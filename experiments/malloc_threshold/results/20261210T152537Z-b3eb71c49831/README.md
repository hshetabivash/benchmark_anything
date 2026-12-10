# glibc malloc's moving mmap threshold, run 20261210T152537Z-b3eb71c49831

glibc 2.39, gcc (Ubuntu 13.3.0-6ubuntu2~24.04.1) 13.3.0, `-O2`, Linux 6.18.44-fc-v1478, THP `always [madvise] never`, Intel(R) Xeon(R) Processor @ 2.10GHz (2 logical CPUs). Each cell: 7 fresh processes × 50 iterations of `malloc(n)`, `memset` the whole buffer, `free`. Steady state = iterations 2 onward (336 samples per cell), median. Malloc environment cleared before running: MALLOC_TRIM_THRESHOLD_, MALLOC_MMAP_THRESHOLD_.

## Headline

- With default settings, a 32 MiB buffer loop takes **13.94 ms** per iteration; 32,760 KiB (31.99 MiB) takes **1.51 ms**. 8 KiB more is **9.2×** slower, with 8193 page faults every iteration instead of 0.
- The moving threshold learns sizes up to a request of **33,550,312 bytes** (32 MiB − 4,120). From there up, every iteration is mmap, fault, munmap.
- Keeping the memory (`keep`) makes 48 MiB **9.4×** faster than default; RSS after free at 64 MiB is 67,380 KiB vs 1,844 KiB.
- Pinning the threshold (any explicit malloc setting turns the moving threshold off) makes a 1 MiB loop **14.4×** slower than default.

## Time per iteration (ms, median of steady state)

| Buffer | default | pinned_128k | mmap_off | keep |
| --- | ---: | ---: | ---: | ---: |
| 256 KiB (0.25 MiB) | 0.005 | 0.067 | 0.040 | 0.005 |
| 1 MiB | 0.019 | 0.280 | 0.245 | 0.019 |
| 4 MiB | 0.196 | 1.274 | 1.240 | 0.180 |
| 16 MiB | 0.778 | 6.009 | 5.688 | 0.747 |
| 30 MiB | 1.386 | 13.407 | 12.551 | 1.403 |
| 32,760 KiB (31.99 MiB) | 1.513 | 13.985 | 13.459 | 1.469 |
| 32 MiB | 13.941 | 13.838 | 13.444 | 1.525 |
| 33 MiB | 13.875 | 14.293 | 14.756 | 1.529 |
| 48 MiB | 21.527 | 21.084 | 20.926 | 2.289 |
| 64 MiB | 28.804 | 28.964 | 28.746 | 3.156 |

## Page faults per iteration · where the block came from · RSS after free (KiB)

| Buffer | default | pinned_128k | mmap_off | keep |
| --- | --- | --- | --- | --- |
| 256 KiB (0.25 MiB) | 0 · heap · 2,096 | 65 · mmap · 1,844 | 32 · heap · 1,972 | 0 · heap · 2,100 |
| 1 MiB | 0 · heap · 2,868 | 257 · mmap · 1,844 | 224 · heap · 1,968 | 0 · heap · 2,864 |
| 4 MiB | 0 · heap · 5,940 | 1025 · mmap · 1,844 | 992 · heap · 1,972 | 0 · heap · 5,940 |
| 16 MiB | 0 · heap · 18,224 | 4097 · mmap · 1,844 | 4064 · heap · 1,972 | 0 · heap · 18,224 |
| 30 MiB | 0 · heap · 32,564 | 7681 · mmap · 1,844 | 7648 · heap · 1,972 | 0 · heap · 32,564 |
| 32,760 KiB (31.99 MiB) | 0 · heap · 34,604 | 8191 · mmap · 1,844 | 8158 · heap · 1,972 | 0 · heap · 34,600 |
| 32 MiB | 8193 · mmap · 1,844 | 8193 · mmap · 1,844 | 8160 · heap · 1,972 | 0 · heap · 34,612 |
| 33 MiB | 8449 · mmap · 1,844 | 8449 · mmap · 1,844 | 8416 · heap · 1,972 | 0 · heap · 35,632 |
| 48 MiB | 12289 · mmap · 1,844 | 12289 · mmap · 1,844 | 12256 · heap · 1,972 | 0 · heap · 50,992 |
| 64 MiB | 16385 · mmap · 1,844 | 16385 · mmap · 1,844 | 16352 · heap · 1,972 | 0 · heap · 67,380 |

## First iteration vs steady state, default (ms)

| Buffer | first | steady |
| --- | ---: | ---: |
| 256 KiB (0.25 MiB) | 0.108 | 0.005 |
| 1 MiB | 0.404 | 0.019 |
| 4 MiB | 1.726 | 0.196 |
| 16 MiB | 6.745 | 0.778 |
| 30 MiB | 12.822 | 1.386 |
| 32,760 KiB (31.99 MiB) | 13.595 | 1.513 |
| 32 MiB | 14.507 | 13.941 |
| 33 MiB | 13.689 | 13.875 |
| 48 MiB | 20.842 | 21.527 |
| 64 MiB | 29.638 | 28.804 |

## System calls for a 10-iteration loop (strace -c, untimed)

| Variant | Buffer | mmap | munmap | brk |
| --- | --- | ---: | ---: | ---: |
| default | 32,760 KiB (31.99 MiB) | 9 | 2 | 4 |
| pinned_128k | 32,760 KiB (31.99 MiB) | 18 | 11 | 3 |
| mmap_off | 32,760 KiB (31.99 MiB) | 8 | 1 | 23 |
| keep | 32,760 KiB (31.99 MiB) | 8 | 1 | 4 |
| default | 32 MiB | 18 | 11 | 3 |
| pinned_128k | 32 MiB | 18 | 11 | 3 |
| mmap_off | 32 MiB | 8 | 1 | 23 |
| keep | 32 MiB | 8 | 1 | 4 |

Counts include the dynamic loader's own mappings at start-up.

## Settings

| Variant | GLIBC_TUNABLES | Meaning |
| --- | --- | --- |
| default | `(none)` | glibc default (moving threshold) |
| pinned_128k | `glibc.malloc.mmap_threshold=131072` | threshold pinned at 128 KiB |
| mmap_off | `glibc.malloc.mmap_max=0` | heap only, trimmed on free |
| keep | `glibc.malloc.mmap_max=0:glibc.malloc.trim_threshold=4294967296` | heap only, never trimmed |

Scope: one thread (main arena), one buffer live at a time, every byte written. Threads use other arenas, and transparent huge pages set to `always` would cut the fault count; neither is measured here.
