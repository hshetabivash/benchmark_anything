"""glibc malloc's moving mmap threshold: python3 experiments/malloc_threshold/run.py [--iters 50] [--rounds 7]

One C program (bufloop.c) does malloc(n), memset the whole buffer, free, in a
loop, and reports every iteration: time, minor page faults, whether the block
came from mmap or the heap, and RSS after free. The program never changes;
glibc's behaviour is switched from outside with GLIBC_TUNABLES:

  default      dynamic threshold (starts at 128 KiB, rises on free, capped near 32 MiB)
  pinned_128k  mmap_threshold=131072: big blocks always mmap, munmap on free
  mmap_off     mmap_max=0: heap only, but free() still trims the heap top
  keep         mmap_max=0 + huge trim_threshold: heap only, memory never handed back

Any MALLOC_* or GLIBC_TUNABLES already in the environment is recorded and
removed first; such variables silently change what "default" means.

Output: runs/malloc_threshold/<id>/ with samples.csv, edge.json, syscalls.csv
and run.json. Summarise with analyze.py.
"""
import argparse
import csv
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import platform
import random
import re
import shutil
import subprocess
import tempfile
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CFLAGS = ["-O2"]
KIB = 1024
MIB = 1024 * 1024

VARIANTS = {
    "default": "",
    "pinned_128k": "glibc.malloc.mmap_threshold=131072",
    "mmap_off": "glibc.malloc.mmap_max=0",
    "keep": "glibc.malloc.mmap_max=0:glibc.malloc.trim_threshold=4294967296",
}
LABELS = {
    "default": "glibc default (moving threshold)",
    "pinned_128k": "threshold pinned at 128 KiB",
    "mmap_off": "heap only, trimmed on free",
    "keep": "heap only, never trimmed",
}
# below, at and above the cap on the moving threshold
SIZES_KIB = [256, 1024, 4096, 16384, 30720, 32760, 32768, 33792, 49152, 65536]


def load_bench():
    spec = importlib.util.spec_from_file_location("bench", ROOT / "bench.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def clean_env():
    env = {k: v for k, v in os.environ.items()}
    found = {k: env.pop(k) for k in list(env) if k.startswith("MALLOC_") or k == "GLIBC_TUNABLES"}
    return env, found


def run_loop(binary, env, variant, size, iters):
    e = dict(env)
    if VARIANTS[variant]:
        e["GLIBC_TUNABLES"] = VARIANTS[variant]
    out = subprocess.run([str(binary), str(size), str(iters)], env=e, capture_output=True, text=True, check=True)
    rows = [line.split(",") for line in out.stdout.strip().splitlines()]
    assert len(rows) == iters and all(int(r[0]) == size for r in rows), "bufloop output malformed"
    return rows


def find_edge(binary, env):
    """Largest request whose block, once freed, sends the next request of that size to the heap."""
    def learns(n):
        return run_loop(binary, env, "default", n, 2)[1][4] == "heap"
    lo, hi = 32 * MIB - 64 * KIB, 32 * MIB
    assert learns(lo) and not learns(hi), "edge is not between 32 MiB - 64 KiB and 32 MiB"
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (mid, hi) if learns(mid) else (lo, mid)
    return lo


def syscalls(binary, env, variant, size, iters):
    """mmap/munmap/brk calls for one loop, from strace -c (not timed)."""
    if not shutil.which("strace"):
        return None
    with tempfile.NamedTemporaryFile(suffix=".txt") as log:
        e = dict(env)
        if VARIANTS[variant]:
            e["GLIBC_TUNABLES"] = VARIANTS[variant]
        subprocess.run(["strace", "-f", "-c", "-e", "trace=mmap,munmap,brk", "-o", log.name,
                        str(binary), str(size), str(iters)], env=e, capture_output=True, check=True)
        counts = {}
        for line in Path(log.name).read_text().splitlines():
            parts = line.split()
            if parts and parts[-1] in ("mmap", "munmap", "brk"):
                counts[parts[-1]] = int(parts[3]) if len(parts) >= 5 and parts[3].isdigit() else int(parts[-2])
        return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--iters", type=int, default=50, help="loop iterations per process")
    parser.add_argument("--rounds", type=int, default=7, help="fresh processes per (size, variant)")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    bench = load_bench()
    env, found = clean_env()
    timestamp = datetime.now(timezone.utc)
    run_id = timestamp.strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:12]
    parent = ROOT / "runs" / "malloc_threshold"
    parent.mkdir(parents=True, exist_ok=True)
    order = random.Random(args.seed)

    with tempfile.TemporaryDirectory(dir=parent) as staging:
        stage = Path(staging)
        data = stage / "result"
        data.mkdir()
        binary = stage / "bufloop"
        subprocess.run(["gcc", *CFLAGS, str(HERE / "bufloop.c"), "-o", str(binary)], check=True)

        # 1. every (size, variant) in a fresh process, order shuffled each round
        cells = [(kib * KIB, v) for kib in SIZES_KIB for v in VARIANTS]
        with (data / "samples.csv").open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["round", "variant", "size_bytes", "iter", "ns", "minflt", "source", "rss_kib"])
            for round_id in range(1, args.rounds + 1):
                order.shuffle(cells)
                for size, variant in cells:
                    for row in run_loop(binary, env, variant, size, args.iters):
                        writer.writerow([round_id, variant, *row])
                f.flush()
                print(f"round {round_id}/{args.rounds}", flush=True)

        # 2. exact edge of the moving threshold
        edge = find_edge(binary, env)
        (data / "edge.json").write_text(json.dumps(dict(
            last_learning_request_bytes=edge, below_32_mib_bytes=32 * MIB - edge), indent=2) + "\n")
        print(f"edge: {edge} bytes (32 MiB - {32 * MIB - edge})", flush=True)

        # 3. system calls for one 10-iteration loop at the two sizes either side of the edge
        with (data / "syscalls.csv").open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["variant", "size_bytes", "iters", "mmap", "munmap", "brk"])
            for kib in (32760, 32768):
                for variant in VARIANTS:
                    c = syscalls(binary, env, variant, kib * KIB, 10)
                    if c is not None:
                        writer.writerow([variant, kib * KIB, 10, c.get("mmap", 0), c.get("munmap", 0), c.get("brk", 0)])

        cc = subprocess.check_output(["gcc", "--version"], text=True).splitlines()[0]
        thp = Path("/sys/kernel/mm/transparent_hugepage/enabled")
        meta = dict(
            experiment="malloc_threshold", run_id=run_id, utc=timestamp.isoformat(), seed=args.seed,
            iters=args.iters, rounds=args.rounds, sizes_kib=SIZES_KIB,
            variants={v: dict(glibc_tunables=VARIANTS[v], label=LABELS[v]) for v in VARIANTS},
            workload="malloc(n); memset(p, x, n); free(p); per iteration, timed with CLOCK_MONOTONIC "
                     "around all three; single thread (main arena)",
            steady_state="iterations 2 and later; iteration 0 always faults its pages in",
            compiler=cc, cflags=CFLAGS, glibc=os.confstr("CS_GNU_LIBC_VERSION"),
            kernel=platform.release(), thp=thp.read_text().strip() if thp.exists() else None,
            page_size=os.sysconf("SC_PAGE_SIZE"),
            malloc_env_cleared=found, cpu=bench.cpu_name(), logical_cpus=os.cpu_count(),
            commit=bench.git_info("rev-parse", "HEAD"), git_status=bench.git_info("status", "--porcelain"),
        )
        (data / "run.json").write_text(json.dumps(meta, indent=2) + "\n")
        destination = parent / run_id
        shutil.move(str(data), destination)
    print(destination)


if __name__ == "__main__":
    main()
