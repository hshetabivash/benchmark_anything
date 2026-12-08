#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

static int read_word(uint32_t *value) {
    unsigned char b[4];
    size_t n = fread(b, 1, 4, stdin);
    if (n != 4) return n == 0 && feof(stdin) ? 0 : -1;
    *value = (uint32_t)b[0] | (uint32_t)b[1] << 8 |
             (uint32_t)b[2] << 16 | (uint32_t)b[3] << 24;
    return 1;
}

int main(void) {
    uint32_t size, event;
    if (read_word(&size) != 1) return 1;
    uint32_t *keys = calloc(size, sizeof(*keys));
    if (size && !keys) return 1;
    for (uint32_t i = 0; i < size; i++) {
        if (read_word(&keys[i]) != 1) { free(keys); return 1; }
    }
    unsigned long long hits = 0;
    int status;
    while ((status = read_word(&event)) == 1) {
        for (uint32_t i = 0; i < size; i++) {
            if (event == keys[i]) { hits++; break; }
        }
    }
    free(keys);
    if (status < 0) return 1;
    printf("%llu\n", hits);
    return 0;
}
