#![no_std]
const FULL: u32 = 9;

fn is_blank(c: u8) -> bool {
    c == b' ' || c == b'\t'
}

fn skip(s: &[u8], mut i: usize, c: u8) -> usize {
    while s.get(i) == Some(&c) {
        i += 1;
    }
    i
}

fn entry(s: &[u8], out: &mut [u8], w: usize) -> Result<(usize, usize), u32> {
    let len = s
        .iter()
        .take_while(|c| matches!(c, b'0'..=b'9' | b'A'..=b'Z' | b'a'..=b'z' | b'.' | b'_'))
        .count();
    if len == 0 {
        return Err(1);
    } else if len > 40 {
        return Err(2);
    }
    let head = out.get_mut(w..=w + len).ok_or(FULL)?;
    head[0] = len as u8;
    head[1..].copy_from_slice(&s[..len]);
    let mut i = skip(s, len, b' ');
    if s.get(i) != Some(&b'=') {
        return Err(3);
    }
    i = skip(s, i + 1, b' ');
    let (size_slot, body) = out[w + len + 1..].split_first_mut().ok_or(FULL)?;
    let mut k = 0;
    if s.get(i) == Some(&b'"') {
        i += 1;
        loop {
            let mut c = *s.get(i).filter(|&&c| c != b'\n').ok_or(4u32)?;
            i += 1;
            if c == b'"' {
                break;
            }
            if c == b'\\' {
                c = match s.get(i) {
                    Some(b'n') => 10,
                    Some(b't') => 9,
                    Some(b'"') => 34,
                    Some(b'\\') => 92,
                    _ => return Err(5),
                };
                i += 1;
            }
            *body.get_mut(k).ok_or(FULL)? = c;
            k += 1;
        }
    } else {
        let mut keep = 0;
        while i < s.len() && s[i] != b'\n' && s[i] != b'#' {
            *body.get_mut(k).ok_or(FULL)? = s[i];
            k += 1;
            if !is_blank(s[i]) {
                keep = k;
            }
            i += 1;
        }
        k = keep;
    }
    if k > 200 {
        return Err(6);
    }
    *size_slot = k as u8;
    Ok((i, w + len + 2 + k))
}

pub fn target(input: &[u8], out: &mut [u8]) -> i32 {
    let mut text = [0u8; 4096];
    let cap = core::cmp::min(out.len(), text.len());
    let mut size = 0;
    let mut line = 1u32;
    let mut i = 0;
    while i < input.len() {
        match input[i] {
            b' ' | b'\t' => i += 1,
            b'\n' => {
                i += 1;
                line += 1;
            }
            b'#' => i += input[i..].iter().position(|&c| c == b'\n').unwrap_or(input.len() - i),
            _ => match entry(&input[i..], &mut text[..cap], size) {
                Ok((read, now)) => {
                    i += read;
                    size = now;
                }
                Err(kind) => return -((kind * 65536 + line) as i32),
            },
        }
    }

    let mut sum = 0x0496FA2Fu32;
    let mut old = 14i32;
    let mut done = 0;
    for i in 0..size {
        let c = text[i] as i32;
        if c == 0xBB {
            old = c;
            continue;
        }
        sum = (sum << 9).wrapping_add(sum >> 23) ^ (c + (old / 3 & i as i32 % 64)) as u32;
        let add = if old & 0x80 == 0 { old - 90 } else { (sum % 7) as i32 };
        if done >= out.len() {
            return -(11 * 65536 + i as i32);
        }
        out[done] = (c * 4 + c + add) as u8;
        done += 1;
        old = c;
    }
    match out.get_mut(done) {
        Some(end) => *end = (sum >> 24) as u8,
        None => return -(12 * 65536 + size as i32),
    }
    done as i32 + 1
}
