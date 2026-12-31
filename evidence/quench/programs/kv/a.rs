#![no_std]
fn is_name(c: u8) -> bool {
    c.is_ascii_alphanumeric() || c == b'_' || c == b'.'
}

fn core_part(input: &[u8], out: &mut [u8]) -> i32 {
    let n = input.len();
    let cap = out.len();
    let mut i = 0;
    let mut w = 0;
    let mut line = 1i32;
    while i < n {
        while i < n && (input[i] == b' ' || input[i] == b'\t') {
            i += 1;
        }
        if i == n {
            break;
        }
        if input[i] == b'\n' {
            line += 1;
            i += 1;
            continue;
        }
        if input[i] == b'#' {
            while i < n && input[i] != b'\n' {
                i += 1;
            }
            continue;
        }
        let start = i;
        while i < n && is_name(input[i]) {
            i += 1;
        }
        let len = i - start;
        if len == 0 {
            return -(65536 + line);
        }
        if len > 40 {
            return -(2 * 65536 + line);
        }
        if w + 1 + len > cap {
            return -(9 * 65536 + line);
        }
        out[w] = len as u8;
        w += 1;
        for k in 0..len {
            out[w] = input[start + k];
            w += 1;
        }
        while i < n && input[i] == b' ' {
            i += 1;
        }
        if i == n || input[i] != b'=' {
            return -(3 * 65536 + line);
        }
        i += 1;
        while i < n && input[i] == b' ' {
            i += 1;
        }
        let mark = w;
        if w >= cap {
            return -(9 * 65536 + line);
        }
        out[w] = 0;
        w += 1;
        if i < n && input[i] == b'"' {
            i += 1;
            loop {
                if i == n || input[i] == b'\n' {
                    return -(4 * 65536 + line);
                }
                let mut c = input[i];
                i += 1;
                if c == b'"' {
                    break;
                }
                if c == b'\\' {
                    if i == n {
                        return -(5 * 65536 + line);
                    }
                    c = input[i];
                    i += 1;
                    if c == b'n' {
                        c = b'\n';
                    } else if c == b't' {
                        c = b'\t';
                    } else if c != b'"' && c != b'\\' {
                        return -(5 * 65536 + line);
                    }
                }
                if w >= cap {
                    return -(9 * 65536 + line);
                }
                out[w] = c;
                w += 1;
            }
        } else {
            while i < n && input[i] != b'\n' && input[i] != b'#' {
                if w >= cap {
                    return -(9 * 65536 + line);
                }
                out[w] = input[i];
                w += 1;
                i += 1;
            }
            while w > mark + 1 && (out[w - 1] == b' ' || out[w - 1] == b'\t') {
                w -= 1;
            }
        }
        if w - mark - 1 > 200 {
            return -(6 * 65536 + line);
        }
        out[mark] = (w - mark - 1) as u8;
    }
    w as i32
}

fn post(q: &[u8], out: &mut [u8]) -> i32 {
    let cap = out.len();
    let mut w = 0;
    let mut acc: u32 = 77003311;
    let mut p: u8 = 14;
    for i in 0..q.len() {
        let c = q[i];
        if c == 187 {
            p = c;
            continue;
        }
        acc = acc.rotate_left(9) ^ (c as i32 + ((p as i32 / 3) & (i as i32 & 63))) as u32;
        let extra = if (p as i8) < 0 { (acc % 7) as i32 } else { p as i32 - 90 };
        let v = (c as i32 * 5 + extra) as u8;
        if w >= cap {
            return -(11 * 65536 + i as i32);
        }
        out[w] = v;
        w += 1;
        p = c;
    }
    if w >= cap {
        return -(12 * 65536 + q.len() as i32);
    }
    out[w] = (acc >> 24) as u8;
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
