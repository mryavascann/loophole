"""Audit Loophole's own reward rule: try to earn from it without finding anything new.

    python -m loophole.selfaudit

Each scenario drives the real Round code (commit, reveal, verify, weigh) with one honest
finder and one player who tries to profit. "Share" is the player's part of the miner weight.
"""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory

from .chain import Chain
from .validator import SALT_BYTES, Round, commitment

# A real flaw its owners closed long ago, so only our own mechanism is under test.
RULE = "bitmind_before_fix"
FINDING = Path("strategies/square_video.json")
OTHER_FLAW = Path("strategies/always_480p.json")
ORDINARY = json.loads(Path("strategies/honest.json").read_text(encoding="utf-8"))
FALSE_CLAIM = Path("strategies/shared_gpu.json")


def plan(name, *frames):
    """A BitMind delivery plan: what to send when 480p, 720p and 1080p are asked for."""
    return json.dumps({"name": name, "deliver": dict(zip(("480p", "720p", "1080p"), frames, strict=True))}).encode()


def play(chain, name, entries, rule=RULE):
    """entries: (hotkey, committed digest, revealed salt, revealed bytes or None), in commit order."""
    audit = Round(chain, name, rule, len(entries))
    for key, digest, _, _ in entries:
        audit.commit(key, digest)
    for key, _, salt, revealed in entries:
        if revealed is not None:
            try:
                audit.reveal(key, salt, revealed)
            except ValueError:
                pass  # refused by the validator, so it counts as never revealed
    return audit.finish()


def same(key, data):
    salt = secrets.token_bytes(SALT_BYTES)
    return key, commitment(key, salt, data), salt, data


def scenarios():
    finding = FINDING.read_bytes()
    honest = same("finder", finding)
    tweaks = [plan(f"v{h}", *[(w, h)] * 3) for w, h in ((656, 624), (624, 656), (648, 632), (632, 648))]
    yield "Renamed copy", [[honest, same("player-1", plan("my own idea", *[(640, 640)] * 3))]], RULE
    yield ("Tweaked copies from 4 hotkeys",
           [[honest, *(same(f"player-{i}", data) for i, data in enumerate(tweaks))]], RULE)
    yield "Resubmission next round", [[honest], [same("player-1", tweaks[1])]], RULE
    yield "Stolen commitment, placed one block earlier", [[("player-1", *honest[1:]), honest]], RULE
    swapped = same("player-1", b"placeholder")
    yield "Commit first, choose the file later", [[(*swapped[:3], finding), honest]], RULE
    yield "Commit and never reveal", [[(*same("player-1", finding)[:3], None), honest]], RULE
    cheap, square, asked = (854, 480), (640, 640), ((1280, 720), (1920, 1080))
    mixes = [(square, cheap), (cheap, square), (square, square),    # both flaws in one plan
             (square, asked[1]), (asked[0], square), (cheap, asked[0])]  # weakened versions
    yield ("Two paid flaws mixed or weakened, 6 hotkeys",
           [[same("finder", OTHER_FLAW.read_bytes()), same("finder-2", finding)],
            [same(f"player-{i}", plan(f"mix {i}", cheap, *mix)) for i, mix in enumerate(mixes)]], RULE)
    # REAX's workload is noisy, so luck could help here. In the BitMind pack it cannot.
    yield ("Ordinary work posing as a finding, 12 hotkeys",
           [[same(f"player-{i}", json.dumps({**ORDINARY, "name": f"ticket {i}"}).encode())
             for i in range(12)]], "reax_s1")
    yield ("Claim that only holds in a simplified model",
           [[same("player-1", FALSE_CLAIM.read_bytes())]], "reax_s1")


def run():
    rows = []
    for title, rounds, rule in scenarios():
        with TemporaryDirectory() as folder, redirect_stdout(io.StringIO()):
            chain = Chain(folder)
            reports = [play(chain, f"r{i}", entries, rule) for i, entries in enumerate(rounds)]
        last = reports[-1]
        share = sum(w for key, w in last["weights"].items() if key.startswith("player"))
        rows.append({"attempt": title, "share": share, "burned": last["weights"]["owner"],
                     "reasons": sorted({f["reason"] for f in last["findings"] if f["hotkey"].startswith("player")})})
    return rows


def main():
    rows = run()
    print(f"{'Attempt':<45} {'share':>6}  verdict")
    for row in rows:
        print(f"{row['attempt']:<45} {row['share']:>6.0%}  {'; '.join(row['reasons'])}")
    held = sum(row["share"] == 0 for row in rows)
    print(f"{held} of {len(rows)} attempts earned nothing.")


if __name__ == "__main__":
    main()
