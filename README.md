# go-brotli-vs-gzip-bench

Reproducible Go benchmark comparing stdlib `compress/gzip` and `github.com/andybalholm/brotli` for high-frequency real-time JSON streaming / WebSocket payloads (small tick events vs. large repetitive snapshots).

**Articles:**
- **English:** [Why Max Compression Is a Mistake in Real-Time Systems: Brotli vs. Gzip in Practice](article/brotli-vs-gzip-realtime-en.md)
- **Português:** [Por que comprimir no máximo é um erro em tempo real: Brotli vs. Gzip na prática](article/brotli-vs-gzip-tempo-real.md)

![Summary Card](results/summary_card.png)

---

## Execution Environment

Recorded directly in [`results/terminal_output.txt`](results/terminal_output.txt) and [`results/benchmark_results.json`](results/benchmark_results.json):

| Field | Value |
| --- | --- |
| **Timestamp (UTC)** | `2026-12-28T22:58:22Z` |
| **OS** | `Fedora Linux 44 (Workstation Edition)` (kernel `7.3.8-200.fc44.x86_64`) |
| **Architecture** | `amd64` |
| **CPU** | `Intel(R) Xeon(R) CPU E3-1240 v5 @ 3.50GHz` (8 logical CPUs) |
| **Memory** | `15.5 GiB` |
| **Go Version** | `go1.26.11-X:nodwarf5` (`GOMAXPROCS=1`) |
| **Brotli Package** | `github.com/andybalholm/brotli v1.3.0` |
| **Payloads** | `small`: `201` bytes (single tick JSON) · `large`: `28509` bytes (order book snapshot: 160 bids + 160 asks), deterministic seed `PCG(42, 1337)` |

---

## Summary Results

All writers and buffers are reused (`Reset`) inside the measured loop after warm-up and a lossless round-trip decompression check. Illustrative monthly egress assumes decimal GB (`10^9` bytes):

```text
compressed_bytes * 30,000 msg/cycle * 1 cycle/s * 2,592,000 s/month / 1,000,000,000
```

| Payload | Algorithm | N | Orig (B) | Comp (B) | Reduction (%) | p50 (µs) | p95 (µs) | p99 (µs) | msg/s (1 core) | Egress (GB/mo) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `small` | `none` | 50000 | 201 | 201 | 0.00 | 0.06 | 0.06 | 0.08 | 9781345.8 | 15629.76 |
| `small` | `gzip-1` | 5000 | 201 | 181 | 9.95 | 8.06 | 18.67 | 29.95 | 95613.2 | 14074.56 |
| `small` | `gzip-4` | 5000 | 201 | 180 | 10.45 | 21.93 | 39.33 | 61.91 | 38476.1 | 13996.80 |
| `small` | `gzip-9` | 5000 | 201 | 180 | 10.45 | 21.96 | 37.05 | 52.71 | 41753.1 | 13996.80 |
| `small` | `brotli-1` | 5000 | 201 | 181 | 9.95 | 7.44 | 10.09 | 22.48 | 123622.4 | 14074.56 |
| `small` | `brotli-4` | 5000 | 201 | 147 | 26.87 | 22.62 | 41.54 | 58.54 | 39304.4 | 11430.72 |
| `small` | `brotli-6` | 2000 | 201 | 143 | 28.86 | 22.12 | 36.86 | 52.71 | 41840.4 | 11119.68 |
| `small` | `brotli-11` | 200 | 201 | 135 | 32.84 | 1128.81 | 1361.28 | 1592.79 | 862.7 | 10497.60 |
| `large` | `none` | 20000 | 28509 | 28509 | 0.00 | 0.64 | 0.70 | 0.89 | 1349446.5 | 2216859.84 |
| `large` | `gzip-1` | 1000 | 28509 | 3158 | 88.92 | 85.65 | 127.98 | 163.63 | 10762.4 | 245566.08 |
| `large` | `gzip-4` | 1000 | 28509 | 2921 | 89.75 | 165.71 | 215.32 | 278.42 | 5771.1 | 227136.96 |
| `large` | `gzip-9` | 1000 | 28509 | 2527 | 91.14 | 1125.00 | 1361.87 | 1470.52 | 855.6 | 196499.52 |
| `large` | `brotli-1` | 1000 | 28509 | 3227 | 88.68 | 86.21 | 175.89 | 197.48 | 9160.7 | 250931.52 |
| `large` | `brotli-4` | 500 | 28509 | 2646 | 90.72 | 356.80 | 607.90 | 628.63 | 2601.3 | 205752.96 |
| `large` | `brotli-6` | 250 | 28509 | 2390 | 91.62 | 565.99 | 900.50 | 1045.71 | 1622.7 | 185846.40 |
| `large` | `brotli-11` | 30 | 28509 | 2032 | 92.87 | 64757.29 | 66408.78 | 66690.82 | 15.4 | 158008.32 |

Raw exports: [`results/benchmark_results.csv`](results/benchmark_results.csv) · [`results/benchmark_results.json`](results/benchmark_results.json) · [`results/terminal_output.txt`](results/terminal_output.txt)

---

## Charts

### Payload Reduction vs. p95 Latency (`large`)
![Payload Reduction vs. p95 Latency — Large JSON](results/size_vs_latency_large.png)

### Compression Ratio: Small Tick vs. Large Snapshot
![Compression Ratio: Small Tick vs. Large Snapshot](results/size_comparison_small_vs_large.png)

### Single-Core Throughput (msg/s)
![Single-Core Compression Throughput](results/throughput_comparison.png)

---

## How to Reproduce

### Requirements
- Go (`1.26+` tested; uses `math/rand/v2` and `slices`, so Go `1.22+` works)
- Python 3 with `playwright` and a Chromium/Google Chrome binary (only needed to regenerate PNG charts)

### Using Make
```bash
# Run benchmark and regenerate all charts + summary card
make all

# Run only the Go benchmark
make bench

# Regenerate only charts from results/benchmark_results.json
make charts
```

### Manual Commands
```bash
go run ./cmd/bench
python3 scripts/generate_charts.py
```

---

## Repository Structure

```text
.
├── article/
│   ├── brotli-vs-gzip-realtime-en.md   # English technical article
│   └── brotli-vs-gzip-tempo-real.md    # Portuguese technical article
├── cmd/
│   └── bench/
│       └── main.go                     # Reproducible Go benchmark
├── results/
│   ├── benchmark_results.csv           # Tabular benchmark data
│   ├── benchmark_results.json          # Structured data + environment metadata
│   ├── size_comparison_small_vs_large.png
│   ├── size_vs_latency_large.png
│   ├── summary_card.html               # HTML source for social summary card
│   ├── summary_card.png                # Rendered summary card image
│   ├── terminal_output.txt             # Exact console output from run
│   └── throughput_comparison.png
├── scripts/
│   └── generate_charts.py              # Playwright SVG/HTML chart generator
├── .gitignore
├── go.mod
├── go.sum
├── LICENSE
├── Makefile
└── README.md
```

---

## License

MIT License — see [LICENSE](LICENSE).
