# Build triangle, run 20261209T180013Z-be282bb02b45

clang 18.1.3 and lld 18.1.3 on a 2-vCPU Linux VM (8 GB RAM). SQLite 3.55.0 (amalgamation + speedtest1, in-memory, size 50) and simdjson 5.4.1 (On-Demand, twitter.json parsed 10,000 times). 5 paired build blocks, 30 interleaved benchmark rounds. Medians; "vs -O2" values are medians of paired differences (same block or same round).

| Project | Setting | Clean build (s) | Extra vs -O2 (s) | Benchmark (s) | Runtime vs -O2 | Stripped size (KiB) | Peak build memory (MiB) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| sqlite | -O2 | 20.16 | +0.00 | 1.202 | +0.0% | 1,282 | 239 |
| sqlite | -O3 | 21.28 | +1.55 | 1.188 | -1.3% | 1,386 | 247 |
| sqlite | -O2 + ThinLTO | 24.01 | +4.02 | 1.200 | -0.5% | 1,284 | 225 |
| sqlite | -O2 + full LTO | 24.80 | +5.24 | 1.181 | -1.4% | 1,295 | 228 |
| simdjson | -O2 | 11.73 | +0.00 | 0.713 | +0.0% | 531 | 299 |
| simdjson | -O3 | 12.26 | +0.41 | 0.707 | -0.6% | 535 | 299 |
| simdjson | -O2 + ThinLTO | 13.15 | +1.44 | 0.700 | -1.5% | 502 | 299 |
| simdjson | -O2 + full LTO | 13.70 | +1.81 | 0.704 | -1.3% | 502 | 299 |

Threshold, set before the run: adopt a setting over -O2 for release if it cuts benchmark runtime by at least 5% and its build fits in memory. No setting met it.

Not in this run: build plus tests (SQLite's tests need Tcl; simdjson's take too long on 2 cores) and Rust/ripgrep (its crates.io dependencies can't be downloaded on this machine).

Reproduce: `experiments/build_triangle/fetch.sh`, then `python3 bench.py build build_triangle`, `python3 experiments/build_triangle/analyze.py <run>` and `python3 experiments/build_triangle/figures.py <run> --canvas 1:1`.
