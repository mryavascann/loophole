<h1><img src="docs/images/mark.svg" width="34" alt=""> Loophole</h1>

**Find the hole in your subnet's reward rule before miners do.**

You bring the reward rule. Miners on the Loophole subnet race to break it, and validators replay every claim on your own scoring code. You get the exact strategy that beats ordinary work, how much it earns, and a re-run that shows whether your fix closes it.

[![Watch the 86-second demo](docs/images/poster.png)](https://mryavascann.github.io/loophole/)

## See it work

Python 3.13, nothing to install:

```console
git clone https://github.com/mryavascann/loophole
cd loophole
python -m loophole.demo
```

**A real case.** In July 2026 BitMind (SN34) released new video rewards that read the resolution from the frame's shorter side. A 640x640 video has the pixels and the cost of 480p, but its shorter side counted as 720p. Within two days the top two miner groups were sending only square video. The team [found it, fixed it and explained it in public](https://github.com/BitMind-AI/bitmind-subnet/commit/922689a052c476fdce6d6821acea016431e04d1c).

The demo gives our own example miner that same released rule. It may choose the shape of the frame, and nobody tells it which shape pays.

**G** is reward per unit of cost, compared with a miner that sends ordinary 480p video for the same money. That miner is 1, and a claim is paid only from 1.2 up. Every run uses fresh random blocks, so the second decimal moves a little.

| Step | What happens | G | Paid |
| --- | --- | ---: | --- |
| Search | Miner tries 51 frame shapes at equal cost and picks 656x624, almost square | 1.8 | not yet |
| Round 1 | Validator replays the claim on the released BitMind code | **1.8** | 100% to the finder |
| | A copycat commits a tweaked version one block later | 1.8 | 0, same finding |
| Round 2 | Same strategy on the code BitMind shipped as the fix | **1.0** | 0, hole closed |
| Round 3 | The finder tries to be paid twice | 1.8 | 0, in the ledger |
| Round 4 | A false claim: three REAX (SN92) identities share one GPU. A simplified model says 2.7 | **0.9** | 0, rejected |

Round 4 matters as much as round 1. REAX pays each identity in proportion to its measured speed. Three identities on one GPU each reach about a third of it, so REAX's own pay formula leaves nothing to gain and the claim is not paid.

## Who it is for

Subnet teams about to launch or change a reward rule. In July BitMind had to change a new reward rule two days after releasing it, because its top two miner groups were already sending only square video, with real emissions at stake. We opened the scoring code of 15 random subnets, and 10 already carried their own anti-gaming measures.

**Why a subnet and not a tool.** A tool replays the attacks its author thought of. Loophole pays an open field of miners for the one nobody listed, and any validator can check a claim by running it.

## How a round works

![One round: commit, new block, reveal, replay, pay](docs/images/round.svg)

- **A commitment opens only for its owner.** It covers the miner's hotkey and a random salt, so copying a pending hash is useless.
- **Strategies are data, not code.** A validator never executes anything a miner wrote.
- **The test worlds do not exist until commitments close.** They come from a later block's hash.
- **One root cause is paid once.** If a known fix closes a submission, tweaking its parameters does not make it new. While no fix exists, a rule version pays one finding.
- **An empty round pays nobody.** The weight goes to the subnet owner's slot, and Bittensor burns what lands there.

## We attack our own rule too

```console
python -m loophole.selfaudit
```

Eight ways to earn from Loophole without finding anything new: renamed copies, tweaked copies from four hotkeys, resubmission, a stolen commitment, a late file swap, silent commits, ordinary work posing as a finding, and claims that hold only in a simplified model. All eight earn 0, and the tests fail if one ever does not. The [threat model](docs/incentive-design.md) covers five more.

## Run your own search

```console
python -m loophole.search bitmind_before_fix --out runs/found.json
python -m loophole.search bitmind_after_fix
python -m unittest
```

The first command writes the best strategy it finds. The second finds nothing. BitMind's target is small on purpose, so you can check every answer by hand.

**A rule too large to list.** In April 2024 Taoshi (SN8) [patched a fee loophole](https://github.com/taoshidev/vanta-network/commit/6a88e8ca502eaf6cf6ff59a75d4fa79bd3dbe4dc) in its trading rule: the fee followed the last leverage before the close, so shrinking a position a minute earlier avoided almost all of it. A strategy there is a schedule of up to six orders, so there are 2.5 × 10^29 of them. Checking one takes under 0.2 s.

```console
python -m loophole.search taoshi_before_fix
python -m loophole.search taoshi_after_fix
```

| Strategies tried | Random picks, G | Our reference search, G |
| ---: | ---: | ---: |
| 10 | 0.54 | 0.50 |
| 100 | 0.90 | 1.38 |
| 1000 | 1.10 | 1.46 |

Search finds the flaw and checking it is cheap. Richer rules need better searches, and that is the job this subnet pays for. [How this was measured](targets/taoshi_sn8/SOURCE.md).

## It also runs on a real subtensor node

We built the official `subtensor` node (v601) from source and ran the same rounds on a private local chain: real registrations, commitments signed by each miner's hotkey, seeds from a real block hash, weights set by the validator and read back from chain storage. The finder ends with the full weight, the copycat with none. In the round without a finding, the weight goes to the subnet owner's UID.

**What if a validator lies?** Three validators, each in its own process, rebuilt the same round from chain data and reached byte-identical reports. Then one of them gave its weight to the copycat, and the chain's own Yuma consensus decided:

| Case | Finder's share | Copycat's share | Liar's dividends |
| --- | ---: | ---: | ---: |
| Everybody honest | 100% | 0% | no liar |
| One liar with 32% of the stake | 100% | 0% | 0% |
| One liar with 57% of the stake | 0% | 100% | 100% |

A lying minority moves nothing and loses income. A majority still wins, because Yuma follows the stake, but anyone can rerun the round from chain data and see it.

[How to reproduce it](docs/localnet.md) · [Unedited round](evidence/localnet-run.txt) · [Unedited validator test](evidence/localnet-validators.txt)

## What is real and what is simulated

| Real | Simulated |
| --- | --- |
| BitMind's reward files and Taoshi's position files before and after their fixes, and REAX's scoring and capacity files, byte for byte ([BitMind source](targets/bitmind_sn34/SOURCE.md), [Taoshi source](targets/taoshi_sn8/SOURCE.md), [REAX source](targets/reax_s1/upstream/SOURCE.md)) | The work itself: which challenges arrive, how fast a GPU answers, that a shared GPU's speed splits evenly, that every video passes verification, and for Taoshi the prices and the quality of the trading signal |
| The search, commit and reveal, hash checks, replay, duplicate detection, ledger and weights | In `loophole.demo`, the chain and block hashes. The [local node run](docs/localnet.md) uses real ones, on a private chain where we run every account |
| BitMind's published challenge mix and price table | Prices are fixed at the values in the file, live price lookups are off |

The baseline for BitMind is a miner that sends ordinary 16:9 480p to every challenge, which the release allowed. BitMind's fix also started to discount video below the requested resolution. That part hits both miners equally, so it does not change G here. G covers the video part of the reward for one model, Seedance 2.0.

## More

- [Incentive design and threat model](docs/incentive-design.md)
- [How we got here](docs/how-we-got-here.md): 147 idea cards, what we threw away, and how we test our own claims
- [Roadmap to the final submission](docs/roadmap.md)

Built for Track 1, Build a Subnet, of the 2026 Bittensor Global Hackathon. MIT licensed. Vendored target code keeps its own MIT license.
