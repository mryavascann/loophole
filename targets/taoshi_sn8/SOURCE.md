# Source

Twelve files copied unchanged from [taoshidev/vanta-network](https://github.com/taoshidev/vanta-network), the Proprietary Trading Network on SN8 (MIT, see LICENSE). Wrap them, do not edit them. The tests check their hashes.

| Folder | Commit | Date | What it is |
| --- | --- | --- | --- |
| `before/` | [9e5a4af](https://github.com/taoshidev/vanta-network/commit/9e5a4af9d9908cbdaeb1366ca27651170fb47ca8) | 4 April 2024 | The last commit before the fix |
| `after/` | [6a88e8c](https://github.com/taoshidev/vanta-network/commit/6a88e8ca502eaf6cf6ff59a75d4fa79bd3dbe4dc) | 5 April 2024 | The maintainers' fix, "Patch fee loophole", merged as [PR #94](https://github.com/taoshidev/vanta-network/pull/94) |

Upstream paths: `vali_config.py`, `time_util/time_util.py`, and under `vali_objects/`: `position.py`, `enums/order_type_enum.py`, `vali_dataclasses/order.py`, `vali_dataclasses/signal.py`. The fix is in `position.py`. Four of the six files are the same in both commits.

## The flaw

A position is charged a fee in proportion to its leverage, 0.2% at 1x for BTC. Before the fix, the leverage used was the last one held before the close. A miner could trade at 1x, cut the position to 0.001x a minute before closing, and pay a thousandth of the fee. The fix charges the highest leverage the position ever had.

The maintainers found it, named it and fixed it in the commit above, more than two years before this repository existed. It is used here because it is closed.

## The numbers

| | Before | After |
| --- | ---: | ---: |
| Ordinary miner: open 1x, hold, close | 1.00 | 1.00 |
| Trim to 0.001x one minute before the close, fourth-lowest of 20 worlds, five seeds | 1.44 to 1.50 | 0.98 to 0.99 |

A strategy is up to six orders. Each picks a minute out of 240 and a leverage from 0.001x to 1x in steps of 0.001x. That is 2.48 × 10^29 strategies (`SPACE` in `pack.py`). Checking one on 20 worlds takes about 0.1 s.

`python -m scripts.search_curve taoshi_before_fix`, 10 seeds per row. Each search uses its own worlds, and its best strategy is then scored on worlds it never saw. The table shows the median of the fourth-lowest G, and how many seeds reach 1.2:

| Tries | Random picks | | Reference search | |
| ---: | ---: | ---: | ---: | ---: |
| 10 | 0.54 | 0 of 10 | 0.50 | 0 of 10 |
| 30 | 0.90 | 0 of 10 | 0.97 | 1 of 10 |
| 100 | 0.90 | 0 of 10 | 1.38 | 7 of 10 |
| 300 | 0.96 | 0 of 10 | 1.46 | 10 of 10 |
| 1000 | 1.10 | 2 of 10 | 1.46 | 10 of 10 |

The same runs on `taoshi_after_fix` never reach 1.2. With 1000 tries the best of 10 seeds is 1.00, the ordinary miner.

## Real and simulated

| Real | Simulated |
| --- | --- |
| How orders become a position, its return and its fee: upstream code, run as shipped | Prices: a random walk, one step a minute |
| BTC's fee, the 0.001x smallest order and the one-minute gap between orders, all from upstream | The miner's skill: the signal is right by 0.6% per trade on average, with a spread of 0.4% |
| Compounding of closed positions, the same product upstream takes in `get_return_per_closed_position` | 30 trades of four hours in each world |

- **Reward** is profit after fees. Upstream then turned returns into weights together with risk measures and a time decay. That step is not run.
- **Cost** is capital: both miners hold at most 1x for the same four hours. The strategy may hold less, never more.
- **G depends on the assumed skill.** It is about `edge / (edge - 0.2%)`, because the fee saved is fixed and the profit is not. At 0.6% per trade that is 1.5. It stays above 1.2 as long as the average trade moves less than about 1.2%.
- `bittensor` logging is silenced. `pydantic` is replaced by a plain attribute holder so the pack needs no installs, and `Strategy` enforces the same limits on orders. Two of the maintainers' own test values are reproduced in `tests/test_taoshi.py`.
