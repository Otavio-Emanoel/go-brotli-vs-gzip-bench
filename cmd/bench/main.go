package main

import (
	"bufio"
	"bytes"
	"compress/gzip"
	"encoding/csv"
	"encoding/json"
	"fmt"
	"io"
	"math"
	"math/rand/v2"
	"os"
	"path/filepath"
	"runtime"
	"slices"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/andybalholm/brotli"
)

const (
	resultsDir          = "results"
	messagesPerCycle    = 30_000
	cyclesPerSecond     = 1.0
	secondsPerMonth     = 30 * 24 * 60 * 60 // 2,592,000 s
	totalMessagesMonth  = messagesPerCycle * cyclesPerSecond * secondsPerMonth
	bytesPerDecimalGB   = 1e9
	brotliModuleVersion = "github.com/andybalholm/brotli v1.3.0"
)

type TickEvent struct {
	Type      string `json:"type"`
	Channel   string `json:"channel"`
	Symbol    string `json:"symbol"`
	Price     string `json:"price"`
	Quantity  string `json:"quantity"`
	Side      string `json:"side"`
	Sequence  uint64 `json:"sequence"`
	Timestamp string `json:"timestamp"`
	TradeID   string `json:"trade_id"`
}

type BookLevel struct {
	Price     string `json:"price"`
	Quantity  string `json:"quantity"`
	Orders    int    `json:"orders"`
	UpdatedAt string `json:"updated_at"`
}

type OrderBookSnapshot struct {
	Type      string      `json:"type"`
	Channel   string      `json:"channel"`
	Symbol    string      `json:"symbol"`
	Sequence  uint64      `json:"sequence"`
	Timestamp string      `json:"timestamp"`
	Bids      []BookLevel `json:"bids"`
	Asks      []BookLevel `json:"asks"`
}

type Environment struct {
	CPUModel     string `json:"cpu_model"`
	LogicalCPUs  int    `json:"logical_cpus"`
	MemoryTotal  string `json:"memory_total"`
	MemoryBytes  uint64 `json:"memory_bytes"`
	OS           string `json:"os"`
	Kernel       string `json:"kernel"`
	Arch         string `json:"arch"`
	GoVersion    string `json:"go_version"`
	BrotliPkg    string `json:"brotli_package"`
	GOMAXPROCS   int    `json:"gomaxprocs"`
	TimestampUTC string `json:"timestamp_utc"`
}

type EgressScenario struct {
	MessagesPerCycle     int     `json:"messages_per_cycle"`
	CyclesPerSecond      float64 `json:"cycles_per_second"`
	DaysPerMonth         int     `json:"days_per_month"`
	SecondsPerMonth      int     `json:"seconds_per_month"`
	TotalMessagesMonth   float64 `json:"total_messages_per_month"`
	Unit                 string  `json:"unit"`
	Formula              string  `json:"formula"`
}

type PayloadInfo struct {
	Name        string `json:"name"`
	Description string `json:"description"`
	Bytes       int    `json:"bytes"`
}

type BenchmarkResult struct {
	Payload             string  `json:"payload"`
	Algorithm           string  `json:"algorithm"`
	Level               int     `json:"level"`
	Label               string  `json:"label"`
	Iterations          int     `json:"iterations"`
	Warmup              int     `json:"warmup"`
	OriginalBytes       int     `json:"original_bytes"`
	CompressedBytes     int     `json:"compressed_bytes"`
	ReductionPct        float64 `json:"reduction_pct"`
	P50Us               float64 `json:"p50_us"`
	P95Us               float64 `json:"p95_us"`
	P99Us               float64 `json:"p99_us"`
	ThroughputMsgPerSec float64 `json:"throughput_msg_per_sec"`
	MonthlyEgressGB     float64 `json:"monthly_egress_gb"`
}

type BenchmarkOutput struct {
	Environment    Environment       `json:"environment"`
	EgressScenario EgressScenario    `json:"egress_scenario"`
	Payloads       []PayloadInfo     `json:"payloads"`
	Results        []BenchmarkResult `json:"results"`
}

type benchCase struct {
	algorithm string
	level     int
	warmup    int
	itersSmall int
	itersLarge int
}

func roundTo(v float64, decimals int) float64 {
	factor := math.Pow(10, float64(decimals))
	return math.Round(v*factor) / factor
}

func percentileUs(sorted []time.Duration, p float64) float64 {
	n := len(sorted)
	if n == 0 {
		return 0
	}
	idx := int(math.Ceil(p*float64(n))) - 1
	if idx < 0 {
		idx = 0
	}
	if idx >= n {
		idx = n - 1
	}
	return float64(sorted[idx].Nanoseconds()) / 1000.0
}

func generateSmallPayload(rng *rand.Rand) ([]byte, error) {
	baseTS := time.Date(2026, 6, 15, 14, 30, 0, 0, time.UTC)
	price := 64250.0 + float64(rng.IntN(5000))/100.0
	qty := 0.005 + float64(rng.IntN(2500))/10000.0
	seq := uint64(10_485_760 + rng.IntN(5000))
	tradeID := fmt.Sprintf("trd-%012d-%04x", seq, rng.IntN(0xFFFF))

	evt := TickEvent{
		Type:      "tick",
		Channel:   "trades",
		Symbol:    "BTC-USD",
		Price:     fmt.Sprintf("%.2f", price),
		Quantity:  fmt.Sprintf("%.6f", qty),
		Side:      "buy",
		Sequence:  seq,
		Timestamp: baseTS.Add(time.Duration(rng.IntN(999)) * time.Millisecond).Format(time.RFC3339Nano),
		TradeID:   tradeID,
	}

	data, err := json.Marshal(evt)
	if err != nil {
		return nil, err
	}
	if len(data) < 200 || len(data) > 350 {
		return nil, fmt.Errorf("small payload size %d bytes outside required range [200, 350]", len(data))
	}
	return data, nil
}

func generateLargePayload(rng *rand.Rand) ([]byte, error) {
	const levelsPerSide = 160
	baseTS := time.Date(2026, 6, 15, 14, 30, 0, 0, time.UTC)
	midPrice := 64250.00
	bids := make([]BookLevel, levelsPerSide)
	asks := make([]BookLevel, levelsPerSide)

	for i := 0; i < levelsPerSide; i++ {
		bidPrice := midPrice - 0.50*float64(i+1)
		bidQty := 0.05 + float64(rng.IntN(800))/100.0
		bids[i] = BookLevel{
			Price:     fmt.Sprintf("%.2f", bidPrice),
			Quantity:  fmt.Sprintf("%.4f", bidQty),
			Orders:    1 + rng.IntN(24),
			UpdatedAt: baseTS.Add(-time.Duration(rng.IntN(1500)) * time.Millisecond).Format(time.RFC3339),
		}

		askPrice := midPrice + 0.50*float64(i+1)
		askQty := 0.05 + float64(rng.IntN(800))/100.0
		asks[i] = BookLevel{
			Price:     fmt.Sprintf("%.2f", askPrice),
			Quantity:  fmt.Sprintf("%.4f", askQty),
			Orders:    1 + rng.IntN(24),
			UpdatedAt: baseTS.Add(-time.Duration(rng.IntN(1500)) * time.Millisecond).Format(time.RFC3339),
		}
	}

	snap := OrderBookSnapshot{
		Type:      "snapshot",
		Channel:   "orderbook",
		Symbol:    "BTC-USD",
		Sequence:  uint64(10_485_760 + rng.IntN(5000)),
		Timestamp: baseTS.Format(time.RFC3339Nano),
		Bids:      bids,
		Asks:      asks,
	}

	data, err := json.Marshal(snap)
	if err != nil {
		return nil, err
	}
	if len(data) < 20_000 || len(data) > 40_000 {
		return nil, fmt.Errorf("large payload size %d bytes outside required range [20000, 40000]", len(data))
	}
	return data, nil
}

func runCase(payloadName string, payload []byte, bc benchCase) (BenchmarkResult, error) {
	iters := bc.itersSmall
	if payloadName == "large" {
		iters = bc.itersLarge
	}

	var buf bytes.Buffer
	buf.Grow(len(payload))

	var gzWriter *gzip.Writer
	var brWriter *brotli.Writer
	var err error

	switch bc.algorithm {
	case "gzip":
		gzWriter, err = gzip.NewWriterLevel(&buf, bc.level)
		if err != nil {
			return BenchmarkResult{}, fmt.Errorf("gzip writer init (level %d): %w", bc.level, err)
		}
	case "brotli":
		brWriter = brotli.NewWriterLevel(&buf, bc.level)
	}

	compressOnce := func() error {
		buf.Reset()
		switch bc.algorithm {
		case "none":
			_, werr := buf.Write(payload)
			return werr
		case "gzip":
			gzWriter.Reset(&buf)
			if _, werr := gzWriter.Write(payload); werr != nil {
				return werr
			}
			return gzWriter.Close()
		case "brotli":
			brWriter.Reset(&buf)
			if _, werr := brWriter.Write(payload); werr != nil {
				return werr
			}
			return brWriter.Close()
		default:
			return fmt.Errorf("unknown algorithm: %s", bc.algorithm)
		}
	}

	verifyRoundTrip := func(compressed []byte) error {
		switch bc.algorithm {
		case "none":
			if !bytes.Equal(compressed, payload) {
				return fmt.Errorf("none round-trip mismatch")
			}
			return nil
		case "gzip":
			r, rerr := gzip.NewReader(bytes.NewReader(compressed))
			if rerr != nil {
				return rerr
			}
			defer r.Close()
			got, rerr := io.ReadAll(r)
			if rerr != nil {
				return rerr
			}
			if !bytes.Equal(got, payload) {
				return fmt.Errorf("gzip level %d round-trip mismatch", bc.level)
			}
			return nil
		case "brotli":
			r := brotli.NewReader(bytes.NewReader(compressed))
			got, rerr := io.ReadAll(r)
			if rerr != nil {
				return rerr
			}
			if !bytes.Equal(got, payload) {
				return fmt.Errorf("brotli level %d round-trip mismatch", bc.level)
			}
			return nil
		default:
			return fmt.Errorf("unknown algorithm: %s", bc.algorithm)
		}
	}

	// Warm-up and lossless round-trip verification
	for i := 0; i < bc.warmup; i++ {
		if err := compressOnce(); err != nil {
			return BenchmarkResult{}, err
		}
		if i == 0 {
			if err := verifyRoundTrip(buf.Bytes()); err != nil {
				return BenchmarkResult{}, err
			}
		}
	}
	compressedSize := buf.Len()

	// Measured loop
	runtime.GC()
	durations := make([]time.Duration, iters)
	loopStart := time.Now()
	for i := 0; i < iters; i++ {
		t0 := time.Now()
		if err := compressOnce(); err != nil {
			return BenchmarkResult{}, err
		}
		durations[i] = time.Since(t0)
	}
	loopElapsed := time.Since(loopStart)

	if buf.Len() != compressedSize {
		return BenchmarkResult{}, fmt.Errorf("non-deterministic compressed size for %s %s-%d: %d vs %d",
			payloadName, bc.algorithm, bc.level, buf.Len(), compressedSize)
	}

	slices.Sort(durations)

	origBytes := len(payload)
	reductionPct := (1.0 - float64(compressedSize)/float64(origBytes)) * 100.0
	throughput := float64(iters) / loopElapsed.Seconds()
	monthlyEgressGB := float64(compressedSize) * totalMessagesMonth / bytesPerDecimalGB

	label := bc.algorithm
	if bc.algorithm != "none" {
		label = fmt.Sprintf("%s-%d", bc.algorithm, bc.level)
	}

	return BenchmarkResult{
		Payload:             payloadName,
		Algorithm:           bc.algorithm,
		Level:               bc.level,
		Label:               label,
		Iterations:          iters,
		Warmup:              bc.warmup,
		OriginalBytes:       origBytes,
		CompressedBytes:     compressedSize,
		ReductionPct:        roundTo(reductionPct, 2),
		P50Us:               roundTo(percentileUs(durations, 0.50), 2),
		P95Us:               roundTo(percentileUs(durations, 0.95), 2),
		P99Us:               roundTo(percentileUs(durations, 0.99), 2),
		ThroughputMsgPerSec: roundTo(throughput, 1),
		MonthlyEgressGB:     roundTo(monthlyEgressGB, 2),
	}, nil
}

func readCPUModel() string {
	f, err := os.Open("/proc/cpuinfo")
	if err != nil {
		return "unknown"
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		line := sc.Text()
		if strings.HasPrefix(line, "model name") {
			if _, val, ok := strings.Cut(line, ":"); ok {
				return strings.TrimSpace(val)
			}
		}
	}
	return "unknown"
}

func readMemoryTotal() (string, uint64) {
	f, err := os.Open("/proc/meminfo")
	if err != nil {
		return "unknown", 0
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		line := sc.Text()
		if strings.HasPrefix(line, "MemTotal:") {
			fields := strings.Fields(line)
			if len(fields) >= 2 {
				kb, err := strconv.ParseUint(fields[1], 10, 64)
				if err == nil {
					b := kb * 1024
					gib := float64(b) / (1024 * 1024 * 1024)
					return fmt.Sprintf("%.1f GiB", gib), b
				}
			}
		}
	}
	return "unknown", 0
}

func readOSPrettyName() string {
	f, err := os.Open("/etc/os-release")
	if err != nil {
		return runtime.GOOS
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		line := sc.Text()
		if strings.HasPrefix(line, "PRETTY_NAME=") {
			val := strings.TrimPrefix(line, "PRETTY_NAME=")
			return strings.Trim(val, `"`)
		}
	}
	return runtime.GOOS
}

func readKernelRelease() string {
	var uts syscall.Utsname
	if err := syscall.Uname(&uts); err != nil {
		return "unknown"
	}
	var b strings.Builder
	for _, c := range uts.Release {
		if c == 0 {
			break
		}
		b.WriteByte(byte(c))
	}
	return b.String()
}

func collectEnvironment() Environment {
	memHuman, memBytes := readMemoryTotal()
	return Environment{
		CPUModel:     readCPUModel(),
		LogicalCPUs:  runtime.NumCPU(),
		MemoryTotal:  memHuman,
		MemoryBytes:  memBytes,
		OS:           readOSPrettyName(),
		Kernel:       readKernelRelease(),
		Arch:         runtime.GOARCH,
		GoVersion:    runtime.Version(),
		BrotliPkg:    brotliModuleVersion,
		GOMAXPROCS:   runtime.GOMAXPROCS(0),
		TimestampUTC: time.Now().UTC().Format(time.RFC3339),
	}
}

func writeCSV(path string, results []BenchmarkResult) error {
	f, err := os.Create(path)
	if err != nil {
		return err
	}
	defer f.Close()

	w := csv.NewWriter(f)
	header := []string{
		"payload",
		"algorithm",
		"level",
		"label",
		"iterations",
		"warmup",
		"original_bytes",
		"compressed_bytes",
		"reduction_pct",
		"p50_us",
		"p95_us",
		"p99_us",
		"throughput_msg_per_sec",
		"monthly_egress_gb",
	}
	if err := w.Write(header); err != nil {
		return err
	}

	for _, r := range results {
		row := []string{
			r.Payload,
			r.Algorithm,
			strconv.Itoa(r.Level),
			r.Label,
			strconv.Itoa(r.Iterations),
			strconv.Itoa(r.Warmup),
			strconv.Itoa(r.OriginalBytes),
			strconv.Itoa(r.CompressedBytes),
			fmt.Sprintf("%.2f", r.ReductionPct),
			fmt.Sprintf("%.2f", r.P50Us),
			fmt.Sprintf("%.2f", r.P95Us),
			fmt.Sprintf("%.2f", r.P99Us),
			fmt.Sprintf("%.1f", r.ThroughputMsgPerSec),
			fmt.Sprintf("%.2f", r.MonthlyEgressGB),
		}
		if err := w.Write(row); err != nil {
			return err
		}
	}
	w.Flush()
	return w.Error()
}

func writeJSON(path string, out BenchmarkOutput) error {
	data, err := json.MarshalIndent(out, "", "  ")
	if err != nil {
		return err
	}
	data = append(data, '\n')
	return os.WriteFile(path, data, 0o644)
}

func formatReport(out BenchmarkOutput) string {
	var b strings.Builder
	env := out.Environment

	b.WriteString("=== Gzip vs. Brotli Real-Time JSON Benchmark (Go) ===\n")
	fmt.Fprintf(&b, "Timestamp (UTC): %s\n", env.TimestampUTC)
	fmt.Fprintf(&b, "OS:              %s (kernel %s)\n", env.OS, env.Kernel)
	fmt.Fprintf(&b, "Arch:            %s\n", env.Arch)
	fmt.Fprintf(&b, "CPU:             %s (%d logical CPUs)\n", env.CPUModel, env.LogicalCPUs)
	fmt.Fprintf(&b, "Memory:          %s\n", env.MemoryTotal)
	fmt.Fprintf(&b, "Go Version:      %s (GOMAXPROCS=%d)\n", env.GoVersion, env.GOMAXPROCS)
	fmt.Fprintf(&b, "Brotli Package:  %s\n", env.BrotliPkg)
	b.WriteString("\nPayloads (deterministic seed PCG(42, 1337)):\n")
	for _, p := range out.Payloads {
		fmt.Fprintf(&b, "  - %-6s %6d bytes  (%s)\n", p.Name+":", p.Bytes, p.Description)
	}
	b.WriteString("\nMonthly egress scenario (illustrative, decimal GB = 10^9 bytes):\n")
	fmt.Fprintf(&b, "  %s\n", out.EgressScenario.Formula)
	b.WriteString("\n")

	fmt.Fprintf(&b, "%-7s %-9s %7s %8s %8s %10s %10s %10s %10s %13s %13s\n",
		"PAYLOAD", "ALGO", "N", "ORIG(B)", "COMP(B)", "REDUCT(%)", "P50(us)", "P95(us)", "P99(us)", "MSG/S(1CORE)", "EGRESS(GB/MO)")
	b.WriteString(strings.Repeat("-", 118) + "\n")

	for i, r := range out.Results {
		if i > 0 && out.Results[i-1].Payload != r.Payload {
			b.WriteString(strings.Repeat("-", 118) + "\n")
		}
		fmt.Fprintf(&b, "%-7s %-9s %7d %8d %8d %10.2f %10.2f %10.2f %10.2f %13.1f %13.2f\n",
			r.Payload,
			r.Label,
			r.Iterations,
			r.OriginalBytes,
			r.CompressedBytes,
			r.ReductionPct,
			r.P50Us,
			r.P95Us,
			r.P99Us,
			r.ThroughputMsgPerSec,
			r.MonthlyEgressGB,
		)
	}
	b.WriteString(strings.Repeat("-", 118) + "\n")
	return b.String()
}

func main() {
	runtime.GOMAXPROCS(1)

	rng := rand.New(rand.NewPCG(42, 1337))
	smallPayload, err := generateSmallPayload(rng)
	if err != nil {
		fmt.Fprintf(os.Stderr, "error generating small payload: %v\n", err)
		os.Exit(1)
	}
	largePayload, err := generateLargePayload(rng)
	if err != nil {
		fmt.Fprintf(os.Stderr, "error generating large payload: %v\n", err)
		os.Exit(1)
	}

	payloads := []struct {
		info PayloadInfo
		data []byte
	}{
		{
			info: PayloadInfo{
				Name:        "small",
				Description: "Single real-time tick JSON event",
				Bytes:       len(smallPayload),
			},
			data: smallPayload,
		},
		{
			info: PayloadInfo{
				Name:        "large",
				Description: "Order book snapshot JSON (160 bids + 160 asks)",
				Bytes:       len(largePayload),
			},
			data: largePayload,
		},
	}

	cases := []benchCase{
		{algorithm: "none", level: 0, warmup: 50, itersSmall: 50_000, itersLarge: 20_000},
		{algorithm: "gzip", level: 1, warmup: 50, itersSmall: 5_000, itersLarge: 1_000},
		{algorithm: "gzip", level: 4, warmup: 50, itersSmall: 5_000, itersLarge: 1_000},
		{algorithm: "gzip", level: 9, warmup: 50, itersSmall: 5_000, itersLarge: 1_000},
		{algorithm: "brotli", level: 1, warmup: 50, itersSmall: 5_000, itersLarge: 1_000},
		{algorithm: "brotli", level: 4, warmup: 50, itersSmall: 5_000, itersLarge: 500},
		{algorithm: "brotli", level: 6, warmup: 50, itersSmall: 2_000, itersLarge: 250},
		{algorithm: "brotli", level: 11, warmup: 5, itersSmall: 200, itersLarge: 30},
	}

	var results []BenchmarkResult
	for _, p := range payloads {
		for _, bc := range cases {
			r, err := runCase(p.info.Name, p.data, bc)
			if err != nil {
				fmt.Fprintf(os.Stderr, "benchmark failed (%s %s-%d): %v\n", p.info.Name, bc.algorithm, bc.level, err)
				os.Exit(1)
			}
			results = append(results, r)
		}
	}

	out := BenchmarkOutput{
		Environment: collectEnvironment(),
		EgressScenario: EgressScenario{
			MessagesPerCycle:   messagesPerCycle,
			CyclesPerSecond:    cyclesPerSecond,
			DaysPerMonth:       30,
			SecondsPerMonth:    secondsPerMonth,
			TotalMessagesMonth: totalMessagesMonth,
			Unit:               "GB (decimal, 10^9 bytes)",
			Formula:            "compressed_bytes * 30,000 msg/cycle * 1 cycle/s * 2,592,000 s/month / 1,000,000,000",
		},
		Payloads: []PayloadInfo{payloads[0].info, payloads[1].info},
		Results:  results,
	}

	if err := os.MkdirAll(resultsDir, 0o755); err != nil {
		fmt.Fprintf(os.Stderr, "error creating results dir: %v\n", err)
		os.Exit(1)
	}

	csvPath := filepath.Join(resultsDir, "benchmark_results.csv")
	jsonPath := filepath.Join(resultsDir, "benchmark_results.json")
	txtPath := filepath.Join(resultsDir, "terminal_output.txt")

	if err := writeCSV(csvPath, results); err != nil {
		fmt.Fprintf(os.Stderr, "error writing CSV: %v\n", err)
		os.Exit(1)
	}
	if err := writeJSON(jsonPath, out); err != nil {
		fmt.Fprintf(os.Stderr, "error writing JSON: %v\n", err)
		os.Exit(1)
	}

	report := formatReport(out)
	if err := os.WriteFile(txtPath, []byte(report), 0o644); err != nil {
		fmt.Fprintf(os.Stderr, "error writing terminal output: %v\n", err)
		os.Exit(1)
	}

	fmt.Print(report)
}
