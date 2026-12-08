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
import shutil
import statistics
import subprocess
import sys
import tempfile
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


def checked_call(command, fixture, expected, stages):
    start = time.perf_counter_ns()
    result = subprocess.run(command, input=fixture, stdout=subprocess.PIPE, check=True)
    elapsed = time.perf_counter_ns() - start
    answer = result.stdout.strip()
    timings = []
    if stages:
        answer, *values = answer.split()
        timings = [int(value) for value in values]
        if len(timings) != len(stages) or any(value < 0 for value in timings):
            raise ValueError(f"Invalid timings from {command[0]}")
    if answer != expected:
        raise ValueError(f"{command[0]} returned {result.stdout[:100]!r}, expected {expected!r}")
    return [elapsed, *timings]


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
        for name in variants:
            build, command = workload.VARIANTS[name]
            if build:
                subprocess.run(build + ["-o", str(stage / name)], cwd=path.parent, check=True)
                command = [str(stage / name)]
            else:
                command = [sys.executable, str(path.parent / command)]
            tool = build[0] if build else sys.executable
            versions[name] = subprocess.check_output([tool, "--version"], text=True).splitlines()[0]
            commands[name] = command
        if hasattr(workload, "make_fixture"):
            inputs, expected, settings = workload.make_fixture(args.seed, args)
        else:
            inputs, expected, settings = workload.fixture(args.seed)
        stages = getattr(workload, "STAGES", ())
        (data / "input.bin").write_bytes(inputs)
        for command in commands.values():
            checked_call(command, inputs, expected, stages)
        order = random.Random(args.seed)
        with (data / "samples.csv").open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["round", "variant", "elapsed_ns", *stages])
            for round_id in range(1, args.repeat + 1):
                for name in order.sample(variants, len(variants)):
                    writer.writerow([round_id, name, *checked_call(commands[name], inputs, expected, stages)])
        metadata = dict(experiment=args.experiment, run_id=run_id, utc=timestamp.isoformat(),
                        metric="end-to-end process latency", seed=args.seed, settings=settings,
                        stages=stages, repeats=args.repeat, variants=variants, tool_versions=versions,
                        build_commands={n: workload.VARIANTS[n][0] for n in variants},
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
    groups = {name: [] for name in meta["variants"]}
    metrics = {"process": ("elapsed_ns", 1e6, "Whole process elapsed time (ms)")}
    if "build_ns" in meta.get("stages", []):
        metrics["build"] = ("build_ns", 1e3, "Additional index construction (µs)")
    if "lookup_ns" in meta.get("stages", []):
        metrics["lookup"] = ("lookup_ns", meta["settings"]["queries"], "Lookup time (ns/query)")
    if args.metric not in metrics:
        raise ValueError(f"This run supports: {', '.join(metrics)}")
    column, divisor, ylabel = metrics[args.metric]
    with (folder / "samples.csv").open() as f:
        for row in csv.DictReader(f):
            groups[row["variant"]].append(int(row[column]) / divisor)
    settings = " · ".join(f"{key}={value}" for key, value in meta["settings"].items())
    tools = sorted(set(meta["tool_versions"].values()))
    commit = meta["commit"][:10] if meta.get("commit") else "none"
    commit += " (uncommitted changes)" if meta.get("git_status") else ""
    footer = (f"{'; '.join(tools)} · CPU: {meta['cpu']} · {meta['os']} · "
              f"commit {commit} · run {meta['run_id']}")
    title = [f"{meta['experiment']} · {settings}",
             f"Each dot is one run ({meta['repeats']} per variant); bars mark medians"]
    name = "latency" if args.metric == "process" else args.metric
    return dict(groups=groups, ylabel=ylabel, title=title, footer=footer), folder / name


def plot_matplotlib(chart, dest):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(8, 4.8), layout="constrained")
    fig.get_layout_engine().set(h_pad=0.25)
    for x, (name, samples) in enumerate(chart["groups"].items()):
        ax.scatter([x] * len(samples), samples, alpha=0.45, color="#2563a5")
        ax.plot(x, statistics.median(samples), "_", markersize=25, color="black")
    ax.set_xticks(range(len(chart["groups"])), list(chart["groups"]))
    ax.set_ylabel(chart["ylabel"])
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
        written = latex_plot.render(chart, stem, args.formats)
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
    chart.add_argument("--metric", choices=["process", "build", "lookup"], default="process")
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
