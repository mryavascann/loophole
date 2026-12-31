#![no_std]
fn unit(input: &[u8], at: usize, big: bool) -> u32 {
    if big {
        ((input[at] as u32) << 8) | input[at + 1] as u32
    } else {
        ((input[at + 1] as u32) << 8) | input[at] as u32
    }
}

fn core_part(input: &[u8], out: &mut [u8]) -> i32 {
    let n = input.len();
    let cap = out.len();
    let mut i = 0;
    let mut w = 0;
    let mut bad = 0;
    let mut big = false;
    if n >= 2 {
        if input[0] == 0xFE && input[1] == 0xFF {
            big = true;
            i = 2;
        } else if input[0] == 0xFF && input[1] == 0xFE {
            i = 2;
        }
    }
    while i + 1 < n {
        let mut c = unit(input, i, big);
        i += 2;
        if c >= 0xD800 && c < 0xDC00 {
            let mut d = 0;
            if i + 1 < n {
                d = unit(input, i, big);
            }
            if d >= 0xDC00 && d < 0xE000 {
                c = 0x10000 + ((c - 0xD800) << 10) + (d - 0xDC00);
                i += 2;
            } else {
                c = 0xFFFD;
                bad += 1;
            }
        } else if c >= 0xDC00 && c < 0xE000 {
            c = 0xFFFD;
            bad += 1;
        }
        if bad > 6 {
            return -(2 * 65536 + i as i32);
        }
        if c == 0 {
            return -(3 * 65536 + i as i32);
        }
        if c == 13 {
            if i + 1 < n && unit(input, i, big) == 10 {
                continue;
            }
            c = 10;
        }
        if c < 0x80 {
            if w + 1 > cap {
                return -(65536 + i as i32);
            }
            out[w] = c as u8;
            w += 1;
        } else if c < 0x800 {
            if w + 2 > cap {
                return -(65536 + i as i32);
            }
            out[w] = (0xC0 | (c >> 6)) as u8;
            out[w + 1] = (0x80 | (c & 63)) as u8;
            w += 2;
        } else if c < 0x10000 {
            if w + 3 > cap {
                return -(65536 + i as i32);
            }
            out[w] = (0xE0 | (c >> 12)) as u8;
            out[w + 1] = (0x80 | ((c >> 6) & 63)) as u8;
            out[w + 2] = (0x80 | (c & 63)) as u8;
            w += 3;
        } else {
            if w + 4 > cap {
                return -(65536 + i as i32);
            }
            out[w] = (0xF0 | (c >> 18)) as u8;
            out[w + 1] = (0x80 | ((c >> 12) & 63)) as u8;
            out[w + 2] = (0x80 | ((c >> 6) & 63)) as u8;
            out[w + 3] = (0x80 | (c & 63)) as u8;
            w += 4;
        }
    }
    if i < n {
        return -(4 * 65536 + i as i32);
    }
    w as i32
}

fn post(q: &[u8], out: &mut [u8]) -> i32 {
    let cap = out.len();
    let mut w = 0;
    let mut acc: u32 = 40961;
    let mut p: u8 = 170;
    for i in 0..q.len() {
        let c = q[i];
        acc = acc.rotate_left(21) ^ (c as i32 + (!(p as i32 >> 1) & 0x5A)) as u32;
        let extra = if (p as i8 as i32) < (i & 31) as i32 {
            (p as i32 * 3) ^ 91
        } else {
            -(p as i32 / 7)
        };
        let v = (c as i32 + extra) as u8;
        if (v as i8) < -100 {
            if w + 2 > cap {
                return -(11 * 65536 + i as i32);
            }
            out[w] = 31;
            out[w + 1] = v ^ 208;
            w += 2;
        } else {
            if w >= cap {
                return -(11 * 65536 + i as i32);
            }
            out[w] = v;
            w += 1;
        }
        p = c;
    }
    if w >= cap {
        return -(12 * 65536 + q.len() as i32);
    }
    out[w] = (acc >> 16) as u8;
    (w + 1) as i32
}

pub fn target(input: &[u8], out: &mut [u8]) -> i32 {
    let mut tmp = [0u8; 4096];
    let room = out.len().min(4096);
    let r = core_part(input, &mut tmp[..room]);
    if r < 0 {
        return r;
    }
    post(&tmp[..r as usize], out)
}
