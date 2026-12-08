use std::hint::black_box;
use std::io::{self, Read};
use std::time::Instant;

fn main() {
    let mut bytes = Vec::new();
    io::stdin().read_to_end(&mut bytes).unwrap();
    assert_eq!(bytes.len() % 4, 0);
    let words: Vec<u32> = bytes.chunks_exact(4)
        .map(|word| u32::from_le_bytes(word.try_into().unwrap()))
        .collect();
    let (keys, events) = words[1..].split_at(words[0] as usize);

    // Charge only additional indexing work after decoding the common input.
    let start = Instant::now();
    #[cfg(scan)]
    let index = black_box(keys);
    #[cfg(sorted)]
    let index = {
        let mut sorted = keys.to_vec();
        sorted.sort_unstable();
        black_box(sorted)
    };
    #[cfg(hash)]
    let index = black_box(keys.iter().copied().collect::<std::collections::HashSet<u32>>());
    let build_ns = start.elapsed().as_nanos();

    let start = Instant::now();
    let mut count = 0_usize;
    for event in black_box(events) {
        #[cfg(sorted)]
        let found = index.binary_search(event).is_ok();
        #[cfg(any(hash, scan))]
        let found = index.contains(event);
        count += usize::from(found);
    }
    let hits = black_box(count);
    let lookup_ns = start.elapsed().as_nanos();
    println!("{hits} {build_ns} {lookup_ns}");
}
