import random
import struct

# Each binary compiles one lookup strategy over the same input representation.
VARIANTS = {
    name: (["rustc", "--edition=2021", "-C", "opt-level=3", "--cfg", name, "lookup.rs"], None)
    for name in ("scan", "sorted", "hash")
}
STAGES = ("build_ns", "lookup_ns")


def add_arguments(parser):
    parser.add_argument("--keys", type=int, default=128)
    parser.add_argument("--queries", type=int, default=8192)
    parser.add_argument("--hit-percent", type=int, default=50)


def make_fixture(seed, args):
    if not 1 <= args.keys <= 1 << 20:
        raise ValueError("--keys must be between 1 and 1048576")
    if args.queries < 1 or not 0 <= args.hit_percent <= 100:
        raise ValueError("--queries must be positive and --hit-percent between 0 and 100")
    rng = random.Random(seed)
    keys = rng.sample(range(1 << 20), args.keys)
    hits = args.queries * args.hit_percent // 100
    events = [rng.choice(keys) for _ in range(hits)]
    events.extend(rng.randrange(1 << 20, 1 << 21) for _ in range(args.queries - hits))
    rng.shuffle(events)
    words = [len(keys), *keys, *events]
    data = struct.pack(f"<{len(words)}I", *words)
    settings = dict(keys=len(keys), queries=len(events), hits=hits, hit_percent=args.hit_percent)
    return data, str(hits).encode(), settings
