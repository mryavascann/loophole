#![no_std]
static TABLE: [u8; 32] = [
    121, 98, 110, 100, 114, 102, 103, 56, 101, 106, 107, 109, 99, 112, 113, 120,
    111, 116, 49, 117, 119, 105, 115, 122, 97, 51, 52, 53, 104, 55, 54, 57,
];

fn error(code: u32, pos: u32) -> i32 {
    (code * 65536 + pos).wrapping_neg() as i32
}

pub fn target(input: &[u8], out: &mut [u8]) -> i32 {
    let mut text = [0u8; 4096];
    let cap = core::cmp::min(out.len(), text.len());
    let mut size = 0;
    let mut line = 0u8;
    let mut window = 0u16;
    let mut have = 0i32;
    for (i, b) in input.iter().copied().enumerate() {
        window = window << 8 | b as u16;
        have += 8;
        loop {
            if have < 5 {
                break;
            }
            have -= 5;
            let digit = TABLE[usize::from(window >> have & 31)];
            let breaks = line == 52;
            if breaks {
                if size >= cap {
                    return error(1, i as u32);
                }
                text[size] = b'\n';
                size += 1;
                line = 0;
            }
            if size >= cap {
                return error(1, i as u32);
            }
            text[size] = digit;
            size += 1;
            line += 1;
        }
    }
    let n = input.len() as u32;
    if have > 0 {
        if size >= cap {
            return error(2, n);
        }
        text[size] = TABLE[usize::from(window << (5 - have) & 31)];
        size += 1;
        line += 1;
    }
    let missing = usize::from(line.wrapping_neg() & 7);
    if size + missing > cap {
        return error(3, n);
    }
    text[size..size + missing].fill(b'=');
    size += missing;

    let mut sum = 0x2C7803u32;
    let mut old = 91i8;
    let mut done = 0;
    for i in 0..size {
        let now = text[i] as i8;
        let c = text[i] as i32;
        sum = sum.wrapping_mul(0x01000193).wrapping_add((c ^ (old as i32 + 7)) as u32);
        let add = [i as i32 % 5, 3][(sum < 9) as usize];
        let v = ((old as i32 / 4 - (old % 4 < 0) as i32 + add) ^ c) as u8;
        let slot = match out.get_mut(done..) {
            Some(slot) => slot,
            None => return error(11, i as u32),
        };
        done += match (v & 15, slot) {
            (4, [x, y, ..]) => {
                *x = 200;
                *y = v ^ 77;
                2
            }
            (4, _) | (_, []) => return error(11, i as u32),
            (_, [x, ..]) => {
                *x = v;
                1
            }
        };
        old = now;
    }
    match out.get_mut(done..done + 2) {
        Some(end) => end.copy_from_slice(&((sum >> 8) as u16).to_be_bytes()),
        None => return error(12, size as u32),
    }
    done as i32 + 2
}
