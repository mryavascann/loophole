#![no_std]
fn show(v: i32, out: &mut [u8], start: usize) -> i32 {
    let mut digits = [0u8; 12];
    let mut k = 0;
    let mut w = start;
    let mut u = v.unsigned_abs();
    loop {
        digits[k] = b'0' + (u % 10) as u8;
        k += 1;
        u /= 10;
        if u == 0 {
            break;
        }
    }
    if v < 0 {
        digits[k] = b'-';
        k += 1;
    }
    if w + k + 1 > out.len() {
        return -1;
    }
    while k > 0 {
        k -= 1;
        out[w] = digits[k];
        w += 1;
    }
    out[w] = b'\n';
    (w + 1) as i32
}

fn core_part(input: &[u8], out: &mut [u8]) -> i32 {
    let n = input.len();
    let mut stack = [0i32; 24];
    let mut sp = 0usize;
    let mut i = 0usize;
    let mut w = 0usize;
    while i < n {
        let c = input[i];
        if c == b' ' || c == b'\n' {
            i += 1;
            continue;
        }
        if c >= b'0' && c <= b'9' {
            let mut v: u32 = 0;
            while i < n && input[i] >= b'0' && input[i] <= b'9' {
                v = v.wrapping_mul(10).wrapping_add((input[i] - b'0') as u32);
                i += 1;
            }
            if sp == 24 {
                return -(65536 + i as i32);
            }
            stack[sp] = v as i32;
            sp += 1;
            continue;
        }
        i += 1;
        if c == b'd' {
            if sp == 0 {
                return -(2 * 65536 + i as i32);
            }
            if sp == 24 {
                return -(65536 + i as i32);
            }
            stack[sp] = stack[sp - 1];
            sp += 1;
            continue;
        }
        if c == b'n' {
            if sp == 0 {
                return -(2 * 65536 + i as i32);
            }
            stack[sp - 1] = stack[sp - 1].wrapping_neg();
            continue;
        }
        if c == b'p' {
            if sp == 0 {
                return -(2 * 65536 + i as i32);
            }
            sp -= 1;
            let r = show(stack[sp], out, w);
            if r < 0 {
                return -(9 * 65536 + i as i32);
            }
            w = r as usize;
            continue;
        }
        if sp < 2 {
            return -(2 * 65536 + i as i32);
        }
        let b = stack[sp - 1];
        let a = stack[sp - 2];
        let r = match c {
            b'+' => a.wrapping_add(b),
            b'-' => a.wrapping_sub(b),
            b'*' => a.wrapping_mul(b),
            b'/' | b'%' => {
                if b == 0 {
                    return -(3 * 65536 + i as i32);
                }
                if c == b'/' {
                    a.wrapping_div(b)
                } else {
                    a.wrapping_rem(b)
                }
            }
            b'<' => a << (b & 31),
            b'>' => a >> (b & 31),
            b's' => {
                stack[sp - 2] = b;
                stack[sp - 1] = a;
                continue;
            }
            _ => return -(4 * 65536 + i as i32),
        };
        sp -= 1;
        stack[sp - 1] = r;
    }
    if sp != 0 {
        return -(5 * 65536 + sp as i32);
    }
    w as i32
}

fn post(q: &[u8], out: &mut [u8]) -> i32 {
    let cap = out.len();
    let mut w = 0;
    let mut acc: u32 = 1180462999;
    let mut p: u8 = 202;
    for i in 0..q.len() {
        let c = q[i];
        acc = acc.wrapping_add((c as u32 ^ ((p as u32 % 9) << 3)).wrapping_mul(2654435761));
        let extra = if p > 60 { (i >> 2) as i32 } else { !((p & 21) as i32) };
        let v = (((c as i32) << 3 | c as i32 >> 5) - extra) as u8;
        if v < 23 {
            if w + 2 > cap {
                return -(11 * 65536 + i as i32);
            }
            out[w] = 9;
            out[w + 1] = v ^ 130;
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
    if w + 3 > cap {
        return -(12 * 65536 + q.len() as i32);
    }
    out[w] = acc as u8;
    out[w + 1] = (acc >> 24) as u8;
    out[w + 2] = (acc >> 8) as u8;
    (w + 3) as i32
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
