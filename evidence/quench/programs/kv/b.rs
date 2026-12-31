#![no_std]
struct Reader<'a> {
    text: &'a [u8],
    line: i32,
}

impl<'a> Reader<'a> {
    fn peek(&self) -> Option<u8> {
        self.text.first().copied()
    }

    fn next(&mut self) -> Option<u8> {
        let (&byte, rest) = self.text.split_first()?;
        self.text = rest;
        Some(byte)
    }

    fn take(&mut self, wanted: impl Fn(u8) -> bool) -> &'a [u8] {
        let end = self.text.iter().position(|&b| !wanted(b)).unwrap_or(self.text.len());
        let (found, rest) = self.text.split_at(end);
        self.text = rest;
        found
    }

    fn fail<T>(&self, kind: i32) -> Result<T, i32> {
        Err(-(kind * 65536 + self.line))
    }
}

struct Writer<'a> {
    room: &'a mut [u8],
    used: usize,
}

impl Writer<'_> {
    fn push(&mut self, byte: u8) -> Option<()> {
        *self.room.get_mut(self.used)? = byte;
        self.used += 1;
        Some(())
    }
}

fn name_byte(b: u8) -> bool {
    matches!(b, b'a'..=b'z' | b'A'..=b'Z' | b'0'..=b'9' | b'_' | b'.')
}

fn value(reader: &mut Reader, writer: &mut Writer) -> Result<(), i32> {
    if reader.peek() != Some(b'"') {
        let raw = reader.take(|b| b != b'\n' && b != b'#');
        if writer.room.len() - writer.used < raw.len() {
            return reader.fail(9);
        }
        let blanks = raw.iter().rev().take_while(|&&b| b == b' ' || b == b'\t').count();
        for &b in &raw[..raw.len() - blanks] {
            writer.push(b);
        }
        return Ok(());
    }
    reader.next();
    loop {
        let plain = match reader.peek() {
            None | Some(b'\n') => return reader.fail(4),
            Some(b) => b,
        };
        reader.next();
        let real = match plain {
            b'"' => return Ok(()),
            b'\\' => match reader.next() {
                Some(b'n') => b'\n',
                Some(b't') => b'\t',
                Some(same @ (b'"' | b'\\')) => same,
                _ => return reader.fail(5),
            },
            other => other,
        };
        if writer.push(real).is_none() {
            return reader.fail(9);
        }
    }
}

fn parse(reader: &mut Reader, writer: &mut Writer) -> Result<(), i32> {
    loop {
        reader.take(|b| b == b' ' || b == b'\t');
        match reader.peek() {
            None => return Ok(()),
            Some(b'\n') => {
                reader.next();
                reader.line += 1;
                continue;
            }
            Some(b'#') => {
                reader.take(|b| b != b'\n');
                continue;
            }
            Some(_) => {}
        }
        let name = reader.take(name_byte);
        match name.len() {
            0 => return reader.fail(1),
            1..=40 => {}
            _ => return reader.fail(2),
        }
        if writer.room.len() - writer.used < name.len() + 1 {
            return reader.fail(9);
        }
        writer.push(name.len() as u8);
        for &b in name {
            writer.push(b);
        }
        reader.take(|b| b == b' ');
        if reader.next() != Some(b'=') {
            return reader.fail(3);
        }
        reader.take(|b| b == b' ');
        let mark = writer.used;
        if writer.push(0).is_none() {
            return reader.fail(9);
        }
        value(reader, writer)?;
        let length = writer.used - mark - 1;
        if length > 200 {
            return reader.fail(6);
        }
        writer.room[mark] = length as u8;
    }
}

fn seal(plain: &[u8], writer: &mut Writer) -> Result<(), i32> {
    let mut acc = 77003311u32;
    let mut last = 14u8;
    for (at, &c) in plain.iter().enumerate() {
        let p = core::mem::replace(&mut last, c);
        if c == 187 {
            continue;
        }
        let mask = u32::from(p / 3) & (at as u32 & 63);
        acc = acc.rotate_right(23) ^ (u32::from(c) + mask);
        let shift = if p > 127 { (acc % 7) as u8 } else { p.wrapping_sub(90) };
        if writer.push(c.wrapping_mul(5).wrapping_add(shift)).is_none() {
            return Err(-(11 * 65536 + at as i32));
        }
    }
    match writer.push(acc.to_be_bytes()[0]) {
        Some(()) => Ok(()),
        None => Err(-(12 * 65536 + plain.len() as i32)),
    }
}

pub fn target(input: &[u8], out: &mut [u8]) -> i32 {
    let mut store = [0u8; 4096];
    let limit = store.len().min(out.len());
    let mut first = Writer { room: &mut store[..limit], used: 0 };
    let mut reader = Reader { text: input, line: 1 };
    if let Err(code) = parse(&mut reader, &mut first) {
        return code;
    }
    let used = first.used;
    let mut second = Writer { room: out, used: 0 };
    match seal(&store[..used], &mut second) {
        Ok(()) => second.used as i32,
        Err(code) => code,
    }
}
