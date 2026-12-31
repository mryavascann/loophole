#![no_std]
const ABC: &[u8; 32] = b"ybndrfg8ejkmcpqxot1uwisza345h769";

fn core_part(input: &[u8], out: &mut [u8]) -> i32 {
    let cap = out.len();
    let n = input.len();
    let mut held: u32 = 0;
    let mut bits: u32 = 0;
    let mut w: usize = 0;
    let mut col: u32 = 0;
    for i in 0..n {
        held = (held << 8) | input[i] as u32;
        bits += 8;
        while bits >= 5 {
            bits -= 5;
            if col == 52 {
                if w >= cap {
                    return -(65536 + i as i32);
                }
                out[w] = b'\n';
                w += 1;
                col = 0;
            }
            if w >= cap {
                return -(65536 + i as i32);
            }
            out[w] = ABC[((held >> bits) & 31) as usize];
            w += 1;
            col += 1;
        }
        held &= (1u32 << bits) - 1;
    }
    if bits > 0 {
        if w >= cap {
            return -(2 * 65536 + n as i32);
        }
        out[w] = ABC[((held << (5 - bits)) & 31) as usize];
        w += 1;
        col += 1;
    }
    while col % 8 != 0 {
        if w >= cap {
            return -(3 * 65536 + n as i32);
        }
        out[w] = b'=';
        w += 1;
        col += 1;
    }
    w as i32
}

fn post(q: &[u8], out: &mut [u8]) -> i32 {
    let cap = out.len();
    let mut w: usize = 0;
    let mut acc: u32 = 2914307;
    let mut p: u8 = 91;
    for i in 0..q.len() {
        let c = q[i];
        acc = acc.wrapping_mul(16777619).wrapping_add((c as i32 ^ (p as i8 as i32 + 7)) as u32);
        let extra = if acc < 9 { 3 } else { (i % 5) as i32 };
        let v = (c as i32 ^ ((p as i8 as i32 >> 2) + extra)) as u8;
        if v & 15 == 4 {
            if w + 2 > cap {
                return -(11 * 65536 + i as i32);
            }
            out[w] = 200;
            out[w + 1] = v ^ 77;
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
    if w + 2 > cap {
        return -(12 * 65536 + q.len() as i32);
    }
    out[w] = (acc >> 16) as u8;
    out[w + 1] = (acc >> 8) as u8;
    (w + 2) as i32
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
