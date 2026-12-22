# Source

Four files copied unchanged from [BitMind-AI/bitmind-subnet](https://github.com/BitMind-AI/bitmind-subnet) (MIT, see LICENSE), folder `gas/evaluation/`. Wrap them, do not edit them. The tests check their hashes.

| Folder | Commit | Date | What it is |
| --- | --- | --- | --- |
| `before/` | [cbc916c](https://github.com/BitMind-AI/bitmind-subnet/commit/cbc916c0b1e41b213bab599c7a7676ed75e74e1f) | 21 July 2026 | Resolution-tier rewards at the release tag [v4.9.4](https://github.com/BitMind-AI/bitmind-subnet/releases/tag/v4.9.4) |
| `after/` | [53a3a68](https://github.com/BitMind-AI/bitmind-subnet/commit/53a3a68646e0ec01dfcfa28f08f23e36a66ef239) | 23 July 2026 | The maintainers' fix, [PR #420](https://github.com/BitMind-AI/bitmind-subnet/pull/420) |

The BitMind team found, fixed and explained these flaws in public, five months before this repository existed. Their [commit message](https://github.com/BitMind-AI/bitmind-subnet/commit/922689a052c476fdce6d6821acea016431e04d1c) is the reference answer we test against. It is used here because it is closed and well documented.

## Two flaws, one commit

| Flaw | Before | After |
| --- | --- | --- |
| Square frame priced as a higher tier | The tier follows the shorter side, so 640x640 counts as 720p | The tier follows the pixel count |
| Cheapest tier pays best | A video below the requested tier earns its own tier's reward in full | It earns 0.6 of that for each tier missed |

The same commit also changed Veo prices, signature checks and the image/video split. None of that is measured here.

## Baseline and cost

The baseline miner delivers what each challenge requests: 854x480, 1280x720 or 1920x1080. A strategy chooses the frame it sends for each of the three requests. It answers every challenge, so declining expensive requests is outside this target.

The cost comes from BitMind's own `rewards.py`. Its price table holds provider quotes for Seedance 2.0: $0.10, $0.40 and $0.48 per second at 480p, 720p and 1080p. The maintainers write that providers bill these tiers by pixel count. So a frame is billed at the smallest tier whose 16:9 frame has at least as many pixels. Anything in between is rounded up, which can only make a claim look worse.

## Derived rules, not BitMind's

`pack.py` combines BitMind's functions into two more versions of the rule, each with one flaw left open. BitMind never shipped them.

| Rule | Tier of a frame | Reward |
| --- | --- | --- |
| `bitmind_derived_only_shape_open` | `tier_from_resolution` from `before/` | `after/rewards.py` |
| `bitmind_derived_only_undershoot_open` | `after/resolution_tiers.py` | `before/rewards.py` |

## Measurements

Median G over 200 random blocks, with the lowest and highest block in brackets. A claim is paid if the fourth-lowest of its 20 worlds reaches 1.2. On the released rule all three plans did that on every block. After the fix none did on any block.

| Plan | Released rule | Fourth-lowest world | BitMind's fix |
| --- | ---: | ---: | ---: |
| 480p for everything | 1.98 [1.95, 2.02] | 1.93 [1.87, 1.98] | 1.16 [1.11, 1.19] |
| 640x640 for 720p requests, the rest as asked | 1.48 [1.38, 1.62] | 1.34 [1.23, 1.47] | 1.04 [1.02, 1.05] |
| 640x640 for everything, both flaws | 3.57 [3.41, 3.72] | 3.36 [3.02, 3.57] | 1.16 [1.11, 1.19] |

After the fix, 480p for everything still earns about 1.16 per dollar under this cost model. BitMind's stated goal was that honouring the request earns the most per challenge, and it does.
