"""Quench's translator pay for one round, in our own words. Written from reading, not copied. See SOURCE.md.

A round's translators share one slot. Two translations that are the same work share one share of it.
How alike two are is measured twice, on the Rust and on the compiled code, and the higher number counts.
Version 6 takes the compiled code at three settings, each time only the operations that the hidden tests need.
Each keeps between 40% and 100% of its share, by how fast and how small it is next to the C.
"""

from collections import Counter
import re

# How much of the smaller program must be found in the larger: strangers up to the first, one work from the second.
WORD_LINE, OP_LINE = (0.60, 0.80), (0.70, 0.85)
NEEDED_LINE = (0.65, 0.80)    # version 6: the same for the compiled operations that the tests need
TWICE = 2                     # a program more than this many times larger is not held against the smaller one
WORD_NEED, OP_NEED = 1.2, 1.0  # versions 4 and 5: what a translation needs, from the C's tokens and compiled runs
IN_A_ROW = {"words": 6, "ops": 5}
FLOOR, SPEED, SIZE = 0.4, 0.3, 0.3
ROOM_TOKENS, ROOM_BYTES, ROOM_TIMES = 1.5, 4096, 3

KEPT = set("""as break const continue else enum fn for if impl in let loop match mod move mut pub ref return self static struct
    trait type where while i8 u8 i16 u16 i32 u32 i64 u64 usize isize bool true false""".split())

RAW = r'(?:br|cr|r)(?P<fence>#*)"'
SIZED = re.compile(r'\b[bc]?r(?P<fence>#*)"|(?P<text>(?:\b[bcLuU])?"(?:\\[\s\S]|[^"\\])*")'
                   r"|(?P<one>(?:\b[bLuU])?'(?:\\(?:x[0-9a-fA-F]+|u\{[^}]*\}|[0-7]{1,3}|[\s\S])|[^'\\\n])'|'[A-Za-z_]\w*)"
                   r"|(?P<number>\b\d\w*(?:\.\d\w*)?)|(?P<word>(?:r#)?[^\W\d]\w*)|(?P<note>//[^\n]*)|(?P<open>/\*)|\S")
PIECE = re.compile(r"(?P<gap>\s+|//[^\n]*)|" + RAW + r'|(?P<text>[bc]?"(?:[^"\\]|\\[\s\S])*")'
                   r"|(?P<one>b?'(?:\\(?:x[0-9a-fA-F]{2}|u\{[^}]*\}|[^\n])|[^\\'\n])')|(?P<word>(?:r#)?[^\W\d]\w*)|(?P<sign>[\s\S])")
ATTRIBUTE = re.compile(r"#!?\s*\[[^\]]*\]")
INLINE_WISH = re.compile(r"#!?\s*\[[^\]]*\b(?:inline|cold)\b[^\]]*\]")


def _after_note(text, at):
    """Where a /* note */ that opens at `at` ends. Notes nest. None if it never ends."""
    depth = 0
    for edge in re.compile(r"/\*|\*/").finditer(text, at):
        depth += 1 if edge[0] == "/*" else -1
        if not depth:
            return edge.end()
    return None


def size(text):
    """Tokens of C or Rust. Notes and spaces are free, long literals and very long names count by length."""
    at, total = 0, 0
    while found := SIZED.search(text, at):
        at = found.end()
        if found["open"]:
            at = _after_note(text, found.start())
            if at is None:
                return total
        elif found["fence"] is not None:
            end = text.find('"' + found["fence"], at)
            if end < 0:        # not a raw string after all: its first letter is a word
                at = found.start() + 1
                total += 1
                continue
            at = end + 1 + len(found["fence"])
            total += -(-(at - found.start()) // 4)
        elif not found["note"]:
            total += -(-len(found[0]) // (4 if found["text"] or found["number"] else 32))
    return total


def words(rust):
    """The Rust as a row of words and signs. Every name is `x`, every number `0`. Literals, notes and attributes are gone."""
    rust, at, row = ATTRIBUTE.sub("", rust), 0, []
    while at < len(rust):
        if rust.startswith("/*", at):
            at = _after_note(rust, at) or len(rust)
            continue
        found = PIECE.match(rust, at)
        at = found.end()
        if found["fence"] is not None:
            end = rust.find('"' + found["fence"], at)
            at = len(rust) if end < 0 else end + 1 + len(found["fence"])
        elif found["word"]:
            word = found["word"].removeprefix("r#")
            row.append(word if word in KEPT else "x")
        elif found["sign"]:
            sign = "0" if found["sign"].isdigit() else found["sign"]
            if sign != "0" or row[-1:] != ["0"]:
                row.append(sign)
    return row


def _runs(row, length):
    return Counter(tuple(row[at:at + length]) for at in range(len(row) - length + 1))


def word_runs(rust):
    return _runs(words(rust), IN_A_ROW["words"])


# How many numbers follow an operation. Those not named here have none.
FOLLOWS = {op: 1 for op in (0x02, 0x03, 0x04, 0x0C, 0x0D, 0x10, 0x12, 0x3F, 0x40, 0x41, 0x42, 0xD0, 0xD2, *range(0x20, 0x27))}
FOLLOWS |= {op: 2 for op in (0x11, 0x13, *range(0x28, 0x3F))}
BULK = {8: 2, 9: 1, 10: 2, 11: 1, 12: 2, 13: 1, 14: 2, 15: 1, 16: 1, 17: 1}
SILENT = {0x01, 0x0B, 0x1A, 0x20, 0x21, 0x22}   # nothing, end, drop, and moving locals about


def operations(module):
    """What each function of a compiled module does, without operands."""
    at, functions = 8, []

    def number():
        nonlocal at
        value = shift = 0
        while True:
            byte, at = module[at], at + 1
            value |= (byte & 127) << shift
            shift += 7
            if byte < 128:
                return value

    while at < len(module):
        section, at = module[at], at + 1
        length = number()
        after = at + length
        for _ in range(number() if section == 10 else 0):
            length = number()
            end, row = at + length, []
            for _ in range(number()):
                number()
                at += 1
            while at < end:
                op, at = module[at], at + 1
                if op > 0xFC:
                    break
                if op == 0xFC:
                    kind = number()
                    op, follow = 0xFC00 | kind, BULK.get(kind, 0)
                elif op == 0x0E:
                    follow = number() + 1
                else:
                    follow = FOLLOWS.get(op, 0)
                for _ in range(follow):
                    number()
                at += number() if op == 0x1C else {0x43: 4, 0x44: 8}.get(op, 0)
                if op not in SILENT:
                    row.append(op)
            functions.append(row)
            at = end
        at = after
    return functions


def op_runs(module):
    total = Counter()
    for row in operations(module):
        total += _runs(row, IN_A_ROW["ops"])
    return total


def same(mine, other, common, line, need):
    """How far `other` is the same work as `mine`, from the number of runs in each and in both. `need` is None in version 3."""
    if other > TWICE * mine:
        return 0.0
    part = common / max(1, min(mine, other, need or mine))
    alike = min(1.0, max(0.0, (part - line[0]) / (line[1] - line[0])))
    if need and mine > TWICE * other:       # a large program around a small one is paid for what is new in it
        return alike / max(1e-9, 1 - alike)
    return alike


def same_needed(mine, other, common):
    """Version 6's compiled measure: the most alike of the three settings. Here no program is held to what the C needs."""
    return max(same(a, b, both, NEEDED_LINE, float("inf")) for a, b, both in zip(mine, other, common))


def shares(names, held_against):
    """The slot, divided. `held_against(a, b)` is how far b counts against a."""
    names = list(names)
    part = {a: 1 / sum(1.0 if a == b else held_against(a, b) for b in names) for a in names}
    whole = sum(part.values())
    return {name: value / whole for name, value in part.items()}


def quality(fuel_c, fuel, tokens_c, tokens, bytes_c=None, code=None):
    """What part of its share a translation keeps."""
    speed = min(1.0, fuel_c / max(1, fuel))
    small = min(1.0, ROOM_TOKENS * tokens_c / max(1, tokens))
    if code is not None:
        small = min(small, (ROOM_BYTES + ROOM_TIMES * bytes_c) / max(1, code))
    return round(FLOOR + SPEED * speed + SIZE * small, 4)
