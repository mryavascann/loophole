<h1><img src="docs/images/mark.svg" width="34" alt=""> Loophole</h1>

**Find the hole in your subnet's reward rule before miners do.**

Loophole is a Bittensor subnet where miners race to break other subnets' reward rules. Validators replay every claim on the target's own scoring code and pay only the first one that really earns more than honest work.

[![Watch the 80-second demo](docs/images/poster.png)](media/loophole-cp2.mp4)

## See it work

Python 3.13, nothing to install:

```console
git clone https://github.com/mryavascann/loophole
cd loophole
python -m loophole.demo
```

In July 2026 BitMind (SN34) released new video rewards. Within two days its top two miner groups were sending only square video, which cost as much as 480p but was paid as 720p. The team [found it, fixed it and explained it in public](https://github.com/BitMind-AI/bitmind-subnet/commit/922689a052c476fdce6d6821acea016431e04d1c).

The demo hands our reference miner that same released rule. It may choose the shape of the frame, and nobody tells it which shape pays:

| Round | What happens | G | Paid |
| --- | --- | ---: | --- |
| Search | Miner tries 51 frame shapes at equal cost and picks a near-square one | 1.80 | |
| 1 | Validator replays it on the released BitMind code | **1.80** | Finder 100% |
| 1 | A copycat commits a tweaked version one block later | 1.80 | 0 |
| 2 | Same strategy on the code BitMind shipped as the fix | **1.00** | 0, closed |
| 3 | The finder tries to be paid twice | 1.80 | 0, in the ledger |
| 4 | A false claim: share one GPU between three REAX (SN92) identities | **0.90** | 0, rejected |

**G** is reward per unit of cost compared with an honest miner. Honest work is 1. Round 4 matters as much as round 1: a simplified model of REAX says 2.70, its real per-identity speed check says 0.90, so nobody gets paid for a problem REAX does not have.

## How a round works

```mermaid
flowchart LR
    T[Target pack<br/>real scoring code] --> M[Miners search<br/>off-chain]
    M -->|1 commit hash| C[(Chain)]
    C -->|2 window closes,<br/>new block hash| W[20 seeded worlds]
    M -->|3 reveal strategy| V[Validator]
    W --> V
    T --> V
    V -->|4 replay next to<br/>an honest twin| D{G at least 1.2 in<br/>17 of 20 worlds?}
    D -->|yes, and new| P[Finder earns weight]
    D -->|no, or already known| B[Share is burned]
    P -->|5 set weights| C
    B -->|5 set weights| C
```

- **Strategies are data, not code.** A validator never executes anything a miner wrote.
- **The test worlds do not exist until commitments close.** They come from a later block's hash.
- **One root cause is paid once.** If a known fix closes a submission, tweaking its parameters does not make it new.
- **An empty round pays nobody.** The share goes to the owner UID, where Bittensor burns it.

## We attack our own rule too

```console
python -m loophole.selfaudit
```

Seven ways to earn from Loophole without finding anything new: renamed copies, tweaked copies from four hotkeys, resubmission, a late file swap, silent commits, honest work posing as a finding, and claims that hold only in a simplified model. All seven earn 0, and the tests fail if one ever does not. The [threat model](docs/incentive-design.md) also lists what is still open.

## Run your own search

```console
python -m loophole.search bitmind_before_fix --out runs/found.json
python -m loophole.search bitmind_after_fix
python -m unittest
```

The first command writes the best strategy it finds. The second finds nothing. To beat the reference miner, write a better search: that is the job this subnet pays for.

<!-- LOCALNET -->

## What is real and what is simulated

| Real | Simulated |
| --- | --- |
| BitMind's reward files before and after the fix, and REAX's scoring and capacity files, byte for byte ([BitMind source](targets/bitmind_sn34/SOURCE.md), [REAX source](targets/reax_s1/upstream/SOURCE.md)) | The work itself: which challenges arrive, how fast a GPU answers, that every video passes verification |
| The search, commit and reveal, hash checks, replay, duplicate detection, ledger and weights | In `loophole.demo`, the chain and block hashes |
| BitMind's published challenge mix and price table | Prices are fixed at the values in the file, live price lookups are off |

The BitMind baseline is a miner that sends ordinary 16:9 480p to every challenge, which the release allowed. G covers the video part of the reward for one model, Seedance 2.0.

## More

- [Incentive design and threat model](docs/incentive-design.md)
- [How we got here](docs/how-we-got-here.md): 147 idea cards, what we threw away, and the finding we had to take back
- [Roadmap to the final submission](docs/roadmap.md)

Built for Track 1, Build a Subnet, of the 2026 Bittensor Global Hackathon. MIT licensed. Vendored target code keeps its own MIT license.
