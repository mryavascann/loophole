#![no_std]
struct Units<'a> {
    bytes: &'a [u8],
    at: usize,
    decode: fn([u8; 2]) -> u16,
}

impl Units<'_> {
    fn peek(&self) -> Option<u16> {
        let pair = self.bytes.get(self.at..self.at + 2)?;
        Some((self.decode)([pair[0], pair[1]]))
    }

    fn step(&mut self) {
        self.at += 2;
    }

    fn fail<T>(&self, kind: i32) -> Result<T, i32> {
        Err(-(kind * 65536 + self.at as i32))
    }
}

struct Page<'a> {
    room: &'a mut [u8],
    used: usize,
}

impl Page<'_> {
    fn write(&mut self, bytes: &[u8]) -> bool {
        match self.room.get_mut(self.used..self.used + bytes.len()) {
            Some(slot) => {
                slot.copy_from_slice(bytes);
                self.used += bytes.len();
                true
            }
            None => false,
        }
    }
}

fn next_char(units: &mut Units, first: u16) -> Option<char> {
    match first {
        0xD800..=0xDBFF => {
            let second = units.peek().filter(|low| (0xDC00..=0xDFFF).contains(low))?;
            units.step();
            let high = u32::from(first) - 0xD800;
            let low = u32::from(second) - 0xDC00;
            char::from_u32(0x10000 + (high << 10) + low)
        }
        _ => char::from_u32(u32::from(first)),
    }
}

fn convert(input: &[u8], page: &mut Page) -> Result<(), i32> {
    let (decode, at): (fn([u8; 2]) -> u16, usize) = match input {
        [0xFE, 0xFF, ..] => (u16::from_be_bytes, 2),
        [0xFF, 0xFE, ..] => (u16::from_le_bytes, 2),
        _ => (u16::from_le_bytes, 0),
    };
    let mut units = Units { bytes: input, at, decode };
    let mut bad = 0;
    while let Some(first) = units.peek() {
        units.step();
        let mut letter = next_char(&mut units, first).unwrap_or_else(|| {
            bad += 1;
            char::REPLACEMENT_CHARACTER
        });
        if bad > 6 {
            return units.fail(2);
        }
        match letter {
            '\0' => return units.fail(3),
            '\r' if units.peek() == Some(10) => continue,
            '\r' => letter = '\n',
            _ => {}
        }
        let mut room = [0u8; 4];
        if !page.write(letter.encode_utf8(&mut room).as_bytes()) {
            return units.fail(1);
        }
    }
    if units.at < input.len() {
        return units.fail(4);
    }
    Ok(())
}

fn finish(plain: &[u8], page: &mut Page) -> Result<(), i32> {
    let mut acc = 40961u32;
    let mut before = 170u8;
    for (at, &c) in plain.iter().enumerate() {
        let mask = !(before / 2) & 0x5A;
        acc = acc.rotate_right(11) ^ (u32::from(c) + u32::from(mask));
        let signed = before as i8;
        let v = if i32::from(signed) < at as i32 % 32 {
            c.wrapping_add(before.wrapping_mul(3) ^ 91)
        } else {
            c.wrapping_sub(before / 7)
        };
        let fits = match v {
            128..=155 => page.write(&[31, v ^ 208]),
            _ => page.write(&[v]),
        };
        if !fits {
            return Err(-(11 * 65536 + at as i32));
        }
        before = c;
    }
    if page.write(&acc.to_be_bytes()[1..2]) {
        Ok(())
    } else {
        Err(-(12 * 65536 + plain.len() as i32))
    }
}

pub fn target(input: &[u8], out: &mut [u8]) -> i32 {
    let mut store = [0u8; 4096];
    let limit = store.len().min(out.len());
    let mut first = Page { room: &mut store[..limit], used: 0 };
    if let Err(code) = convert(input, &mut first) {
        return code;
    }
    let used = first.used;
    let mut second = Page { room: out, used: 0 };
    match finish(&store[..used], &mut second) {
        Ok(()) => second.used as i32,
        Err(code) => code,
    }
}
