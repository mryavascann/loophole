<h1><img src="docs/images/mark.svg" width="34" alt=""> Loophole</h1>

**Find the hole in your subnet's reward rule before miners do.**

You bring the reward rule. Miners on the Loophole subnet race to break it, and validators replay every claim on your own scoring code. You get the exact strategy that beats ordinary work, how much it earns, and a re-run that shows whether your fix closes it.

**Judging?** [One page](docs/judges.md): each criterion, what we did, and how to check it in a minute.

**Three subnets in this hackathon changed their reward rule the same day we told them what was open:** Assay, ClearNet and Clearance. [What was open and what they changed](#three-teams-changed-their-rule-after-our-check).

**A miner from outside our team has been paid.** On 27 December 2026, on Bittensor's test network, it sent the hole in an old Taoshi (SN8) rule, and the chain sent it 24.74 test alpha in block 8,752,390. [One command](docs/testnet.md#check-us-no-wallet-needed) replays the claims on our subnet, 770, and checks the weights of every validator, in a minute or two. No wallet needed. GitHub runs it every six hours: [the last run](https://github.com/mryavascann/loophole/actions/workflows/check.yml).

**One in five subnets had to close such a hole.** In the last 12 months at least 24 of the 119 live subnets with public code closed a way to be paid without doing the work, and said so in their own commits. 11 of the 24 had to do it again. [The list, with a link to every change](docs/closed-holes.md).

**What it cost two of them, in their own numbers:** on Almanac (SN41), 24 near-identical agents took [74.8% of the forecasting share](https://github.com/corvxai/almanac/pull/68). On Hippius (SN75), 90 miners that stored about 15 GiB each on average, a USB stick's worth, took [38.7% of the storage emission](https://github.com/thenervelab/thebrain/pull/56).

BitMind (SN34), which we counted separately, closed one too. This is what a square 640x640 video, sent to every challenge, earned per dollar next to a miner that did what was asked:

| BitMind's rule, in our simulation | Square video earns |
| --- | ---: |
| With the hole open | **2.9x** |
| With BitMind's own fix | **1.15x** |

Ordinary work earns 1x. Below 1.2x we do not call it a hole, and nobody is paid for it.

**Want yours checked? The first check is free and private.** You give permission and one commit. We write the test, search your rule, and only you see the result. [How it works](docs/go-to-market.md#the-first-offer-a-free-private-pilot).

[![Watch the 86-second video of our Checkpoint 2 version](docs/images/poster.png)](https://mryavascann.github.io/loophole/)

*The video shows our Checkpoint 2 version. The demo below is newer.*

## How a round works

A miner seals its claim on chain, which is its commitment, and opens it later. Validators replay the claim in test worlds that did not exist when it was sealed. The first miner with a new flaw, a hole that earns at least 1.2 times ordinary work, is paid.

![One round: commit, new block, reveal, replay, pay](docs/images/round.svg)

- **A commitment opens only for its owner.** It covers the miner's hotkey and a random salt, so copying a pending hash is useless.
- **Strategies are data, not code.** A validator never executes anything a miner wrote.
- **The test worlds do not exist until commitments close.** They come from a later block's hash.
- **One flaw is paid once.** It goes to the first strategy that still earns when only that flaw is left open. Copies, tweaks and mixes of paid flaws show nothing new.
- **Whoever was on chain first is paid.** A flaw is paid only to a miner who committed before the team put the hash of its fix on chain. So a team can publish its fix without paying for it.
- **Validators vote a new rule in.** A team hands in its rule as a **pack**: one folder with its scoring code, in a form that validators can run. It counts once validators with more than half of the stake have [approved it on chain](docs/add-your-rule.md#how-validators-accept-it). No code changes for a new customer.
- **On a live rule, your team reads a finding first.** Everybody else sees it after a time you set. Then it is paid, whether you have fixed it or not.

[Incentive design and threat model](docs/incentive-design.md) has the reasons and the attacks, including those that still work.

## See it work

Python 3.13 or newer, nothing to install:

```console
git clone https://github.com/mryavascann/loophole
cd loophole
python -m loophole.demo
```

**A real case.** In July 2026 BitMind (SN34) released video rewards that paid more for higher resolution. The rule read the resolution from the frame's shorter side, so a 640x640 video cost as much as 480p and was paid as 720p. Sending 480p to every challenge also paid more per dollar than doing what was asked. The top two miner groups were sending only square video, and 99% of it ignored requests for 720p and 1080p, when [one commit](https://github.com/BitMind-AI/bitmind-subnet/commit/922689a052c476fdce6d6821acea016431e04d1c) closed both holes, two days after the release.

The demo plays that rule as a new customer would. **1x** is what a miner earns per dollar when it does what each challenge asks. From **1.2x** up, we call it a hole. Below that nobody is paid, but you still see the number: the rule keeps 1.15x here even with BitMind's own fix.

| What happens | Earns per dollar, simulated |
| --- | ---: |
| The team searches its rule with the three sizes it names. Sending 480p to every challenge pays too much | **2.0x** |
| It closes that hole and searches again. The rule looks clean | 1.15x |
| A miner also tries square and tall videos, and 640x640 pays even more | **2.9x** |
| BitMind's own fix goes in, and the miner tries the same trick again | **1.15x**, closed |

These numbers come from a simulation, not from the live subnet. The scoring code and the prices are BitMind's. The challenges are drawn from fresh random blocks, so the numbers move a little. The team's first scan is our example.

Square video earns 2.9x here because the team has already closed the 480p hole. On the rule as BitMind released it, with both holes open, it earns about 3.6x in the same simulation.

<details>
<summary><b>Who gets paid, round by round</b></summary>

**Alpha** is our subnet's own token, and miners are paid in it. A team burns alpha to put its rule on offer. That offer is a **listing**, and up to 80% of the burn goes to the miners who break the rule. Naming a new pack costs a small burn too. The demo prints the "earns per dollar" number as **G**.

| Round | What happens | Paid |
| ---: | --- | --- |
| 1 | The team lists its rule. Its pack cannot read a 640x640 file yet | Nothing yet. The miner's claim keeps its place in line |
| 2 | The team burns alpha worth 1 TAO to name a pack that reads any frame. A copycat sends a tweaked version of the claim | 1,561 alpha to the miner, half of the 3,122 on offer. 0 to the copycat |
| 3 | The team burns alpha worth 1 TAO to name the pack with BitMind's fix. The miner tries again | 0. 1,774 alpha stays on offer to anyone who breaks the fixed rule |
| 4 | A false claim on another rule: three REAX (SN92) identities share one GPU. It looks like 2.7x on paper, but REAX pays by measured speed, so it earns 0.9x | 0 |

</details>

## Three teams changed their rule after our check

All three are subnets in this hackathon, and all three changed the rule on the day they heard. [The full stories, with the numbers and the runs](docs/found-in-other-subnets.md).

- **[Assay](https://github.com/AncungAulia/assay)** pays miners to catch wrong answers from data APIs. The search ran on its real scoring code, in a simulation, and found three holes. [Version 5](https://github.com/AncungAulia/assay/commit/6ccfbff57d0a28bfd47abc519f03af937678027d) and [version 6](https://github.com/AncungAulia/assay/commit/fe392ab96928fd8b50eb294d06b6f1aafa9513d3) closed them.
- **[ClearNet](https://github.com/koredeve/clearnet-subnet)**: in our offline simulation, the search found that one operator with six hotkeys could take about two thirds of the weights. [Now](https://github.com/koredeve/clearnet-subnet/commit/4cf6618c990522ec8bb930d15580b37f4e934bb5) only the best plan from each coldkey is scored. Separate coldkeys remain a limit that ClearNet documents.
- **[Clearance](https://github.com/OoJae/clearance-subnet)** still paid a beaten leader for some weeks, so it could lose on purpose to its own second hotkey. We found this one by reading. The rule [changed](https://github.com/OoJae/clearance-subnet/commit/0580aa26e2d919ad6ba0568d429526bf76fd80d8), and on our short version of it the search found the hole too, in 11 of 11 runs.

Where to check these three, and the count of closed holes. Dates are UTC.

| Claim | Source | Date |
| --- | --- | --- |
| Assay: three holes in versions 4 and 5 | [What the searches printed](evidence/assay-runs.txt) | Runs and both fixes, 26 December 2026 |
| ClearNet: one plan per coldkey is scored now | [Its change and its own test with six hotkeys](https://github.com/koredeve/clearnet-subnet/commit/4cf6618c990522ec8bb930d15580b37f4e934bb5). Our simulation is not public | Fix, 27 December 2026 |
| Clearance, our short version of the rule: found in 11 of 11 runs, in none after the change | `python scripts/clearance_runs.py`, about four minutes. [What it printed](evidence/clearance-runs.txt) | Runs and fix, 25 December 2026 |
| 24 of 119 subnets closed a hole, 11 of them again | [A link to every change](evidence/closed-holes.csv) and [how we counted](docs/closed-holes.md#how-we-counted) | Changes up to 22 December 2026 |

On our short version of [Quench](https://github.com/fexx301/quench)'s pay rule, the search reached a hole that its owner had already closed, and nothing in 6,000 tries each on version 5 and an early version 6. [One weakness that we saw by reading](docs/found-in-other-subnets.md#quench-one-old-hole-then-nothing-new) is fixed too.

## Who it is for

Subnet teams about to launch or change a reward rule, and teams whose rule is live.

## Why not just run the tool yourself?

Do, it is free and runs on your machine. In the demo it finds a 2.0x hole in seconds.

> Edy Cu, developer of Dryfork, on whether to act on a Loophole finding: "It comes with a plan I can replay, and that is hard to argue with."

A listing buys what your own scan cannot give you:

- **Moves you did not list.** A search tries what its author wrote down. Miners are paid for the move that is not on your list, and if your pack cannot even read it, the claim waits in line until the pack can.
- **A price on every hole that is left.** The rest of the budget stays on offer for 90 days, to anyone.
- **Evidence for other people.** Your burn and its date are on chain, and anyone can recompute how much of it nobody has claimed. For your own scan, miners and stakers only have your word.

[Bitsec](https://docs.bitsec.ai/incentive-mechanism/) (SN60) runs a contest for the best AI auditor and [reviews subnets](https://github.com/Bitsec-AI/subnet-reports) with such agents. There an answer is a finding in words. Here it is a strategy that every validator replays on your scoring code, with a number and a payment that follow from it. [RedTeam](https://github.com/RedTeamSubnet/RedTeam) (SN61) pays for security challenges such as bot detection, not for a subnet's own reward rule.

## Who pays, and what miners earn

A team burns Loophole alpha to open a **listing**, the offer to break its rule for 90 days. At most 80% of that burn can ever be paid out, so an owner who plants a hole in its own listing loses money. Each flaw earns half of what is left, once. What nobody finds stays burned. Miners search first and register only with a finding in hand.

| Worked example, not an offer | TAO |
| --- | ---: |
| Minimum listing | 14.30 |
| First finding | 5.89 |
| Owner who plants a hole and wins everything | -2.75 |

The example uses mainnet prices of 22 December 2026, and the amounts move with them. The team's purchase itself lifts the alpha price a little, so the first finding sells for 5.89 and not for 5.72, which is 40% of 14.30.

[The full economics](docs/economics.md) also covers when a miner is better off reporting a flaw than using it.

## We attack our own rule too

`python -m loophole.selfaudit` plays seventeen ways to earn from Loophole without finding anything new, eight more than at Checkpoint 2: copies from four hotkeys, a stolen commitment, two paid flaws mixed into new plans, reading the fix and sending what it closes, reserving a place with vague files, and more. All seventeen earn 0, and the tests fail if one ever does not.

**Our payout rule is a target like any other.** [Its pack](targets/loophole_payout/SOURCE.md) runs three versions of it, from the bytes on chain to the ledger. On the first, sending back the example from a team's own fix earned 3.5 times ordinary work. The third is the code that runs today: none of 805 plans beats it, and GitHub scans it again at every commit. The setup of our test subnet lists it too, at the owner's cost, so whoever breaks Loophole is paid by Loophole.

## It also runs on a real subtensor node

The same rounds run on the official `subtensor` node, on a private chain: real burns, registrations, signed commitments, seeds from a real block hash, and weights read back from chain storage. In the recorded run the team burns 85.5 alpha, the chain pays the first finder 34.2 and, once the fix arrives, the second finder 17.2. The copycat gets nothing.

**What if a validator lies?** Three validators in separate processes rebuilt the round from chain data and wrote byte-identical reports. Then one gave its weight to the copycat, and the chain's own consensus decided:

| Case | Finder's share | Copycat's share | Liar's dividends |
| --- | ---: | ---: | ---: |
| One liar with 35% of the stake | 100% | 0% | 0% |
| One liar with 60% of the stake | 0% | 100% | 100% |

A majority wins, because Yuma follows the stake, but anyone can rerun the round and see it. At Checkpoint 2 the liar held 32%, with the same result ([that run](evidence/localnet-validators-earlier.txt)).

[How to reproduce it](docs/localnet.md) · [Unedited round](evidence/localnet-run.txt) · [Unedited validator test](evidence/localnet-validators.txt) · [The public test network](docs/testnet.md)

## Mine, or bring your own rule

```console
python -m loophole.search bitmind_before_fix --out runs/found.json
python -m loophole.ideas bitmind_before_fix
cp -r targets/TEMPLATE targets/my_rule
python -m loophole.check_pack my_rule
```

- **Search** finds square frames for everything at about 3.6 on BitMind's released rule, with both holes open, and 480p for everything at 2.0, in the same simulation as the demo. On `bitmind_after_fix` it finds nothing above 1.2.
- **Ideas** prints the whole job for a coding agent or for you, and with `--try ideas.jsonl` it tests your ideas. It matters where a list ends: on [Taoshi's (SN8) trading rule](targets/taoshi_sn8/SOURCE.md) there are 2.5 × 10^29 strategies. After 100 tries, random picks found its fee loophole in none of 10 runs and our reference search in 7.
- **Check** tells you whether validators would agree on your rule. Drop your scoring code into the copied folder first. [Add your rule](docs/add-your-rule.md).

## What is real and what is simulated

| Real | Simulated |
| --- | --- |
| The scoring code of [BitMind](targets/bitmind_sn34/SOURCE.md), [Taoshi](targets/taoshi_sn8/SOURCE.md) and [InfiniteQuant](targets/infinitequant_sn89/SOURCE.md) before and after their fixes, of [REAX](targets/reax_s1/upstream/SOURCE.md), and of [our own payout](targets/loophole_payout/SOURCE.md), byte for byte | The work itself: which challenges arrive, how fast a GPU answers, prices and trading signals, other miners. Each source page lists it |
| Search, commit and reveal, replay, ledger and weights | In `loophole.demo`, the chain, block hashes, burns and miner pay. The [local node run](docs/localnet.md) uses real ones, on a private chain where we run every account |
| BitMind's published challenge mix and price table, for both reward and cost | Live price lookups are off |

To tell BitMind's two flaws apart, we combine its functions from before and after the fix into two more versions, each with one flaw left open. BitMind never shipped those.

## More

[Go to market](docs/go-to-market.md) · [Roadmap to the final submission](docs/roadmap.md) · [How we got here](docs/how-we-got-here.md): 147 idea cards, and what we threw away

Built for Track 1, Build a Subnet, of the 2026 Bittensor Global Hackathon. MIT licensed. Vendored target code keeps its own MIT license.
