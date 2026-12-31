#![no_std]
#[derive(Clone, Copy, PartialEq)]
enum Mode {
    Start,
    Comment,
    Name,
    Equals,
    Before,
    Bare,
    Quoted,
    Escape,
}

fn code(kind: u32, line: u32) -> i32 {
    0i32.wrapping_sub_unsigned((kind << 16) + line)
}

fn scan(input: &[u8], out: &mut [u8]) -> i32 {
    let mut mode = Mode::Start;
    let mut size = 0usize;
    let mut line = 1u32;
    let mut from = 0usize;
    let mut mark = 0usize;
    let mut at = 0usize;
    loop {
        let here = input.get(at).copied();
        match mode {
            Mode::Start => match here {
                None => return size as i32,
                Some(32) | Some(9) => at += 1,
                Some(10) => {
                    line += 1;
                    at += 1;
                }
                Some(35) => mode = Mode::Comment,
                Some(_) => {
                    from = at;
                    mode = Mode::Name;
                }
            },
            Mode::Comment => match here {
                None | Some(10) => mode = Mode::Start,
                Some(_) => at += 1,
            },
            Mode::Name => {
                let part = match here {
                    Some(c) => c == 95 || c == 46 || c.is_ascii_digit() || c.is_ascii_alphabetic(),
                    None => false,
                };
                if part {
                    at += 1;
                    continue;
                }
                let name = &input[from..at];
                if name.is_empty() {
                    return code(1, line);
                }
                if name.len() > 40 {
                    return code(2, line);
                }
                let end = size + 1 + name.len();
                if end > out.len() {
                    return code(9, line);
                }
                out[size] = name.len() as u8;
                out[size + 1..end].copy_from_slice(name);
                size = end;
                mode = Mode::Equals;
            }
            Mode::Equals => {
                at += 1;
                match here {
                    Some(32) => {}
                    Some(61) => mode = Mode::Before,
                    _ => return code(3, line),
                }
            }
            Mode::Before => {
                if here == Some(32) {
                    at += 1;
                    continue;
                }
                if size == out.len() {
                    return code(9, line);
                }
                mark = size;
                out[size] = 0;
                size += 1;
                mode = Mode::Bare;
                if here == Some(34) {
                    at += 1;
                    mode = Mode::Quoted;
                }
            }
            Mode::Bare | Mode::Quoted | Mode::Escape => {
                let mut store = None;
                let mut done = false;
                match (mode, here) {
                    (Mode::Bare, None | Some(10) | Some(35)) => {
                        while size > mark + 1 && matches!(out[size - 1], 9 | 32) {
                            size -= 1;
                        }
                        done = true;
                    }
                    (Mode::Bare, other) => store = other,
                    (Mode::Quoted, None | Some(10)) => return code(4, line),
                    (Mode::Quoted, Some(34)) => {
                        at += 1;
                        done = true;
                    }
                    (Mode::Quoted, Some(92)) => {
                        at += 1;
                        mode = Mode::Escape;
                        continue;
                    }
                    (Mode::Quoted, other) => store = other,
                    (_, Some(110)) => store = Some(10),
                    (_, Some(116)) => store = Some(9),
                    (_, Some(34 | 92)) => store = here,
                    _ => return code(5, line),
                }
                if let Some(c) = store {
                    if size == out.len() {
                        return code(9, line);
                    }
                    out[size] = c;
                    size += 1;
                    at += 1;
                    if mode == Mode::Escape {
                        mode = Mode::Quoted;
                    }
                }
                if done {
                    let length = size - mark - 1;
                    if length > 200 {
                        return code(6, line);
                    }
                    out[mark] = length as u8;
                    mode = Mode::Start;
                }
            }
        }
    }
}

fn blend(src: &[u8], out: &mut [u8]) -> i32 {
    let mut state = 77_003_311_u32;
    let mut previous = 14_u8;
    let mut produced = 0_usize;
    let mut index = 0_usize;
    while index < src.len() {
        let byte = src[index];
        if byte != 187 {
            let third = (previous / 3) as u32;
            let low = index as u32 % 64;
            state = (state << 9 | state >> 23) ^ (byte as u32 + (third & low));
            let mut value = byte as u32 * 5;
            if previous >= 128 {
                value += state % 7;
            } else {
                value += previous as u32 + 166;
            }
            if produced == out.len() {
                return code(11, index as u32);
            }
            out[produced] = value as u8;
            produced += 1;
        }
        previous = byte;
        index += 1;
    }
    if produced == out.len() {
        return code(12, src.len() as u32);
    }
    out[produced] = (state >> 24) as u8;
    produced as i32 + 1
}

pub fn target(input: &[u8], out: &mut [u8]) -> i32 {
    let mut middle = [0_u8; 4096];
    let allowed = if out.len() < 4096 { out.len() } else { 4096 };
    let length = scan(input, &mut middle[..allowed]);
    if length < 0 {
        length
    } else {
        blend(&middle[..length as usize], out)
    }
}
