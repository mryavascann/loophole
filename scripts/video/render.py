"""Render the demo video. Its middle part is the product at work, recorded by record.py.

    python scripts/video/record.py page runs/video/page
    python scripts/video/record.py terminal runs/video/demo "python -m loophole.demo"
    python scripts/video/record.py replay runs/video/chain runs/ci/testnet-rehearsal-verify
    python scripts/video/render.py runs/video docs/media/loophole.mp4

The two files for `replay` are in the artifact of the GitHub workflow `localnet`. Every number that is drawn comes from
evidence/closed-holes.csv or from the rule itself. Captions are burned in and also written next to the video as .srt.
The video of Checkpoint 2 came from this script at commit 6099cd9.
"""

from collections import Counter
import csv
from pathlib import Path
import re
import sys

from clip import Clip
import draw as d

clips, out = map(Path, sys.argv[1:3])
only = {int(number) for number in sys.argv[3:]}  # scene numbers: save their first, middle and last picture and stop
out.parent.mkdir(parents=True, exist_ok=True)


class Pictures:
    """Stands in for the video while a scene is being drawn."""
    time, count = 0.0, 0

    def scene(self, seconds, paint, caption, animated=None):
        self.count += 1
        if self.count in only:
            for part in (0.15, 0.5, 1):
                paint(seconds * part).save(out.with_name(f"scene-{self.count}-{part}.png"))
        self.time += seconds

    def close(self, _):
        pass


video = Pictures() if only else d.Video(out)
real = 0.0


def centered(g, y, text, face, color=d.TEXT):
    g.text((d.W / 2, y), text, font=face, fill=color, anchor="mm")


def scene(seconds, caption, make, *args, animated=None):
    video.scene(seconds, make(caption, *args), caption, animated)


def show(seconds, caption, chapter, clip, begin, end=None):
    global real
    real += seconds
    video.scene(seconds, clip.play(caption, chapter, begin, end), caption)


def title(t):
    image, g = d.frame()
    g.rectangle((0, 0, d.W, 140), fill=d.INK)
    r = 74
    g.arc((d.W/2 - r, 270 - r, d.W/2 + r, 270 + r), -20, -20 + 310 * d.ease(t / 1.2), fill=d.HOT, width=22)
    centered(g, 430, "Loophole", d.font("bold", 112))
    centered(g, 570, "Find the hole in your subnet's reward rule", d.font("text", 54))
    centered(g, 640, "before miners do.", d.font("text", 54))
    centered(g, 860, "A Bittensor subnet", d.font("text", 34), d.MUTED)
    return image


def frames(caption, chapter, answer):
    """Two frames with the same pixel count and what each was paid as."""
    def paint(t):
        image, g = d.frame(caption, chapter)
        for x, w, h, name, paid, color, start in (
                (560, 854, 480, "854 x 480", "paid as 480p", d.GOOD, 0.0),
                (1390, 640, 640, "640 x 640", answer, d.BAD, 0.8)):
            grow = d.ease((t - start) / 0.8)
            if grow <= 0:
                continue
            a, b = w * 0.78 * grow / 2, h * 0.78 * grow / 2
            g.rounded_rectangle((x - a, 440 - b, x + a, 440 + b), 10, fill=d.PANEL, outline=color, width=5)
            if grow > 0.9:
                g.text((x, 410), name, font=d.font("bold", 52), fill=d.TEXT, anchor="mm")
                g.text((x, 470), f"{w * h:,} pixels", font=d.font("text", 34), fill=d.MUTED, anchor="mm")
                g.text((x, 750), paid, font=d.font("bold", 44), fill=color, anchor="mm")
        return image
    return paint


def dots(caption, chapter, total, closed, again):
    """One dot for each subnet with public code."""
    def paint(t):
        image, g = d.frame(caption, chapter)
        for i in range(total):
            x, y = 330 + i % 17 * 58, 190 + i // 17 * 84
            shown = t > 1.2 + i * 0.03
            color = d.BAD if i < again and shown else d.HOT if i < closed and shown else d.LINE
            g.ellipse((x, y, x + 40, y + 40), fill=color)
        for y, number, text, color in ((230, total, "live subnets with public code", d.MUTED),
                                       (420, closed, "closed a way to be paid without the work", d.HOT),
                                       (610, again, "had to do it more than once", d.BAD)):
            g.text((1370, y), str(number), font=d.font("bold", 92), fill=color, anchor="lm")
            for i, line in enumerate(d.wrap(g, text, d.font("text", 32), 420)):
                g.text((1370, y + 74 + 40 * i), line, font=d.font("text", 32), fill=d.TEXT, anchor="lm")
        return image
    return paint


page, demo, chain = (Clip(clips / name) for name in ("page", "demo", "chain"))
video.scene(3, title, "Loophole. Find the hole in your subnet's reward rule before miners do.", 1)

wide, square = (second for _, second in page.shown)
gains = re.findall(r"(\d\.\d\d)x", page.text)  # before and after the fix, for the wide frame and then for the square one
show(6, f"BitMind's own reward code of July 2026, running in the browser. A miner that sends 720p for every video earns {float(gains[0]):.1f} of ordinary work.",
     "Try it on our page", page, wide - 1.4, wide + 2.6)
show(10, f"The same miner sends a square frame. Now it earns {float(gains[2]):.1f} times ordinary work, until BitMind's fix two days later.",
     "Try it on our page", page, wide + 2.6)
scene(8, "Why? A square frame costs the same as 480p, but the rule read its shorter side and paid it as 720p.",
      frames, "Try it on our page", "paid as 720p", animated=2)

show(9, "Before launch, a team scans its own rule for free. It finds a hole, closes it, and the next scan looks clean.",
     "The free scan", demo, demo.when("$ python -m loophole.demo") - 1.5, demo.when("still open"))
missed = float(re.search(r"SEARCH.*?best G (\d\.\d+)", demo.text, re.S).group(1))
show(8, f"But a scan only tries the moves on the team's list. A miner also tries square frames, and the clean rule pays {missed:.1f} times ordinary work.",
     "What the list missed", demo, demo.when("SEARCH"), demo.when("1080p: 640x640. That is above"))
show(10, "So the team burns alpha, and miners race. The first who shows the hole is paid. A copycat with a tweaked file gets nothing.",
     "The race", demo, demo.when("ROUND 1"), demo.when("all to miner-1"))
show(7, "When the fix arrives, the same plan earns nothing. What is left stays on offer for 90 days, to anyone who breaks the fixed rule.",
     "The race", demo, demo.when("ROUND 3"), demo.when("cannot show it"))

done = chain.when("miners were paid")
show(6, "On chain, a miner commits first. Then a new block draws 20 worlds that nobody could know, and every validator replays the claim.",
     "On chain", chain, chain.when("verify") - 0.5, min(chain.when("verify") + 5.5, done))
show(8, "Anybody can check it. One command reads the burns, the claims and the weights from the chain and works out every payment again.",
     "Check it yourself", chain, max(done - 3, chain.when("verify") + 5.5), done)

with open("evidence/closed-holes.csv", encoding="utf-8", newline="") as file:
    teams = Counter(row["subnet"] for row in csv.DictReader(file))
total, closed, again = 119, len(teams), sum(number > 1 for number in teams.values())
scene(7, f"In the last 12 months, {closed} of {total} live subnets with public code closed a way to be paid without doing the work. {again} of them had to do it more than once.",
      dots, "Who needs this", total, closed, again, animated=6)


def end(t):
    image, g = d.frame()
    centered(g, 330, "Launch your subnet with the hole already found.", d.font("bold", 66))
    centered(g, 470, "Break a real rule yourself:", d.font("text", 40), d.MUTED)
    centered(g, 545, "mryavascann.github.io/loophole", d.font("mono", 50), d.HOT)
    centered(g, 690, "github.com/mryavascann/loophole", d.font("mono", 40), d.MUTED)
    return image


video.scene(5, end, "Launch your subnet with the hole already found. mryavascann.github.io/loophole", 0.1)
video.close(out.with_suffix(".srt"))
if not only:
    page.gif("docs/images/try.gif", wide + 1.8)
    # What the recordings show, as text. The README takes its numbers from here, so they come from the same run.
    Path("evidence/video.txt").write_text("\n".join(clip.text.replace("\r", "") for clip in (page, demo, chain)), encoding="utf-8", newline="\n")
print(f"{out}: {video.time:.0f} s, {real:.0f} s of it recorded")
