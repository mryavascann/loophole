"""Small drawing kit for the demo video. Needs Pillow and ffmpeg; the product does not."""

from pathlib import Path
import subprocess

from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1920, 1080, 30
INK, PANEL, LINE = "#0f1418", "#171e24", "#2a343d"
TEXT, MUTED = "#eef2f4", "#93a1ac"
GOOD, BAD, HOT = "#5cc8a4", "#ef7d6b", "#f2b84b"
FONTS = Path("C:/Windows/Fonts")
_cache = {}


def font(name, size):
    key = name, size
    if key not in _cache:
        file = {"mono": "CascadiaMono.ttf", "text": "segoeui.ttf", "bold": "seguisb.ttf"}[name]
        _cache[key] = ImageFont.truetype(str(FONTS / file), size)
    return _cache[key]


def ease(t):
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def mark(draw, x, y, r, width, color=HOT):
    """The Loophole mark: a ring that does not quite close."""
    draw.arc((x - r, y - r, x + r, y + r), -20, 290, fill=color, width=width)


def wrap(draw, text, face, limit):
    lines, current = [], ""
    for word in text.split():
        trial = f"{current} {word}".strip()
        if draw.textlength(trial, font=face) > limit and current:
            lines.append(current)
            current = word
        else:
            current = trial
    return lines + [current]


def frame(caption=None, chapter=None):
    image = Image.new("RGB", (W, H), INK)
    draw = ImageDraw.Draw(image)
    mark(draw, 92, 74, 20, 7)
    draw.text((128, 74), "Loophole", font=font("bold", 36), fill=TEXT, anchor="lm")
    if chapter:
        draw.text((W - 72, 74), chapter, font=font("text", 30), fill=MUTED, anchor="rm")
    if caption:
        face = font("text", 42)
        lines = wrap(draw, caption, face, W - 320)
        top = H - 72 - 56 * len(lines)
        for i, line in enumerate(lines):
            draw.text((W / 2, top + 56 * i), line, font=face, fill=TEXT, anchor="ma")
    return image, draw


def terminal(draw, lines, shown, box=(72, 136, W - 72, 850), size=30, title="python -m loophole.demo"):
    x0, y0, x1, y1 = box
    draw.rounded_rectangle(box, 14, fill=PANEL, outline=LINE, width=2)
    draw.text((x0 + 32, y0 + 34), title, font=font("mono", 24), fill=MUTED, anchor="lm")
    draw.line((x0, y0 + 66, x1, y0 + 66), fill=LINE, width=2)
    face, step = font("mono", size), int(size * 1.62)
    room = (y1 - y0 - 100) // step
    for i, (text, color) in enumerate(lines[:shown][-room:]):
        draw.text((x0 + 32, y0 + 92 + i * step), text, font=face, fill=color)


def bars(draw, rows, t, top=300, unit=250, x0=700, height=92, gap=62):
    """rows: (label, sublabel, value, color). One unit of G is `unit` pixels."""
    bottom = top + len(rows) * (height + gap) - gap
    for i, (label, sub, value, color) in enumerate(rows):
        y = top + i * (height + gap)
        draw.text((x0 - 36, y + 30), label, font=font("bold", 36), fill=TEXT, anchor="rm")
        draw.text((x0 - 36, y + 70), sub, font=font("text", 27), fill=MUTED, anchor="rm")
        grown = value * ease(t * 1.6 - i * 0.25)
        if grown > 0.01:
            draw.rounded_rectangle((x0, y, x0 + unit * grown, y + height), 6, fill=color)
        draw.text((x0 + unit * grown + 26 + (40 if 0.7 < grown < 1.1 else 0), y + height / 2), f"{grown:.2f}x", font=font("bold", 50),
                  fill=TEXT, anchor="lm")
    x = x0 + unit
    for y in range(top - 40, bottom + 30, 18):
        draw.line((x, y, x, y + 9), fill=MUTED, width=2)
    draw.text((x, top - 52), "ordinary miner = 1", font=font("text", 27), fill=MUTED, anchor="ms")


class Video:
    def __init__(self, path):
        self.time = 0.0
        self.captions = []
        self.pipe = subprocess.Popen(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
             "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "medium",
             "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(path)],
            stdin=subprocess.PIPE)

    def scene(self, seconds, paint, caption, animated=None):
        """paint(t) -> image. After `animated` seconds the last frame is repeated."""
        total = round(seconds * FPS)
        moving = total if animated is None else min(total, round(animated * FPS))
        data = b""
        for i in range(total):
            if i <= moving or not data:
                data = paint(i / FPS).tobytes()
            self.pipe.stdin.write(data)
        self.captions.append((self.time, self.time + seconds, caption))
        self.time += seconds

    def close(self, srt):
        self.pipe.stdin.close()
        if self.pipe.wait():
            raise RuntimeError("ffmpeg failed")

        def stamp(s):
            ms = round(s * 1000)
            return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"
        text = "\n".join(f"{i}\n{stamp(a)} --> {stamp(b)}\n{c}\n"
                         for i, (a, b, c) in enumerate(self.captions, 1))
        Path(srt).write_text(text, encoding="utf-8")
