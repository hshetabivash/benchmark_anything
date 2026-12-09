"""Build triangle: what one optimization setting costs in build time and
memory, and what it buys in run speed and binary size.

Run with:  experiments/build_triangle/fetch.sh
           python3 bench.py build build_triangle

Each project is built from scratch with every setting, in paired blocks:
every block builds each setting once, in random order, in a fresh build
directory, so slow drift on the machine hits all settings alike. Steps run
one after another, so the peak memory of the build is the peak of its
largest step. After the builds, each setting's binary runs its benchmark in
interleaved rounds.
"""

KIND = "build"
TITLE = "Build triangle"

# The setting under test. Everything else is fixed: clang 18, lld as the
# linker for every setting, -DNDEBUG, and the same sources.
SETTINGS = {
    "O2": ["-O2"],
    "O3": ["-O3"],
    "thinlto": ["-O2", "-flto=thin"],
    "fulllto": ["-O2", "-flto"],
}
LABELS = {"O2": "-O2", "O3": "-O3", "thinlto": "-O2 + ThinLTO", "fulllto": "-O2 + full LTO"}
BASELINE = "O2"

AMALGAMATION = "sources/sqlite-amalgamation"
SIMDJSON = "sources/simdjson/singleheader"

# Steps are argument lists; {flags} becomes the setting's flags and {out}
# the fresh build directory. Paths are relative to this folder.
PROJECTS = {
    "sqlite": dict(
        label="SQLite 3.55.0",
        language="c",
        steps=[
            ("compile sqlite3.c", ["clang", "{flags}", "-DNDEBUG", "-c", f"{AMALGAMATION}/sqlite3.c",
                                   "-o", "{out}/sqlite3.o"]),
            ("compile speedtest1.c", ["clang", "{flags}", "-DNDEBUG", f"-I{AMALGAMATION}", "-c",
                                      f"{AMALGAMATION}/speedtest1.c", "-o", "{out}/speedtest1.o"]),
            ("link", ["clang", "{flags}", "-fuse-ld=lld", "{out}/sqlite3.o", "{out}/speedtest1.o",
                      "-o", "{out}/speedtest1", "-lm"]),
        ],
        binary="speedtest1",
        # SQLite's own benchmark, in an in-memory database so disk I/O stays out.
        benchmark=["{bin}", "--memdb", "--size", "50"],
        check_output=False,  # its output carries timings; the exit status is checked
    ),
    "simdjson": dict(
        label="simdjson 5.4.1",
        language="cpp",
        steps=[
            ("compile simdjson.cpp", ["clang++", "-std=c++17", "{flags}", "-DNDEBUG", f"-I{SIMDJSON}", "-c",
                                      f"{SIMDJSON}/simdjson.cpp", "-o", "{out}/simdjson.o"]),
            ("compile simdjson_bench.cpp", ["clang++", "-std=c++17", "{flags}", "-DNDEBUG", f"-I{SIMDJSON}",
                                            "-c", "simdjson_bench.cpp", "-o", "{out}/bench.o"]),
            ("link", ["clang++", "{flags}", "-fuse-ld=lld", "{out}/simdjson.o", "{out}/bench.o",
                      "-o", "{out}/simdjson_bench"]),
        ],
        binary="simdjson_bench",
        # Parse twitter.json (631 KB) 10,000 times, walking every tweet.
        benchmark=["{bin}", "sources/simdjson/jsonexamples/twitter.json", "10000"],
        check_output=True,  # every setting must print the same sum
    ),
}

BLOCKS = 5
RUNTIME_ROUNDS = 30

# Written before any data was collected, and copied into run.json.
THRESHOLDS = {
    "release": "adopt a setting over -O2 if it cuts benchmark runtime by at least 5% "
               "and the build's peak memory fits the runner",
    "runner_memory": "this machine's RAM (MemTotal), recorded in run.json",
    "ci": "adopt a setting for CI only if build plus tests gets shorter "
          "(not measured in this run: SQLite's tests need Tcl and simdjson's take too long on 2 cores)",
}

# Rust (ripgrep) is part of the plan but not of this run: its dependencies
# come from crates.io, which this machine cannot reach.
