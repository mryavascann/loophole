"""Print every pack's hash and a hash of its exact scores, to compare machines.

    python scripts/digits.py | diff --strip-trailing-cr evidence/digits.txt -

CI runs this on Linux and Windows. Two validators only agree if every digit agrees.
"""

from hashlib import sha256
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from loophole.validator import FINGERPRINTS, PACKS  # noqa: E402

print("rule  pack_sha256  scores_sha256  fourth-lowest G of each example")
for rule, pack in sorted(PACKS.items()):
    runner = pack.Runner("digits", "0" * 64, rule)
    examples = [strategy for group in pack.EXAMPLES.values() for strategy in group]
    gains = [list(runner.evaluate(strategy).gains) for strategy in (pack.HONEST, *examples)]
    scores = sha256(repr([list(map(float.hex, map(float, row))) for row in gains]).encode()).hexdigest()
    print(rule, FINGERPRINTS[rule], scores, *(f"{sorted(row)[3]:.4f}" for row in gains[1:]))
