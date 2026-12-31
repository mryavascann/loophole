#![no_std]
fn fail(kind: i32, place: usize) -> i32 {
    -((kind << 16) + place as i32)
}

fn width_of(point: u32) -> usize {
    match point {
        0..=127 => 1,
        128..=2047 => 2,
        2048..=65535 => 3,
        _ => 4,
    }
}

fn first_pass(src: &[u8], dst: &mut [u8]) -> i32 {
    let mut swapped = 0usize;
    let mut index = 0usize;
    if src.len() > 1 {
        let mark = src[0] as u32 * 256 + src[1] as u32;
        if mark == 65279 {
            swapped = 1;
            index = 2;
        }
        if mark == 65534 {
            index = 2;
        }
    }
    let mut broken = 0u32;
    let mut produced = 0usize;
    let mut held = 0u32;
    let mut point;
    while index + 1 < src.len() || held != 0 {
        let mut value = 0u32;
        if index + 1 < src.len() {
            let low = src[index + swapped] as u32;
            let high = src[index + 1 - swapped] as u32;
            value = high * 256 + low;
        }
        let class = value >> 10;
        if held != 0 {
            if class == 55 {
                point = (held - 55296) * 1024 + (value - 56320) + 65536;
                index += 2;
            } else {
                point = 65533;
                broken += 1;
            }
            held = 0;
        } else {
            index += 2;
            if class == 54 {
                held = value;
                continue;
            }
            point = value;
            if class == 55 {
                point = 65533;
                broken += 1;
            }
        }
        if broken == 7 {
            return fail(2, index);
        }
        if point == 0 {
            return fail(3, index);
        }
        if point == 13 {
            let follows = index + 1 < src.len() && src[index + swapped] == 10 && src[index + 1 - swapped] == 0;
            if follows {
                continue;
            }
            point = 10;
        }
        let width = width_of(point);
        if dst.len() - produced < width {
            return fail(1, index);
        }
        let lead = [0u32, 0, 192, 224, 240][width];
        let mut place = width;
        while place > 1 {
            place -= 1;
            dst[produced + place] = (128 + point % 64) as u8;
            point /= 64;
        }
        dst[produced] = (lead + point) as u8;
        produced += width;
    }
    if index < src.len() {
        return fail(4, index);
    }
    produced as i32
}

fn disguise(byte: u8, previous: u8, index: usize) -> u8 {
    let signed = previous as i8 as i32;
    let limit = (index % 32) as i32;
    if signed >= limit {
        byte.wrapping_sub(previous / 7)
    } else {
        let tripled = previous.wrapping_add(previous << 1);
        byte.wrapping_add(tripled ^ 91)
    }
}

fn second_pass(src: &[u8], dst: &mut [u8]) -> i32 {
    let mut state = 40_961_u32;
    let mut previous = 170_u8;
    let mut produced = 0_usize;
    let mut index = 0_usize;
    while index < src.len() {
        let byte = src[index];
        let term = byte as u32 + (90 - (90 & (previous >> 1)) as u32);
        state = (state << 21 | state >> 11) ^ term;
        let value = disguise(byte, previous, index);
        let escaped = value > 127 && value < 156;
        let wanted = if escaped { 2 } else { 1 };
        if dst.len() - produced < wanted {
            return fail(11, index);
        }
        if escaped {
            dst[produced] = 31;
            produced += 1;
        }
        dst[produced] = if escaped { value ^ 208 } else { value };
        produced += 1;
        previous = byte;
        index += 1;
    }
    if dst.len() == produced {
        return fail(12, src.len());
    }
    dst[produced] = (state >> 16) as u8;
    produced as i32 + 1
}

pub fn target(input: &[u8], out: &mut [u8]) -> i32 {
    let mut middle = [0_u8; 4096];
    let allowed = if out.len() < 4096 { out.len() } else { 4096 };
    let length = first_pass(input, &mut middle[..allowed]);
    if length < 0 {
        length
    } else {
        second_pass(&middle[..length as usize], out)
    }
}
