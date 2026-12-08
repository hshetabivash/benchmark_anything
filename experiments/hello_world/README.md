# Hello, world

**Question:** How long does a C, C++, Rust or Python program take just to start, print one line and exit?

Every program in this folder prints `Hello, world!` and nothing else, so the measured time is the fixed cost each language adds to every run: loading the executable or interpreter, starting the runtime, writing one line and shutting down. That cost decides whether a language suits short command-line tools, git hooks and scripts that run thousands of times.

| Variant | What it is |
| --- | --- |
| C | `printf`, clang `-O2`, dynamically linked to the C library |
| C (static) | The same C program linked with `-static`, so no shared libraries load at startup |
| C++ | `std::cout`, clang++ `-O2`, dynamically linked to the C++ standard library |
| Rust | `println!`, rustc `-C opt-level=3`, std's debug info stripped as `cargo build --release` does |
| Python | `print`, run by the same interpreter as the runner |
| Python -S | The same script with `-S`, which skips importing the `site` module at startup |

Run it and chart it:

```sh
run=$(python3 bench.py run hello_world --repeat 300)
python3 bench.py plot "$run"                          # startup time
python3 bench.py plot "$run" --metric memory          # peak resident memory
python3 bench.py plot "$run" --metric size            # executable size
```

The runner launches every variant in a random order each round and checks that each one printed the expected line. Timings include the runner's own cost of launching a process, which is the same for every variant.
