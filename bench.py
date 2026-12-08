"""Run a single workload or plot a completed run."""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import random
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import uuid

ROOT = Path(__file__).resolve().parent
EXPERIMENTS = ROOT / "experiments"


def experiments():
    return {p.parent.name: p for p in sorted(EXPERIMENTS.glob("*/experiment.py"))}


def load(path):
    spec = importlib.util.spec_from_file_location("workload", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PIPE_BUFFER = 65536


def build_launcher(directory):
    """Compile tools/launch.c; return its path, or None where it can't be built."""
    if os.name != "posix":
        return None
    compiler = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
    if not compiler:
        return None
    dest = Path(directory) / "launch"
    for flags in (["-static"], []):
        result = subprocess.run([compiler, "-O2", *flags, str(ROOT / "tools" / "launch.c"), "-o", str(dest)],
                                capture_output=True)
        if result.returncode == 0:
            return str(dest)
    return None


def _feed(pipe, data):
    try:
        pipe.write(data)
    except BrokenPipeError:
        pass
    finally:
        try:
            pipe.close()
        except BrokenPipeError:
            pass


def spawn(command, fixture, launcher=None):
    """Run one process; return its stdout, elapsed ns and peak resident KiB (None if unknown).

    With the launcher, time and peak memory are measured around the program alone.
    Without it, time is measured by this runner and peak memory is not recorded.
    """
    report_r = report_w = None
    if launcher:
        report_r, report_w = os.pipe()
        command = [launcher, str(report_w), *command]
    start = time.perf_counter_ns()
    proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            pass_fds=(report_w,) if launcher else ())
    if launcher:
        os.close(report_w)
    writer = None
    if len(fixture) <= PIPE_BUFFER:
        _feed(proc.stdin, fixture)
    else:
        writer = threading.Thread(target=_feed, args=(proc.stdin, fixture))
        writer.start()
    out = proc.stdout.read()
    proc.stdout.close()
    if writer:
        writer.join()
    proc.wait()
    elapsed, peak_kib = time.perf_counter_ns() - start, None
    if launcher:
        with os.fdopen(report_r, "rb") as report:
            fields = report.read().split()
        if len(fields) == 2:
            elapsed, peak_kib = int(fields[0]), int(fields[1])
    if proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, command)
    return out, elapsed, peak_kib


def checked_call(command, fixture, expected, stages, launcher=None):
    stdout, elapsed, peak_kib = spawn(command, fixture, launcher)
    answer = stdout.strip()
    timings = []
    if stages:
        answer, *values = answer.split()
        timings = [int(value) for value in values]
        if len(timings) != len(stages) or any(value < 0 for value in timings):
            raise ValueError(f"Invalid timings from {command[0]}")
    if answer != expected:
        raise ValueError(f"{command[0]} returned {stdout[:100]!r}, expected {expected!r}")
    return [elapsed, "" if peak_kib is None else peak_kib, *timings]


def git_info(*args):
    if shutil.which("git"):
        result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
        if result.returncode == 0:
            return result.stdout.strip()
    return None


def cpu_name():
    system = platform.system()
    try:
        if system == "Linux":
            text = Path("/proc/cpuinfo").read_text()
            for line in text.splitlines():
                if line.lower().startswith(("model name", "hardware", "cpu model")):
                    return line.split(":", 1)[1].strip()
            if shutil.which("lscpu"):
                for line in subprocess.check_output(["lscpu"], text=True).splitlines():
                    if line.startswith("Model name:"):
                        return line.split(":", 1)[1].strip()
        elif system == "Darwin":
            return subprocess.check_output(
                ["sysctl", "-n", "machdep.cpu.brand_string"], text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        pass
    return platform.processor() or "unknown"


def run(args):
    path = experiments()[args.experiment]
    workload = load(path)
    variants = args.variants or list(workload.VARIANTS)
    unknown = set(variants) - workload.VARIANTS.keys()
    if unknown or len(set(variants)) != len(variants):
        raise ValueError(f"Choose distinct variants from {list(workload.VARIANTS)}")
    if args.repeat < 1:
        raise ValueError("--repeat must be positive")
    timestamp = datetime.now(timezone.utc)
    run_id = timestamp.strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:12]
    parent = ROOT / "runs" / args.experiment
    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent) as staging:
        stage = Path(staging)
        data = stage / "result"
        data.mkdir()
        commands = {}
        versions = {}
        binary_bytes = {}
        for name in variants:
            build, command = workload.VARIANTS[name]
            if build:
                subprocess.run(build + ["-o", str(stage / name)], cwd=path.parent, check=True)
                binary_bytes[name] = (stage / name).stat().st_size
                command = [str(stage / name)]
            else:
                # "script.py", or ["-S", "script.py"] to pass interpreter flags.
                parts = [command] if isinstance(command, str) else list(command)
                command = [sys.executable, *parts[:-1], str(path.parent / parts[-1])]
            tool = build[0] if build else sys.executable
            versions[name] = subprocess.check_output([tool, "--version"], text=True).splitlines()[0]
            commands[name] = command
        if hasattr(workload, "make_fixture"):
            inputs, expected, settings = workload.make_fixture(args.seed, args)
        else:
            inputs, expected, settings = workload.fixture(args.seed)
        stages = getattr(workload, "STAGES", ())
        (data / "input.bin").write_bytes(inputs)
        launcher = None if args.no_launcher else build_launcher(stage)
        for command in commands.values():
            checked_call(command, inputs, expected, stages, launcher)
        order = random.Random(args.seed)
        with (data / "samples.csv").open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["round", "variant", "elapsed_ns", "peak_rss_kib", *stages])
            for round_id in range(1, args.repeat + 1):
                for name in order.sample(variants, len(variants)):
                    writer.writerow([round_id, name, *checked_call(commands[name], inputs, expected, stages, launcher)])
        metadata = dict(experiment=args.experiment, run_id=run_id, utc=timestamp.isoformat(),
                        metric="end-to-end process latency",
                        timer=("tools/launch.c: fork, exec and wait4 around each program"
                               if launcher else "runner: subprocess launch to exit, no memory"), seed=args.seed, settings=settings,
                        stages=stages, repeats=args.repeat, variants=variants, tool_versions=versions,
                        build_commands={n: workload.VARIANTS[n][0] for n in variants},
                        run_commands={n: [Path(c).name if os.path.isabs(c) else c for c in cmd]
                                      for n, cmd in commands.items()},
                        binary_bytes=binary_bytes, labels=getattr(workload, "LABELS", {}),
                        title=getattr(workload, "TITLE", None),
                        os=platform.platform(), architecture=platform.machine(),
                        cpu=cpu_name(), logical_cpus=os.cpu_count(), commit=git_info("rev-parse", "HEAD"),
                        git_status=git_info("status", "--porcelain"), expected=expected.decode(),
                        input_sha256=hashlib.sha256(inputs).hexdigest())
        (data / "run.json").write_text(json.dumps(metadata, indent=2) + "\n")
        destination = parent / run_id
        data.rename(destination)
    print(destination)


def chart_data(args):
    folder = args.run_dir
    meta = json.loads((folder / "run.json").read_text())
    with (folder / "samples.csv").open() as f:
        rows = list(csv.DictReader(f))
    columns = rows[0].keys() if rows else ()
    metrics = {"process": ("elapsed_ns", 1e6, "Time to start, run and exit", "ms")}
    if "build_ns" in meta.get("stages", []):
        metrics["build"] = ("build_ns", 1e3, "Additional index construction", "µs")
    if "lookup_ns" in meta.get("stages", []):
        metrics["lookup"] = ("lookup_ns", meta["settings"]["queries"], "Lookup time", "ns/query")
    if "peak_rss_kib" in columns and all(row["peak_rss_kib"] for row in rows):
        metrics["memory"] = ("peak_rss_kib", 1024, "Peak resident memory", "MiB")
    if meta.get("binary_bytes"):
        metrics["size"] = (None, 1024, "Executable size", "KiB")
    if args.metric not in metrics:
        raise ValueError(f"This run supports: {', '.join(metrics)}")
    column, divisor, label, unit = metrics[args.metric]
    if column:
        groups = {name: [] for name in meta["variants"]}
        for row in rows:
            groups[row["variant"]].append(int(row[column]) / divisor)
    else:
        groups = {name: [size / divisor] for name, size in meta["binary_bytes"].items()}
    settings = " · ".join(f"{key}={value}" for key, value in meta["settings"].items())
    title = meta.get("title")
    if isinstance(title, dict):  # an experiment may title each metric separately
        title = title.get(args.metric)
    heading = title or meta["experiment"] + (f" · {settings}" if settings else "")
    if column:
        detail = f"Each dot is one run ({meta['repeats']} per variant); the line marks the median"
    else:
        detail = "Compiled output for each variant, in bytes on disk"
    # "rustc 1.97.0 (2d8144b78 2026-07-07)" -> "rustc 1.97.0": drop build hashes and distro tags.
    tools = sorted({re.sub(r"^.*?clang version ", "clang ", re.sub(r"\s*\([^)]*\)", "", v))
                    for v in meta["tool_versions"].values()})
    labels = {name: meta.get("labels", {}).get(name, name) for name in groups}
    # Presentation text for branded figures comes from the experiment's FIGURES, when present.
    source = ROOT / "experiments" / meta["experiment"] / "experiment.py"
    module = load(source) if source.exists() else None
    figure = getattr(module, "FIGURES", {}).get(args.metric, {})
    labels.update({n: v for n, v in getattr(module, "LABELS", {}).items() if n in labels})
    name = "latency" if args.metric == "process" else args.metric
    return dict(groups=groups, labels=labels, ylabel=f"{label} ({unit})", unit=unit,
                title=[heading, detail], footer="; ".join(tools), tools=tools, log=args.log,
                bars=column is None, metric=args.metric, repeats=meta["repeats"],
                description=label, settings=settings, experiment=meta["experiment"],
                figure=figure, theme=getattr(args, "theme", "dark")), folder / name


def plot_matplotlib(chart, dest):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(8, 4.8), layout="constrained")
    fig.get_layout_engine().set(h_pad=0.25)
    for x, (name, samples) in enumerate(chart["groups"].items()):
        ax.scatter([x] * len(samples), samples, alpha=0.45, color="#2563a5")
        ax.plot(x, statistics.median(samples), "_", markersize=25, color="black")
    ax.set_xticks(range(len(chart["groups"])), [chart["labels"][n] for n in chart["groups"]])
    ax.set_ylabel(chart["ylabel"])
    if chart["log"]:
        ax.set_yscale("log")
    else:
        ax.set_ylim(bottom=0)
    ax.set_title("\n".join(chart["title"]), fontsize=11)
    fig.text(0.01, 0.005, chart["footer"], fontsize=7, color="#555555", wrap=True)
    fig.savefig(dest, dpi=160)
    return [dest]


def plot(args):
    chart, default_stem = chart_data(args)
    if args.backend == "latex":
        latex_plot = load(ROOT / "latex_plot.py")
        stem = args.output.with_suffix("") if args.output else default_stem
        written = latex_plot.render(chart, stem, args.formats, style=args.style)
    else:
        written = plot_matplotlib(chart, args.output or default_stem.with_suffix(".png"))
    for path in written:
        print(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    subs.add_parser("list")
    runner = subs.add_parser("run")
    def run_options(target, default):
        target.add_argument("--variants", nargs="+", default=default(None))
        target.add_argument("--repeat", type=int, default=default(7))
        target.add_argument("--seed", type=int, default=default(42))
        target.add_argument("--no-launcher", action="store_true", default=default(False),
                            help="time from the runner instead of tools/launch.c; skips peak memory")

    run_options(runner, lambda value: value)
    workloads = runner.add_subparsers(dest="experiment", required=True)
    for name, path in experiments().items():
        sub = workloads.add_parser(name)
        run_options(sub, lambda _: argparse.SUPPRESS)
        module = load(path)
        if hasattr(module, "add_arguments"):
            module.add_arguments(sub)
    chart = subs.add_parser("plot")
    chart.add_argument("run_dir", type=Path)
    chart.add_argument("--metric", choices=["process", "build", "lookup", "memory", "size"],
                       default="process")
    chart.add_argument("--style", choices=["brand", "ranked", "columns"], default="brand",
                       help="brand: 16:9 headline figure for posting; ranked: every run as a dot; "
                            "columns: one column per variant (latex only)")
    chart.add_argument("--theme", choices=["dark", "light"], default="dark",
                       help="brand style only (default: dark)")
    chart.add_argument("--log", action="store_true", help="logarithmic value axis")
    chart.add_argument("--output", type=Path,
                       help="latex: file stem for every format; matplotlib: the image path")
    chart.add_argument("--backend", choices=["latex", "matplotlib"], default="latex")
    chart.add_argument("--formats", nargs="+", default=["svg", "jpg"],
                       choices=["svg", "jpg", "png", "pdf", "tex"],
                       help="latex backend only (default: svg jpg)")
    args = parser.parse_args()
    if args.action == "run":
        run(args)
    elif args.action == "plot":
        plot(args)
    else:
        for name, path in experiments().items():
            print(name, ", ".join(load(path).VARIANTS))


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError, ValueError, ImportError) as error:
        sys.exit(str(error))
