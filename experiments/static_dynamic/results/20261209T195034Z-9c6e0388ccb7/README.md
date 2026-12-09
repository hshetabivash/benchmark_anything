# Static vs dynamic linking, run 20261209T195034Z-9c6e0388ccb7

gcc 13.3, glibc 2.39, musl 1.2.6, on a 2-vCPU Linux VM. Lua 5.5.1, SQLite 3.55.0's speedtest1, hello world in C and C++. 5 paired build blocks, 200 start-up rounds, 20 workload rounds, 100 rounds per loader-scaling point. Changes are medians of paired differences against the default build (glibc dynamic PIE; libstdc++ dynamic for C++).

## Start-up and shipping

| Program | Build | Start-up (ms) | Saved per start (ms) | Shipped (KiB) | Needs glibc | Runs with no libc |
| --- | --- | ---: | ---: | ---: | --- | --- |
| hello_c | glibc dynamic (default) | 0.932 | -0.000 | 2,325 | 2.34 | no |
| hello_c | glibc dynamic, no PIE | 0.925 | +0.007 | 2,325 | 2.34 | no |
| hello_c | glibc dynamic, lazy binding | 0.935 | -0.001 | 2,325 | 2.34 | no |
| hello_c | glibc static | 0.848 | +0.074 | 690 | none | yes |
| hello_c | glibc static PIE | 0.842 | +0.084 | 726 | none | yes |
| hello_c | musl static | 0.238 | +0.693 | 13 | none | yes |
| hello_cpp | libstdc++ dynamic | 1.521 | -0.000 | 5,965 | 2.34 | no |
| hello_cpp | libstdc++ static | 1.017 | +0.500 | 3,334 | 2.38 | no |
| hello_cpp | fully static | 0.953 | +0.565 | 1,819 | none | yes |
| lua | glibc dynamic (default) | 1.068 | -0.000 | 3,523 | 2.38 | no |
| lua | glibc dynamic, no PIE | 1.044 | +0.016 | 3,516 | 2.38 | no |
| lua | glibc dynamic, lazy binding | 1.058 | +0.007 | 3,524 | 2.38 | no |
| lua | glibc static | 0.946 | +0.123 | 1,358 | none | yes |
| lua | glibc static PIE | 0.932 | +0.136 | 1,415 | none | yes |
| lua | musl static | 0.393 | +0.671 | 350 | none | yes |
| speedtest1 | glibc dynamic (default) | – | – | 3,465 | 2.34 | no |
| speedtest1 | glibc dynamic, no PIE | – | – | 3,430 | 2.34 | no |
| speedtest1 | glibc dynamic, lazy binding | – | – | 3,462 | 2.34 | no |
| speedtest1 | glibc static | – | – | 1,931 | none | yes |
| speedtest1 | glibc static PIE | – | – | 2,019 | none | yes |
| speedtest1 | musl static | – | – | 1,154 | none | yes |

## Run time

| Workload | Build | Median (s) | Change vs default | Verdict |
| --- | --- | ---: | ---: | --- |
| lua_alloc | glibc dynamic, lazy binding | 0.995 | +1.0% | neutral |
| lua_alloc | glibc dynamic, no PIE | 0.987 | +1.5% | neutral |
| lua_alloc | glibc dynamic (default) | 1.001 | +0.0% | neutral |
| lua_alloc | musl static | 1.267 | +26.7% | flag: 5%+ slower |
| lua_alloc | glibc static | 1.006 | +3.3% | slower |
| lua_alloc | glibc static PIE | 0.964 | -1.7% | neutral |
| lua_numeric | glibc dynamic, lazy binding | 0.801 | -0.1% | neutral |
| lua_numeric | glibc dynamic, no PIE | 0.803 | +0.8% | neutral |
| lua_numeric | glibc dynamic (default) | 0.801 | +0.0% | neutral |
| lua_numeric | musl static | 0.812 | +1.9% | neutral |
| lua_numeric | glibc static | 0.819 | +2.2% | slower |
| lua_numeric | glibc static PIE | 0.813 | +1.2% | neutral |
| lua_strings | glibc dynamic, lazy binding | 1.174 | -1.2% | neutral |
| lua_strings | glibc dynamic, no PIE | 1.166 | -0.1% | neutral |
| lua_strings | glibc dynamic (default) | 1.179 | +0.0% | neutral |
| lua_strings | musl static | 1.813 | +53.6% | flag: 5%+ slower |
| lua_strings | glibc static | 1.185 | +1.7% | neutral |
| lua_strings | glibc static PIE | 1.202 | -0.2% | neutral |
| speedtest1 | glibc dynamic, lazy binding | 1.143 | +1.6% | neutral |
| speedtest1 | glibc dynamic, no PIE | 1.105 | -2.4% | faster |
| speedtest1 | glibc dynamic (default) | 1.133 | +0.0% | neutral |
| speedtest1 | musl static | 2.246 | +99.9% | flag: 5%+ slower |
| speedtest1 | glibc static | 1.121 | -0.7% | neutral |
| speedtest1 | glibc static PIE | 1.113 | -1.1% | neutral |

## Loader cost against shared libraries

| Libraries | Dynamic, -z now (ms) | Dynamic, lazy (ms) | Static (ms) |
| ---: | ---: | ---: | ---: |
| 1 | 0.987 | 0.977 | 0.883 |
| 10 | 1.149 | 1.147 | 0.906 |
| 50 | 1.967 | 1.958 | 0.958 |
| 200 | 6.503 | 6.652 | 1.165 |

Thresholds (set before the run) are in run.json. Static linking added 0.02-0.04 s to each link and nothing to compiling.

Reproduce: `experiments/static_dynamic/fetch.sh`, `python3 experiments/static_dynamic/run.py`, `python3 experiments/static_dynamic/analyze.py <run>`, `python3 experiments/static_dynamic/figures.py <run> [--canvas 1:1]`.
