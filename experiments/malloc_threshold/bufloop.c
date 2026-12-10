// bufloop.c — cost of "malloc a buffer, fill it, free it" in a loop, per buffer size.
// Build: gcc -O2 -o bufloop bufloop.c
// Run:   ./bufloop <size_bytes> <iterations>
// Prints one CSV line per iteration: size,iter,ns,minflt,source,rss_kb_after_free
//   source = mmap | heap (read from the chunk header's IS_MMAPPED bit; glibc-specific)
// Variants are chosen from outside with GLIBC_TUNABLES, so the program never changes:
//   default                                   (dynamic threshold)
//   GLIBC_TUNABLES=glibc.malloc.mmap_threshold=131072   (pinned: big blocks always mmap)
//   GLIBC_TUNABLES=glibc.malloc.mmap_max=0              (mmap off: everything from the heap)
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <time.h>
#include <sys/resource.h>
#include <unistd.h>

static inline uint64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static long minflt(void) {
    struct rusage ru;
    getrusage(RUSAGE_SELF, &ru);
    return ru.ru_minflt;
}

static long rss_kb(void) {
    long pages_total, pages_rss;
    FILE *f = fopen("/proc/self/statm", "r");
    if (!f) return -1;
    if (fscanf(f, "%ld %ld", &pages_total, &pages_rss) != 2) pages_rss = -1;
    fclose(f);
    return pages_rss * (sysconf(_SC_PAGESIZE) / 1024);
}

int main(int argc, char **argv) {
    if (argc < 3) { fprintf(stderr, "usage: %s size_bytes iterations\n", argv[0]); return 1; }
    size_t n = strtoull(argv[1], NULL, 10);
    int iters = atoi(argv[2]);
    volatile unsigned long sink = 0;

    for (int i = 0; i < iters; i++) {
        long f0 = minflt();
        uint64_t t0 = now_ns();

        unsigned char *p = malloc(n);
        if (!p) { perror("malloc"); return 1; }
        memset(p, (int)(i & 0xff) | 1, n);          // the work: fill the whole buffer
        sink += p[n / 2] + p[n - 1];                  // keep the writes alive
        int mmapped = (((size_t *)p)[-1] & 2) != 0;   // glibc chunk header, read before free
        free(p);

        uint64_t t1 = now_ns();
        long f1 = minflt();
        printf("%zu,%d,%llu,%ld,%s,%ld\n", n, i, (unsigned long long)(t1 - t0),
               f1 - f0, mmapped ? "mmap" : "heap", rss_kb());
    }
    fprintf(stderr, "checksum %lu\n", sink);
    return 0;
}
