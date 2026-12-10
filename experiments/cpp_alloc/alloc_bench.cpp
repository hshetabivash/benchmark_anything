// C++ memory: what each way of getting memory costs.
//   g++ -std=c++20 -O2 alloc_bench.cpp -o bench && ./bench [comparison ...] > samples.csv
// Every case is timed as a batch of calls (about 20 ms), in random order, for ROUNDS rounds.
// Output: build,comparison,variant,param,round,ns   (ns = nanoseconds per call)
#include <algorithm>
#include <array>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <memory>
#include <random>
#include <string>
#include <vector>

#ifndef BUILD
#define BUILD "O2"
#endif
static constexpr int ROUNDS = 21;

// Keep the optimizer from deleting work whose result is never used.
static inline void escape(const void* p) { asm volatile("" : : "g"(p) : "memory"); }
template <class T> static inline void keep(const T& v) { asm volatile("" : : "r,m"(v) : "memory"); }

using clk = std::chrono::steady_clock;
template <class F> static double ns_per_call(F& f, long reps) {
    auto t0 = clk::now();
    for (long i = 0; i < reps; ++i) f();
    return std::chrono::duration<double, std::nano>(clk::now() - t0).count() / reps;
}

struct Case { std::string comparison, variant, param; std::function<void()> fn; long reps = 1; };
static std::vector<Case> cases;
static void add(std::string c, std::string v, std::string p, std::function<void()> f) {
    cases.push_back({std::move(c), std::move(v), std::move(p), std::move(f)});
}

// ---- 1. ::operator new vs malloc: allocate and free one block ----
static void new_vs_malloc() {
    for (size_t s : {16, 64, 256, 1024, 4096, 65536, 262144, 1048576}) {
        auto p = std::to_string(s);
        add("new_vs_malloc", "malloc", p, [s] { void* q = std::malloc(s); escape(q); std::free(q); });
        add("new_vs_malloc", "operator new", p, [s] { void* q = ::operator new(s); escape(q); ::operator delete(q); });
        add("new_vs_malloc", "new char[]", p, [s] { char* q = new char[s]; escape(q); delete[] q; });
    }
}

// ---- 2. a buffer of n ints that you then fill: who pays for zeroing? ----
template <class P> static inline void fill(P* q, size_t n) { for (size_t i = 0; i < n; ++i) q[i] = int(i * 3 + 1); escape(q); }
static void zeroed_buffer() {
    for (size_t n : {1024, 65536, 1048576}) {
        auto p = std::to_string(n);
        add("zeroed_buffer", "new int[n]", p, [n] { int* q = new int[n]; fill(q, n); delete[] q; });
        add("zeroed_buffer", "make_unique_for_overwrite", p, [n] { auto q = std::make_unique_for_overwrite<int[]>(n); fill(q.get(), n); });
        add("zeroed_buffer", "vector<int>(n)", p, [n] { std::vector<int> v(n); fill(v.data(), n); });
        add("zeroed_buffer", "new int[n]()", p, [n] { int* q = new int[n](); fill(q, n); delete[] q; });
        add("zeroed_buffer", "malloc + memset", p, [n] { int* q = (int*)std::malloc(n * 4); std::memset(q, 0, n * 4); fill(q, n); std::free(q); });
        add("zeroed_buffer", "calloc", p, [n] { int* q = (int*)std::calloc(n, 4); fill(q, n); std::free(q); });
    }
}

// ---- 3. growing to n ints ----
static void growth() {
    for (size_t n : {1024, 65536, 1048576}) {
        auto p = std::to_string(n);
        add("growth", "push_back", p, [n] { std::vector<int> v; for (size_t i = 0; i < n; ++i) v.push_back(int(i)); escape(v.data()); });
        add("growth", "reserve + push_back", p, [n] { std::vector<int> v; v.reserve(n); for (size_t i = 0; i < n; ++i) v.push_back(int(i)); escape(v.data()); });
        add("growth", "resize + v[i]", p, [n] { std::vector<int> v; v.resize(n); for (size_t i = 0; i < n; ++i) v[i] = int(i); escape(v.data()); });
        add("growth", "new int[n] + p[i]", p, [n] { int* q = new int[n]; for (size_t i = 0; i < n; ++i) q[i] = int(i); escape(q); delete[] q; });
    }
}

// ---- 4. reading n ints back: does the container cost anything? ----
static constexpr size_t RN = 65536;
static std::array<int, RN> g_array;
volatile size_t g_rn = RN;  // a length the compiler can't see, like most real buffers
static void reading() {
    static std::vector<int> v(RN);
    static int* raw = new int[RN];
    for (size_t i = 0; i < RN; ++i) v[i] = raw[i] = g_array[i] = int(i % 7);
    auto p = std::to_string(RN);
    add("reading", "vector v[i]", p, [] { long s = 0; for (size_t i = 0; i < v.size(); ++i) s += v[i]; keep(s); });
    add("reading", "vector range-for", p, [] { long s = 0; for (int x : v) s += x; keep(s); });
    add("reading", "std::array", p, [] { long s = 0; for (size_t i = 0; i < g_array.size(); ++i) s += g_array[i]; keep(s); });
    add("reading", "raw pointer", p, [] { size_t n = g_rn; long s = 0; for (size_t i = 0; i < n; ++i) s += raw[i]; keep(s); });
}

// ---- 5. many small objects: one block vs one allocation each ----
struct Particle { double x, y, z, m; };
static constexpr size_t PN = 1000000;
static void small_objects() {
    auto p = std::to_string(PN);
    add("small_objects", "build: vector<Particle>", p, [] {
        std::vector<Particle> v; v.reserve(PN);
        for (size_t i = 0; i < PN; ++i) { v.push_back({double(i), 0, 0, 1}); }
        escape(v.data()); });
    add("small_objects", "build: vector<unique_ptr>", p, [] {
        std::vector<std::unique_ptr<Particle>> v; v.reserve(PN);
        for (size_t i = 0; i < PN; ++i) { v.push_back(std::make_unique<Particle>(Particle{double(i), 0, 0, 1})); }
        escape(v.data()); });
    static std::vector<Particle> flat;
    static std::vector<std::unique_ptr<Particle>> ptrs, shuffled;
    for (size_t i = 0; i < PN; ++i) {
        flat.push_back({double(i), 0, 0, 1});
        ptrs.push_back(std::make_unique<Particle>(Particle{double(i), 0, 0, 1}));
        shuffled.push_back(std::make_unique<Particle>(Particle{double(i), 0, 0, 1}));
    }
    std::shuffle(shuffled.begin(), shuffled.end(), std::mt19937_64(7));  // a heap after real use isn't in order
    add("small_objects", "read: vector<Particle>", p, [] { double s = 0; for (auto& q : flat) s += q.m; keep(s); });
    add("small_objects", "read: pointers in order", p, [] { double s = 0; for (auto& q : ptrs) s += q->m; keep(s); });
    add("small_objects", "read: pointers shuffled", p, [] { double s = 0; for (auto& q : shuffled) s += q->m; keep(s); });
}

int main(int argc, char** argv) {
    std::vector<std::string> want(argv + 1, argv + argc);
    auto on = [&](const char* c) { return want.empty() || std::find(want.begin(), want.end(), c) != want.end(); };
    if (on("new_vs_malloc")) new_vs_malloc();
    if (on("zeroed_buffer")) zeroed_buffer();
    if (on("growth")) growth();
    if (on("reading")) reading();
    if (on("small_objects")) small_objects();
    for (auto& c : cases) {  // warm up, then pick a batch size of about 20 ms
        c.fn();
        long reps = 1; double t;
        while ((t = ns_per_call(c.fn, reps)) * reps < 5e6 && reps < (1L << 30)) reps *= 2;
        c.reps = std::max(1L, long(2e7 / t));
    }
    std::mt19937 rng(42);
    std::vector<size_t> order(cases.size());
    std::printf("build,comparison,variant,param,round,ns\n");
    for (int r = 1; r <= ROUNDS; ++r) {
        for (size_t i = 0; i < order.size(); ++i) order[i] = i;
        std::shuffle(order.begin(), order.end(), rng);
        for (size_t i : order) {
            auto& c = cases[i];
            std::printf("%s,%s,%s,%s,%d,%.3f\n", BUILD, c.comparison.c_str(), c.variant.c_str(), c.param.c_str(), r, ns_per_call(c.fn, c.reps));
        }
        std::fflush(stdout);
    }
}
