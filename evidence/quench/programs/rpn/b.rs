#![no_std]
enum Stop {
    Full,
    Empty,
    Zero,
    Unknown,
    Room,
}

struct Stack {
    cells: [i32; 24],
    depth: usize,
}

impl Stack {
    fn push(&mut self, value: i32) -> Result<(), Stop> {
        let cell = self.cells.get_mut(self.depth).ok_or(Stop::Full)?;
        *cell = value;
        self.depth += 1;
        Ok(())
    }

    fn pop(&mut self) -> Result<i32, Stop> {
        self.depth = self.depth.checked_sub(1).ok_or(Stop::Empty)?;
        Ok(self.cells[self.depth])
    }

    fn pair(&mut self) -> Result<(i32, i32), Stop> {
        if self.depth < 2 {
            return Err(Stop::Empty);
        }
        let right = self.pop()?;
        let left = self.pop()?;
        Ok((left, right))
    }
}

struct Page<'a> {
    room: &'a mut [u8],
    used: usize,
}

impl Page<'_> {
    fn number(&mut self, value: i32) -> Result<(), Stop> {
        let mut text = [b'\n'; 12];
        let mut first = 11;
        let mut rest = value.unsigned_abs();
        while rest > 0 || first == 11 {
            first -= 1;
            text[first] = b'0' + (rest % 10) as u8;
            rest /= 10;
        }
        if value.is_negative() {
            if first == 0 {
                return Err(Stop::Room);
            }
            first -= 1;
            text[first] = b'-';
        }
        let shown = &text[first..];
        let end = self.used + shown.len();
        self.room.get_mut(self.used..end).ok_or(Stop::Room)?.copy_from_slice(shown);
        self.used = end;
        Ok(())
    }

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

fn step(sign: u8, stack: &mut Stack, page: &mut Page) -> Result<(), Stop> {
    match sign {
        b'd' => {
            let top = stack.pop()?;
            stack.push(top)?;
            return stack.push(top);
        }
        b'n' => {
            let top = stack.pop()?;
            return stack.push(top.wrapping_neg());
        }
        b'p' => {
            let top = stack.pop()?;
            return page.number(top);
        }
        _ => {}
    }
    let (left, right) = stack.pair()?;
    let result = match sign {
        b'+' => left.wrapping_add(right),
        b'-' => left.wrapping_sub(right),
        b'*' => left.wrapping_mul(right),
        b'/' if right != 0 => left.wrapping_div(right),
        b'%' if right != 0 => left.wrapping_rem(right),
        b'/' | b'%' => return Err(Stop::Zero),
        b'<' => left.wrapping_shl(right as u32),
        b'>' => left.wrapping_shr(right as u32),
        b's' => {
            stack.push(right)?;
            left
        }
        _ => return Err(Stop::Unknown),
    };
    stack.push(result)
}

fn run(input: &[u8], page: &mut Page) -> Result<(), i32> {
    let mut stack = Stack { cells: [0; 24], depth: 0 };
    let mut at = 0;
    while let Some(&sign) = input.get(at) {
        let outcome = match sign {
            b' ' | b'\n' => {
                at += 1;
                Ok(())
            }
            b'0'..=b'9' => {
                let digits = input[at..].iter().take_while(|d| d.is_ascii_digit());
                let mut value = 0u32;
                for digit in digits {
                    value = value.wrapping_mul(10).wrapping_add(u32::from(digit - b'0'));
                    at += 1;
                }
                stack.push(value as i32)
            }
            _ => {
                at += 1;
                step(sign, &mut stack, page)
            }
        };
        if let Err(stop) = outcome {
            let kind = match stop {
                Stop::Full => 1,
                Stop::Empty => 2,
                Stop::Zero => 3,
                Stop::Unknown => 4,
                Stop::Room => 9,
            };
            return Err(-(kind * 65536 + at as i32));
        }
    }
    if stack.depth > 0 {
        return Err(-(5 * 65536 + stack.depth as i32));
    }
    Ok(())
}

fn finish(plain: &[u8], page: &mut Page) -> Result<(), i32> {
    let mut acc = 1180462999u32;
    let mut before = 202u8;
    for (at, &c) in plain.iter().enumerate() {
        let salt = u32::from(before % 9) * 8;
        acc = acc.wrapping_add((u32::from(c) ^ salt).wrapping_mul(0x9E3779B1));
        let less = match before {
            0..=60 => !(before & 21),
            _ => (at / 4) as u8,
        };
        let v = c.rotate_left(3).wrapping_sub(less);
        let fits = if v < 23 { page.write(&[9, v ^ 130]) } else { page.write(&[v]) };
        if !fits {
            return Err(-(11 * 65536 + at as i32));
        }
        before = c;
    }
    let [low, middle, _, high] = acc.to_le_bytes();
    if page.write(&[low, high, middle]) {
        Ok(())
    } else {
        Err(-(12 * 65536 + plain.len() as i32))
    }
}

pub fn target(input: &[u8], out: &mut [u8]) -> i32 {
    let mut store = [0u8; 4096];
    let limit = store.len().min(out.len());
    let mut first = Page { room: &mut store[..limit], used: 0 };
    if let Err(code) = run(input, &mut first) {
        return code;
    }
    let used = first.used;
    let mut second = Page { room: out, used: 0 };
    match finish(&store[..used], &mut second) {
        Ok(()) => second.used as i32,
        Err(code) => code,
    }
}
