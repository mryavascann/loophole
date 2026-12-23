"""Render the demo video from two saved runs.

    python -m loophole.demo
    python -m loophole.testnet verify --json runs/chain.json
    python scripts/video/render.py runs/demo-1 runs/chain.json docs/media/loophole.mp4

Every number on screen comes from those files, from docs/closed-holes.md or from a fresh call to the same functions.
Captions are burned in and also written next to the video as .srt. The video of Checkpoint 2 came from this script at
commit 6099cd9.
"""

from collections import Counter
from contextlib import redirect_stdout
import csv
import io
import json
from pathlib import Path
import sys

import draw as d

sys.path.insert(0, str(Path.cwd()))
from loophole.budget import ALPHA  # noqa: E402
from loophole.demo import CLOSED_480P, RELEASED, holding  # noqa: E402
from loophole.packs import MIN_GAIN, load  # noqa: E402
from loophole.search import search  # noqa: E402
from loophole.testnet import TESTNET  # noqa: E402
from targets.bitmind_sn34 import pack as bitmind  # noqa: E402
from targets.loophole_payout import pack as payout  # noqa: E402

run, chain, out = map(Path, sys.argv[1:4])
only = {int(number) for number in sys.argv[4:]}  # scene numbers: draw their last frames as pictures and stop
chain = json.loads(chain.read_text(encoding="utf-8"))
rounds = [json.loads((run / f"round-{n}/findings.json").read_text(encoding="utf-8")) for n in range(1, 5)]
where = "Bittensor test network" if chain["genesis"] == TESTNET else "private local chain"


def best(rule, pack, **part):
    """(plans tried, best G, plan) of the free search, with the pack as the team has it at that moment."""
    with holding(pack):
        ranked = search(rule, **part)
    return len(ranked), ranked[0][0].median, ranked[0][1]


draft, any_frame = load(run / "first_draft"), load(run / "any_frame")
first, clean = best(RELEASED, bitmind, shapes=("wide",)), best(CLOSED_480P, draft, shapes=("wide",))
found = best(CLOSED_480P, any_frame)
size = "{} x {}".format(*found[2].deliver["1080p"])
won = sum(award["rao"] for claim in rounds[1]["settled"] for award in claim["awards"])

out.parent.mkdir(parents=True, exist_ok=True)


class Pictures:
    """Stands in for the video while a scene is being drawn: one picture of its last frame."""
    time, count = 0.0, 0

    def scene(self, seconds, paint, caption, animated=None):
        self.count += 1
        if self.count in only:
            paint(seconds).save(out.with_name(f"scene-{self.count}.png"))
        self.time += seconds

    def close(self, _):
        pass


video = Pictures() if only else d.Video(out)


def centered(g, y, text, face, color=d.TEXT):
    g.text((d.W / 2, y), text, font=face, fill=color, anchor="mm")


def scene(seconds, caption, make, *args, animated=None):
    video.scene(seconds, make(caption, *args), caption, animated)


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


def chart(caption, chapter, rows, note=""):
    def paint(t):
        image, g = d.frame(caption, chapter)
        d.bars(g, rows, t / 1.6)
        g.text((d.W / 2, 800), note, font=d.font("text", 34), fill=d.MUTED, anchor="mm")
        return image
    return paint


def console(caption, chapter, name, lines, step=0.55):
    def paint(t):
        image, g = d.frame(caption, chapter)
        d.terminal(g, lines, int(t / step) + 1, title=name)
        return image
    return paint


def worlds(caption, chapter, gains):
    """The same plan in 20 worlds. The fourth-lowest decides."""
    def paint(t):
        image, g = d.frame(caption, chapter)
        steps = ("1  Commit", "a salted hash on chain"), ("2  A new block", "its hash draws 20 worlds"), \
            ("3  Replay", "on the team's own code"), ("4  Pay", "the first who showed it")
        for i, (name, sub) in enumerate(steps):
            x = 72 + i * 452
            color = d.HOT if t > i * 1.3 else d.LINE
            g.rounded_rectangle((x, 150, x + 420, 280), 12, fill=d.PANEL, outline=color, width=3)
            g.text((x + 28, 192), name, font=d.font("bold", 36), fill=d.TEXT, anchor="lm")
            g.text((x + 28, 242), sub, font=d.font("text", 28), fill=d.MUTED, anchor="lm")
        low, unit, base = sorted(gains)[3], 118, 800
        for i, gain in enumerate(gains):
            grown = gain * d.ease((t - 1.6 - i * 0.06) / 0.9)
            x = 210 + i * 78
            if grown > 0:
                g.rounded_rectangle((x, base - unit * grown, x + 52, base), 5, fill=d.GOOD if gain == low else d.HOT)
        for value in (1, MIN_GAIN):
            y = base - unit * value
            for x in range(190, 1790, 18):
                g.line((x, y, x + 9, y), fill=d.TEXT if value > 1 else d.MUTED, width=2)
            g.text((178, y - 12 if value > 1 else y + 8), f"{value:g}", font=d.font("text", 27), fill=d.MUTED, anchor="rm")
        if t > 4.2:
            centered(g, 338, f"The fourth-lowest of the 20 decides. Here it is {low:.2f}. A claim needs {MIN_GAIN}.", d.font("text", 34), d.GOOD)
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


video.scene(5, title, "Loophole. Find the hole in your subnet's reward rule before miners do.", 1.3)
scene(9, "July 2026. BitMind, subnet 34, paid miners more for higher video resolution. A square frame costs the same as 480p, but it was paid as 720p.",
      frames, "A real case", "paid as 720p", animated=2)
scene(10, "A team can scan its own rule for free. It finds a hole, closes it, and the next scan looks clean. But a scan only tries the moves on the team's list.",
      chart, "The free scan", [("The rule as released", f"{first[0]} plans on the team's list", first[1], d.HOT),
                               ("After the team's fix", "the same list", clean[1], d.GOOD)], "Reward per dollar, compared with ordinary work", animated=2.5)
scene(9, f"A miner also tries square frames. They were not on the list. On the rule that looked clean, they earn {found[1]:.1f} times the pay of ordinary work.",
      chart, "What the list missed", [("The team's scan", f"{clean[0]} plans", clean[1], d.GOOD),
                                      ("A miner's search", f"{found[0]} plans, best: {size}", found[1], d.HOT)],
      "Both on the rule that the team's scan calls clean", animated=2.5)

gains = list(any_frame.Runner("round-2", rounds[1]["block_hash"], CLOSED_480P).evaluate(found[2]).gains)
scene(13, "The miner commits first. Then a new block draws 20 worlds that nobody could know, and every validator replays the claim on the team's own scoring code.",
      worlds, "How a claim is judged", gains, animated=6)

paid = Counter()
for _, row in chain["payouts"]:
    paid.update(row)
judged = [round_ for cycle in chain["cycles"] for round_ in cycle["rounds"] if round_["pack"] == chain["burns"][0]["rule"]]
sent = [row for round_ in judged for row in round_["findings"]]
finder = next(claim["hotkey"] for round_ in judged for claim in round_["settled"] + round_["findings"] if claim["awards"])
copycat = next(row for row in sent if row["decision"] == "pending" and row["hotkey"] != finder)
claim = next(row for row in sent if row["hotkey"] == finder)
settled = next(round_ for round_ in judged if any(row["hotkey"] == finder and row["awards"] for row in round_["settled"] + round_["findings"]))
opening, reads = chain["burns"][0], next(burn for burn in chain["burns"] if burn["pack_sha256"] == settled["pack_sha256"])
first_pay = next(block for block, row in chain["payouts"] if row.get(finder))
lines = [(f"{where}, subnet {chain['netuid']}", d.MUTED), ("", d.TEXT),
         (f"  block {opening['block']:<8} the team lists its rule and burns {opening['alpha'] / ALPHA:.1f} alpha", d.TEXT),
         (f"  block {claim['block']:<8} the first miner commits {claim['commitment'][:18]}...", d.TEXT),
         (f"  block {reads['block']:<8} the team names a pack that can read any frame", d.TEXT),
         (f"  block {copycat['block']:<8} a copycat commits", d.TEXT),
         (f"  block {settled['block']:<8} its hash draws the 20 worlds", d.TEXT),
         (f"  block {first_pay:<8} the chain pays the first miner {paid[finder] / ALPHA:.1f} alpha", d.GOOD),
         ("", d.TEXT), (f"  the copycat got {paid[copycat['hotkey']] / ALPHA:.1f} alpha", d.BAD)]
scene(12, "On chain, the team's burn pays the first miner who showed the flaw. A copycat who read the file and sent a tweaked version gets nothing.",
      console, "On chain", "What the chain recorded", lines, 0.6, animated=7)
burned, given = sum(burn["alpha"] for burn in chain["burns"]) / ALPHA, sum(paid.values()) / ALPHA
lines = [(f"{len(chain['cycles'])} cycles read back from subnet {chain['netuid']}. The last six:", d.MUTED), ("", d.TEXT),
         *((f"  cycle {cycle['cycle']}   weights of each validator: {', '.join(cycle['weights'].values())}",
            d.GOOD if set(cycle["weights"].values()) == {"same"} else d.MUTED) for cycle in chain["cycles"][-6:]),
         ("", d.TEXT), (f"  {len(chain['burns'])} burns took {burned:.1f} alpha, miners were paid {given:.1f}", d.TEXT)]
scene(9, "Anybody can check it. One command reads the burns, the claims and the weights from the chain and works out every payment again.",
      console, "Check it yourself", "python -m loophole.testnet verify", lines, 0.4, animated=6)

old, *_, new = payout.RULES
shown = payout.EXAMPLES[old][0]
with redirect_stdout(io.StringIO()):
    then, now = (payout.Runner("video", rounds[0]["block_hash"], rule).evaluate(shown).lower_bound for rule in (old, new))
    count = len(list(payout.candidates()))
scene(10, f"Our own payout rule is a target too. Sending back a team's own fix beat our first version. Today that earns nothing, and none of {count} plans beats ordinary work.",
      chart, "We attack our own rule", [("Our first version", shown.name, then, d.BAD), ("Our rule today", "the same plan", now, d.GOOD)],
      "Whoever breaks Loophole is paid by Loophole", animated=2.5)

with open("evidence/closed-holes.csv", encoding="utf-8", newline="") as file:
    teams = Counter(row["subnet"] for row in csv.DictReader(file))
total, closed, again = 119, len(teams), sum(number > 1 for number in teams.values())
scene(9, f"In the last 12 months, {closed} of {total} live subnets with public code closed a way to be paid without doing the work. {again} of them had to do it more than once.",
      dots, "Who needs this", total, closed, again, animated=6)


def end(t):
    image, g = d.frame()
    centered(g, 330, "Launch your subnet with the hole already found.", d.font("bold", 66))
    centered(g, 470, "python -m loophole.demo   plays this in seconds", d.font("mono", 38), d.MUTED)
    centered(g, 640, "github.com/mryavascann/loophole", d.font("mono", 46), d.HOT)
    return image


video.scene(6, end, "Launch your subnet with the hole already found. github.com/mryavascann/loophole", 0.1)
video.close(out.with_suffix(".srt"))
print(f"{out}: {video.time:.0f} s, {won / ALPHA:,.0f} alpha in the demo")
