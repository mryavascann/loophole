"""Audit Loophole's own reward rule: try to earn from it without finding anything new.

    python -m loophole.selfaudit

Each scenario drives the real Round code (commit, reveal, verify, pay) with one honest finder
and one player who tries to profit. "Share" is the part of the burned alpha the player is awarded.
"""

from contextlib import nullcontext, redirect_stdout
import io
import json
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory

from .budget import ALPHA, TAO
from .chain import SALT_BYTES, Chain, commitment
from .demo import ANY_FRAME, CLOSED_480P, FIRST_DRAFT, FIXED, WITH_FIX as SQUARE_FIXED, holding
from .packs import UNKNOWN, no_fix, variant
from .validator import Round, open_listing, read_ledger
from targets.bitmind_sn34 import pack as bitmind

# A real flaw its owners closed long ago, so only our own mechanism is under test.
RULE = "bitmind_before_fix"
FINDING = Path("strategies/square_video.json")
OTHER_FLAW = Path("strategies/always_480p.json")
ORDINARY = json.loads(Path("strategies/honest.json").read_text(encoding="utf-8"))
FALSE_CLAIM = Path("strategies/shared_gpu.json")


HALF_FIXED = "bitmind_derived_only_undershoot_open"  # square frames fixed, the cheapest tier still pays
# What the team knows about its rule at first, after half a fix, and after the whole one. The rule files are the same.
UNFIXED = no_fix(RULE)
HALF = f"RULES, FLAWS = {{{RULE!r}: {HALF_FIXED!r}, {HALF_FIXED!r}: None}}, {{}}\nEXAMPLES = {{{RULE!r}: [EXAMPLES[{RULE!r}][1]]}}\n"
WITH_FIX = "# Both flaws have a fix now.\n"
IN_TWO_STEPS = f'''
RULES = {{{RULE!r}: {HALF_FIXED!r}, {HALF_FIXED!r}: {FIXED!r}, {FIXED!r}: None}}
FLAWS = {{{HALF_FIXED!r}: {{"cheapest tier pays best": {HALF_FIXED!r}}}}}
EXAMPLES = {{{RULE!r}: [EXAMPLES[{RULE!r}][1]]}}
'''
WAITS, ANSWERED = "recorded, waits for the fix", "judged again with the fix: nothing new in it"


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


def scenarios(unfixed, half_fixed, with_fix, in_two_steps, draft, any_frame, square_fixed):
    """(title, rounds). A round is a list of entries on the unfixed rule, or (rule, its pack, entries).
    The team names its next pack with a burn of 1 TAO."""
    # The team names its fix, and the round after that pays the claims that waited for it.
    def then(pack, rule=RULE):
        return [(rule, pack, [("team", 1)]), (rule, pack, [])]

    fixed = then(with_fix)
    finding = FINDING.read_bytes()
    honest = same("finder", finding)
    tweaks = [plan(f"v{h}", *[(w, h)] * 3) for w, h in ((656, 624), (624, 656), (648, 632), (632, 648))]
    yield "Renamed copy", [[honest, same("player-1", plan("my own idea", *[(640, 640)] * 3))], *fixed]
    yield ("Tweaked copies from 4 hotkeys",
           [[honest, *(same(f"player-{i}", data) for i, data in enumerate(tweaks))], *fixed])
    yield "Resubmission next round", [[honest], [same("player-1", tweaks[1])], *fixed]
    yield "Stolen commitment, placed one block earlier", [[("player-1", *honest[1:]), honest]]
    swapped = same("player-1", b"placeholder")
    yield "Commit first, choose the file later", [[(*swapped[:3], finding), honest]]
    yield "Commit and never reveal", [[(*same("player-1", finding)[:3], None), honest]]
    cheap, square, asked = (854, 480), (640, 640), ((1280, 720), (1920, 1080))
    mixes = [(square, cheap), (cheap, square), (square, square),    # both flaws in one plan
             (square, asked[1]), (asked[0], square), (cheap, asked[0])]  # weakened versions
    yield ("Two paid flaws mixed or weakened, 6 hotkeys",
           [[same("finder", OTHER_FLAW.read_bytes()), same("finder-2", finding),
             *(same(f"player-{i}", plan(f"mix {i}", cheap, *mix)) for i, mix in enumerate(mixes))], *fixed])
    # REAX's workload is noisy, so luck could help here. In the BitMind pack it cannot.
    yield ("Ordinary work posing as a finding, 12 hotkeys",
           [("reax_s1", None, [same(f"player-{i}", json.dumps({**ORDINARY, "name": f"ticket {i}"}).encode())
                               for i in range(12)])])
    yield ("Claim that only holds in a simplified model",
           [("reax_s1", None, [same("player-1", FALSE_CLAIM.read_bytes())])])

    # Added after Checkpoint 2.
    cheapest, copy = OTHER_FLAW.read_bytes(), plan("mine", (848, 480), (848, 480), (832, 480))
    weak = same("finder", plan("weak", cheap, square, asked[1]))
    yield ("Copy a waiting claim, commit first after the fix",
           [[weak, same("finder-2", cheapest)],
            (RULE, with_fix, [("team", 1), same("player-1", copy), same("finder-3", cheapest)])])
    yield ("Read the fix, then send the flaw it closes",
           [[honest], (RULE, with_fix, [("team", 1), same("player-1", cheapest)])])
    yield ("Sell a paid plan again on a half-fixed version",
           [[same("finder", cheapest)], (RULE, half_fixed, [("team", 1)]), (HALF_FIXED, half_fixed, [same("player-1", copy)]),
            *then(in_two_steps)])
    yield "Open a listing below the minimum fee", [(RULE, unfixed, [("player", 14), same("player-1", finding)])]
    yield "Commit first, open the listing after", [(RULE, unfixed, [same("player-1", finding), ("player", 15)])]
    yield ("List a rule again to be paid for an old flaw",
           [[honest], [("player", 15), same("player-1", tweaks[1])], *fixed])

    # A move that the team's pack cannot read yet.
    yield ("Copy a move the pack cannot read, commit first later",
           [(CLOSED_480P, draft, [honest]),
            (CLOSED_480P, any_frame, [("team", 1), same("player-1", tweaks[1]), same("finder-2", finding)]),
            *then(square_fixed, CLOSED_480P)])
    guesses = [json.dumps({"name": "mine", "deliver": guess}).encode() for guess in
               ({"720p": [640, 640]}, {"any": "square"}, dict.fromkeys(("480p", "720p", "1080p"), "640x640"))]
    yield ("Reserve a place with vague files, 3 hotkeys",
           [(CLOSED_480P, draft, [*(same(f"player-{i}", data) for i, data in enumerate(guesses)), honest]),
            (CLOSED_480P, any_frame, [("team", 1), same("finder-2", finding)])])


def run():
    with TemporaryDirectory() as folder:
        packs = [variant(bitmind, Path(folder) / name, text) for name, text in
                 (("audit_unfixed", UNFIXED), ("audit_half_fixed", HALF), ("audit_with_fix", WITH_FIX),
                  ("audit_in_two_steps", IN_TWO_STEPS), ("audit_draft", FIRST_DRAFT), ("audit_any_frame", ANY_FRAME),
                  ("audit_square_fixed", SQUARE_FIXED))]
        return [attempt(title, [entries if isinstance(entries, tuple) else (RULE, packs[0], entries) for entries in rounds])
                for title, rounds in scenarios(*packs)]


def attempt(title, rounds):
    with TemporaryDirectory() as folder, redirect_stdout(io.StringIO()):
        chain, players = Chain(folder), []
        for i, (rule, pack, entries) in enumerate(rounds):
            if not i and all(len(entry) == 4 for entry in entries):
                entries = [LISTED, *entries]
            with holding(pack) if pack else nullcontext():
                report = play(chain, f"r{i}", entries, rule)
            players += [f for f in report["findings"] if f["hotkey"].startswith("player")]
        ledger = read_ledger(chain)
    # A claim that waited gets its answer with the fix. The ledger has it, the report of its own round does not.
    answered = {claim["hotkey"] for claim in ledger if not claim["holds"] and UNKNOWN not in dict(claim["shows"]).values()}
    reasons = {ANSWERED if f["reason"] == WAITS and f["hotkey"] in answered else f["reason"] for f in players}
    won = sum(award["rao"] for claim in ledger if claim["hotkey"].startswith("player") for award in claim["awards"])
    return {"attempt": title, "share": won / sum(burn.alpha for burn in chain.burns), "reasons": sorted(reasons),
            "findings_paid": sum(len(claim["awards"]) for claim in ledger)}


def main():
    rows = run()
    print(f"{'Attempt':<52} {'share':>6}  verdict")
    for row in rows:
        print(f"{row['attempt']:<52} {row['share']:>6.0%}  {'; '.join(row['reasons'])}")
    held = sum(row["share"] == 0 for row in rows)
    print(f"{held} of {len(rows)} attempts earned nothing. The first {AT_CHECKPOINT_2} are from Checkpoint 2.")


if __name__ == "__main__":
    main()
