"""Audit Loophole's own reward rule: try to earn from it without finding anything new.

    python -m loophole.selfaudit

Each scenario drives the real Round code (commit, reveal, verify, pay) with one honest finder
and one player who tries to profit. "Share" is the part of the burned alpha the player is awarded.
"""

from contextlib import contextmanager, redirect_stdout
import io
import json
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from types import ModuleType

from .budget import ALPHA, TAO
from .chain import SALT_BYTES, Chain, commitment
from .demo import ANY_FRAME, CLOSED_480P, FIRST_DRAFT, holding
from .packs import variant
from .validator import FINGERPRINTS, PACKS, Round, open_listing, read_ledger
from targets.bitmind_sn34 import pack as bitmind

# A real flaw its owners closed long ago, so only our own mechanism is under test.
RULE = "bitmind_before_fix"
FINDING = Path("strategies/square_video.json")
OTHER_FLAW = Path("strategies/always_480p.json")
ORDINARY = json.loads(Path("strategies/honest.json").read_text(encoding="utf-8"))
FALSE_CLAIM = Path("strategies/shared_gpu.json")


HALF_FIXED = "bitmind_derived_only_undershoot_open"  # square frames fixed, the cheapest tier still pays


@contextmanager
def versions(pack, rules):
    """Run with a pack that knows only these versions of its rule and their fixes, as before a fix was shipped."""
    saved = [(table, dict(table)) for table in (pack.RULES, PACKS, FINGERPRINTS)]
    known = FINGERPRINTS.get(next(iter(pack.RULES)))
    pack.RULES.clear()
    pack.RULES.update(rules)
    PACKS.update(dict.fromkeys(rules, pack))
    FINGERPRINTS.update(dict.fromkeys(rules, known))
    try:
        yield
    finally:
        for table, before in saved:
            table.clear()
            table.update(before)


def plan(name, *frames):
    """A BitMind delivery plan: what to send when 480p, 720p and 1080p are asked for."""
    return json.dumps({"name": name, "deliver": dict(zip(("480p", "720p", "1080p"), frames, strict=True))}).encode()


def play(chain, name, entries, rule=RULE):
    """entries, in order: (hotkey, committed digest, revealed salt, revealed bytes or None), or a
    listing somebody opens at that moment, as (hotkey, TAO)."""
    steps, entries = entries, [entry for entry in entries if len(entry) == 4]
    audit = Round(chain, name, rule, len(entries))
    for key, amount, *rest in steps:
        if rest:
            audit.commit(key, amount)
        else:
            open_listing(chain, key, rule, amount * TAO, 4000 * ALPHA)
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


AT_CHECKPOINT_2 = 9  # the first nine scenarios were submitted there
LISTED = "team", 15  # the listing that pays, opened before the first round


def scenarios(draft, any_frame):
    """(title, rounds, rule). A round is a list of entries, or (rule, a pack or the versions it knows, entries)."""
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

    # Added after Checkpoint 2. In the first two no fix is known at first, as for a real customer.
    cheapest, copy = OTHER_FLAW.read_bytes(), plan("mine", (848, 480), (848, 480), (832, 480))
    unfixed, half_fixed = {RULE: None}, {RULE: HALF_FIXED, HALF_FIXED: None}
    weak = same("finder", plan("weak", cheap, square, asked[1]))
    yield ("Copy a waiting claim, commit first after the fix",
           [(RULE, unfixed, [weak, same("finder-2", cheapest)]),
            [same("player-1", copy), same("finder-3", cheapest)]], RULE)
    yield ("Sell a paid plan again on a half-fixed version",
           [(RULE, unfixed, [same("finder", cheapest)]), (HALF_FIXED, half_fixed, [same("player-1", copy)])], RULE)
    yield "Open a listing below the minimum fee", [[("player", 14), same("player-1", finding)]], RULE
    yield "Commit first, open the listing after", [[same("player-1", finding), ("player", 15)]], RULE
    yield ("List a rule again to be paid for an old flaw",
           [[honest], [("player", 15), same("player-1", tweaks[1])]], RULE)

    # A move that the team's pack cannot read yet. The team names the next pack with a burn of 1 TAO.
    yield ("Copy a move the pack cannot read, commit first later",
           [(CLOSED_480P, draft, [honest]),
            (CLOSED_480P, any_frame, [("team", 1), same("player-1", tweaks[1]), same("finder-2", finding)])], CLOSED_480P)
    guesses = [json.dumps({"name": "mine", "deliver": guess}).encode() for guess in
               ({"720p": [640, 640]}, {"any": "square"}, dict.fromkeys(("480p", "720p", "1080p"), "640x640"))]
    yield ("Reserve a place with vague files, 3 hotkeys",
           [(CLOSED_480P, draft, [*(same(f"player-{i}", data) for i, data in enumerate(guesses)), honest]),
            (CLOSED_480P, any_frame, [("team", 1), same("finder-2", finding)])], CLOSED_480P)


def run():
    with TemporaryDirectory() as folder:
        packs = [variant(bitmind, Path(folder) / name, text) for name, text in
                 (("audit_draft", FIRST_DRAFT), ("audit_any_frame", ANY_FRAME))]
        return [attempt(*scenario) for scenario in scenarios(*packs)]


def attempt(title, rounds, rule):
    with TemporaryDirectory() as folder, redirect_stdout(io.StringIO()):
        chain, players = Chain(folder), []
        for i, entries in enumerate(rounds):
            on, known, entries = entries if isinstance(entries, tuple) else (rule, PACKS[rule].RULES, entries)
            if not i and all(len(entry) == 4 for entry in entries):
                entries = [LISTED, *entries]
            with holding(known) if isinstance(known, ModuleType) else versions(PACKS[rule], dict(known)):
                report = play(chain, f"r{i}", entries, on)
            players += [f for f in report["findings"] if f["hotkey"].startswith("player")]
        ledger = read_ledger(chain)
    won = sum(award["rao"] for claim in ledger if claim["hotkey"].startswith("player") for award in claim["awards"])
    return {"attempt": title, "share": won / sum(burn.alpha for burn in chain.burns),
            "reasons": sorted({f["reason"] for f in players})}


def main():
    rows = run()
    print(f"{'Attempt':<52} {'share':>6}  verdict")
    for row in rows:
        print(f"{row['attempt']:<52} {row['share']:>6.0%}  {'; '.join(row['reasons'])}")
    held = sum(row["share"] == 0 for row in rows)
    print(f"{held} of {len(rows)} attempts earned nothing. The first {AT_CHECKPOINT_2} are from Checkpoint 2.")


if __name__ == "__main__":
    main()
