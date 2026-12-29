# Why Max Compression Is a Mistake in Real-Time Systems: Brotli vs. Gzip in Practice

If you operate high-frequency WebSocket or streaming services, you already know the pattern: repetitive JSON payloads (order book snapshots, state updates, event batches) burn through egress bandwidth fast. A structured snapshot with a few hundred entries repeating keys like `"price"`, `"quantity"`, `"orders"`, and `"updated_at"` quickly hits tens of kilobytes per message.

When bandwidth bills climb, teams often reach for compression and fall for a classic myth: **"if compression helps, just crank it to max (`gzip -9` or `brotli -11`)"**.

That intuition works for static assets served through a CDN, where you compress once and serve millions of times. In real-time streaming, you compress **on every message**, right inside the critical latency path, competing for CPU with serialization, networking, and socket writes.

To measure the actual trade-off instead of guessing, I built a reproducible Go benchmark comparing stdlib `compress/gzip` against `github.com/andybalholm/brotli` on two representative JSON payloads: a short event (`small`) and a structured snapshot (`large`).

---

## Execution Environment

All numbers in this article come verbatim from the run recorded in [`results/terminal_output.txt`](../results/terminal_output.txt):

| Item | Value |
| --- | --- |
| **OS** | Fedora Linux 44 (Workstation Edition) — kernel `7.3.8-200.fc44.x86_64` |
| **Architecture** | `amd64` |
| **CPU** | `Intel(R) Xeon(R) CPU E3-1240 v5 @ 3.50GHz` (8 logical CPUs) |
| **Memory** | `15.5 GiB` |
| **Go** | `go1.26.11-X:nodwarf5` (`GOMAXPROCS=1`) |
| **Brotli** | `github.com/andybalholm/brotli v1.3.0` |
| **Timestamp (UTC)** | `2026-12-28T22:58:22Z` |

---

## Methodology

To measure realistic compression cost rather than allocator and GC overhead, the benchmark follows production-minded practices:

1. **Deterministic synthetic payloads** (fixed seed `PCG(42, 1337)`):
   - `small` (`201 bytes`): single tick event (`type`, `channel`, `symbol`, `price`, `quantity`, `side`, `sequence`, `timestamp`, `trade_id`).
   - `large` (`28509 bytes`): order book snapshot with 160 `bids` and 160 `asks`, each containing `price`, `quantity`, `orders`, and `updated_at`.
2. **Buffer and writer reuse**: a single `bytes.Buffer` and reused writer instances (`Reset(&buf)`) across all iterations.
3. **Lossless verification and warm-up**: before timing, the benchmark decompresses the first output to confirm lossless round-trip integrity and runs a warm-up (`50` iterations for fast levels, `5` for `brotli-11`).
4. **Single-core isolation**: `runtime.GOMAXPROCS(1)` to measure true per-core throughput.
5. **Explicit iteration counts (`N`)**: slower levels use fewer iterations to keep total runtime reasonable while remaining stable; every row reports the exact `N`.
6. **Illustrative monthly egress scenario** (decimal GB = 10⁹ bytes):

```text
compressed_bytes * 30,000 msg/cycle * 1 cycle/s * 2,592,000 s/month / 1,000,000,000
```

That represents 30,000 messages per cycle, at 1 cycle per second, over 30 days (`77,760,000,000` messages/month). Applying that rate directly to `large` snapshots gives an illustrative upper-bound ceiling (~2.2 PB/month uncompressed); in real production traffic, most of the 30k msg/s consists of small ticks/deltas and only a fraction are full snapshots.

---

## Measured Results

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

### Payload Reduction vs. p95 Latency (`large`)

![Payload Reduction vs. p95 Latency — Large JSON](../results/size_vs_latency_large.png)

### Small vs. Large Payloads

![Compression Ratio: Small Tick vs. Large Snapshot](../results/size_comparison_small_vs_large.png)

### Single-Core Throughput

![Single-Core Compression Throughput](../results/throughput_comparison.png)

---

## Finding the Sweet Spot (and Watching Max Levels Fall Off a Cliff)

On the `large` payload (`28509 bytes`), diminishing returns kick in almost immediately:

- Moving from `none` to **`gzip-1`** shrinks each message from `28509` to `3158` bytes (**`88.92%`** reduction). In the illustrative 30,000 msg/s scenario, monthly egress drops from `2216859.84` GB to `245566.08` GB — saving `1971293.76` GB/month — at `127.98 µs` p95 and `10762.4` msg/s on a single core.
- **`gzip-4`** trims another `237` bytes (`+0.83` pp), but p95 jumps `1.68×` (`215.32 µs`) and throughput nearly halves (`5771.1` msg/s).
- **`gzip-9`** saves `631` bytes beyond `gzip-1` (`+2.22` pp), while p95 spikes **`10.64×`** (`1361.87 µs`) and throughput drops `12.58×` (`855.6` msg/s).
- **`brotli-6`** reaches `91.62%` (`2390` bytes, `+2.70` pp over `gzip-1`), at **`7.04×` higher p95** (`900.50 µs`) and `1622.7` msg/s.
- **`brotli-11`** hits `92.87%` (`2032` bytes). Relative to `gzip-1`, that is only **`+3.95` percentage points** (`1126` bytes) of extra savings — in exchange for **`518.90×` higher p95 latency** (`66408.78 µs`, ~66 ms per message) and **`698.86×` lower throughput** (`15.4` msg/s on 1 core).
- Even comparing `brotli-6` to `brotli-11`, you trade **`73.75×` p95 latency** for just `+1.25` pp (`358` bytes).

To make the infrastructure cost concrete, here is a naive linear core estimate (`30,000 / single-core msg/s`, excluding JSON marshaling, networking, and scheduler overhead):

- `gzip-1`: **~2.79 cores**
- `gzip-4`: **~5.20 cores**
- `brotli-1`: **~3.27 cores**
- `brotli-4`: **~11.53 cores**
- `brotli-6`: **~18.49 cores**
- `gzip-9`: **~35.06 cores**
- `brotli-11`: **~1948.05 cores**

At that point, the question stops being "how many bytes can we shave?" and becomes "how many CPU cores are we willing to pay for the last 1%?".

---

## What About Small Payloads (`small`, 201 bytes)?

The `201`-byte tick event highlights the second common mistake: blindly compressing every frame.

- **`gzip-1`** and **`brotli-1`** save just `20` bytes (`9.95%`), down to `181` bytes. **`gzip-4`** and **`gzip-9`** plateau at `21` bytes saved (`10.45%`) because codec headers and framing eat most of the potential win.
- **`brotli-4`** and **`brotli-6`** score higher ratios (`26.87%` and `28.86%`) thanks to Brotli's built-in static dictionary, yet absolute savings are still only `54`–`58` bytes per message for `41.54 µs` and `36.86 µs` p95.
- **`brotli-11`** saves `66` bytes (`32.84%`) and collapses to `862.7` msg/s at `1361.28 µs` p95.

For even shorter messages (under ~100–120 bytes) or higher-entropy data, header overhead flips the reduction rate **negative** — the compressed output ends up larger than the input. Also note that `gzip-4` and `gzip-9` produced the exact same `180`-byte output on `small`; the minor difference in p95 (`39.33 µs` vs. `37.05 µs`) is normal OS scheduling noise at the tens-of-microseconds scale.

---

## Practical Production Rules

1. **Start at `gzip-1`.** It captures `88.92%` reduction on the `large` JSON payload at `127.98 µs` p95 and `10762.4` msg/s per core. Only consider `brotli-4`/`brotli-6` when egress per GB outweighs the extra CPU bill.
2. **Keep `gzip-9` and `brotli-11` off the hot path.** Max compression levels belong in offline build pipelines for static assets, not real-time streaming.
3. **Set a minimum payload threshold.** Avoid compressing standalone ~200-byte events. Either send them uncompressed or batch multiple events together so repeated keys compress back toward ~90%.
4. **Reuse writers and buffers (`Reset`), with an eye on memory.** Allocating a new `gzip.Writer` or `brotli.Writer` per message turns a compression workload into a GC pressure problem. At the same time, pinning a dedicated writer to every open WebSocket connection adds meaningful memory overhead (especially with Brotli's larger internal state) — on high-concurrency servers, share writers through a `sync.Pool` or bounded pool instead.
5. **Know when to step past Gzip and Brotli.** If both CPU and egress stay tight, benchmark **Zstandard (`zstd`)** for a stronger speed-to-ratio curve in streaming workloads, or drop JSON on the wire in favor of schema-driven binary formats like **Protobuf** or **MessagePack** to eliminate repeated keys before compressing at all.

---

## How to Reproduce

```bash
git clone https://github.com/Otavio-Emanoel/go-brotli-vs-gzip-bench.git
cd go-brotli-vs-gzip-bench
make all

# Or run each step individually:
make bench   # runs go run ./cmd/bench and writes results/*.csv, .json, and .txt
make charts  # runs python3 scripts/generate_charts.py (requires Playwright + Chromium/Chrome)
```

Generated outputs live in `results/` so runs can be compared cleanly across machines and Go versions.
