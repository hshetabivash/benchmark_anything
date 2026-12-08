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
    "c_static": "C, static",
    "cpp": "C++",
    "rust": "Rust",
    "python": "Python",
    "python_nosite": "Python -S",
}


def fixture(seed):
    return b"", b"Hello, world!", {}
