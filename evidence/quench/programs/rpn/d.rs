#![no_std]
fn print(value: i32, page: &mut [u8]) -> Option<usize> {
    let mut left = value.unsigned_abs();
    let mut size = 2 + (value < 0) as usize;
    let mut scale = 1u32;
    while left / scale > 9 {
        scale *= 10;
        size += 1;
    }
    let page = page.get_mut(..size)?;
    page[0] = b'-';
    for slot in &mut page[(value < 0) as usize..size - 1] {
        *slot = b'0' + (left / scale) as u8;
        left %= scale;
        scale /= 10;
    }
    page[size - 1] = b'\n';
    Some(size)
}

fn error(code: u32, pos: usize) -> i32 {
    -((code * 65536 + pos as u32) as i32)
}

pub fn target(input: &[u8], out: &mut [u8]) -> i32 {
    let mut text = [0u8; 4096];
    let cap = core::cmp::min(out.len(), text.len());
    let mut size = 0;
    let mut s = [0i32; 24];
    let mut top = 0;
    let mut i = 0;
    while i < input.len() {
        let c = input[i];
        i += 1;
        let made = match (c, top) {
            (b' ' | b'\n', _) => continue,
            (b'0'..=b'9', _) => {
                let mut v = (c - b'0') as i32;
                while let Some(d @ b'0'..=b'9') = input.get(i) {
                    v = v.wrapping_mul(10).wrapping_add((d - b'0') as i32);
                    i += 1;
                }
                if top == 24 {
                    return error(1, i);
                }
                top += 1;
                v
            }
            (b'd' | b'n' | b'p', 0) => return error(2, i),
            (b'd', 24) => return error(1, i),
            (b'd', _) => {
                top += 1;
                s[top - 2]
            }
            (b'n', _) => s[top - 1].wrapping_neg(),
            (b'p', _) => {
                top -= 1;
                match print(s[top], &mut text[size..cap]) {
                    Some(more) => size += more,
                    None => return error(9, i),
                }
                continue;
            }
            (_, 0 | 1) => return error(2, i),
            _ => {
                let (a, b) = (s[top - 2], s[top - 1]);
                let r = match c {
                    b'+' => a.wrapping_add(b),
                    b'-' => a.wrapping_sub(b),
                    b'*' => a.wrapping_mul(b),
                    b'/' | b'%' if b == 0 => return error(3, i),
                    b'/' => a.overflowing_div(b).0,
                    b'%' => a.overflowing_rem(b).0,
                    b'<' => a << (b & 31),
                    b'>' => a >> (b & 31),
                    b's' => {
                        s.swap(top - 1, top - 2);
                        continue;
                    }
                    _ => return error(4, i),
                };
                top -= 1;
                r
            }
        };
        s[top - 1] = made;
    }
    if top > 0 {
        return error(5, top);
    }

    let mut sum = 0x465C6F97u32;
    let mut old = 0xCAu8;
    let mut done = 0;
    for i in 0..size {
        let c = text[i];
        let term = (c ^ old % 9 * 8) as u32;
        sum = sum.wrapping_add(term.wrapping_mul(2654435761));
        let less = if old > 60 { i >> 2 } else { !(old as usize & 21) };
        let v = c.rotate_right(5).wrapping_sub(less as u8);
        let slot = match out.get_mut(done..) {
            Some(slot) => slot,
            None => return error(11, i),
        };
        done += match (v, slot) {
            (0..=22, [x, y, ..]) => {
                *x = 9;
                *y = v ^ 130;
                2
            }
            (0..=22, _) | (_, []) => return error(11, i),
            (_, [x, ..]) => {
                *x = v;
                1
            }
        };
        old = c;
    }
    let [a, b, _, d] = sum.to_le_bytes();
    match out.get_mut(done..done + 3) {
        Some(end) => end.copy_from_slice(&[a, d, b]),
        None => return error(12, size),
    }
    done as i32 + 3
}
