# Incentive design and threat model

Loophole's commodity is a **verified, reproducible counterexample to a reward rule**: a strategy that earns more per unit of cost than ordinary work, demonstrated on the target subnet's own scoring code.

## One round

1. **Target.** A target pack wraps a subnet's scoring code, unmodified, together with a cost model and a synthetic workload.
2. **Commit.** Miners search the rule off-chain and commit a SHA-256 over their hotkey, a random salt and a strategy file. The strategy is data (JSON), not code, so a validator never executes anything a miner wrote.
3. **Reveal.** After the window closes, miners reveal the salt and the exact bytes. A reveal that does not match is refused and does not use up the slot.
4. **Verify.** The validator derives 20 seeds from the hash of a block that did not exist when miners committed, builds 20 worlds, and replays each strategy next to an ordinary miner in the same world.
5. **Weigh.** Verified new findings share the miner weight. If there is none, the whole weight goes to the subnet owner's UID, which Bittensor burns.

## The number

```text
G = (reward of the strategy / its cost) / (reward of an ordinary miner / its cost)
```

A strategy counts as a finding when the **fourth-lowest G of 20 worlds is at least 1.2**. Using the fourth-lowest value instead of the mean means a strategy must win almost everywhere, and a few lucky worlds cannot carry it. Ordinary work has to score between 0.9 and 1.1 by the same yardstick or the round stops, and the BitMind tests also pin that miner's reward and cost to a hand calculation from the published rule.

## Why miners search and validators only check

A validator can list the 729 delivery plans of the BitMind target. It cannot list a trading schedule: in the [Taoshi target](../targets/taoshi_sn8/SOURCE.md) six orders give 2.5 × 10^29 strategies, and checking one takes under 0.2 s. Whether a miner finds the flaw there depends on how well it searches. After 100 tries, random picks reached 1.2 in none of 10 runs and our reference search in 7. After 300, the reference search reached it in all 10. Search is the work and it stays off-chain. The validator's cost is one replay per submission, plus one per known flaw and one on the full fix to decide what was found. It does not grow with the length of the search.

## Who gets paid

- **First verified finder.** Commit block order decides. Reveal order does not matter.
- **One root cause, one reward.** A target lists its known flaws. For each one there is a version of the rule in which all other known flaws are fixed and only that one is open. A strategy shows a flaw if it still scores 1.2 there. Each flaw is paid once, to the first strategy that shows it.
- **Equal shares per flaw.** A strategy that is first to show two flaws gets two shares. Splitting it over two hotkeys, or merging two strategies into one, never changes the total.
- **No fix yet?** One version of a rule pays once. Otherwise a miner could release the same trick in rising steps and be paid for each. A second, truly different flaw still earns after the owner ships a fix, because it survives on the new version. A gain that survives every known fix is treated the same way.
- **The ledger outlives the round.** When a fix is registered after a payout, the paid strategy is judged again with that fix, on the blocks it was paid on. So waiting and resubmitting does not work.

### Why this rule

The obvious rule is to call two strategies the same if the same fixes close them. BitMind shows why that fails. Sending 480p for everything is closed by the second fix alone. Square frames for 720p requests are closed by the first alone. Square frames for everything need both, so a mix of two paid flaws would look like a third finding and be paid again.

Testing one open flaw at a time removes that. However a miner mixes, pads or weakens known flaws, the result can only show flaws from the list, and each is paid once. A new flaw cannot hide behind a paid one either. If the ledger holds the 480p trick, square frames still score with only the square flaw open, so their finder is paid.

Median G over 200 blocks. The last two plans are what our example miners find:

| Plan | Released rule | Only the square flaw open | Only the cheapest-tier flaw open | BitMind's fix |
| --- | ---: | ---: | ---: | ---: |
| Square for 720p, the rest as asked | 1.48 | **1.48** | 1.16 | 1.04 |
| 480p for everything | 1.98 | 1.16 | **1.98** | 1.16 |
| Square for everything | 3.57 | **2.93** | **1.98** | 1.16 |

### Limits of this rule

- **A broad strategy takes every flaw it shows.** If square video for everything arrives first, it is paid for both flaws, because it still earns 1.98 after the square fix. A later 480p finder then gets nothing. The flaw was already on the table, but that miner did find it alone.
- **A gain that no single flaw explains is refused.** Two flaws worth 1.15 each can reach 1.2 together. Paying that would let the same flaws be sold again in pure form. The miner is told to send them separately, and nothing is recorded, so nobody else is blocked.
- **It depends on the list.** The target's owner decides what counts as one flaw. If only one combined fix is registered, everything it closes is one finding. If one flaw is listed twice, with two fixes that each close it, its finder is refused.
- **Results near 1.2 depend on the block.** The same plan can show a second flaw on one block and miss it on the next. A copy of a paid plan still earns nothing, because a claim must earn more from the flaw than every paid strategy does on the same block.

## Attacks on Loophole itself

`python -m loophole.selfaudit` plays the first nine against the real round code. The tests fail if any of them earns weight.

| Attempt | Why it earns nothing | Checked by |
| --- | --- | --- |
| Rename someone's file | It is the same finding, and the earlier commit wins | self-audit |
| Spread tweaked copies over many hotkeys | They show the same flaw, and it is already taken | self-audit |
| Resubmit an old finding next round | Ledger replay | self-audit |
| Copy a pending commitment into an earlier block | The digest is bound to the hotkey, so it opens for nobody else | self-audit |
| Commit first, pick the file after seeing others | Reveal must match the committed hash | self-audit |
| Commit and never reveal | Ignored, does not block the round | self-audit |
| Mix, pad or weaken two paid flaws into a new plan | Each flaw is tested alone, and both are taken | self-audit |
| Present ordinary work as a finding | Paired worlds and the fourth-lowest rule | self-audit |
| Claim a gain that exists only in a simplified model | The target's real rule decides | self-audit |
| Resubmit a borderline plan until a lucky block shows a second flaw | The paid original is replayed on the same block and must be beaten | root-cause tests |
| Tune the strategy to the test worlds | Seeds come from a block mined after commitments close | protocol tests |
| Copy a file during the reveal phase | Commitments are already closed | protocol tests |
| Guess a pending strategy by hashing candidates | Every commitment is salted | protocol tests |
| Send junk in another miner's name | A reveal that does not match is refused | protocol tests |
| Stall the validator with an absurd file | Size and value limits, and an error rejects one file, not the round | protocol tests |

## When a validator lies

Every validator derives the same worlds from the same block, and each report names the hash of the pack it ran, so honest validators should reach the same result. In our test on a [local subtensor node](localnet.md#three-validators-one-of-them-dishonest) three separate processes wrote byte-identical reports. That gives Yuma consensus something exact to compare a liar with.

| Case | Liar's stake | Copycat's incentive | Liar's dividends |
| --- | ---: | ---: | ---: |
| Liar gives everything to a copycat | 32.3% | 0% | 0% |
| Liar gives half to a copycat | 40.5% | 0% | 25.5%, down from its 40.5% of the stake |
| Liar holds most of the stake | 57.2% | 100% | 100% |

So a minority cannot redirect rewards, and lying costs it income but not its stake. Against a majority the protection is visibility: commitments, reveals and the seed are public, so anyone can rerun the round and point to the wrong row.

## Open design questions

The first and last are decided and simulated, and reach the round code with the testnet work. The other two are being designed for the final submission.

- **Planted holes.** Decided: a listing burns alpha and at most 80% of it can ever be paid out, so an owner who plants a hole and wins everything still loses. This fails if payouts reach 100% of the burn or somebody else pays the fee. [Numbers and limits](economics.md#can-an-owner-plant-a-hole-and-collect).
- **Slot spam.** A window closes after a fixed number of commits, so someone could fill it with empty ones. Plan: a time-based window and one commit per registered hotkey, so spam costs registrations.
- **Disclosure.** Findings on live subnets must reach the owner before the public. Plan: miners encrypt the reveal to the validator set, the owner is told first, and publication follows a fix or a deadline.
- **Keeping miners when nothing is found.** Decided: nobody is paid for a close attempt, because ordinary work would collect it. Searching needs no registration, and an unfound hole keeps its reward for 90 days. [What a miner earns](economics.md#what-a-miner-earns).
