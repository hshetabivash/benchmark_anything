"""How long does each language take to start, print one line and exit?

Every variant prints the same line. Nothing else happens, so the whole-process
time is the language's fixed cost: loading the program, starting its runtime,
writing to stdout and shutting down.
"""

TITLE = {
    "process": "Hello, world: time to start, print one line and exit",
    "memory": "Hello, world: peak memory while running",
    "size": "Hello, world: size of the compiled program",
}

# clang for C and C++ so all three compiled languages use an LLVM backend.
# rustc strips std's debug info, as `cargo build --release` does by default.
VARIANTS = {
    "c": (["clang", "-std=c11", "-O2", "hello.c"], None),
    "c_static": (["clang", "-std=c11", "-O2", "-static", "hello.c"], None),
    "cpp": (["clang++", "-std=c++17", "-O2", "hello.cpp"], None),
    "rust": (["rustc", "--edition=2021", "-C", "opt-level=3", "-C", "strip=debuginfo", "hello.rs"], None),
    "python": (None, "hello.py"),
    "python_nosite": (None, ["-S", "hello.py"]),
}

LABELS = {
    "c": "C",
    "c_static": "C (static)",
    "cpp": "C++",
    "rust": "Rust",
    "python": "Python",
    "python_nosite": "Python -S",
}


def fixture(seed):
    return b"", b"Hello, world!", {}


# Branded figures (bench.py plot, default style). Headlines are filled from the
# run: {fastest}, {slowest}, {fastest_value}, {slowest_value}, {ratio}.
FIGURES = {
    "process": {
        "kicker": "Hello, world · startup time",
        "headline": "{slowest} is {ratio:.0f}× slower to say hello",
        "subtitle": "Time to start, print “Hello, world” and exit · median of {repeats} runs per program",
    },
    "memory": {
        "kicker": "Hello, world · peak memory",
        "headline": "{slowest} needs {slowest_value} to say hello",
        "subtitle": "Peak resident memory while printing “Hello, world” · median of {repeats} runs",
    },
    "size": {
        "kicker": "Hello, world · executable size",
        "headline": "Static linking makes C {ratio:.0f}× bigger",
        "subtitle": "Compiled program on disk · Python runs as a script, so it has none",
    },
}


# The posting series (bench.py series), simplest idea first. Each entry is a
# branded figure: metric, kind (bars, dots, tail, waterfall, code) and its text.
# Templates can use {best}, {worst}, {ratio}, {repeats}, and per variant
# {value_<name>}, {num_<name>}, {min_<name>}, {max_<name>}, {p90_<name>}, {p99_<name>},
# and {min_group_<g>} / {max_group_<g>} for a named list of variants in "groups".
SERIES = [
    {
        "id": "the-code", "metric": "process", "kind": "code", "canvas": "auto", "columns": 2,
        "variants": ["c", "cpp", "rust", "python"],
        "tags": False, "numbered": False,  # the question card: no results, sorts first as 00-
        "kicker": "Hello, world · the code",
        "headline": "Same job, four languages",
        "subtitle": "Each one prints “Hello, world” and exits. Which one finishes first?",
    },
    {
        "id": "hellos-per-second", "metric": "rate", "unit": "hellos/s", "best_chip": "MOST",
        "kicker": "Hello, world · how many per second",
        "headline": "C says hello {num_c_static} times a second",
        "subtitle": "Start, print “Hello, world”, exit, repeat · median of {repeats} runs",
        "caption": "hellos per second · higher is better · bars show the median of {repeats} runs",
    },
    {
        "id": "startup-time", "metric": "process",
        "kicker": "Hello, world · startup time",
        "headline": "{worst} is {ratio:.0f}× slower to say hello",
        "subtitle": "Time to start, print “Hello, world” and exit · median of {repeats} runs per program",
    },
    {
        "id": "peak-memory", "metric": "memory",
        "kicker": "Hello, world · peak memory",
        "headline": "{worst} needs {worst_value} to say hello",
        "subtitle": "Peak resident memory while printing “Hello, world” · median of {repeats} runs",
    },
    {
        "id": "executable-size", "metric": "size",
        "kicker": "Hello, world · executable size",
        "headline": "Static linking makes C {ratio:.0f}× bigger",
        "subtitle": "Compiled program on disk · Python runs as a script, so it has none",
    },
    {
        "id": "where-python-time-goes", "metric": "process", "kind": "waterfall",
        "kicker": "Hello, world · where Python’s time goes",
        "headline": "Where Python’s {value_python} goes",
        "subtitle": "Each step is the extra time over the step above it · medians of {repeats} runs",
        "steps": [("Start any process", "c_static"),
                  ("Start the interpreter", "python_nosite"),
                  ("Import the site module", "python")],
        "total": "Python, start to exit",
    },
    {
        "id": "system-calls", "metric": "syscalls",
        "kicker": "Hello, world · system calls",
        "headline": "Python: {num_python} system calls to say hello",
        "subtitle": "Requests to the operating system during one run, counted with strace",
        "caption": "system calls in one run · fewer means less startup work",
    },
    {
        "id": "every-run", "metric": "process", "kind": "dots",
        "kicker": "Hello, world · every run",
        "headline": "{repeats} runs each: the gap never closes",
        "subtitle": "Slowest compiled run: {max_group_compiled} · fastest Python run: {min_group_python}",
        "groups": {"compiled": ["c", "c_static", "cpp", "rust"], "python": ["python", "python_nosite"]},
    },
    {
        "id": "slowest-runs", "metric": "process", "kind": "tail",
        "kicker": "Hello, world · slowest runs",
        "headline": "Python’s slowest 1% of runs: {p99_python}",
        "subtitle": "Median, slowest 10% and slowest 1% of {repeats} runs per program",
    },
]
