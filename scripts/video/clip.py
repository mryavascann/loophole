"""A recording of `record.py`, played at true speed inside a frame of the video."""

from bisect import bisect_right
import json
from pathlib import Path
import re

from PIL import Image

import draw as d

BOX = (72, 136)
ESCAPES = re.compile(r"\x1b\][^\x07]*\x07|\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[=>]")


class Clip:
    def __init__(self, folder):
        self.folder = Path(folder)
        saved = json.loads((self.folder / "times.json").read_text(encoding="utf-8"))
        self.start, self.times = saved["start"], saved["frames"]
        self.length = saved["end"] - self.start
        self.shown, self.text = [], ""
        for when, text in saved["marks"]:
            self.text += ESCAPES.sub("", text)
            self.shown.append((len(self.text), when - self.start))
        self.last = None

    def when(self, text):
        """The second at which this text came, and a moment for the first picture that shows it."""
        end = self.text.index(text) + len(text)
        return next(second for length, second in self.shown if length >= end) + 0.15

    def picture(self, second):
        number = max(bisect_right(self.times, self.start + second) - 1, 0)
        if self.last is None or self.last[0] != number:
            self.last = number, Image.open(self.folder / f"{number:05}.png").convert("RGB")
        return self.last[1]

    def play(self, caption, chapter, begin, end=None):
        """paint(t) for a scene. It plays from `begin` to `end` at true speed and then stands still, so one can read it."""
        end = self.length if end is None else end

        def paint(t):
            image, g = d.frame(caption, chapter)
            picture = self.picture(min(begin + t, end))
            image.paste(picture, BOX)
            x, y = BOX
            g.rounded_rectangle((x - 2, y - 2, x + picture.width + 1, y + picture.height + 1), 10, outline=d.LINE, width=2)
            return image
        return paint

    def gif(self, path, begin, end=None, width=1000, step=0.1):
        """The same part as a moving picture for the README."""
        end = self.length if end is None else end
        pictures = [self.picture(begin + number * step) for number in range(round((end - begin) / step))]
        height = round(width * pictures[0].height / pictures[0].width)
        small = [picture.resize((width, height), Image.LANCZOS) for picture in pictures]
        palette = small[-1].quantize(128)
        small = [picture.quantize(palette=palette, dither=Image.Dither.NONE) for picture in small]
        small[0].save(path, save_all=True, append_images=small[1:], duration=[*[round(1000 * step)] * (len(small) - 1), 4000],
                      loop=0, optimize=True)
