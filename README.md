<h1><img src="docs/images/mark.svg" width="34" alt=""> Loophole</h1>

**Find the hole in your subnet's reward rule before miners do.**

You bring the reward rule. Miners on the Loophole subnet race to break it, and validators replay every claim on your own scoring code. You get the exact strategy that beats ordinary work, how much it earns, and a re-run that shows whether your fix closes it.

[![Watch the 86-second video of our Checkpoint 2 version](docs/images/poster.png)](https://mryavascann.github.io/loophole/)

*The video shows our Checkpoint 2 version. The demo below is newer.*

## See it work

Python 3.13, nothing to install:

```console
git clone https://github.com/mryavascann/loophole
cd loophole
python -m loophole.demo
```

**A real case.** In July 2026 BitMind (SN34) released new video rewards that paid more for higher resolution. The rule had two holes, and [one public commit](https://github.com/BitMind-AI/bitmind-subnet/commit/922689a052c476fdce6d6821acea016431e04d1c) closed both two days later.

- **Square frames.** The rule read the resolution from the frame's shorter side. A 640x640 video has the pixels and the cost of 480p, but it was paid as 720p. The top two miner groups were sending only square video.
- **The cheapest tier.** Sending 480p to every challenge earned the most per dollar. 99% of the top groups' videos ignored requests for 720p and 1080p.

The demo plays it as a new customer would. The team first runs our free search on its own rule and closes what it finds. Then it lists the rule, and a miner finds what is left. The rule and the numbers are BitMind's, the team's first scan is our example.

**G** is reward per dollar, compared with a miner that sends what each challenge asks for in ordinary 16:9 video. That miner is 1, and a claim is paid only from 1.2 up. Every run uses fresh random blocks, so the numbers move a little.

| Step | What happens | G | Paid |
| --- | --- | ---: | --- |
| Self-check | The team tries the three 16:9 sizes its rule names, 27 plans. Sending 480p for everything pays best | **2.0** | nothing to pay, it closes this hole itself |
| | The same 27 plans on the corrected rule | 1.15 | looks clean |
| Search | A miner also tries square and tall frames, 729 plans, and picks 640x640 | **2.9** | not yet |
| Round 1 | The team's pack, its rule wrapped so that validators can run it, knows three sizes and cannot read a 640x640 file | | recorded, the claim keeps its place in line |
| Round 2 | The team lets its pack read any frame, and validators replay the miner's claim first | **2.9** | 1,561 alpha to the miner |
| | A copycat commits a tweaked version | 2.9 | 0, recorded behind the miner |
| Round 3 | BitMind's own fix arrives, and the miner tries again | **1.15** | 0, and 1,774 alpha stays on offer |
| Round 4 | A false claim: three REAX (SN92) identities share one GPU. A simplified model says 2.7 | **0.9** | 0, rejected |

Round 4 matters as much as round 1. REAX pays each identity in proportion to its measured speed. Three identities on one GPU each reach about a third of it, so REAX's own pay formula leaves nothing to gain and the claim is not paid.

## Who it is for

Subnet teams about to launch or change a reward rule, and teams whose rule is live.

**One in five has been there.** In the last 12 months at least 24 of the 119 live subnets with public code closed a way to be paid without doing the work, and said so in their own commits. On Hippius (SN75), 90 accounts that stored about 15 GiB each took 38.7% of the storage emission between them. On Almanac (SN41), one group of 24 near-identical agents took 74.8% of the forecasting share. [The list, with a link to every change](docs/closed-holes.md).

In July BitMind had to change a new reward rule two days after releasing it, because its top two miner groups were already sending only square video, with real emissions at stake. We opened the scoring code of 15 random subnets, and 10 already carried their own anti-gaming measures.

## Why not just run the tool yourself?

Do, it is free and runs on your machine. In the demo it finds a 2.0x hole in seconds. A listing buys what your own scan cannot give you:

- **Moves you did not list.** A search tries what its author wrote down, and the demo's team wrote down three sizes. Miners are paid for the move that is not on your list. If your pack cannot even read it, the claim is recorded in order and paid once the pack can.
- **A price on every hole that is left.** The rest of the budget stays on offer for 90 days, to anyone.
- **Proof for other people.** Your burn and its date are on chain, and anyone can recompute how much of it nobody has claimed. For your own scan, miners and stakers only have your word.

| Alternative | How Loophole differs |
| --- | --- |
| [Bitsec](https://docs.bitsec.ai/incentive-mechanism/) (SN60) | Bitsec looks for code vulnerabilities. Loophole looks for profitable behaviour that the code allows, and proves it by replaying the target's scoring code |
| [RedTeam](https://github.com/RedTeamSubnet/RedTeam) (SN61) | Its miners solve security challenges such as bot detection. Here the target is a subnet's reward rule |
| [Preflight](https://github.com/Adwaitbytes/preflight) | It checks a fixed list of 27 rules. Loophole pays for the case that is not on a list |

## Who pays, and what miners earn

A team burns Loophole alpha to list its rule. At most 80% of that burn can ever be paid out, so an owner who plants a hole in its own listing loses money. Each flaw earns half of what is left, once. No finding, no pay: the rest is burned. Miners search first and register only with a finding in hand.

| Example at mainnet prices of 22 December 2026 | TAO |
| --- | ---: |
| Minimum listing | 14.30 |
| First finding | 5.89 |
| Owner who plants a hole and wins everything | -2.75 |

The rounds pay with this rule, and `python -m loophole.economics` simulates it over many listings. Burns are real on our local node and simulated in `loophole.demo`. [The full economics](docs/economics.md) also covers when a miner is better off reporting a flaw than using it.

## How a round works

![One round: commit, new block, reveal, replay, pay](docs/images/round.svg)

- **A commitment opens only for its owner.** It covers the miner's hotkey and a random salt, so copying a pending hash is useless.
- **Strategies are data, not code.** A validator never executes anything a miner wrote.
- **The test worlds do not exist until commitments close.** They come from a later block's hash.
- **One root cause is paid once.** Each known flaw goes to the first strategy that still earns when only that flaw is left open. Tweaking a paid strategy or mixing paid flaws shows nothing new. While no fix exists, the first finding is paid and later ones are recorded. The fix then settles them in the order they were committed, so a copycat who waits for it gets nothing.
- **A move your pack cannot read is not lost.** It is recorded as the miner sent it, and judged in the same order when a later pack reads it.
- **On a live rule, your team reads a finding first.** The miner seals it, for you at once and for everybody else after a time you set. Then it is paid, whether you have fixed it or not. [How that works](docs/incentive-design.md#live-rules-the-team-reads-first).
- **An empty round pays nobody.** The weight goes to the subnet owner's slot, and Bittensor burns what lands there.

## We attack our own rule too

```console
python -m loophole.selfaudit
```

Sixteen ways to earn from Loophole without finding anything new (nine at Checkpoint 2): renamed copies, tweaked copies from four hotkeys, resubmission, a stolen commitment, a late file swap, silent commits, two paid flaws mixed into new plans, ordinary work posing as a finding, claims that hold only in a simplified model, copying a claim that waits for a fix, reselling a flaw on a half-fixed version, three listing tricks, copying a move the pack cannot read yet, and reserving a place with vague files. All sixteen earn 0, and the tests fail if one ever does not. The [threat model](docs/incentive-design.md) covers more, including attacks that still work.

## Run your own search

```console
python -m loophole.search bitmind_before_fix --out runs/found.json
python -m loophole.search bitmind_after_fix
python -m unittest
```

The first command lists what pays on the released rule and writes the best plan: square frames for everything earn about 3.6, 480p for everything about 2.0. The second finds nothing above 1.2. BitMind's target is small on purpose, so you can check every answer by hand.

**Mine with ideas.** `python -m loophole.ideas bitmind_before_fix` prints the whole job for a coding agent or for you: which files to read, what a strategy looks like, what counts. With `--try ideas.jsonl` it tests your ideas and answers each one.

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

## Bring your own rule

Copy `targets/TEMPLATE`, drop in your scoring code, and run `python -m loophole.check_pack my_rule`. It checks that validators would agree on the result, that broken strategy files cannot stop a round, and that each listed flaw is real and closed by its fix. Our fourth target, InfiniteQuant's (SN89) slot-copying rule of June 2026 and its fix, took a coding agent that already knew this repo 20 minutes from this template. [Add your rule](docs/add-your-rule.md).

## It also runs on a real subtensor node

We built the official `subtensor` node (v601) from source and ran the same rounds on a private local chain: real registrations, commitments signed by each miner's hotkey, seeds from a real block hash, weights set by the validator and read back from chain storage. A real burn opens the listing, and a debt counts as settled only when the chain has paid it. In the recorded run the team burns 85.5 alpha, the chain pays the first finder 34.2 and, once the fix arrives, the second finder 17.2. The copycat gets nothing.

**What if a validator lies?** Three validators, each in its own process, rebuilt the same round from chain data and reached byte-identical reports. Then one of them gave its weight to the copycat, and the chain's own Yuma consensus decided:

| Case | Finder's share | Copycat's share | Liar's dividends |
| --- | ---: | ---: | ---: |
| Everybody honest | 100% | 0% | no liar |
| One liar with 35% of the stake | 100% | 0% | 0% |
| One liar with 60% of the stake | 0% | 100% | 100% |

A lying minority moves nothing and loses income. A majority still wins, because Yuma follows the stake, but anyone can rerun the round from chain data and see it. At Checkpoint 2 the liar held 32%, with the same result ([that run](evidence/localnet-validators-earlier.txt)).

[How to reproduce it](docs/localnet.md) · [Unedited round](evidence/localnet-run.txt) · [Unedited validator test](evidence/localnet-validators.txt)

## What is real and what is simulated

| Real | Simulated |
| --- | --- |
| BitMind's reward files, Taoshi's position files and InfiniteQuant's validator files before and after their fixes, and REAX's scoring and capacity files, byte for byte ([BitMind source](targets/bitmind_sn34/SOURCE.md), [Taoshi source](targets/taoshi_sn8/SOURCE.md), [InfiniteQuant source](targets/infinitequant_sn89/SOURCE.md), [REAX source](targets/reax_s1/upstream/SOURCE.md)) | The work itself: which challenges arrive, how fast a GPU answers, that a shared GPU's speed splits evenly, that every video passes verification, for Taoshi the prices and the quality of the trading signal, and for InfiniteQuant the calls, whether they win, and the other miners |
| The search, commit and reveal, hash checks, replay, duplicate detection, ledger and weights | In `loophole.demo`, the chain, block hashes, burns and miner pay. The [local node run](docs/localnet.md) uses real ones, on a private chain where we run every account |
| BitMind's published challenge mix and price table, which gives both the reward and the cost of a video | Prices are fixed at the values in the file, live price lookups are off |

The baseline for BitMind is a miner that delivers the resolution each challenge asks for, in ordinary 16:9 frames. A video costs what BitMind's own file says the provider charges for that many pixels: $0.10, $0.40 or $0.48 per second. To tell the two flaws apart, we combine BitMind's before and after functions into two more versions of the rule, each with one flaw left open. Those two are ours and BitMind never shipped them. G covers the video part of the reward for one model, Seedance 2.0. [Costs, derived rules and all measurements](targets/bitmind_sn34/SOURCE.md).

## More

- [Incentive design and threat model](docs/incentive-design.md)
- [Economics: who pays, who earns, what cannot be farmed](docs/economics.md)
- [Go to market](docs/go-to-market.md): who needs this first, and the free private pilot
- [How we got here](docs/how-we-got-here.md): 147 idea cards, what we threw away, and how we test our own claims
- [Roadmap to the final submission](docs/roadmap.md)

Built for Track 1, Build a Subnet, of the 2026 Bittensor Global Hackathon. MIT licensed. Vendored target code keeps its own MIT license.
