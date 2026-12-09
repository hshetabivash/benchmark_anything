"""Static vs dynamic linking: python3 experiments/static_dynamic/run.py [--blocks 5]

Builds the same sources with one linking choice changed at a time and
measures what changes: build and link time, binary size, everything that
has to be shipped, the oldest glibc it runs on, whether it runs with no
libc at all, start-up time, run time of real workloads, and how loader
cost grows with the number of shared libraries.

Sources (fetch.sh): Lua 5.5.1, musl 1.2.6, and SQLite 3.55.0's
amalgamation from experiments/build_triangle. Output: runs/static_dynamic/<id>/.
"""
import argparse
import csv
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import tempfile
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SRC = HERE / "sources"
WORK = HERE / "workloads"
MUSL_GCC = str(SRC / "musl-install" / "bin" / "musl-gcc")
AMALGAMATION = ROOT / "experiments" / "build_triangle" / "sources" / "sqlite-amalgamation"

COMMON = ["-O2", "-DNDEBUG"]
# One linking choice per variant; compiler, optimization and everything else fixed.
C_VARIANTS = {
    "dyn_pie":     dict(cc="gcc", cflags=["-fPIE"], ldflags=["-pie"], label="glibc dynamic (default)"),
    "dyn_nopie":   dict(cc="gcc", cflags=["-fno-pie"], ldflags=["-no-pie"], label="glibc dynamic, no PIE"),
    "dyn_lazy":    dict(cc="gcc", cflags=["-fPIE"], ldflags=["-pie", "-Wl,-z,lazy"], label="glibc dynamic, lazy binding"),
    "static":      dict(cc="gcc", cflags=["-fno-pie"], ldflags=["-no-pie", "-static"], label="glibc static"),
    "static_pie":  dict(cc="gcc", cflags=["-fPIE"], ldflags=["-static-pie"], label="glibc static PIE"),
    "musl_static": dict(cc=MUSL_GCC, cflags=["-fno-pie"], ldflags=["-no-pie", "-static"], label="musl static"),
}
CPP_VARIANTS = {
    "cpp_dyn":        dict(cc="g++", cflags=[], ldflags=[], label="libstdc++ dynamic (default)"),
    "cpp_static_std": dict(cc="g++", cflags=[], ldflags=["-static-libstdc++", "-static-libgcc"], label="libstdc++ static"),
    "cpp_static":     dict(cc="g++", cflags=["-fno-pie"], ldflags=["-no-pie", "-static"], label="fully static"),
}
LUA_SOURCES = sorted(p for p in (SRC / "lua").glob("*.c") if p.stem not in ("ltests", "onelua", "luac"))
PROGRAMS = {
    "hello_c":    dict(variants=C_VARIANTS, sources=[WORK / "hello.c"], extra=[], libs=[]),
    "hello_cpp":  dict(variants=CPP_VARIANTS, sources=[WORK / "hello.cpp"], extra=[], libs=[]),
    "lua":        dict(variants=C_VARIANTS, sources=LUA_SOURCES, extra=["-DLUA_USE_POSIX"], libs=["-lm"]),
    "speedtest1": dict(variants=C_VARIANTS, sources=[AMALGAMATION / "sqlite3.c", AMALGAMATION / "speedtest1.c"],
                       extra=[f"-I{AMALGAMATION}", "-DSQLITE_THREADSAFE=0", "-DSQLITE_OMIT_LOAD_EXTENSION"],
                       libs=["-lm"]),
}
TIMED_BUILDS = ("hello_c", "hello_cpp", "lua")  # speedtest1 is built once (its 270k-line file takes ~40 s)
STARTUP = {"hello_c": [], "hello_cpp": [], "lua": ["-e", ""]}
WORKLOADS = {
    "lua_alloc": ("lua", [str(WORK / "alloc.lua"), "18"]),
    "lua_strings": ("lua", [str(WORK / "strings.lua"), "1000000"]),
    "lua_numeric": ("lua", [str(WORK / "numeric.lua"), "800"]),
    "speedtest1": ("speedtest1", ["--memdb", "--size", "50"]),
}
CHECK_OUTPUT = {"lua_alloc", "lua_strings", "lua_numeric"}
SCALING_N = [1, 10, 50, 200]
FUNCS_PER_LIB = 100

THRESHOLDS = {
    "size": "prefer static if everything shipped is at most 1 MB more than the dynamic total",
    "startup": "static matters for a CLI if it saves at least 0.1 ms per start (100 s per million starts)",
    "runtime": "static is neutral if hot-loop runtime moves less than 2%; flag a libc 5% or more slower",
    "portability": "static wins outright where the target has an older glibc or no libc",
}


def load_bench():
    spec = importlib.util.spec_from_file_location("bench", ROOT / "bench.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def measure(launcher, command, cwd=None, stdout=subprocess.DEVNULL):
    read_end, write_end = os.pipe()
    proc = subprocess.Popen([launcher, str(write_end), *command], cwd=cwd, stdout=stdout,
                            stderr=subprocess.PIPE, pass_fds=(write_end,))
    os.close(write_end)
    out, err = proc.communicate()
    with os.fdopen(read_end, "rb") as report:
        fields = report.read().split()
    if proc.returncode:
        raise RuntimeError(f"{' '.join(map(str, command))} failed ({proc.returncode}): {err.decode(errors='replace')[-1500:]}")
    wall, peak, user, system = (int(x) for x in fields[:4])
    return wall, peak, user + system, out


def build(launcher, program, variant, out):
    """Compile every source, then link; return [(step, wall_ns, peak_kib, cpu_us)] and the binary path."""
    spec = PROGRAMS[program]
    v = spec["variants"][variant]
    steps, objects = [], []
    for source in spec["sources"]:
        obj = Path(out) / (source.stem + ".o")
        wall, peak, cpu, _ = measure(launcher, [v["cc"], *COMMON, *v["cflags"], *spec["extra"], "-c", str(source), "-o", str(obj)])
        steps.append(("compile", wall, peak, cpu))
        objects.append(str(obj))
    binary = Path(out) / program
    wall, peak, cpu, _ = measure(launcher, [v["cc"], *COMMON, *v["ldflags"], *objects, "-o", str(binary), *spec["libs"]])
    steps.append(("link", wall, peak, cpu))
    return steps, binary


def shared_deps(binary):
    """Real paths of every shared object the binary loads (including the loader); [] if static."""
    result = subprocess.run(["ldd", str(binary)], capture_output=True, text=True)
    if result.returncode or "not a dynamic executable" in result.stdout + result.stderr \
            or "statically linked" in result.stdout + result.stderr:
        return []
    paths = []
    for line in result.stdout.splitlines():
        match = re.search(r"=>\s+(/\S+)", line) or re.match(r"\s*(/\S+)\s+\(", line)
        if match:
            paths.append(os.path.realpath(match.group(1)))
    return sorted(set(paths))


def glibc_needed(binary):
    out = subprocess.run(["objdump", "-T", str(binary)], capture_output=True, text=True).stdout
    versions = [tuple(int(x) for x in m.split(".")) for m in re.findall(r"GLIBC_(\d+(?:\.\d+)+)", out)]
    return ".".join(map(str, max(versions))) if versions else None


def runs_without_libc(binary, args):
    """Run the binary in an otherwise empty root directory (like a scratch container)."""
    with tempfile.TemporaryDirectory() as root:
        shutil.copy2(binary, Path(root) / "prog")
        result = subprocess.run(["chroot", root, "/prog", *args], capture_output=True, timeout=60)
        return result.returncode == 0


def scaling(launcher, stage, rounds, order, writer):
    """Programs calling into N shared libraries (FUNCS_PER_LIB exported functions each)."""
    gen = Path(stage) / "scaling"
    libdir = gen / "libs"
    libdir.mkdir(parents=True)
    n_max = max(SCALING_N)
    for i in range(n_max):
        body = "\n".join(f"int f_{i}_{k}(int x) {{ return x + {k}; }}" for k in range(FUNCS_PER_LIB))
        (gen / f"lib{i}.c").write_text(body + "\n")
        subprocess.run(["gcc", "-O2", "-fPIC", "-c", str(gen / f"lib{i}.c"), "-o", str(gen / f"lib{i}.o")], check=True)
        subprocess.run(["gcc", "-shared", "-o", str(libdir / f"libs{i}.so"), str(gen / f"lib{i}.o")], check=True)
        subprocess.run(["ar", "rcs", str(libdir / f"libs{i}.a"), str(gen / f"lib{i}.o")], check=True)
    binaries = {}
    for n in SCALING_N:
        decls = "\n".join(f"int f_{i}_0(int);" for i in range(n))
        calls = "\n".join(f"  s += f_{i}_0(s);" for i in range(n))
        main = gen / f"main{n}.c"
        main.write_text(f"#include <stdio.h>\n{decls}\nint main(void) {{\n  int s = 1;\n{calls}\n  printf(\"%d\\n\", s);\n  return 0;\n}}\n")
        libs = [f"-ls{i}" for i in range(n)]
        for kind, flags in (("dyn_now", ["-Wl,-z,now"]), ("dyn_lazy", ["-Wl,-z,lazy"]), ("static", ["-static"])):
            binary = gen / f"main{n}_{kind}"
            subprocess.run(["gcc", "-O2", str(main), "-o", str(binary), f"-L{libdir}", f"-Wl,-rpath,{libdir}",
                            *flags, *libs], check=True)
            binaries[(n, kind)] = binary
    for key, binary in binaries.items():  # warm up and check
        measure(launcher, [str(binary)])
    keys = list(binaries)
    for round_id in range(1, rounds + 1):
        order.shuffle(keys)
        for n, kind in keys:
            wall, peak, _, _ = measure(launcher, [str(binaries[(n, kind)])])
            writer.writerow([round_id, n, kind, wall, peak])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--blocks", type=int, default=5)
    parser.add_argument("--startup-rounds", type=int, default=200)
    parser.add_argument("--runtime-rounds", type=int, default=20)
    parser.add_argument("--scaling-rounds", type=int, default=100)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    bench = load_bench()
    order = random.Random(args.seed)
    timestamp = datetime.now(timezone.utc)
    run_id = timestamp.strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:12]
    parent = ROOT / "runs" / "static_dynamic"
    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent) as staging:
        stage = Path(staging)
        data = stage / "result"
        bins = stage / "bin"
        data.mkdir()
        bins.mkdir()
        launcher = bench.build_launcher(stage)
        pairs = [(p, v) for p in PROGRAMS for v in PROGRAMS[p]["variants"]]

        # 1. builds: timed in paired blocks for the small programs; speedtest1 once
        with (data / "builds.csv").open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["block", "program", "variant", "step", "wall_ns", "peak_rss_kib", "cpu_us"])
            for block in range(1, args.blocks + 1):
                todo = [pv for pv in pairs if pv[0] in TIMED_BUILDS or block == 1]
                order.shuffle(todo)
                for program, variant in todo:
                    with tempfile.TemporaryDirectory(dir=stage) as out:
                        steps, binary = build(launcher, program, variant, out)
                        for step in steps:
                            writer.writerow([block, program, variant, *step])
                        if block == 1:
                            shutil.copy2(binary, bins / f"{program}-{variant}")
                f.flush()
                print(f"build block {block}/{args.blocks}", flush=True)

        # 2. what ships, and where it runs
        shipping = {}
        for program, variant in pairs:
            binary = bins / f"{program}-{variant}"
            stripped = stage / "stripped"
            subprocess.run(["strip", "-o", str(stripped), str(binary)], check=True)
            deps = shared_deps(binary)
            probe = ["--memdb", "--size", "1"] if program == "speedtest1" else STARTUP.get(program, [])
            shipping[f"{program}/{variant}"] = dict(
                bytes=binary.stat().st_size, stripped_bytes=stripped.stat().st_size,
                shared_libraries={d: os.path.getsize(d) for d in deps},
                shipped_bytes=stripped.stat().st_size + sum(os.path.getsize(d) for d in deps),
                glibc_needed=glibc_needed(binary), runs_without_libc=runs_without_libc(binary, probe))
        print("shipping checks done", flush=True)

        # 3. start-up time: process start to exit for a trivial run
        with (data / "startup.csv").open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["round", "program", "variant", "wall_ns", "peak_rss_kib"])
            startup_pairs = [pv for pv in pairs if pv[0] in STARTUP]
            for round_id in range(0, args.startup_rounds + 1):
                order.shuffle(startup_pairs)
                for program, variant in startup_pairs:
                    wall, peak, _, _ = measure(launcher, [str(bins / f"{program}-{variant}"), *STARTUP[program]])
                    if round_id:
                        writer.writerow([round_id, program, variant, wall, peak])
        print("startup done", flush=True)

        # 4. run time of real workloads, with outputs checked across variants
        expected = {}
        with (data / "runtime.csv").open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["round", "workload", "variant", "wall_ns", "peak_rss_kib", "cpu_us"])
            jobs = [(w, v) for w, (p, _) in WORKLOADS.items() for v in PROGRAMS[p]["variants"]]
            for round_id in range(0, args.runtime_rounds + 1):
                order.shuffle(jobs)
                for workload, variant in jobs:
                    program, wargs = WORKLOADS[workload]
                    wall, peak, cpu, out = measure(launcher, [str(bins / f"{program}-{variant}"), *wargs],
                                                   stdout=subprocess.PIPE)
                    if workload in CHECK_OUTPUT:
                        answer = out.strip()
                        if expected.setdefault(workload, answer) != answer:
                            raise RuntimeError(f"{workload}/{variant} printed {answer!r}, expected {expected[workload]!r}")
                    if round_id:
                        writer.writerow([round_id, workload, variant, wall, peak, cpu])
                f.flush()
        print("runtime done", flush=True)

        # 5. loader cost against the number of shared libraries
        with (data / "scaling.csv").open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["round", "libraries", "kind", "wall_ns", "peak_rss_kib"])
            scaling(launcher, stage, args.scaling_rounds, order, writer)
        print("scaling done", flush=True)

        versions = {}
        for tool in ("gcc", "g++", "ld"):
            versions[tool] = subprocess.check_output([tool, "--version"], text=True).splitlines()[0]
        versions["glibc"] = subprocess.check_output(["ldd", "--version"], text=True).splitlines()[0]
        versions["musl"] = "1.2.6 (github.com/kraj/musl, commit " + \
            subprocess.check_output(["git", "-C", str(SRC / "musl"), "rev-parse", "HEAD"], text=True).strip() + ")"
        meta = dict(
            experiment="static_dynamic", run_id=run_id, utc=timestamp.isoformat(), seed=args.seed,
            blocks=args.blocks, startup_rounds=args.startup_rounds, runtime_rounds=args.runtime_rounds,
            scaling_rounds=args.scaling_rounds, common_flags=COMMON,
            variants={k: dict(compile=v["cflags"], link=v["ldflags"], label=v["label"], compiler=Path(v["cc"]).name)
                      for k, v in {**C_VARIANTS, **CPP_VARIANTS}.items()},
            programs={p: dict(sources=[str(s.relative_to(ROOT)) for s in s_["sources"]], extra=s_["extra"], libs=s_["libs"])
                      for p, s_ in PROGRAMS.items()},
            workloads={w: dict(program=p, args=[Path(a).name for a in a_]) for w, (p, a_) in WORKLOADS.items()},
            startup_args=STARTUP, scaling=dict(libraries=SCALING_N, functions_per_library=FUNCS_PER_LIB),
            thresholds=THRESHOLDS, shipping=shipping, tool_versions=versions,
            timer="tools/launch.c: fork, exec and wait4; peak memory and CPU time cover the process tree",
            cpu=bench.cpu_name(), logical_cpus=os.cpu_count(),
            commit=bench.git_info("rev-parse", "HEAD"), git_status=bench.git_info("status", "--porcelain"),
        )
        (data / "run.json").write_text(json.dumps(meta, indent=2) + "\n")
        destination = parent / run_id
        data.rename(destination)
    print(destination)


if __name__ == "__main__":
    main()
