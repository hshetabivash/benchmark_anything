# TypeScript 7: is it really 10× faster on real projects?

Microsoft says the Go rewrite (TypeScript 7) typically gives 8–12× faster full builds, measured with `--checkers 4` on a machine it doesn't name, and reports no incremental numbers. This experiment checks the claim on the same kinds of open-source projects, on hardware CI actually uses, and adds what the announcement left out.

## What is measured

Every run is the project's own type-check (`projects.json`, `--noEmit`), timed by `tools/launch.c`: wall time, peak memory of the process tree, CPU time. Each run also counts its `error TS` diagnostics, so a faster compiler that checks less shows up.

| scenario | question | how |
| --- | --- | --- |
| full | cold CI type-check: how much faster? | paired blocks, TS6 and TS7 in random order each block |
| cores | how much of the gain is parallelism? | `taskset` to 1, 2, 4 … cores; TS6, TS7 and TS7 `--singleThreaded` |
| incremental | the everyday loop: rerun with no change, rerun after a one-line edit | `--incremental` with a fresh `.tsbuildinfo` per block |
| memory | does it fit a small runner? | peak memory of every run above |

Not measured in this version: editor (language server) latency.

## Projects

Pinned commits are in `projects.json`. Sizes run from small (ky) to very large (vscode, sentry), and four of the five are in Microsoft's own table.

## Run it

GitHub-hosted runners (4 vCPU, 16 GB), one fresh runner per project: Actions tab → **TypeScript 7 benchmark** → Run workflow. Each project pushes what it has measured so far to the branch `ts7-results/run-<run id>` after every scenario (warm-up, full check, core scaling, incremental); `status` in its `run.json` says how far it got. vscode is left out by default: TypeScript 6 ran out of memory on it at a 12 GB heap.

Before any timing, the harness checks that the two compilers really are TypeScript 6 and 7, runs each project's own code generation (`prep` in `projects.json`), and records whether TypeScript 6 checked the project cleanly (`check_complete`) and whether both compilers report the same errors (`same_errors`). A check full of missing-module errors skips code, so its time isn't the project's real check time.

On your own machine (more cores make the scaling curve longer):

```
python3 experiments/typescript7/ts7bench.py --project vscode --out results
```

Needs git, Node 22 with corepack, gcc and taskset (Linux). Dependencies are installed with `--ignore-scripts`. `--ts6-bin`/`--ts7-bin` use compilers you already have, and `--skip-install` is for smoke-testing the harness only (the check then reports missing modules).

## Output

`results/<project>/runs.csv` holds one row per run. `run.json` holds versions, commit, machine, diagnostics counts, the program's file count and the edited file. `diagnostics-ts6.txt` and `diagnostics-ts7.txt` hold each compiler's output from the warm-up run.
