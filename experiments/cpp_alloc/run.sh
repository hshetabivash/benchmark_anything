#!/usr/bin/env bash
# Build at -O2 (all comparisons) and -O0 (the reading comparison only), run, and
# write results/<UTC stamp>/ with samples.csv and run.json.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
out="$here/results/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$out"
for opt in O2 O0 O3; do
  g++ -std=c++20 -$opt -DBUILD="\"$opt\"" "$here/alloc_bench.cpp" -o "$out/bench_$opt"
done
"$out/bench_O2" > "$out/samples_O2.csv"
"$out/bench_O0" reading > "$out/samples_O0.csv"
"$out/bench_O3" reading > "$out/samples_O3.csv"
{ cat "$out/samples_O2.csv"; tail -n +2 "$out/samples_O0.csv"; tail -n +2 "$out/samples_O3.csv"; } > "$out/samples.csv"
rm "$out"/samples_O?.csv "$out"/bench_O*
python3 - "$out" <<'PY'
import json, platform, subprocess, sys
def run(*c): return subprocess.run(c, capture_output=True, text=True).stdout.strip()
cpu = next((l.split(":", 1)[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name")), "")
mem = next(int(l.split()[1]) for l in open("/proc/meminfo") if l.startswith("MemTotal"))
json.dump(dict(compiler=run("g++", "--version").splitlines()[0], libc=platform.libc_ver(), flags="-std=c++20 -O2 (reading also -O0 and -O3)",
               cpu=cpu, cpus=run("nproc"), mem_kib=mem, kernel=platform.release(), rounds=21,
               commit=run("git", "-C", sys.argv[1], "rev-parse", "HEAD")),
          open(f"{sys.argv[1]}/run.json", "w"), indent=2)
PY
echo "$out"
