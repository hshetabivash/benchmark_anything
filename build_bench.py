"""Build-time experiments for bench.py: `python3 bench.py build <experiment>`.

An experiment folder declares KIND = "build", SETTINGS, PROJECTS, BLOCKS,
RUNTIME_ROUNDS and THRESHOLDS (see experiments/build_triangle/experiment.py).

The run has three parts, all written to runs/<experiment>/<run id>/:

1. Builds, in paired blocks: each block builds every project with every
   setting once, in a random order, from scratch in a fresh directory.
   builds.csv has one row per step: wall time, CPU time, peak memory.
2. Benchmarks: the binary each setting produced in block 1 runs its
   benchmark in interleaved rounds. runtime.csv has one row per run.
3. A build-phase breakdown: each compile step once more with clang's
   -ftime-trace, giving the frontend's share of compile time (phases.json).

run.json records versions, commands, sizes and the thresholds that were
written before the run.
"""
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import random
import shutil
import subprocess
import tempfile
import uuid


def _fill(argv, flags, out, binary=None):
    filled = []
    for part in argv:
        if part == "{flags}":
            filled.extend(flags)
        else:
            filled.append(part.replace("{out}", str(out)).replace("{bin}", str(binary) if binary else "{bin}"))
    return filled


def _measure(command, cwd, launcher, stdout=subprocess.DEVNULL):
    """Run one command under the launcher; return wall ns, peak KiB, user us, system us."""
    read_end, write_end = os.pipe()
    proc = subprocess.Popen([launcher, str(write_end), *command], cwd=cwd, stdout=stdout,
                            stderr=subprocess.PIPE, pass_fds=(write_end,))
    os.close(write_end)
    out, err = proc.communicate()
    with os.fdopen(read_end, "rb") as report:
        fields = report.read().split()
    if proc.returncode:
        raise RuntimeError(f"{' '.join(command)} failed ({proc.returncode}):\n{err.decode(errors='replace')[-2000:]}")
    wall, peak, user, system = (int(x) for x in fields[:4])
    return wall, peak, user, system, out


def _memtotal_kib():
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                return int(line.split()[1])
    except OSError:
        pass
    return None


def _version(tool):
    try:
        return subprocess.check_output([tool, "--version"], text=True).splitlines()[0]
    except (OSError, subprocess.CalledProcessError):
        return None


def _frontend_share(trace_file):
    """Share of a compile spent in clang's frontend, from a -ftime-trace file."""
    events = json.loads(Path(trace_file).read_text())["traceEvents"]
    totals = {e["name"]: e["dur"] for e in events if e.get("name", "").startswith("Total ") and "dur" in e}
    whole = totals.get("Total ExecuteCompiler")
    front = totals.get("Total Frontend")
    if not whole or front is None:
        return None
    return front / whole


def run_build(args, helpers):
    path = helpers.experiments()[args.experiment]
    folder = path.parent
    exp = helpers.load(path)
    settings = list(exp.SETTINGS)
    projects = list(exp.PROJECTS)
    blocks = args.blocks or exp.BLOCKS
    rounds = args.rounds or exp.RUNTIME_ROUNDS
    order = random.Random(args.seed)

    timestamp = datetime.now(timezone.utc)
    run_id = timestamp.strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:12]
    parent = helpers.ROOT / "runs" / args.experiment
    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent) as staging:
        stage = Path(staging)
        data = stage / "result"
        (data / "bin").mkdir(parents=True)
        launcher = helpers.build_launcher(stage)
        if not launcher:
            raise RuntimeError("build mode needs tools/launch.c compiled; no C compiler found")

        # 1. builds, in paired blocks
        sizes = {}
        with (data / "builds.csv").open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["block", "position", "project", "setting", "step", "wall_ns", "peak_rss_kib",
                             "user_us", "system_us"])
            for block in range(1, blocks + 1):
                pairs = [(p, s) for p in projects for s in settings]
                order.shuffle(pairs)
                for position, (project, setting) in enumerate(pairs, 1):
                    spec = exp.PROJECTS[project]
                    with tempfile.TemporaryDirectory(dir=stage) as out:
                        for step, argv in spec["steps"]:
                            command = _fill(argv, exp.SETTINGS[setting], out)
                            wall, peak, user, system, _ = _measure(command, folder, launcher)
                            writer.writerow([block, position, project, setting, step, wall, peak, user, system])
                        f.flush()
                        built = Path(out) / spec["binary"]
                        if block == 1:
                            keep = data / "bin" / f"{project}-{setting}"
                            shutil.copy2(built, keep)
                            stripped = Path(out) / "stripped"
                            subprocess.run(["llvm-strip" if shutil.which("llvm-strip") else "strip",
                                            "-o", str(stripped), str(built)], check=True)
                            sizes[f"{project}/{setting}"] = dict(bytes=built.stat().st_size,
                                                                 stripped_bytes=stripped.stat().st_size)
                print(f"block {block}/{blocks} done", flush=True)

        # 2. benchmarks, interleaved
        expected = {}
        with (data / "runtime.csv").open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["round", "project", "setting", "wall_ns", "peak_rss_kib", "user_us", "system_us"])
            for round_id in range(0, rounds + 1):  # round 0 warms the caches and checks outputs
                pairs = [(p, s) for p in projects for s in settings]
                order.shuffle(pairs)
                for project, setting in pairs:
                    spec = exp.PROJECTS[project]
                    binary = data / "bin" / f"{project}-{setting}"
                    command = _fill(spec["benchmark"], [], stage, binary)
                    wall, peak, user, system, out = _measure(command, folder, launcher, stdout=subprocess.PIPE)
                    if spec.get("check_output"):
                        answer = out.strip()
                        if expected.setdefault(project, answer) != answer:
                            raise RuntimeError(f"{project}/{setting} printed {answer!r}, "
                                               f"others printed {expected[project]!r}")
                    if round_id:
                        writer.writerow([round_id, project, setting, wall, peak, user, system])
            print("benchmarks done", flush=True)

        # 3. frontend share of each compile step, from -ftime-trace
        phases = {}
        for project in projects:
            spec = exp.PROJECTS[project]
            for setting in settings:
                with tempfile.TemporaryDirectory(dir=stage) as out:
                    shares = {}
                    for step, argv in spec["steps"]:
                        if step == "link":
                            continue
                        command = _fill(argv, exp.SETTINGS[setting] + ["-ftime-trace"], out)
                        subprocess.run(command, cwd=folder, check=True, capture_output=True)
                        target = Path(command[command.index("-o") + 1])
                        shares[step] = _frontend_share(target.with_suffix(".json"))
                    phases[f"{project}/{setting}"] = shares

        (data / "phases.json").write_text(json.dumps(phases, indent=2) + "\n")
        for binary in (data / "bin").iterdir():  # binaries are large and rebuildable
            binary.unlink()
        (data / "bin").rmdir()
        metadata = dict(
            experiment=args.experiment, kind="build", run_id=run_id, utc=timestamp.isoformat(),
            title=getattr(exp, "TITLE", None), seed=args.seed, blocks=blocks, runtime_rounds=rounds,
            settings=exp.SETTINGS, labels=getattr(exp, "LABELS", {}), baseline=getattr(exp, "BASELINE", None),
            projects={p: dict(label=s["label"], language=s["language"], steps=s["steps"],
                              benchmark=s["benchmark"]) for p, s in exp.PROJECTS.items()},
            thresholds=getattr(exp, "THRESHOLDS", {}), sizes=sizes,
            tool_versions={t: _version(t) for t in ("clang", "clang++", "ld.lld")},
            timer="tools/launch.c: fork, exec and wait4 around each step; CPU time and peak memory cover the step's process tree",
            os=platform.platform(), architecture=platform.machine(), cpu=helpers.cpu_name(),
            logical_cpus=os.cpu_count(), memtotal_kib=_memtotal_kib(),
            commit=helpers.git_info("rev-parse", "HEAD"), git_status=helpers.git_info("status", "--porcelain"),
        )
        (data / "run.json").write_text(json.dumps(metadata, indent=2) + "\n")
        destination = parent / run_id
        data.rename(destination)
    print(destination)
