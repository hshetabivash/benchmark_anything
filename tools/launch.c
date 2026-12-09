/* Start one program, wait for it, and report its own cost.
 *
 * usage: launch FD PROGRAM [ARGS...]
 *
 * Writes "<elapsed_ns> <peak_rss_kib> <user_us> <system_us>\n" to file
 * descriptor FD (peak memory of the largest process in the program's tree;
 * CPU time summed over the whole tree), then exits
 * with the program's exit status. stdin, stdout and stderr pass straight
 * through to the program.
 *
 * Why a separate launcher: Linux records the memory high-water mark of the
 * process image that exec() replaces. A program started directly by the
 * Python runner would report the runner's ~20 MB as its own peak. Forking
 * from this small launcher keeps that inherited floor near the launcher's
 * own size, and timing here leaves out the runner's overhead.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/resource.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc < 3) {
        fprintf(stderr, "usage: launch FD PROGRAM [ARGS...]\n");
        return 2;
    }
    int report = atoi(argv[1]);
    fcntl(report, F_SETFD, FD_CLOEXEC);

    struct timespec start, end;
    clock_gettime(CLOCK_MONOTONIC, &start);
    pid_t pid = fork();
    if (pid < 0) {
        perror("fork");
        return 2;
    }
    if (pid == 0) {
        execvp(argv[2], argv + 2);
        perror(argv[2]);
        _exit(127);
    }
    int status;
    struct rusage usage;
    while (wait4(pid, &status, 0, &usage) < 0) {
        if (errno != EINTR) {
            perror("wait4");
            return 2;
        }
    }
    clock_gettime(CLOCK_MONOTONIC, &end);
    long long elapsed = (long long)(end.tv_sec - start.tv_sec) * 1000000000LL
                        + (end.tv_nsec - start.tv_nsec);
#ifdef __APPLE__
    long peak_kib = usage.ru_maxrss / 1024; /* bytes on macOS */
#else
    long peak_kib = usage.ru_maxrss;        /* KiB on Linux */
#endif
    long long user_us = (long long)usage.ru_utime.tv_sec * 1000000LL + usage.ru_utime.tv_usec;
    long long sys_us = (long long)usage.ru_stime.tv_sec * 1000000LL + usage.ru_stime.tv_usec;
    dprintf(report, "%lld %ld %lld %lld\n", elapsed, peak_kib, user_us, sys_us);
    if (WIFEXITED(status)) return WEXITSTATUS(status);
    return 128 + WTERMSIG(status);
}
