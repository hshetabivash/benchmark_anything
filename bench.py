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
        if len(fields) >= 2:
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


def trace(commands, fixture, directory):
    """One extra run per variant under strace -f -c: total system calls, and the
    shared libraries each compiled program loads (from ldd). Linux only."""
    calls, libraries = {}, {}
    if not shutil.which("strace"):
        print("--trace: strace not found; skipping system-call counts", file=sys.stderr)
        return calls, libraries
    for name, command in commands.items():
        out = Path(directory) / f"strace-{name}.txt"
        subprocess.run(["strace", "-f", "-c", "-o", str(out), *command], input=fixture,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        for line in out.read_text().splitlines():
            fields = line.split()
            if fields and fields[-1] == "total":
                calls[name] = int(fields[3])
        if shutil.which("ldd") and not command[0].endswith(("python", Path(sys.executable).name)):
            result = subprocess.run(["ldd", command[0]], capture_output=True, text=True)
            libraries[name] = [line.split()[0] for line in result.stdout.splitlines()
                               if "=>" in line or line.strip().startswith("/")]
    return calls, libraries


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
        syscalls, libraries = trace(commands, inputs, stage) if args.trace else ({}, {})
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
                        binary_bytes=binary_bytes, syscalls=syscalls, shared_libraries=libraries,
                        labels=getattr(workload, "LABELS", {}),
                        title=getattr(workload, "TITLE", None),
                        os=platform.platform(), architecture=platform.machine(),
                        cpu=cpu_name(), logical_cpus=os.cpu_count(), commit=git_info("rev-parse", "HEAD"),
                        git_status=git_info("status", "--porcelain"), expected=expected.decode(),
                        input_sha256=hashlib.sha256(inputs).hexdigest())
        (data / "run.json").write_text(json.dumps(metadata, indent=2) + "\n")
        destination = parent / run_id
        data.rename(destination)
    print(destination)


METRICS = ("process", "rate", "build", "lookup", "memory", "size", "syscalls")


def load_run(folder):
    meta = json.loads((Path(folder) / "run.json").read_text())
    with (Path(folder) / "samples.csv").open() as f:
        rows = list(csv.DictReader(f))
    source = ROOT / "experiments" / meta["experiment"] / "experiment.py"
    module = load(source) if source.exists() else None
    return meta, rows, module


def available_metrics(meta, rows):
    """metric -> (column or metadata key, transform, description, unit, higher is better)"""
    columns = rows[0].keys() if rows else ()
    metrics = {
        "process": ("elapsed_ns", lambda v: v / 1e6, "Time to start, run and exit", "ms", False),
        "rate": ("elapsed_ns", lambda v: 1e9 / v, "Completed runs per second", "runs/s", True),
    }
    if "build_ns" in meta.get("stages", []):
        metrics["build"] = ("build_ns", lambda v: v / 1e3, "Additional index construction", "µs", False)
    if "lookup_ns" in meta.get("stages", []):
        q = meta["settings"]["queries"]
        metrics["lookup"] = ("lookup_ns", lambda v: v / q, "Lookup time", "ns/query", False)
    if "peak_rss_kib" in columns and all(row["peak_rss_kib"] for row in rows):
        metrics["memory"] = ("peak_rss_kib", lambda v: v / 1024, "Peak resident memory", "MiB", False)
    if meta.get("binary_bytes"):
        metrics["size"] = ("meta:binary_bytes", lambda v: v / 1024, "Executable size", "KiB", False)
    if meta.get("syscalls"):
        metrics["syscalls"] = ("meta:syscalls", lambda v: v, "System calls in one run", "calls", False)
    return metrics


SOURCE_SUFFIXES = (".c", ".cc", ".cpp", ".cxx", ".rs", ".py", ".go", ".zig", ".java", ".js", ".ts")


def source_file(module, folder, variant):
    """(file name, text) of the source a variant builds or runs."""
    build, command = module.VARIANTS[variant]
    parts = build if build else ([command] if isinstance(command, str) else list(command))
    name = next(part for part in reversed(parts) if Path(part).suffix in SOURCE_SUFFIXES)
    return Path(name).name, (Path(folder) / name).read_text()


def chart_data(args, metric=None, figure=None):
    folder = args.run_dir
    metric = metric or args.metric
    meta, rows, module = load_run(folder)
    metrics = available_metrics(meta, rows)
    if metric not in metrics:
        raise ValueError(f"This run supports: {', '.join(metrics)}")
    column, transform, label, unit, higher = metrics[metric]
    single = column.startswith("meta:")
    if single:
        groups = {name: [transform(value)] for name, value in meta[column[5:]].items()}
    else:
        groups = {name: [] for name in meta["variants"]}
        for row in rows:
            groups[row["variant"]].append(transform(int(row[column])))
    settings = " · ".join(f"{key}={value}" for key, value in meta["settings"].items())
    title = meta.get("title")
    if isinstance(title, dict):  # an experiment may title each metric separately
        title = title.get(metric)
    heading = title or meta["experiment"] + (f" · {settings}" if settings else "")
    if single:
        detail = "One value per variant"
    else:
        detail = f"Each dot is one run ({meta['repeats']} per variant); the line marks the median"
    # "rustc 1.97.0 (2d8144b78 2026-07-07)" -> "rustc 1.97.0": drop build hashes and distro tags.
    tools = sorted({re.sub(r"^.*?clang version ", "clang ", re.sub(r"\s*\([^)]*\)", "", v))
                    for v in meta["tool_versions"].values()})
    labels = {name: meta.get("labels", {}).get(name, name) for name in meta["variants"]}
    labels.update({n: v for n, v in getattr(module, "LABELS", {}).items() if n in labels})
    if figure is None:  # presentation text for branded figures, from the experiment's FIGURES
        figure = getattr(module, "FIGURES", {}).get(metric, {})
    sources = {}
    if figure.get("kind") == "code" and module is not None:
        for variant in figure.get("variants") or meta["variants"]:
            sources[variant] = source_file(module, ROOT / "experiments" / meta["experiment"], variant)
    name = "latency" if metric == "process" else metric
    return dict(groups=groups, labels=labels, ylabel=f"{label} ({unit})", unit=unit,
                title=[heading, detail], footer="; ".join(tools), tools=tools, log=args.log,
                bars=single, metric=metric, repeats=meta["repeats"], higher_better=higher,
                description=label, settings=settings, experiment=meta["experiment"],
                figure=figure, sources=sources, theme=getattr(args, "theme", "light")), Path(folder) / name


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


def with_canvas(spec, canvas):
    """The spec with its canvas replaced, for charts; code cards keep their own."""
    if not canvas or spec.get("kind") == "code":
        return spec
    return {**spec, "canvas": canvas}


def plot(args):
    if args.figure:
        _, _, module = load_run(args.run_dir)
        specs = {spec["id"]: spec for spec in getattr(module, "SERIES", [])}
        if args.figure not in specs:
            raise ValueError(f"No figure {args.figure!r}; the series has: {', '.join(specs) or 'none'}")
        spec = with_canvas(specs[args.figure], args.canvas)
        chart, _ = chart_data(args, metric=spec.get("metric", "process"), figure=spec)
        latex_plot = load(ROOT / "latex_plot.py")
        stem = args.output.with_suffix("") if args.output else Path(args.run_dir) / args.figure
        for path in latex_plot.render(chart, stem, args.formats, style="brand"):
            print(path)
        return
    chart, default_stem = chart_data(args)
    if args.backend == "latex":
        latex_plot = load(ROOT / "latex_plot.py")
        stem = args.output.with_suffix("") if args.output else default_stem
        written = latex_plot.render(chart, stem, args.formats, style=args.style)
    else:
        written = plot_matplotlib(chart, args.output or default_stem.with_suffix(".png"))
    for path in written:
        print(path)


def series(args):
    """Render the experiment's SERIES: numbered branded figures, simplest first."""
    meta, rows, module = load_run(args.run_dir)
    specs = getattr(module, "SERIES", None)
    if not specs:
        raise ValueError(f"experiments/{meta['experiment']}/experiment.py defines no SERIES")
    metrics = available_metrics(meta, rows)
    ready = [spec for spec in specs if spec.get("metric", "process") in metrics]
    for spec in specs:
        if spec not in ready:
            print(f"skipping {spec['id']}: this run has no {spec.get('metric')} data "
                  f"(run with --trace for syscalls)", file=sys.stderr)
    suffix = "-" + args.canvas.replace(":", "x") if args.canvas else ""
    folder = args.output_dir or Path(args.run_dir) / "series" / (args.theme + suffix)
    folder.mkdir(parents=True, exist_ok=True)
    latex_plot = load(ROOT / "latex_plot.py")
    # Figures carry no page numbers. The 01-, 02- file prefixes only keep the
    # series in posting order; question cards ("numbered": False) sort first as 00-.
    index = 0
    for spec in ready:
        spec = with_canvas(spec, args.canvas)
        chart, _ = chart_data(args, metric=spec.get("metric", "process"), figure=spec)
        if spec.get("numbered", True):
            index += 1
            stem = folder / f"{index:02d}-{spec['id']}"
        else:
            stem = folder / f"00-{spec['id']}"
        for path in latex_plot.render(chart, stem, args.formats, style="brand"):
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
        target.add_argument("--trace", action="store_true", default=default(False),
                            help="also count system calls per variant with strace (Linux)")

    run_options(runner, lambda value: value)
    workloads = runner.add_subparsers(dest="experiment", required=True)
    for name, path in experiments().items():
        if getattr(load(path), "KIND", "run") == "build":
            continue
        sub = workloads.add_parser(name)
        run_options(sub, lambda _: argparse.SUPPRESS)
        module = load(path)
        if hasattr(module, "add_arguments"):
            module.add_arguments(sub)
    chart = subs.add_parser("plot")
    chart.add_argument("run_dir", type=Path)
    chart.add_argument("--metric", choices=METRICS, default="process")
    chart.add_argument("--style", choices=["brand", "ranked", "columns"], default="brand",
                       help="brand: 16:9 headline figure for posting; ranked: every run as a dot; "
                            "columns: one column per variant (latex only)")
    chart.add_argument("--theme", choices=["light", "dark"], default="light",
                       help="brand style only (default: light)")
    chart.add_argument("--figure", help="render one figure of the experiment's SERIES, by id")
    chart.add_argument("--canvas", choices=["16:9", "4:5", "1:1"],
                       help="override the figure's canvas (charts only); 1:1 survives X's multi-image crop")
    chart.add_argument("--log", action="store_true", help="logarithmic value axis")
    chart.add_argument("--output", type=Path,
                       help="latex: file stem for every format; matplotlib: the image path")
    chart.add_argument("--backend", choices=["latex", "matplotlib"], default="latex")
    chart.add_argument("--formats", nargs="+", default=["svg", "jpg"],
                       choices=["svg", "jpg", "png", "pdf", "tex"],
                       help="latex backend only (default: svg jpg)")
    deck = subs.add_parser("series", help="render the experiment's SERIES of branded figures")
    deck.add_argument("run_dir", type=Path)
    deck.add_argument("--theme", choices=["light", "dark"], default="light")
    deck.add_argument("--formats", nargs="+", default=["svg", "jpg"],
                      choices=["svg", "jpg", "png", "pdf", "tex"])
    deck.add_argument("--output-dir", type=Path, help="default: <run>/series/<theme>[-<canvas>]")
    deck.add_argument("--canvas", choices=["16:9", "4:5", "1:1"],
                      help="override every chart's canvas; code cards keep theirs. "
                           "Use 1:1 for posts with several images, which X crops to near-square tiles")
    deck.set_defaults(log=False)
    builder = subs.add_parser("build", help="time builds of real projects under several settings (KIND = \"build\")")
    builder.add_argument("experiment", choices=[n for n, p in experiments().items()
                                                if getattr(load(p), "KIND", "run") == "build"])
    builder.add_argument("--blocks", type=int, help="paired build blocks (default: the experiment's BLOCKS)")
    builder.add_argument("--rounds", type=int, help="benchmark rounds (default: the experiment's RUNTIME_ROUNDS)")
    builder.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if args.action == "run":
        run(args)
    elif args.action == "plot":
        plot(args)
    elif args.action == "series":
        series(args)
    elif args.action == "build":
        import build_bench
        build_bench.run_build(args, sys.modules[__name__])
    else:
        for name, path in experiments().items():
            module = load(path)
            print(name, ", ".join(getattr(module, "VARIANTS", None) or getattr(module, "SETTINGS", {})))


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError, ValueError, ImportError) as error:
        sys.exit(str(error))
