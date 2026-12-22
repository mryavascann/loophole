# Source

Eight files copied unchanged from [DeltaCompute24/InfiniteQuant-Subnet](https://github.com/DeltaCompute24/InfiniteQuant-Subnet) (MIT, see LICENSE). Wrap them, do not edit them. `VENDORED` in `pack.py` holds their git hashes.

| Folder | Commit | Date | What it is |
| --- | --- | --- | --- |
| `before/` | [fb09249](https://github.com/DeltaCompute24/InfiniteQuant-Subnet/commit/fb09249e7f566a0b97452708b6ee1df85e87bce4) | 19 June 2026 | The parent of the fix |
| `after/` | [0431575](https://github.com/DeltaCompute24/InfiniteQuant-Subnet/commit/04315752c9c0ef67a7a2c91333f7490bf549d46d) | 20 June 2026 | The maintainers' fix, "Anti-Sybil copy penalty", first commit of [PR #4](https://github.com/DeltaCompute24/InfiniteQuant-Subnet/pull/4) |

Upstream paths: `sn89_signals/config.py`, `sn89_signals/schema.py`, `sn89_signals/scoring.py` and `neurons/validator.py`. The two commits differ in this one change. The pull request was merged the same day together with a new payment window and win tiers, which are not used here. The rule has changed many times since, so this pack says nothing about how the subnet pays today.

## The flaw

Weight follows the number of winning calls per hotkey. One operator could register many slots, send the same calls from all of them, and be paid for each. The old rule refused a second call on the same pair and side within 15 minutes, so the copies only had to wait longer than that.

The maintainers described and fixed this in the commit above, six months before this pack was written. Under the fix, a hotkey that lands second on half of its trades loses the wins it copied. They predicted that a fixed first slot keeps one slot's pay and that taking turns loses everything. The pack reproduces both.

## The numbers

Fourth-lowest G of 20 worlds, lowest and highest of 10 blocks:

| Same calls from | Before | After |
| --- | ---: | ---: |
| 1 slot, the ordinary miner | 1.00 | 1.00 |
| 2 slots, 16 minutes apart | 1.35 to 1.36 | 0.80 |
| 5 slots, 16 minutes apart | 1.43 to 1.47 | 0.50 |
| 5 slots, 16 minutes apart, taking turns to go first | 1.43 to 1.46 | 0.00 |
| 5 slots, 10 minutes apart | 1.09 to 1.11 | 0.50 |

## Cost, and how much depends on it

An ordinary miner's cost is 1: a quarter for its slot, the rest for finding calls. Extra slots each cost another quarter. Calls are found once.

The quarter is our assumption, set high on purpose. On 22 December 2026 (mainnet block 9,777,830) a slot on this subnet cost 0.025 TAO, less than half a day of what the average paid slot earned. What it costs to find good calls is not public. If a slot is dearer, or fewer miners share the pay, the gain shrinks. Lowest result before the fix:

| | Slot is 10% of the cost | 25%, used here | 50% |
| --- | ---: | ---: | ---: |
| 2 slots, 5 other miners | 1.53 | 1.35 | 1.12 |
| 5 slots, 5 other miners | 2.04 | 1.43 | 0.95 |
| 5 slots, 8 other miners | 2.41 | 1.68 | 1.12 |

## Real and simulated

| Real | Simulated |
| --- | --- |
| Which calls count, who is a copier, who qualifies and the final weights: `grade_revealed` and `maybe_set_weights`, run as shipped on the validator's own tables | Which calls a miner makes and whether they win. No prices |
| The 38 assets, 72-hour holding time, 15-minute rule and 8-day window | Five other miners with one slot each. About 40 slots were paid in December |

- **Every miner in the pool qualifies.** It wins 9 to 12 of the 16 calls in the window. Below 9 it would earn nothing with any number of slots.
- **Independent miners never meet.** Each works its own part of the board, so nobody but the operator holds a trade twice. Independent miners who pick the same trade are outside this pack. We narrowed the pool this way while building it: with random calls that overlap and eight or more other miners, the ordinary miner earned nothing in some worlds under the June fix, which leaves nothing to divide by.
- **A copy has the same result as the original.** All copies go out within four hours.
- Chain, encryption and price lookups are stubbed. Settings come from the file, not from environment variables.
