use std::io::{self, Read};

fn main() {
    let mut data = Vec::new();
    io::stdin().read_to_end(&mut data).unwrap();
    assert_eq!(data.len() % 4, 0);
    let mut words = data.chunks_exact(4)
        .map(|bytes| u32::from_le_bytes(bytes.try_into().unwrap()));
    let size = words.next().unwrap() as usize;
    let keys: Vec<_> = words.by_ref().take(size).collect();
    assert_eq!(keys.len(), size);
    println!("{}", words.filter(|event| keys.contains(event)).count());
}
