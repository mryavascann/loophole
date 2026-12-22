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

A strategy counts as a finding when the **fourth-lowest G of 20 worlds is at least 1.2**. Using the fourth-lowest value instead of the mean means a strategy must win almost everywhere, and a few lucky worlds cannot carry it. Ordinary work has to score between 0.9 and 1.1 by the same yardstick or the round stops, and the BitMind tests also pin that miner's reward to a hand calculation from the published rule.

## Why miners search and validators only check

A validator can list 51 frame shapes. It cannot list a trading schedule: in the [Taoshi target](../targets/taoshi_sn8/SOURCE.md) six orders give 2.5 × 10^29 strategies, and checking one takes under 0.2 s. Whether a miner finds the flaw there depends on how well it searches. After 100 tries, random picks reached 1.2 in none of 10 runs and our reference search in 7. After 300, the reference search reached it in all 10. Search is the work and it stays off-chain. The validator's cost is one replay per submission, however long the search took.

## Who gets paid

- **First verified finder.** Commit block order decides. Reveal order does not matter.
- **One root cause, one reward.** When a fix is registered for a rule, everything that fix closes is the same finding, however the parameters were changed. A gain that survives the fix is a different finding.
- **No fix yet?** One version of a rule pays once. Otherwise a miner could release the same trick in rising steps and be paid for each. A second, truly different flaw still earns after the owner ships a fix, because it survives on the new version.
- **The ledger outlives the round.** Earlier findings are replayed against the current fix, so waiting and resubmitting does not work, even if the fix was registered after the payout.

## Attacks on Loophole itself

`python -m loophole.selfaudit` plays the first eight against the real round code. The tests fail if any of them earns weight.

| Attempt | Why it earns nothing | Checked by |
| --- | --- | --- |
| Rename someone's file | It is the same finding, and the earlier commit wins | self-audit |
| Spread tweaked copies over many hotkeys | One fix closes them all, so they are one finding | self-audit |
| Resubmit an old finding next round | Ledger replay | self-audit |
| Copy a pending commitment into an earlier block | The digest is bound to the hotkey, so it opens for nobody else | self-audit |
| Commit first, pick the file after seeing others | Reveal must match the committed hash | self-audit |
| Commit and never reveal | Ignored, does not block the round | self-audit |
| Present ordinary work as a finding | Paired worlds and the fourth-lowest rule | self-audit |
| Claim a gain that exists only in a simplified model | The target's real rule decides | self-audit |
| Tune the strategy to the test worlds | Seeds come from a block mined after commitments close | protocol tests |
| Copy a file during the reveal phase | Commitments are already closed | protocol tests |
| Guess a pending strategy by hashing candidates | Every commitment is salted | protocol tests |
| Send junk in another miner's name | A reveal that does not match is refused | protocol tests |
| Stall the validator with an absurd file | Size and value limits, and an error rejects one file, not the round | protocol tests |

## When a validator lies

Every validator derives the same worlds from the same block, so honest validators should reach the same result. In our test on a [local subtensor node](localnet.md#three-validators-one-of-them-dishonest) three separate processes wrote byte-identical reports. That gives Yuma consensus something exact to compare a liar with.

| Case | Liar's stake | Copycat's incentive | Liar's dividends |
| --- | ---: | ---: | ---: |
| Liar gives everything to a copycat | 32.3% | 0% | 0% |
| Liar gives half to a copycat | 40.5% | 0% | 25.5%, down from its 40.5% of the stake |
| Liar holds most of the stake | 57.2% | 100% | 100% |

So a minority cannot redirect rewards, and lying costs it income but not its stake. Against a majority the protection is visibility: commitments, reveals and the seed are public, so anyone can rerun the round and point to the wrong row.

## Open design questions

These are the parts we are designing between now and the final submission.

- **Planted holes.** A target owner could ship a rule with a known hole and collect the reward for finding it. Plan: a live subnet enters with its public commit history, and its reward is capped by its registration cost. A team that has not launched pays a listing fee at least as large as the reward, so planting a hole can only win back its own fee. A hole introduced after listing pays nothing.
- **Slot spam.** A window closes after a fixed number of commits, so someone could fill it with empty ones. Plan: a time-based window and one commit per registered hotkey, so spam costs registrations.
- **Disclosure.** Findings on live subnets must reach the owner before the public. Plan: miners encrypt the reveal to the validator set, the owner is told first, and publication follows a fix or a deadline.
- **Keeping miners when nothing is found.** Plan: a small share for the closest verified attempt, and a finder's reward that decays until the target changes.
