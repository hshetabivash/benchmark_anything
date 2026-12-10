# glibc malloc's moving mmap threshold: what does handing memory back cost?

glibc sends big requests (128 KiB and up) to `mmap`, and `free` unmaps them. But the cutoff moves: freeing an mmapped block raises the threshold to that block's size (and the trim threshold to twice that), so the next request of that size comes from the heap and stays resident. The idea is that a size you free is probably a short-lived buffer you'll ask for again.

This experiment measures what that heuristic saves, where it stops, and what it costs in memory. The workload is the most common large-buffer pattern there is: `malloc(n)`, write every byte, `free`, repeat.

## What is measured

`bufloop.c` times each iteration in-process (`CLOCK_MONOTONIC` around `malloc` + `memset` + `free`) and records minor page faults (`getrusage`), whether the block was mmapped (glibc's chunk header bit), and RSS after `free`. The binary never changes; glibc is switched from outside:

| variant | GLIBC_TUNABLES | isolates |
| --- | --- | --- |
| default | (none) | the moving threshold |
| pinned_128k | `glibc.malloc.mmap_threshold=131072` | always mmap + munmap |
| mmap_off | `glibc.malloc.mmap_max=0` | heap, but `free` trims the heap top back to the kernel |
| keep | `glibc.malloc.mmap_max=0:glibc.malloc.trim_threshold=4294967296` | heap, never handed back |

`mmap_off` vs `keep` separates *where* memory comes from (mmap or heap) from *whether it is handed back*. Setting any malloc parameter turns the moving threshold off, which is why `pinned_128k` also shows what tuning one knob costs.

Sizes run from 256 KiB to 64 MiB, with 32,760 KiB and 32,768 KiB on either side of the cap. The run also bisects the exact largest request the threshold learns (`edge.json`) and counts `mmap`/`munmap`/`brk` with `strace -c` (`syscalls.csv`, untimed).

Any `MALLOC_*` or `GLIBC_TUNABLES` variable already in the environment silently changes what "default" means; `run.py` records and removes them before running (`malloc_env_cleared` in `run.json`).

## Run it

```sh
python3 experiments/malloc_threshold/run.py --iters 50 --rounds 7   # prints the run folder
python3 experiments/malloc_threshold/analyze.py runs/malloc_threshold/<id>
```

Needs gcc, glibc 2.26+ (tunables) and, optionally, strace. About two minutes on a 2-vCPU VM. Published runs are in `results/<id>/`, each with its own README.

Scope: one thread (main arena), one buffer live at a time. Transparent huge pages (`always`) reduce the fault count, and other arenas (threads) or other allocators (jemalloc, mimalloc) behave differently; none of those is measured yet. Related backlog question: 056, reusable scratch buffer per worker.
