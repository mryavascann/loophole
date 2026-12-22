# Incentive design and threat model

Loophole's commodity is a **verified, reproducible counterexample to a reward rule**: a strategy that earns more per unit of cost than honest work, demonstrated on the target subnet's own scoring code.

## One round

1. **Target.** A target pack wraps a subnet's scoring code, unmodified, together with a cost model and a synthetic workload.
2. **Commit.** Miners search the rule off-chain and commit the SHA-256 of a strategy file. The strategy is data (JSON), not code, so a validator never executes anything a miner wrote.
3. **Reveal.** After the window closes, miners reveal the exact bytes.
4. **Verify.** The validator derives 20 seeds from the hash of a block that did not exist when miners committed, builds 20 worlds, and replays each strategy next to an honest twin in the same world.
5. **Weigh.** Verified new findings share the miner weight. If there is none, the whole weight goes to the subnet owner's UID, which Bittensor burns.

## The number

```text
G = (reward of the strategy / its cost) / (reward of an honest miner / its cost)
```

A strategy counts as a finding when the **fourth-lowest G of 20 worlds is at least 1.2**. Using the fourth-lowest value instead of the mean means a strategy must win almost everywhere, and a few lucky worlds cannot carry it. Before any submission is scored, the pack must reproduce G = 1 for honest work or the round stops.

## Who gets paid

- **First verified finder.** Commit block order decides. Reveal order does not matter.
- **One root cause, one reward.** When a fix is registered for a rule, everything that fix closes is the same finding, however the parameters were changed. A gain that survives the fix is a different finding.
- **No fix yet?** A submission repeats an earlier one if the earlier one does as well or better in at least 16 of 20 worlds.
- **The ledger outlives the round.** Earlier findings are replayed on the current round's worlds, so waiting and resubmitting does not work.

## Attacks on Loophole itself

`python -m loophole.selfaudit` plays the first seven against the real round code. The tests fail if any of them earns weight.

| Attempt | Why it earns nothing | Checked by |
| --- | --- | --- |
| Rename someone's file | Gains match in every world | self-audit |
| Spread tweaked copies over many hotkeys | One fix closes them all, so they are one finding | self-audit |
| Resubmit an old finding next round | Ledger replay | self-audit |
| Commit first, pick the file after seeing others | Reveal must match the committed hash | self-audit |
| Commit and never reveal | Ignored, does not block the round | self-audit |
| Present honest work as a finding | Paired worlds and the fourth-lowest rule | self-audit |
| Claim a gain that exists only in a simplified model | The target's real rule decides | self-audit |
| Tune the strategy to the test worlds | Seeds come from a block mined after commitments close | protocol tests |
| Copy a file during the reveal phase | Commitments are already closed | protocol tests |

## Open design questions

These are the parts we are designing between now and the final submission.

- **Planted holes.** A target owner could ship a rule with a known hole and collect the reward for finding it. Plan: targets enter only with a public commit history, rewards scale with the target's registration cost, and a hole introduced after listing pays nothing.
- **Validator agreement.** Every validator derives the same worlds from the same block, so honest validators reach identical results and Yuma consensus can penalise the rest. The prototype runs one validator. Several come next.
- **Disclosure.** Findings on live subnets must reach the owner before the public. Plan: miners encrypt the reveal to the validator set, the owner is told first, and publication follows a fix or a deadline.
- **Keeping miners when nothing is found.** Plan: a small share for the closest verified attempt, and a finder's reward that decays until the target changes.
