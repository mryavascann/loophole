#![no_std]
fn fail(kind: i32, place: usize) -> i32 {
    -((kind << 16) + place as i32)
}

fn needs(symbol: u8) -> usize {
    match symbol {
        100 | 110 | 112 => 1,
        _ => 2,
    }
}

fn length_of(value: i64) -> usize {
    let mut limit = 10i64;
    let mut count = 1;
    while value >= limit {
        limit *= 10;
        count += 1;
    }
    count
}

fn calculate(src: &[u8], dst: &mut [u8]) -> i32 {
    let mut memory = [0i32; 25];
    let mut height = 0usize;
    let mut produced = 0usize;
    let mut number: Option<u32> = None;
    let mut index = 0usize;
    loop {
        let symbol = if index < src.len() { src[index] } else { 32 };
        if symbol.is_ascii_digit() {
            let digit = symbol as u32 - 48;
            number = Some(number.unwrap_or(0).wrapping_mul(10).wrapping_add(digit));
            index += 1;
            continue;
        }
        if let Some(value) = number.take() {
            if height == 24 {
                return fail(1, index);
            }
            memory[height] = value as i32;
            height += 1;
        }
        if index == src.len() {
            break;
        }
        index += 1;
        if symbol == 32 || symbol == 10 {
            continue;
        }
        if height < needs(symbol) {
            return fail(2, index);
        }
        let top = memory[height - 1];
        if symbol == 100 {
            if height == 24 {
                return fail(1, index);
            }
            memory[height] = top;
            height += 1;
            continue;
        }
        if symbol == 110 {
            memory[height - 1] = 0i32.wrapping_sub(top);
            continue;
        }
        if symbol == 112 {
            height -= 1;
            let mut wide = (top as i64).abs();
            let digits = length_of(wide);
            let total = digits + (top < 0) as usize + 1;
            if dst.len() - produced < total {
                return fail(9, index);
            }
            if top < 0 {
                dst[produced] = 45;
            }
            let mut place = produced + total - 1;
            dst[place] = 10;
            for _ in 0..digits {
                place -= 1;
                dst[place] = 48 + (wide % 10) as u8;
                wide /= 10;
            }
            produced += total;
            continue;
        }
        let under = memory[height - 2];
        if symbol == 115 {
            memory.swap(height - 1, height - 2);
            continue;
        }
        let answer = if symbol == 43 {
            under as i64 + top as i64
        } else if symbol == 45 {
            under as i64 - top as i64
        } else if symbol == 42 {
            under as i64 * top as i64
        } else if symbol == 47 || symbol == 37 {
            if top == 0 {
                return fail(3, index);
            }
            if symbol == 47 {
                under as i64 / top as i64
            } else {
                under as i64 % top as i64
            }
        } else if symbol == 60 {
            (under as i64) << (top & 31)
        } else if symbol == 62 {
            (under as i64) >> (top & 31)
        } else {
            return fail(4, index);
        };
        height -= 1;
        memory[height - 1] = answer as i32;
    }
    if height > 0 {
        return fail(5, height);
    }
    produced as i32
}

fn disguise(byte: u8, previous: u8, index: usize) -> u8 {
    let turned = (byte << 3) + (byte >> 5);
    if previous > 60 {
        turned.wrapping_sub((index >> 2) as u8)
    } else {
        turned.wrapping_add(previous & 21).wrapping_add(1)
    }
}

fn second_pass(src: &[u8], dst: &mut [u8]) -> i32 {
    let mut state = 1_180_462_999_u32;
    let mut previous = 202_u8;
    let mut produced = 0_usize;
    let mut index = 0_usize;
    while index < src.len() {
        let byte = src[index];
        let term = byte ^ ((previous % 9) << 3);
        state = state.wrapping_add(2_654_435_761_u32.wrapping_mul(term as u32));
        let value = disguise(byte, previous, index);
        let escaped = value < 23;
        let wanted = if escaped { 2 } else { 1 };
        if dst.len() - produced < wanted {
            return fail(11, index);
        }
        if escaped {
            dst[produced] = 9;
            produced += 1;
        }
        dst[produced] = if escaped { value ^ 130 } else { value };
        produced += 1;
        previous = byte;
        index += 1;
    }
    if dst.len() - produced < 3 {
        return fail(12, src.len());
    }
    dst[produced] = state as u8;
    dst[produced + 1] = (state >> 24) as u8;
    dst[produced + 2] = (state >> 8) as u8;
    produced as i32 + 3
}

pub fn target(input: &[u8], out: &mut [u8]) -> i32 {
    let mut middle = [0_u8; 4096];
    let allowed = if out.len() < 4096 { out.len() } else { 4096 };
    let length = calculate(input, &mut middle[..allowed]);
    if length < 0 {
        length
    } else {
        second_pass(&middle[..length as usize], out)
    }
}
