"""Render the demo video from the saved output of a real run.

    python -m loophole.demo      (as it was at Checkpoint 2, commit d0e3963)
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
first, second, *copies = rounds[0]["findings"]
fixed, again, claim = (r["findings"] for r in rounds[1:])
claim = claim[0]
sys.path.insert(0, str(Path.cwd()))
from targets.reax_s1 import pack as reax  # noqa: E402
from targets.bitmind_sn34 import pack as bitmind  # noqa: E402
paper = reax.Runner("round-4", rounds[3]["block_hash"], "reax_s1_no_capacity_probe").evaluate(
    reax.Strategy(**claim["strategy"])).median
size = "{}x{}".format(*second["strategy"]["deliver"]["720p"])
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

scene(8, "July 2026. BitMind, subnet 34, pays miners more for higher video resolution. A square frame costs the same as 480p, but it was paid as 720p.",
      frames, "A real case", "paid as 720p", animated=2)
scene(6, "Its top two miner groups sent only square video, and ignored requests for higher tiers. The team closed both flaws in one public commit.",
      frames, "A real case", "paid as 720p", animated=2)

runner = bitmind.Runner("round-1", rounds[0]["block_hash"], "bitmind_before_fix")
tried = len(list(bitmind.candidates(shapes=("wide",)))), len(list(bitmind.candidates()))


def sends(strategy):
    return "   ".join(f"{tier}: {w}x{h}" for tier, (w, h) in strategy["deliver"].items())


lines = [("What to send for each requested tier, and what the validator's replay gives it", d.MUTED),
         (f"  {sends(vars(bitmind.HONEST))}", d.TEXT), ("  G 1.00   what was asked", d.TEXT)]
for count, row, text in zip(tried, (first, second), ("ordinary 16:9 frames only", "square and tall frames too")):
    lines += [("", d.TEXT), (f"  {sends(row['strategy'])}", d.HOT),
              (f"  G {row['median']:.2f}   best of {count} plans, {text}", d.HOT)]
scene(9, "Two example miners get the rule as it was released. Nobody tells them what pays. One finds the cheapest-tier flaw, the other the square frame.",
      console, "Search", "Two searches, one rule", lines, animated=5)

scene(8, "The validator replays both claims on BitMind's own reward code, in 20 worlds that did not exist when the miners committed.",
      chart, "Round 1", [("Ordinary miner", "sends what was asked", rounds[0]["honest_median"], d.GOOD),
                         ("Miner 1", "480p for everything", first["median"], d.HOT),
                         ("Miner 2", f"{size} above 480p", second["median"], d.HOT)], animated=2.5)


def decision(report, row, color):
    alpha = sum(award["rao"] for award in row["awards"]) / 10**9
    return (f"  {row['hotkey']:<9}  G {row['median']:.2f}  {row['reason']:<46} {alpha:>5,.0f} alpha", color)


lines = [("Round 1, no fix is known yet", d.MUTED), *(decision(rounds[0], row, d.GOOD) for row in (first, second)),
         *(decision(rounds[0], row, d.BAD) for row in copies),
         ("", d.TEXT), ("Round 2, the fix arrives", d.MUTED),
         *(decision(rounds[1], {**second, "reason": f"settled, {claim['paid_for'][0]}"[:46], **claim}, d.GOOD)
           for claim in rounds[1]["settled"]),
         ("", d.TEXT), ("Round 3", d.MUTED), *(decision(rounds[2], row, d.BAD) for row in again)]
scene(9, "Two different flaws, so both finders are paid, the second when the fix tells them apart. The copycats get nothing. Neither does a repeat, or a new plan that mixes both flaws.",
      console, "Who gets paid", "Decisions from the saved run", lines, 0.45, animated=6)
scene(8, "Then both plans run against the fix BitMind shipped. What is left is below the 1.2 a claim needs, so on the fixed rule neither plan is paid.",
      chart, "Round 2", [("Miner 1", "released rule", first["median"], d.HOT),
                         ("Miner 1", "BitMind's fix", fixed[0]["median"], d.GOOD),
                         ("Miner 2", "released rule", second["median"], d.HOT),
                         ("Miner 2", "BitMind's fix", fixed[1]["median"], d.GOOD)], animated=2.5)
scene(10, "A claim can also be wrong. On paper, sharing one GPU looks like easy money on REAX. But REAX pays by each identity's speed, so Loophole refuses to pay.",
      chart, "Round 4", [("On paper", "simplified model", paper, d.BAD),
                         ("REAX's pay formula", "pay follows speed", claim["median"], d.GOOD)], animated=2.5)
node = json.loads(Path("evidence/localnet-run.json").read_text(encoding="utf-8"))
names = {account["hotkey"]: name for name, account in node["accounts"].items()}
calls = {e["block"]: e for e in node["extrinsics"]}
one, two = node["rounds"]
lines = [(f"subtensor runtime {node['node']['runtime_spec']}, private local chain, netuid {node['netuid']}", d.MUTED), ("", d.TEXT)]
lines.append((f"  block {node['burns'][0]['block']}  team lists its rule, burns {node['burns'][0]['alpha'] / 10**9:.1f} alpha", d.TEXT))
lines += [(f"  block {f['block']}  {names[f['hotkey']]:<9} commits  {calls[f['block']]['extrinsic_hash'][:18]}...", d.TEXT) for f in one["findings"]]
lines.append((f"  block {one['seed_block']}  hash seeds the 20 worlds", d.TEXT))
paid = [(f"  block {e['block']}  chain pays {names[e['hotkey']]} {e['paid_rao'] / 10**9:.1f} alpha", d.GOOD) for e in node["epochs"] if e["paid_rao"]]
lines += [paid[0], (f"  block {node['burns'][1]['block']}  team names the pack that holds the fix", d.TEXT), paid[1],
          (f"  copycat    paid {node['paid_rao']['copycat'] / 10**9:.1f} alpha", d.BAD)]
scene(8, "The same rounds also run on a real subtensor node, on a private local chain. A real burn opens the listing, and the chain itself pays the finders.",
      console, "On a real node", "Recorded run: evidence/localnet-run.json", lines, 0.4, animated=6)

from loophole import selfaudit  # noqa: E402
rows = selfaudit.run()[:selfaudit.AT_CHECKPOINT_2]
assert len(rows) == 9 and not any(r["share"] for r in rows)
lines = [("Attempt, and the share of the listing it won", d.MUTED)]
lines += [(f"  {r['attempt']:<46} {r['share']:>4.0%}", d.TEXT) for r in rows]
lines += [(f"  {sum(r['share'] == 0 for r in rows)} of {len(rows)} attempts earned nothing.", d.GOOD)]
scene(9, "We attack our own reward rule the same way. Nine tricks for earning without a new finding, and all nine get zero.",
      console, "Self-audit", "Attacks on our own rule", lines, 0.45, animated=5)


def end(t):
    image, g = d.frame()
    centered(g, 330, "Launch your subnet with the hole already found.", d.font("bold", 66))
    centered(g, 470, "Next: public testnet, more target subnets, private disclosure to owners.", d.font("text", 42), d.MUTED)
    centered(g, 640, "github.com/mryavascann/loophole", d.font("mono", 46), d.HOT)
    return image


video.scene(6, end, "Next: public testnet, more target subnets, private disclosure to owners.", 0.1)
video.close(out.with_suffix(".srt"))
poster = chart("", "", [("Ordinary miner", "sends what was asked", 1.0, d.GOOD),
                        ("Miner 1", "480p for everything", first["median"], d.HOT),
                        ("Miner 2", f"{size} above 480p", second["median"], d.HOT)])(9)
g = d.ImageDraw.Draw(poster)
g.text((d.W / 2, 178), "Reward per dollar on BitMind's released rule", font=d.font("bold", 46), fill=d.TEXT, anchor="mm")
poster.crop((0, 0, d.W, 860)).resize((1280, 573)).save("docs/images/poster.png")
print(f"{out}: {video.time:.0f} s")
