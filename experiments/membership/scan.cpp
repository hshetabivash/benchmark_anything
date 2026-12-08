#include <algorithm>
#include <cstdint>
#include <iostream>
#include <vector>

bool read_word(std::uint32_t& value) {
    unsigned char b[4];
    if (!std::cin.read(reinterpret_cast<char*>(b), 4)) return false;
    value = std::uint32_t(b[0]) | std::uint32_t(b[1]) << 8 |
            std::uint32_t(b[2]) << 16 | std::uint32_t(b[3]) << 24;
    return true;
}

int main() {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    std::uint32_t size, event;
    if (!read_word(size)) return 1;
    std::vector<std::uint32_t> keys(size);
    for (auto& key : keys) if (!read_word(key)) return 1;
    std::uint64_t hits = 0;
    while (read_word(event))
        hits += std::find(keys.begin(), keys.end(), event) != keys.end();
    if (!std::cin.eof() || std::cin.gcount() != 0) return 1;
    std::cout << hits << '\n';
}
