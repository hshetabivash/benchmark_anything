import random
import struct

VARIANTS = {
    "c": (["cc", "-std=c11", "-O3", "scan.c"], None),
    "cpp": (["c++", "-std=c++17", "-O3", "scan.cpp"], None),
    "rust": (["rustc", "--edition=2021", "-O", "scan.rs"], None),
    "python": (None, "scan.py"),
}


def fixture(seed):
    rng = random.Random(seed)
    keys = rng.sample(range(1 << 20), 128)
    events = [rng.choice(keys) for _ in range(4096)]
    events.extend(rng.randrange(1 << 20, 1 << 21) for _ in range(4096))
    rng.shuffle(events)
    allowed = set(keys)
    expected = str(sum(event in allowed for event in events)).encode()
    words = [len(keys), *keys, *events]
    data = struct.pack(f"<{len(words)}I", *words)
    return data, expected, {"keys": len(keys), "queries": len(events), "hit_rate": 0.5}
