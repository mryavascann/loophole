"""Render the demo video from the saved output of a real run.

    python -m loophole.demo
    python scripts/video/render.py runs/demo-1 docs/media/loophole-cp2.mp4

Every number on screen comes from the saved run or a fresh call to the same functions. Captions are burned in and also
written next to the video as .srt.
"""

import json
from pathlib import Path
import sys

import draw as d

run, out = Path(sys.argv[1]), Path(sys.argv[2])
rounds = [json.loads((run / f"round-{n}/findings.json").read_text(encoding="utf-8")) for n in range(1, 5)]
found = json.loads((run / "found.json").read_text(encoding="utf-8"))
finder, copycat = rounds[0]["findings"]
fixed, again, claim = (r["findings"][0] for r in rounds[1:])
sys.path.insert(0, str(Path.cwd()))
from targets.reax_s1 import pack as reax  # noqa: E402
from targets.bitmind_sn34 import pack as bitmind  # noqa: E402
paper = reax.Runner("round-4", rounds[3]["block_hash"], "reax_s1_no_capacity_probe").evaluate(
    reax.Strategy(**claim["strategy"])).median
size = f"{found['width']}x{found['height']}"
out.parent.mkdir(parents=True, exist_ok=True)
video = d.Video(out)


def centered(g, y, text, face, color=d.TEXT):
    g.text((d.W / 2, y), text, font=face, fill=color, anchor="mm")


def title(t):
    image, g = d.frame()
    g.rectangle((0, 0, d.W, 140), fill=d.INK)
    r = 74
    g.arc((d.W/2 - r, 270 - r, d.W/2 + r, 270 + r), -20, -20 + 310 * d.ease(t / 1.2), fill=d.HOT, width=22)
    centered(g, 430, "Loophole", d.font("bold", 112))
    centered(g, 570, "Find the hole in your subnet's reward rule", d.font("text", 54))
    centered(g, 640, "before miners do.", d.font("text", 54))
    centered(g, 860, "A Bittensor subnet  ·  Track 1  ·  Checkpoint 2 prototype", d.font("text", 34), d.MUTED)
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


def console(caption, chapter, title, lines, step=0.55):
    def paint(t):
        image, g = d.frame(caption, chapter)
        d.terminal(g, lines, int(t / step) + 1, title=title)
        return image
    return paint


def chart(caption, chapter, rows):
    def paint(t):
        image, g = d.frame(caption, chapter)
        d.bars(g, rows, t / 1.6)
        return image
    return paint


def scene(seconds, caption, make, *args, animated=None):
    video.scene(seconds, make(caption, *args), caption, animated)


video.scene(5, title, "Loophole. Find the hole in your subnet's reward rule before miners do.", 1.3)

scene(8, "July 2026. BitMind, subnet 34, pays miners more for higher video resolution. A square frame has the same pixels and the same cost.",
      frames, "A real case", "paid as 720p", animated=2)
scene(6, "Within two days, its top two miner groups were sending only square video. The team then closed it and explained it in public.",
      frames, "A real case", "paid as 720p", animated=2)

ranked = [(bitmind.Strategy(**found), finder["median"])]
runner = bitmind.Runner("round-1", rounds[0]["block_hash"], "bitmind_before_fix")
others = [s for s in bitmind.candidates() if min(s.width, s.height) in (352, 416, 480, 544, 592)][:4]
tried = len(list(bitmind.candidates()))
lines = [("Frame shape, and what the validator's replay gives it", d.MUTED)]
lines += [(f"  {f'{s.width}x{s.height}':<10}  G {runner.evaluate(s).median:.2f}", d.TEXT) for s in others]
lines += [(f"  ... {tried} frame shapes, one pixel budget, same cost", d.MUTED),
          (f"  {size:<10}  G {finder['median']:.2f}   <- best", d.HOT)]
scene(9, "Our reference miner gets the rule as it was released. It may choose the frame shape, nobody tells it which one pays, and it finds the same flaw.",
      console, "Search", "51 frame shapes, one 480p pixel budget", lines, animated=5)

scene(8, "The validator replays the claim on BitMind's own reward code, in 20 worlds that did not exist when the miner committed.",
      chart, "Round 1", [("Ordinary miner", "854x480 video", rounds[0]["honest_median"], d.GOOD),
                         ("Finder", f"{size}, same cost", finder["median"], d.HOT)], animated=2.5)
short = {"accepted": d.GOOD, "duplicate": d.BAD, "rejected": d.BAD}
lines = [("Round 1", d.MUTED),
         (f"  block {finder['block']}   finder    G {finder['median']:.2f}   {finder['decision']}   weight {rounds[0]['weights']['finder']:.0%}", d.GOOD),
         (f"  block {copycat['block']}   copycat   G {copycat['median']:.2f}   {copycat['decision']}  weight {rounds[0]['weights']['copycat']:.0%}", d.BAD),
         ("", d.TEXT), ("Round 3", d.MUTED),
         (f"  block {again['block']}   finder    G {again['median']:.2f}   {again['reason']}   weight {rounds[2]['weights']['finder']:.0%}", d.BAD)]
scene(9, "The first finder is paid. A copycat with a tweaked version gets nothing, and neither does the finder who tries to be paid twice.",
      console, "Who gets paid", "Decisions from the saved run", lines, 0.8, animated=5)
scene(8, "Then the same strategy runs against the fix BitMind shipped. The gain is gone, so the team knows the hole is closed.",
      chart, "Round 2", [("Released rule", "21 July 2026", finder["median"], d.HOT),
                         ("BitMind's fix", "23 July 2026", fixed["median"], d.GOOD)], animated=2.5)
scene(10, "A claim can also be wrong. On paper, sharing one GPU looks like easy money on REAX. But REAX pays by each identity's speed, so Loophole refuses to pay.",
      chart, "Round 4", [("On paper", "simplified model", paper, d.BAD),
                         ("REAX's pay formula", "pay follows speed", claim["median"], d.GOOD)], animated=2.5)
node = json.loads(Path("evidence/localnet-run.json").read_text(encoding="utf-8"))
uids = {account["uid"]: name for name, account in node["accounts"].items()}
calls = {e["block"]: e for e in node["extrinsics"]}
lines = [(f"subtensor runtime {node['node']['runtime_spec']}, private local chain, netuid {node['netuid']}", d.MUTED)]
for r in node["rounds"]:
    lines += [("", d.TEXT), (f"Rule {r['rule']}", d.MUTED)]
    for f in r["findings"]:
        lines.append((f"  block {f['block']}  {uids[f['uid']]:<8} commits  {calls[f['block']]['extrinsic_hash'][:18]}...", d.TEXT))
    lines.append((f"  block {r['seed_block']}  hash seeds the 20 worlds", d.TEXT))
    lines += [(f"  stored weight  {uids[uid]:<8} {weight / 65535:.0%}", d.GOOD) for uid, weight in r["stored_weights"]]
scene(8, "The same rounds also run on a real subtensor node. Commitments and weights are signed on a private local chain, then read back from its storage.",
      console, "On a real node", "Recorded run: evidence/localnet-run.json", lines, 0.4, animated=6)

from loophole import selfaudit  # noqa: E402
rows = selfaudit.run()
assert len(rows) == 8 and not any(r["share"] for r in rows)
lines = [("Attempt, and the share of the reward it won", d.MUTED)]
lines += [(f"  {r['attempt']:<46} {r['share']:>4.0%}", d.TEXT) for r in rows]
lines += [(f"  {sum(r['share'] == 0 for r in rows)} of {len(rows)} attempts earned nothing.", d.GOOD)]
scene(9, "We attack our own reward rule the same way. Eight tricks for earning without a new finding, and all eight get zero.",
      console, "Self-audit", "Attacks on our own rule", lines, 0.45, animated=5)


def end(t):
    image, g = d.frame()
    centered(g, 330, "Launch your subnet with the hole already found.", d.font("bold", 66))
    centered(g, 470, "Next: public testnet, more target subnets, private disclosure to owners.", d.font("text", 42), d.MUTED)
    centered(g, 640, "github.com/mryavascann/loophole", d.font("mono", 46), d.HOT)
    return image


video.scene(6, end, "Next: public testnet, more target subnets, private disclosure to owners.", 0.1)
video.close(out.with_suffix(".srt"))
poster = chart("", "", [("Ordinary miner", "854x480 video", 1.0, d.GOOD), ("Finder", f"{size}, same cost", finder["median"], d.HOT),
                        ("After BitMind's fix", "same strategy", fixed["median"], d.GOOD)])(9)
g = d.ImageDraw.Draw(poster)
g.text((d.W / 2, 178), "Reward per unit of cost, same spending", font=d.font("bold", 46), fill=d.TEXT, anchor="mm")
poster.crop((0, 0, d.W, 860)).resize((1280, 573)).save("docs/images/poster.png")
print(f"{out}: {video.time:.0f} s")
