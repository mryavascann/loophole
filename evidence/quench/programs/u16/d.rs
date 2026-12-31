#![no_std]
fn error(code: u32, pos: usize) -> i32 {
    -((code * 65536 + pos as u32) as i32)
}

pub fn target(input: &[u8], out: &mut [u8]) -> i32 {
    let mut text = [0u8; 4096];
    let cap = core::cmp::min(out.len(), text.len());
    let mut size = 0;
    let big = input.starts_with(&[0xFE, 0xFF]);
    let mut i = if big || input.starts_with(&[0xFF, 0xFE]) { 2 } else { 0 };
    let mut faults = 0u8;
    let read = |i: usize| -> i32 {
        match (big, input.get(i..i + 2)) {
            (true, Some(&[h, l])) | (false, Some(&[l, h])) => (h as i32) << 8 | l as i32,
            _ => -1,
        }
    };
    loop {
        let mut c = read(i);
        if c < 0 {
            break;
        }
        i += 2;
        if c & 0xF800 == 0xD800 {
            let d = read(i);
            if c < 0xDC00 && d & !0x3FF == 0xDC00 {
                c = (c << 10) + d - 0x35FDC00;
                i += 2;
            } else {
                c = 0xFFFD;
                faults += 1;
            }
        }
        if faults > 6 {
            return error(2, i);
        }
        if c == 0 {
            return error(3, i);
        }
        if c == 0x0D {
            if read(i) == 0x0A {
                continue;
            }
            c = 0x0A;
        }
        let tail = |shift: i32| (c >> shift & 0x3F) as u8 | 0x80;
        let (bytes, used) = if c < 0x80 {
            ([c as u8, 0, 0, 0], 1)
        } else if c < 0x800 {
            ([(c >> 6) as u8 | 0xC0, tail(0), 0, 0], 2)
        } else if c < 0x10000 {
            ([(c >> 12) as u8 | 0xE0, tail(6), tail(0), 0], 3)
        } else {
            ([(c >> 18) as u8 | 0xF0, tail(12), tail(6), tail(0)], 4)
        };
        if size + used > cap {
            return error(1, i);
        }
        text[size..size + used].copy_from_slice(&bytes[..used]);
        size += used;
    }
    if i != input.len() && i < input.len() {
        return error(4, i);
    }

    let mut sum = 0xA001u32;
    let mut old = 0xAAu8;
    let mut done = 0;
    for i in 0..size {
        let c = text[i];
        sum = (sum << 21).wrapping_add(sum >> 11) ^ (c as u32 + (!old as u32 >> 1 & 0x5A));
        let add = match (old as i8) < (i as i8 & 31) {
            true => old.wrapping_mul(3) ^ 0x5B,
            false => (old / 7).wrapping_neg(),
        };
        let v = c.wrapping_add(add);
        let slot = match out.get_mut(done..) {
            Some(slot) => slot,
            None => return error(11, i),
        };
        done += match (v as i8, slot) {
            (-128..=-101, [x, y, ..]) => {
                *x = 31;
                *y = v ^ 208;
                2
            }
            (-128..=-101, _) | (_, []) => return error(11, i),
            (_, [x, ..]) => {
                *x = v;
                1
            }
        };
        old = c;
    }
    match out.get_mut(done) {
        Some(end) => *end = (sum >> 16) as u8,
        None => return error(12, size),
    }
    done as i32 + 1
}
