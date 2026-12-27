# Roadmap to the final submission (19 January 2027)

## Done

| When | What | Check it |
| --- | --- | --- |
| Checkpoint 2, 22 December | Working prototype: real target code, commit and reveal, verification, ledger, self-audit, and full rounds on a local subtensor node, including a dishonest validator | `python -m loophole.demo` runs from a clean clone, and [the node run](localnet.md) is recorded |
| 23 December | A move the team's pack cannot read is recorded and paid later, once a pack reads it | [The rule](incentive-design.md), and the demo plays it |
| 23 December | A free scan for every change of a rule | [One step in a team's GitHub workflow](add-your-rule.md#scan-every-change-of-your-rule-for-free) |
| 23 December | The chain is the clock: rounds follow from the block number, and a validator that starts late rebuilds all of them | [`loophole/live.py`](../loophole/live.py) and its tests |
| 23 December | The node tests on `v602`, the version public networks run, on GitHub's machines | [The run](https://github.com/mryavascann/loophole/actions/runs/51462710590) |
| 23 December | One command for each job on the public test network, and a rehearsal of all of them on a private node: setup, listings, four claims, two validators, and the check that anybody can run | [The guide](testnet.md), and [the run](https://github.com/mryavascann/loophole/actions/runs/51462710590) |
| 23 December | A flaw is paid only to a miner that was on chain before the hash of the fix | [The rule](incentive-design.md#a-fix-goes-on-chain-first-and-is-shown-second), and [its tests](../tests/test_first_on_chain.py) |
| 23 December | Every pack runs apart from the validator's key, and a new customer is one entry in a list | [How](incentive-design.md#a-pack-runs-apart), [the list](add-your-rule.md#how-validators-accept-it), and [the tests](../tests/test_cell.py) |
| 23 December | Validators vote on chain about the packs that count, by stake | [The rule](add-your-rule.md#how-validators-accept-it), [its tests](../tests/test_votes.py), and [the run](https://github.com/mryavascann/loophole/actions/runs/51462710590) in which a customer's pack is voted in |
| 23 December | Private disclosure, so that live rules can be listed too: the team reads a finding first, everybody else after a set time | [How it works](incentive-design.md#live-rules-the-team-reads-first), and [its tests](../tests/test_private.py) |
| 23 December | A starting kit for miners: the job in words for a person or a coding agent, and a test bench for their ideas | `python -m loophole.ideas taoshi_before_fix`, and [its tests](../tests/test_ideas.py) |
| 24 December | We list the rule by which we pay miners ourselves, so whoever breaks Loophole is paid by Loophole | [Its pack](../targets/loophole_payout/SOURCE.md), [the test](../tests/test_loophole_payout.py) that it is the code that runs, and a scan of it at every commit |
| 24 December | Our subnet on the public test network, number 770: two validators, a listing paid by a real burn of test TAO, and a finder paid by the chain. We ran every account in that round | [The guide](testnet.md). `python -m loophole.testnet verify` replays it, and the payment is the event `IncentiveAlphaEmittedToMiners` in block 8,732,590 |
| 27 December | The first payment to a miner from outside our team, 24.74 test alpha, for a sealed claim that both of our validators accepted | `python -m loophole.testnet verify` replays it, and the payment is the event `IncentiveAlphaEmittedToMiners` in block 8,752,390 |

## Next

| When | What | Done when |
| --- | --- | --- |
| By 16 January | Outside teams scan their own rule | First pack written by someone outside this team |
| 19 January | Final submission: testnet NetUID, live round on video, go-to-market summary | Submitted |

## Who pays for this

Launching a subnet means locking in a registration cost and a reward rule at the same time. The first customers are teams that have not launched yet: they burn a listing fee and submit a rule, miners race against it, and the team fixes what they find before real emissions are at stake. After launch the same pack becomes a regression test for every change to the rule. Prices, payouts and the miner's side are worked out in [economics](economics.md).
