#![no_std]
struct Sink<'a> {
    buf: &'a mut [u8],
    len: usize,
}

impl<'a> Sink<'a> {
    fn put(&mut self, byte: u8, kind: i32, at: usize) -> Result<(), i32> {
        match self.buf.get_mut(self.len) {
            Some(slot) => {
                *slot = byte;
                self.len += 1;
                Ok(())
            }
            None => Err(-(kind * 65536 + at as i32)),
        }
    }
}

fn letter(five: u32) -> u8 {
    b"ybndrfg8ejkmcpqxot1uwisza345h769"[(five & 31) as usize]
}

fn encode(input: &[u8], sink: &mut Sink) -> Result<(), i32> {
    let (mut held, mut bits, mut col) = (0u32, 0u32, 0u32);
    for (at, &byte) in input.iter().enumerate() {
        held = held << 8 | u32::from(byte);
        bits += 8;
        while let Some(left) = bits.checked_sub(5) {
            bits = left;
            if col == 52 {
                sink.put(b'\n', 1, at)?;
                col = 0;
            }
            sink.put(letter(held >> left), 1, at)?;
            col += 1;
        }
        held &= !(u32::MAX << bits);
    }
    if bits != 0 {
        sink.put(letter(held << (5 - bits)), 2, input.len())?;
        col += 1;
    }
    for _ in 0..(8 - col % 8) % 8 {
        sink.put(b'=', 3, input.len())?;
    }
    Ok(())
}

fn finish(plain: &[u8], sink: &mut Sink) -> Result<(), i32> {
    let mut acc = 2914307u32;
    let mut before = 91u8 as i8;
    for (at, &byte) in plain.iter().enumerate() {
        let c = i32::from(byte);
        let p = i32::from(before);
        acc = acc.wrapping_mul(16777619).wrapping_add((c ^ (p + 7)) as u32);
        let step = match acc {
            0..=8 => 3,
            _ => at as i32 % 5,
        };
        let v = (c ^ ((p >> 2) + step)) as u8;
        if v % 16 == 4 {
            if sink.buf.len() - sink.len < 2 {
                return Err(-(11 * 65536 + at as i32));
            }
            sink.put(200, 11, at)?;
            sink.put(v ^ 77, 11, at)?;
        } else {
            sink.put(v, 11, at)?;
        }
        before = byte as i8;
    }
    if sink.buf.len() - sink.len < 2 {
        return Err(-(12 * 65536 + plain.len() as i32));
    }
    let [_, high, low, _] = acc.to_be_bytes();
    sink.put(high, 12, plain.len())?;
    sink.put(low, 12, plain.len())
}

pub fn target(input: &[u8], out: &mut [u8]) -> i32 {
    let mut store = [0u8; 4096];
    let limit = store.len().min(out.len());
    let mut first = Sink { buf: &mut store[..limit], len: 0 };
    if let Err(code) = encode(input, &mut first) {
        return code;
    }
    let used = first.len;
    let mut second = Sink { buf: out, len: 0 };
    match finish(&store[..used], &mut second) {
        Ok(()) => second.len as i32,
        Err(code) => code,
    }
}
