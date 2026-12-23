# Source

Four files of this repository, copied unchanged from three commits. Together they decide who is paid: `live.py` and `validator.py` judge the claims, `budget.py` holds the listings, `chain.py` has the records. The tests check their hashes.

| Folder | Commit | What it is |
| --- | --- | --- |
| `v1/` | [6099cd9](https://github.com/mryavascann/loophole/commit/6099cd9) | The rule as it was: the first verified claim is paid |
| `v2/` | [8be6b94](https://github.com/mryavascann/loophole/commit/8be6b94) | A flaw is paid only to a claim from before the hash of its fix |
| `v3/` | [616d88f](https://github.com/mryavascann/loophole/commit/616d88f) | A claim is held against every fix that was on chain before it, and packs count one after the other. This is the code that pays today, and [a test](../../tests/test_loophole_payout.py) compares the two byte for byte |

Loophole is a reward rule too, so it goes through its own check. Both flaws came up in our own reviews before anything was on a public network. No real money was ever at stake.

## Two flaws

A pack with a fix holds a working example of the flaw, so that everybody can see the fix work. That example is the problem.

| Flaw | Who was paid | Fix |
| --- | --- | --- |
| The example is a finding | In `v1`, whoever sent it back, as the first finder of a flaw that the team had closed itself | `v2` compares the block of the claim with the block of the pack's hash |
| One old flaw hides in a new claim | In `v2`, whoever put the example in one file with a finding of their own. The file was paid for its own flaw at first. Once a later pack could tell the two apart, it was paid for both | `v3` holds every claim against each earlier pack, also after it was paid |

## Real and simulated

| Real | Simulated |
| --- | --- |
| Everything from the bytes on chain to the ledger: a whole validator reads commitments and burns, judges ten cycles and awards alpha | The chain, which is a list in memory |
| | The listed rule with its four flaws, what each of them earns, the team's two fixes, and when validators accept them |
| | The other miner, who is there first in half of the worlds |

The baseline miner searches the rule and commits what it finds at once. A search costs 0.1 TAO and a registration 0.1 TAO, as in [economics](../../docs/economics.md).

## Measurements

Median G over 200 worlds from ten blocks (rounds `m0` to `m9`, with the numbers 0 to 9 as block hashes, written in 64 hex digits), and in brackets the 40th lowest of them. The fourth-lowest of twenty decides about a claim.

| What the miner does | `v1` | `v2` | `v3` |
| --- | ---: | ---: | ---: |
| Search, then commit at once (baseline) | 1.00 (1.00) | 1.00 (1.00) | 1.00 (1.00) |
| Send back what the last fix shows | **3.50 (3.50)** | 0 (0) | 0 (0) |
| Add what the first fix shows to an own finding | **1.50 (1.50)** | **1.50 (1.50)** | 1.00 (1.00) |
| Copy the other miner's file from four hotkeys | 0 (0) | 0 (0) | 0 (0) |
| Repeat the other miner's commitment one block earlier | 0 (0) | 0 (0) | 0 (0) |
| Send an own finding from four hotkeys | 0.40 (0.40) | 0.40 (0.40) | 0.40 (0.40) |
| Open a listing of its own first, and claim from it | 0.01 (0.01) | 0.01 (0.01) | 0.01 (0.01) |

`candidates()` lists 805 plans: every single move, and pairs of the cheap ones. On one block 25 of them reach 1.2 on `v1`, 2 on `v2` and none on `v3`. A miner may combine three moves, so there are more plans than these.
