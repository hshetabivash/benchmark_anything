# Controlled checks behind the explanations (same machine, same day)

## 1. The cost jump above ~1 KB is glibc's per-thread cache (tcache), not new vs malloc
`./bench new_vs_malloc`, malloc median ns by block size, with glibc tunables changed:

| GLIBC_TUNABLES | 16 B | 64 B | 256 B | 1 KB | 4 KB | 64 KB | 256 KB | 1 MB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| (default) | 9.2 | 8.8 | 9.1 | 7.6 | 19.0 | 20.6 | 22.1 | 22.4 |
| glibc.malloc.tcache_max=512 | 7.2 | 7.4 | 7.2 | 23.5 | 15.3 | 15.4 | 15.4 | 15.3 |
| glibc.malloc.tcache_count=0 | 10.9 | 11.0 | 23.7 | 23.4 | 15.7 | 15.8 | 15.3 | 15.5 |

Shrinking the cache limit to 512 B moves 1 KB blocks onto the slow path; turning it off moves 256 B too
(16 and 64 B fall back to fastbins). Absolute large-block times vary 15–31 ns between runs on this VM.

## 2. operator new is a call that calls malloc
libstdc++.so.6.0.33 (`objdump -d`): `_Znwm` (operator new) sets size 0 to 1, calls `malloc@plt`, returns if
non-null, otherwise loops on the new-handler. `_Znam` (operator new[]) is a single `jmp _Znwm@plt`.

## 3. vector reads as fast as a raw pointer; std::array is faster at -O2 because its length is a constant
Isolated functions (noinline), 65,536 ints, g++ 13.3:

| function | -O2 | -O3 |
| --- | --- | --- |
| `sum(const vector<int>&)` | 84 ns | 42 ns |
| `sum(const int*, size_t n)` | 84 ns | 42 ns |
| `sum(const int*)`, n = 65536 constant | 42 ns | 42 ns |

(The outer loop calls the same pure function 200 times and GCC hoists it, so the absolute ns are not per
pass; the ratios are the point.) At -O2 the runtime-length loop compiles to scalar `movslq`/`add`; the
constant-length loop to SSE2 (`movdqu`, `pcmpgtd`, `punpck*dq`, `paddq`). GCC's -O2 vectorizer only
vectorizes when it needs no runtime checks or leftover loop. At -O3 all three are vectorized.

Repeated reading runs on the full benchmark, median ns per pass:

| build | raw pointer | std::array | vector range-for | vector v[i] |
| --- | --- | --- | --- | --- |
| -O2, run A | 19905 | 11377 | 20101 | 19734 |
| -O3, run A | 9907 | 9728 | 9907 | 9400 |
| -O2, run B | 17815 | 8902 | 17520 | 17986 |
| -O3, run B | 10929 | 10966 | 11262 | 11020 |

The main run's -O3 medians (~14.8 µs) sit above these: run-to-run noise on a 2-vCPU VM. Ratios within a
build are stable; absolute times between separate runs are not.

## 4. push_back's per-element work
`for (...) v.push_back(int(i));` at -O2: every element loads the end pointer from the vector, compares it
with capacity, stores the value, and stores the new end pointer back. The raw `q[i] = i` loop is one store per
element (unrolled by 2). Neither is vectorized at -O2.
