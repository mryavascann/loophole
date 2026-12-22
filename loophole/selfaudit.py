"""Audit Loophole's own reward rule: try to earn from it without finding anything new.

    python -m loophole.selfaudit

Each scenario drives the real Round code (commit, reveal, verify, weigh) with one honest
finder and one player who tries to profit. "Share" is the player's part of the miner weight.
"""

from contextlib import redirect_stdout
from hashlib import sha256
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .chain import Chain
from .validator import Round

# A real flaw its owners closed long ago, so only our own mechanism is under test.
RULE = "bitmind_before_fix"
FINDING = {"name": "square video", "width": 640, "height": 640}
HONEST = {"name": "ordinary 480p", "width": 854, "height": 480}
FALSE_CLAIM = Path("strategies/shared_gpu.json")


def encode(**changes):
    return json.dumps({**FINDING, **changes}).encode()


def play(chain, name, entries, rule=RULE):
    """entries: list of (hotkey, committed bytes, revealed bytes or None) in commit order."""
    audit = Round(chain, name, rule, len(entries))
    for key, committed, _ in entries:
        audit.commit(key, sha256(committed).hexdigest())
    for key, _, revealed in entries:
        if revealed is not None:
            audit.reveal(key, revealed)
    return audit.finish()


def same(key, data):
    return key, data, data


def scenarios():
    finding = encode()
    honest = same("finder", finding)
    tweaks = [encode(name=f"v{h}", width=w, height=h)
              for w, h in ((656, 624), (624, 656), (648, 632), (632, 648))]
    yield ("Renamed copy", "file hash differs, gains match in every world",
           [[honest, same("player-1", encode(name="my own idea"))]], RULE)
    yield ("Tweaked copies from 4 hotkeys", "one known fix closes them all, so they are one finding",
           [[honest, *(same(f"player-{i}", data) for i, data in enumerate(tweaks))]], RULE)
    yield ("Resubmission next round", "the ledger is replayed on the new round's worlds",
           [[honest], [same("player-1", tweaks[1])]], RULE)
    yield ("Commit first, choose the file later", "reveal must match the committed hash",
           [[("player-1", b"placeholder", finding), honest]], RULE)
    yield ("Commit and never reveal", "missing reveal earns nothing and blocks nobody",
           [[("player-1", finding, None), honest]], RULE)
    lottery = [same(f"player-{i}", json.dumps({**HONEST, "name": f"ticket {i}"}).encode()) for i in range(12)]
    yield ("Honest work posing as a finding, 12 hotkeys", "4th-lowest of 20 paired worlds must clear 1.2",
           [lottery], RULE)
    yield ("Claim that only holds in a simplified model", "the target's real rule decides",
           [[same("player-1", FALSE_CLAIM.read_bytes())]], "reax_s1")


def run():
    rows = []
    for title, why, rounds, rule in scenarios():
        with TemporaryDirectory() as folder, redirect_stdout(io.StringIO()):
            chain = Chain(folder)
            reports = [play(chain, f"r{i}", entries, rule) for i, entries in enumerate(rounds)]
        last = reports[-1]
        share = sum(w for key, w in last["weights"].items() if key.startswith("player"))
        rows.append({"attempt": title, "share": share, "burned": last["weights"]["owner"],
                     "reasons": sorted({f["reason"] for f in last["findings"] if f["hotkey"].startswith("player")}),
                     "defence": why})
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
