"""TypeScript 6 vs TypeScript 7 on a real project.

    python3 experiments/typescript7/ts7bench.py --project vscode --out results

Clones the project at its pinned commit (projects.json), installs its
dependencies without running install scripts, installs TypeScript 6
(@typescript/typescript6, command tsc6) and TypeScript 7 (typescript,
command tsc) side by side in a separate folder, then times the project's
own type-check with each:

  full         clean type-check, paired: each block runs both compilers in random order
  cores        the same, limited to 1, 2, 4 ... cores with taskset; TS7 also with --singleThreaded
  incremental  --incremental with a fresh .tsbuildinfo: first run, a rerun with no change,
               and a rerun after a one-line edit to one of the project's own files

Every run goes through tools/launch.c (wall time, peak memory, CPU time of
the process tree) and its diagnostics are counted, so a "faster" compiler
that checks less is caught. Needs: git, node with corepack, gcc, taskset.
Runs on a developer machine or a CI runner; the GitHub Actions workflow
.github/workflows/typescript7.yml runs it on GitHub's runners.
"""
import argparse
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import random
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def sh(cmd, cwd=None, check=True, env=None):
    print("+", " ".join(cmd), flush=True)
    return subprocess.run(cmd, cwd=cwd, check=check, env=env, text=True, capture_output=True)


def build_launcher(dest):
    out = Path(dest) / "launch"
    sh(["gcc", "-O2", str(ROOT / "tools" / "launch.c"), "-o", str(out)])
    return str(out)


def timed(launcher, cmd, cwd, cpus=None):
    """Run cmd; return wall_s, peak_mib, cpu_s, exit code, number of 'error TS' diagnostics."""
    if cpus:
        cmd = ["taskset", "-c", f"0-{cpus - 1}", *cmd]
    read_end, write_end = os.pipe()
    proc = subprocess.Popen([launcher, str(write_end), *cmd], cwd=cwd, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, pass_fds=(write_end,))
    os.close(write_end)
    out, _ = proc.communicate()
    with os.fdopen(read_end, "rb") as report:
        fields = report.read().split()
    wall, peak, user, system = (int(x) for x in fields[:4])
    errors = len(re.findall(rb"error TS\d+", out))
    return wall / 1e9, peak / 1024, (user + system) / 1e6, proc.returncode, errors, out


def package_bin(package_dir, *names):
    """Path of the first of names in a package's own "bin" field."""
    bins = json.loads((package_dir / "package.json").read_text()).get("bin", {})
    if isinstance(bins, str):
        bins = {"tsc": bins}
    for name in names:
        if name in bins:
            return (package_dir / bins[name]).resolve()
    raise SystemExit(f"{package_dir} has no bin named any of {names}: {bins}")


def detect_install(repo):
    if (repo / "pnpm-lock.yaml").exists():
        return ["pnpm", "install", "--frozen-lockfile", "--ignore-scripts"]
    if (repo / "yarn.lock").exists():
        return ["yarn", "install", "--immutable", "--mode=skip-build"]
    if (repo / "package-lock.json").exists():
        return ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"]
    return ["npm", "install", "--ignore-scripts", "--no-audit", "--no-fund"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--ts7", default="7", help="npm version or range for TypeScript 7 (package 'typescript')")
    parser.add_argument("--ts6", default="6", help="npm version or range for TypeScript 6 (package '@typescript/typescript6')")
    parser.add_argument("--reps", type=int, default=5, help="paired blocks for the full check")
    parser.add_argument("--scenario-reps", type=int, default=3, help="blocks for the core and incremental scenarios")
    parser.add_argument("--cores", default="", help="comma-separated core counts; default 1,2,4,... up to this machine's")
    parser.add_argument("--work", type=Path, default=Path("/tmp/ts7bench"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--ts6-bin", help="use this tsc6/tsc (TypeScript 6) instead of installing one")
    parser.add_argument("--ts7-bin", help="use this tsc (TypeScript 7) instead of installing one")
    parser.add_argument("--checkpoint-cmd", help="shell command run after each scenario, once its results are written to --out")
    parser.add_argument("--skip-install", action="store_true",
                        help="don't install the project's dependencies (harness smoke test only: the check will report missing modules)")
    args = parser.parse_args()

    spec = json.loads((HERE / "projects.json").read_text())[args.project]
    work = args.work / args.project
    repo, tools = work / "repo", work / "tools"
    if work.exists():
        shutil.rmtree(work)
    repo.mkdir(parents=True)
    tools.mkdir()
    out = args.out / args.project
    out.mkdir(parents=True, exist_ok=True)
    order = random.Random(args.seed)

    # the project, at its pinned commit, and its dependencies (no install scripts)
    sh(["git", "init", "-q"], cwd=repo)
    sh(["git", "remote", "add", "origin", spec["repo"]], cwd=repo)
    sh(["git", "fetch", "-q", "--depth", "1", "origin", spec["commit"]], cwd=repo)
    sh(["git", "checkout", "-q", "FETCH_HEAD"], cwd=repo)
    install = None if args.skip_install else detect_install(repo)
    t0 = datetime.now()
    if install:
        result = sh(install, cwd=repo, check=False)
        if result.returncode:
            print(result.stdout[-3000:], result.stderr[-3000:])
            raise SystemExit(f"install failed: {' '.join(install)}")
    install_s = (datetime.now() - t0).total_seconds()

    # both compilers, side by side, outside the project
    if not (args.ts6_bin and args.ts7_bin):
        sh(["npm", "install", "--no-audit", "--no-fund", "--prefix", str(tools),
            f"typescript@{args.ts7}", f"@typescript/typescript6@{args.ts6}"])
    # Resolve each compiler from its own package's "bin" entry. Both packages can
    # claim the name "tsc" in node_modules/.bin, and whichever links last wins,
    # which once made the "ts7" runs silently use TypeScript 6.
    ts7 = Path(args.ts7_bin) if args.ts7_bin else package_bin(tools / "node_modules" / "typescript", "tsc")
    ts6 = Path(args.ts6_bin) if args.ts6_bin else package_bin(tools / "node_modules" / "@typescript" / "typescript6", "tsc6", "tsc")
    versions = {
        "ts7": sh([str(ts7), "--version"]).stdout.strip(),
        "ts6": sh([str(ts6), "--version"]).stdout.strip(),
        "node": sh(["node", "--version"]).stdout.strip(),
    }
    for name, major in (("ts7", "7"), ("ts6", "6")):
        found = re.search(r"(\d+)\.\d+", versions[name])
        if not found or found.group(1) != major:
            raise SystemExit(f"{name} is not TypeScript {major}: {versions[name]!r}")
    compilers = {"ts6": [str(ts6)], "ts7": [str(ts7)], "ts7_single": [str(ts7), "--singleThreaded"]}
    launcher = build_launcher(work)
    check = spec["check"]

    # the project's own code generation (its install scripts were skipped)
    prep_log = []
    for step in spec.get("prep", []):
        cmd = [part.replace("{ts6}", str(ts6)) for part in step]
        t0 = datetime.now()
        result = sh(cmd, cwd=repo, check=False)
        prep_log.append(dict(command=" ".join(step), exit_code=result.returncode,
                             seconds=round((datetime.now() - t0).total_seconds(), 1)))
        if result.returncode:
            print(result.stdout[-3000:], result.stderr[-3000:])

    # the files in the program, and one of the project's own files to edit
    listing = subprocess.run([str(ts6), *[a for a in check if a != "--noEmit"], "--listFilesOnly"], cwd=repo,
                             capture_output=True, text=True).stdout.split()
    own = [f for f in listing if "node_modules" not in f and f.endswith((".ts", ".tsx")) and not f.endswith(".d.ts")]
    edit_file = Path(own[len(own) // 2]) if own else None

    n = os.cpu_count()
    cores = [int(c) for c in args.cores.split(",")] if args.cores else \
        sorted({c for c in (1, 2, 4, 8, 16, 32) if c <= n} | {n})
    rows = []
    meta = dict(
        project=args.project, status="started", spec=spec, versions=versions, install_command=install,
        install_s=round(install_s, 1), prep=prep_log, program_files=len(listing), project_files=len(own),
        edit_file=str(edit_file) if edit_file else None, dependencies_installed=not args.skip_install,
        reps=args.reps, scenario_reps=args.scenario_reps, cores=cores,
        machine=dict(cpus=n, platform=platform.platform(), cpu=_cpu_name(), mem_kib=_mem_kib(),
                     runner=os.environ.get("RUNNER_NAME"), runner_os=os.environ.get("ImageOS")),
        seed=args.seed,
        benchmark_commit=subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip(),
    )

    def checkpoint(status):
        """Write everything measured so far, then hand it to --checkpoint-cmd (the workflow pushes it)."""
        meta.update(status=status, utc=datetime.now(timezone.utc).isoformat())
        (out / "run.json").write_text(json.dumps(meta, indent=2) + "\n")
        if rows:
            with (out / "runs.csv").open("w", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
        print(f"== checkpoint: {status}", flush=True)
        if args.checkpoint_cmd:
            subprocess.run(args.checkpoint_cmd, shell=True, cwd=ROOT, check=False)

    def record(scenario, block, compiler, cpus, result):
        wall, peak, cpu, code, errors, _ = result
        rows.append(dict(scenario=scenario, block=block, compiler=compiler, cpus=cpus or n,
                         wall_s=round(wall, 4), peak_mib=round(peak, 1), cpu_s=round(cpu, 3),
                         exit_code=code, errors=errors))
        print(f"{scenario:12} b{block} {compiler:10} cpus={cpus or n} {wall:8.2f}s {peak:8.0f} MiB "
              f"errors={errors}", flush=True)

    # warm-up: fills the file cache and checks both compilers see the same program
    warm = {name: timed(launcher, [*compilers[name], *check], repo) for name in ("ts6", "ts7")}
    meta["diagnostics"] = {name: dict(exit_code=r[3], errors=r[4], wall_s=round(r[0], 2)) for name, r in warm.items()}
    (out / "diagnostics-ts6.txt").write_bytes(warm["ts6"][5][-200000:])
    (out / "diagnostics-ts7.txt").write_bytes(warm["ts7"][5][-200000:])
    # A check full of "cannot find module" errors skips the code that depends on those
    # modules, so its time isn't the project's real check time. Flag it; don't hide it.
    meta["check_complete"] = warm["ts6"][4] <= spec.get("allowed_errors", 0)
    meta["same_errors"] = warm["ts6"][4] == warm["ts7"][4]
    checkpoint("warm-up done")

    for block in range(1, args.reps + 1):
        names = ["ts6", "ts7"]
        order.shuffle(names)
        for name in names:
            record("full", block, name, None, timed(launcher, [*compilers[name], *check], repo))
    checkpoint("full check done")

    for block in range(1, args.scenario_reps + 1):
        for c in cores:
            names = list(compilers)
            order.shuffle(names)
            for name in names:
                record("cores", block, name, c, timed(launcher, [*compilers[name], *check], repo, cpus=c))
    checkpoint("core scaling done")

    if edit_file:
        path = edit_file if edit_file.is_absolute() else repo / edit_file
        original = path.read_bytes()
        for block in range(1, args.scenario_reps + 1):
            names = ["ts6", "ts7"]
            order.shuffle(names)
            for name in names:
                info = work / f"{name}-{block}.tsbuildinfo"
                incr = [*compilers[name], *check, "--incremental", "--tsBuildInfoFile", str(info)]
                record("incr_first", block, name, None, timed(launcher, incr, repo))
                record("incr_nochange", block, name, None, timed(launcher, incr, repo))
                path.write_bytes(original + f"\n// benchmark edit {block}\n".encode())
                try:
                    record("incr_edit", block, name, None, timed(launcher, incr, repo))
                finally:
                    path.write_bytes(original)
    checkpoint("complete")


def _cpu_name():
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor()


def _mem_kib():
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                return int(line.split()[1])
    except OSError:
        pass
    return None


if __name__ == "__main__":
    sys.exit(main())
