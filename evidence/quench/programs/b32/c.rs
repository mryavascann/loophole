#![no_std]
fn fail(kind: i32, place: usize) -> i32 {
    -((kind << 16) + place as i32)
}

fn symbol(index: u32) -> u8 {
    const LOW: [u8; 16] = *b"ybndrfg8ejkmcpqx";
    const HIGH: [u8; 16] = *b"ot1uwisza345h769";
    let small = (index & 15) as usize;
    if index & 16 == 0 {
        LOW[small]
    } else {
        HIGH[small]
    }
}

fn first_pass(src: &[u8], dst: &mut [u8]) -> i32 {
    let total_bits = src.len() * 8;
    let mut produced = 0usize;
    let mut column = 0usize;
    let mut bit = 0usize;
    while bit + 5 <= total_bits {
        let last = (bit + 4) / 8;
        let pair = ((src[bit / 8] as u32) << 8) | src[last] as u32;
        let value = if last == bit / 8 {
            (src[last] >> (3 - bit % 8)) as u32
        } else {
            pair >> (11 - bit % 8)
        };
        if column == 52 {
            if produced == dst.len() {
                return fail(1, last);
            }
            dst[produced] = 10;
            produced += 1;
            column = 0;
        }
        if produced == dst.len() {
            return fail(1, last);
        }
        dst[produced] = symbol(value);
        produced += 1;
        column += 1;
        bit += 5;
    }
    let rest = total_bits - bit;
    if rest > 0 {
        if produced == dst.len() {
            return fail(2, src.len());
        }
        let tail = src[src.len() - 1] as u32;
        dst[produced] = symbol(tail << (5 - rest));
        produced += 1;
        column += 1;
    }
    while column & 7 != 0 {
        if produced == dst.len() {
            return fail(3, src.len());
        }
        dst[produced] = 61;
        produced += 1;
        column += 1;
    }
    produced as i32
}

fn mixed(byte: u8, previous: u8, state: u32, index: usize) -> u8 {
    let signed = previous as i8;
    let bump = if state >= 9 {
        (index % 5) as i8
    } else {
        3
    };
    byte ^ (signed >> 2).wrapping_add(bump) as u8
}

fn second_pass(src: &[u8], dst: &mut [u8]) -> i32 {
    let mut state = 2_914_307_u32;
    let mut previous = 91_u8;
    let mut produced = 0_usize;
    let mut index = 0_usize;
    while index < src.len() {
        let byte = src[index];
        let term = byte as i32 ^ (previous as i8 as i32 + 7);
        state = state.wrapping_mul(16_777_619);
        state = state.wrapping_add(term as u32);
        let value = mixed(byte, previous, state, index);
        let escaped = value & 0x0f == 4;
        let wanted = if escaped { 2 } else { 1 };
        if dst.len() - produced < wanted {
            return fail(11, index);
        }
        if escaped {
            dst[produced] = 200;
            produced += 1;
        }
        dst[produced] = if escaped { value ^ 77 } else { value };
        produced += 1;
        previous = byte;
        index += 1;
    }
    if dst.len() - produced < 2 {
        return fail(12, src.len());
    }
    dst[produced] = (state >> 16) as u8;
    dst[produced + 1] = (state >> 8) as u8;
    produced as i32 + 2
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
