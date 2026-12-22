# Roadmap to the final submission (19 January 2027)

| When | What | Done when |
| --- | --- | --- |
| Checkpoint 2, 25 December | Working prototype: real target code, commit and reveal, verification, ledger, self-audit, and full rounds on a local subtensor node, including a dishonest validator | `python -m loophole.demo` runs from a clean clone, and [the node run](localnet.md) is recorded |
| 3 to 7 January | The same rounds on public testnet, two validators on separate machines | NetUID published, both validators set the same weights for the same block |
| 3 to 10 January | Listing budgets on a real chain. On our [local node](localnet.md#how-a-listing-is-read) a real burn already opens a listing and the finder is paid from it | A listing paid by a real burn on testnet pays its finder and nobody else |
| 5 to 10 January | One more target pack, beyond the four here | The ordinary miner's reward matches a hand calculation on each |
| 8 to 12 January | Stronger reference miner that reads a rule and proposes strategies | It finds a documented, already fixed flaw it was not told about |
| 10 to 14 January | Private disclosure: encrypted reveals, owner notified first | A finding on a live rule is never readable on chain before the owner has it |
| 12 to 16 January | Outside teams audit their own rule before launch | First pack written by someone outside this team |
| By 19 January | Final submission: testnet NetUID, live round on video, go-to-market summary | Submitted |

## Who pays for this

Launching a subnet means locking in a registration cost and a reward rule at the same time. The first customers are teams that have not launched yet: they burn a listing fee and submit a rule, miners race against it, and the team fixes what they find before real emissions are at stake. After launch the same pack becomes a regression test for every change to the rule. Prices, payouts and the miner's side are worked out in [economics](economics.md).
