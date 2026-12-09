// Parse one JSON file N times with simdjson's On-Demand API and sum every
// tweet author's follower count, so the parser has to walk the document.
// usage: simdjson_bench FILE ITERATIONS   (prints the sum, for checking)
#include "simdjson.h"

#include <cstdint>
#include <cstdio>
#include <cstdlib>

int main(int argc, char **argv) {
    if (argc != 3) {
        std::fprintf(stderr, "usage: %s FILE ITERATIONS\n", argv[0]);
        return 2;
    }
    simdjson::padded_string json;
    if (simdjson::padded_string::load(argv[1]).get(json)) {
        std::fprintf(stderr, "cannot read %s\n", argv[1]);
        return 1;
    }
    const long iterations = std::atol(argv[2]);
    simdjson::ondemand::parser parser;
    std::uint64_t total = 0;
    for (long i = 0; i < iterations; i++) {
        simdjson::ondemand::document doc = parser.iterate(json);
        for (auto tweet : doc["statuses"]) {
            total += std::uint64_t(tweet["user"]["followers_count"]);
        }
    }
    std::printf("%llu\n", static_cast<unsigned long long>(total));
    return 0;
}
