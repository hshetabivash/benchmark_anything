# Benchmark Anything

Run one experiment, keep its raw samples, and plot that run whenever you want. The first experiment counts matching event IDs with a linear scan in C, C++, Rust and Python.

## Run a benchmark

Use Python 3.9+ from the repository root. The runner uses the standard library. Install only the toolchains for the variants you select (cc, c++ or rustc on PATH for native variants).

```sh
python3 bench.py list
run=$(python3 bench.py run membership --variants python --repeat 7 --seed 42)
echo "$run"
```

Omit --variants to run all four. Each invocation creates a unique directory under runs/membership/. Input generation and native compilation happen before timing. Each implementation must return the expected count in a warm-up and every measured run. Variant order is shuffled within each round. Failed runs do not publish partial results.

## Plot one saved run

Charts are drawn with LaTeX (pgfplots) and converted to SVG and JPG. This needs pdflatex with the pgfplots and standalone packages, and pdftocairo from poppler-utils. The Python side still needs only the standard library.

```sh
# Debian/Ubuntu: sudo apt install texlive-latex-extra texlive-pictures poppler-utils
# macOS:         brew install --cask basictex && sudo tlmgr install pgfplots standalone && brew install poppler
python3 bench.py plot "$run"                                   # latency.svg + latency.jpg
python3 bench.py plot "$run" --theme dark                      # dark background instead of light
python3 bench.py plot "$run" --style ranked --log              # every run as a dot, log axis
python3 bench.py plot "$run" --metric memory                   # peak resident memory per run
python3 bench.py plot "$run" --metric size                     # compiled executable size
python3 bench.py plot "$run" --style columns                   # one column per variant, in run order (also takes --log)
python3 bench.py plot "$run" --formats svg jpg png pdf tex     # every format, including the .tex source
python3 bench.py series "$run"                                 # the experiment's figure series, in posting order
python3 bench.py series "$run" --canvas 1:1                  # square charts for posts with several images (X crops wide ones)
python3 bench.py series "$run" --theme dark                    # same series on a dark background
python3 bench.py plot "$run" --output charts/comparison        # writes charts/comparison.svg and .jpg
```

JPG and PNG are rendered at 300 dpi; use one of them for X, which does not accept SVG. Use SVG for web pages and the README. The `.tex` file can be edited and recompiled for one-off styling.

To draw with matplotlib instead, install it and pass `--backend matplotlib`:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-plot.txt
.venv/bin/python bench.py plot "$run" --backend matplotlib --output comparison.png
```

The default brand style is a 16:9 card for posting, rendered at 2400 x 1350 px in a light (default) or dark theme. A headline states the finding, each program is a bar labelled with its median and its ratio to the best, bars are coloured by language (or one colour per row when variants are not language names), and the footer carries the toolchain and the @latentlambda mark. An experiment's FIGURES dict sets each metric's kicker, headline and subtitle; headlines can use {fastest}, {slowest}, {fastest_value}, {slowest_value} and {ratio:.0f}, filled from the run, and "spread": True adds a line over the middle 80% of runs. Without FIGURES the headline is written from the run.

An experiment's SERIES lists branded figures in posting order, simplest idea first; `bench.py series` renders them into `<run>/series/<theme>/` as `01-<id>.svg/.jpg`, `02-...` in posting order. Figures carry no page numbers. Entries with "numbered": False (a question card posted before the results) render first as `00-<id>`. Each entry sets a metric (process, rate, memory, size, syscalls, build, lookup), a kind and its text. Kinds: bars (one labelled bar per program), dots (every run, log scale), tail (median, slowest 10% and slowest 1%), waterfall (how one program's total builds up from other programs' medians, given as steps), and code (the variants' source files side by side, syntax-coloured with Pygments when installed, each panel tagged with its median unless "tags": False, for a question card that should not give away the result). Code figures take "variants", "columns" to force a side-by-side grid, and "canvas": "16:9", "4:5", "1:1" or "auto" (as tall as the code needs). `bench.py plot "$run" --figure <id>` renders one figure of the series. Templates can also use {value_<variant>}, {num_<variant>}, {min_<variant>}, {max_<variant>}, {p90_<variant>} and {p99_<variant>}. Figures whose data a run lacks are skipped with a note; system-call figures need a run made with --trace. The ranked style shows every run as a dot, for readers who want the distribution. In the ranked and columns styles the title lists the run's settings (or the experiment's own TITLE), and the footer lists the compiler and runtime versions. CPU, OS and commit stay in run.json. Pass a previous run directory at any time, even on a machine without the native compilers. The CSV is also suitable for independent notebooks or plotting scripts. Copy the entire run directory to share it.

| Saved file | Contents |
| --- | --- |
| input.bin | Exact fixture supplied to each subprocess |
| samples.csv | Round, variant, whole-process elapsed nanoseconds, peak resident KiB and any in-process stages |
| run.json | Experiment, parameters, seed, input digest, correctness result, Git revision/status, platform, CPU, compiler/runtime versions, build and run commands, executable sizes and timer |

## How processes are timed

The runner compiles tools/launch.c and starts every program through it. The launcher forks, execs the program, waits for it with wait4 and reports the elapsed time and the program's own peak resident memory. Launching directly from Python would report the runner's own memory as the program's peak, because Linux carries the replaced process image's high-water mark across exec. Pass --no-launcher to time from the runner instead; peak memory is then not recorded. Pass --trace to also run each variant once under `strace -f -c` (Linux) and record its total system calls and, for compiled programs, the shared libraries ldd lists; these extra runs are not timed.

## Membership workload

Input consists of little-endian unsigned 32-bit words: allowlist length, its keys, then all event IDs. Each matching event contributes one to the output, including repeated events. The seeded fixture uses 128 distinct keys and 8,192 queries, half hits. Implementations use linear search. Python uses built-in list membership.

Timings start when the launcher forks the process and end when the process exits. They include startup, input transfer, parsing, lookup and output. Implementations use their own input routines. Interpret these as command-line program latencies. Isolating lookup cost would require a separate in-process timing experiment.

## Add an experiment

Create experiments/<name>/experiment.py beside its implementation files. The CLI discovers it automatically. Follow the membership example or start with this interface:

```python
VARIANTS = {
    "python": (None, "solution.py"),
    "c": (["cc", "-O3", "solution.c"], None),
}

def fixture(seed):
    # Example task: read one ASCII integer and print its square.
    value = seed % 100
    return str(value).encode(), str(value ** 2).encode(), {"value": value}
```

Each variant reads identical bytes on stdin and writes the expected answer to stdout. Build commands run in the experiment folder and the runner appends -o and a temporary binary path. Python variants run using the runner's interpreter; give a list such as ["-S", "solution.py"] to pass interpreter flags. Optional LABELS map variant names to chart labels, FIGURES sets the branded figure's text per metric, and TITLE sets the ranked and columns chart title (a string, or a dict per metric). The fixture returns input bytes, expected output bytes (compared after stripping stdout whitespace) and JSON-serializable parameters. Save diagnostics to stderr. Use --variants to develop one implementation at a time. For publication, run a committed revision and keep its run folder with the chart.

## Rust membership study

The rust_membership experiment compares a borrowed slice scan, an owned sorted Vec with binary search, and Rust's standard HashSet. Each uses the same u32 input. Requires rustc 1.66 or newer. It builds fresh optimized binaries with the installed compiler.

```sh
run=$(python3 bench.py run rust_membership --keys 128 --queries 8192 --hit-percent 50 --repeat 15)
python3 bench.py plot "$run" --metric lookup
python3 bench.py plot "$run" --metric build
python3 bench.py plot "$run" --metric process
```

Each command writes its own chart (lookup, build and latency, each as .svg and .jpg). Lookup time covers one pass through the queries after constructing the index. Build time includes additional work on top of the decoded keys: borrowing for scan, copying and sorting for sorted, or allocating and inserting for hash. The scan's build measurement is near timer overhead. Process time also includes spawning, decoding, output and teardown. Raw stage values in samples.csv are nanoseconds per batch. The lookup plot divides by the actual query count. Each round launches fresh processes. Rust's default hash seeds can vary across processes. Warm-up is a separate process.

To study a crossover, run the same seed, query count and hit percentage with 8, 128 and 8192 keys. Then hold key count fixed and vary queries to explore whether index construction pays off. Use 0 or 100 for --hit-percent to isolate misses or hits. A requested percentage is rounded down to an integer number of hits. Changing key count regenerates the fixture. Compare variants within each run on identical bytes.
