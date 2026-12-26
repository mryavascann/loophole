# Who pays, who earns, and what cannot be farmed

This page is the money side of Loophole, decided. The payout rule is [`loophole/budget.py`](../loophole/budget.py). The rounds pay with it and the simulator uses the same code. The numbers come from `python -m loophole.economics`, and [`tests/test_economics.py`](../tests/test_economics.py) fails if a claim here stops being true.

Loophole is not on mainnet and its alpha token does not exist yet. TAO and dollar amounts are examples at one mainnet block, not forecasts.

## The mechanism

1. **A listing is paid by burning Loophole alpha.** A team that wants its reward rule attacked buys our alpha with TAO and burns it, in one chain call.
2. **At most 80% of the burned alpha can ever be paid to finders.** This is the listing's budget. The other 20% never comes back to anybody.
3. **Each verified finding gets half of what is left in the budget.** So 40% of the burn, then 20%, then 10%. A finding is one flaw, so a strategy that is first to show two flaws counts as two. A budget lasts 90 days and follows the rule through its fixes.
   Until a fix is known, only the first verified claim can be paid. Later ones are recorded and [wait for the fix](incentive-design.md#claims-that-wait-for-a-fix).
4. **The finder is paid as fast as the chain allows**, with up to 100% of the miner weight per tempo, until the debt is settled. A quick fix by the owner does not stop the payment.
5. **Everything else is burned.** No listing or no finding means no miner is paid. There is no top-up from emission.

The rule that protects all the others: **no alpha leaves without a larger burn first.**

## One example

Mainnet block 9,777,659, read on 22 December 2026: registering a subnet cost 286.0 TAO, the median alpha price was 0.003745 TAO, and one TAO was $166.

A new subnet's pool starts with its whole registration cost at the median alpha price ([official guide](https://www.bittensor.com/docs/guides/subnets)), so we assume Loophole starts there.

| Step | Amount |
| --- | ---: |
| A team pays the minimum fee, 5% of the registration cost | 14.30 TAO ($2,368) |
| The fee buys and burns | 3,637 alpha |
| Budget, 80% of that | 2,909 alpha |
| First finder receives half of the budget, over 10 tempos (12 hours) | 1,455 alpha |
| Sold at once, that is worth | 5.89 TAO ($975) |
| Left for later findings | 1,455 alpha, half of it per finding |

If nobody finds anything in 90 days, the team knows that a paid race did not break its rule. That is evidence, not proof of safety.

## Who pays, and how much

**First customers: teams that are about to launch.** 15 of the 142 subnets alive at that block had registered in the last 30 days, and 27 in the last 60. Each of them paid a registration cost and committed to a reward rule at the same time.

**Price.** The minimum is 5% of the current subnet registration cost, and never less than 10 TAO. A team can always burn more, and the reward grows with it. For a live rule we advise at least one day of the subnet's own miner pay, worth 9.59 TAO on the median subnet, because the reward competes with [using the flaw](#why-report-a-flaw-instead-of-using-it). For comparison, one audit firm puts a simple token contract at [$5,000 to $20,000](https://www.sherlock.xyz/post/smart-contract-audit-pricing-a-market-reference-for-2026).

A live rule can only be listed by the coldkey that owns that subnet on chain. Its pack says `SUBNET = 34`, for example, and counts for nothing until a listing by the owner has named it. After that, anybody can add to the reward.

**Free pilots have no budget.** We run our own reference search on a team's rule and hand over the result. No miner is paid, so there is nothing to farm.

## What emissions are for

Bittensor pays miners only in newly issued alpha. Loophole's miner emission is therefore the payment rail for listings, not a subsidy. A burn takes alpha out, and a finding puts a smaller amount back.

By default the chain gives [41% to miners, 41% to validators and their stakers, 18% to the owner](https://www.bittensor.com/docs/concepts/emissions). Validators earn by agreeing with the others on who is owed what, and a replay of every claim is how each of them finds out. The owner share pays for building target packs, and for one listing that never ends: [our own payout rule](../targets/loophole_payout/SOURCE.md). The smallest listing burns 3,637 alpha, as much as that share brings in 2.8 days (at most 1,296 alpha a day), and it stays open for 90. So whoever finds a way to be paid without finding a flaw can sell it to us. Weight that no finding earns goes to the owner's UID, where the chain burns it. The same page says that burning miner emission does not lower a subnet's share of network emission.

**From fees to demand for alpha.** Every listing is a purchase on the open pool followed by a burn. If one in four newly registered teams listed at the minimum (our assumption), that is about 4 listings a month. They would burn 11% of the alpha that validators and the owner receive in the same month. Matching all of it would take about 35 minimum listings a month. So the plan has two steps: launches first, then rule changes on live subnets, which come back: [11 of the 24 teams](closed-holes.md) that closed a hole in the last 12 months did it more than once.

## What a miner earns

**When no rule is listed: nothing, and it costs nothing.** Searching happens off-chain. A miner needs a registered hotkey only to commit, so it can search first and register when it already holds a finding.

**When a rule is listed:** with a 0.1 TAO registration price (our setting, the mainnet median is 0.025), one first finding pays for 59 registrations. The real cost is the search. We assume 0.1 TAO of compute and time per rule, and that 30% of listed rules have a hole somebody can find. Neither number is measured, so here is the range:

| Expected TAO per listing | 3 equal miners | 5 | 10 | 20 | Breaks even at |
| --- | ---: | ---: | ---: | ---: | ---: |
| 10% of rules have a hole | +0.09 | +0.01 | -0.05 | -0.08 | 5 equal miners |
| 30% | +0.46 | +0.22 | +0.05 | -0.04 | 14 equal miners |
| 50% | +0.83 | +0.44 | +0.14 | 0.00 | 20 equal miners |
| 30%, and the team takes the first finding itself | +0.17 | +0.05 | -0.04 | -0.09 | 7 equal miners |

The last row is a team that knows a flaw in its own rule and claims it with a hotkey of its own. That is a discount: the listing costs it 8.41 TAO instead of 14.30. The next finder gets 727 alpha, or 2.97 TAO. What a listing has left is public, and a commitment names its rule, so a miner sees both before it registers.

If a search costs 1 TAO, the 30% row supports fewer than 2 miners at the minimum fee. Harder rules need larger burns. At the start this is a bounty, not a salary.

**Why not pay the closest attempts?** A miner that submits ordinary work scores G = 1.0 without searching. Any reward for "closest" pays that miner, and pays it again for every extra hotkey. We also looked at paying for better scores on old, already fixed rules. Our own search on the Taoshi rule stops improving after about 300 tries ([table](../targets/taoshi_sn8/SOURCE.md)), so that would pay almost nobody for real progress. What keeps miners watching is the open budget: an unfound hole still pays up to 90 days after listing.

**A second finder may wait forever,** if the team never ships a fix or does not separate two flaws in its pack. [How claims wait](incentive-design.md#claims-that-wait-for-a-fix).

## Can an owner plant a hole and collect?

It can, and it loses money. It burns 3,637 alpha and gets back at most 2,909.

| Owner's result at the minimum fee | Profit |
| --- | ---: |
| Plants one hole, wins the first finding | loses 8.41 TAO |
| Keeps planting until the whole budget is its own | loses 2.75 TAO |
| Same, if we paid out 100% of the burn | 0 |
| Same, if we paid out 125% | gains 3.4 TAO |
| Same, if somebody else had paid the fee | gains 11.5 TAO |

The number of hotkeys it uses does not matter, because the budget is per listing. Holding our alpha does not help either. The burn makes those holdings scarcer, which shrinks the loss toward zero, but never turns it into a profit. Selling our alpha first, so that the fee burns more of it, does not help either.

**Why that holds.** Take a pool with product K, A alpha in it, H alpha already held by the owner, B alpha burned, and a payable share c. The owner's profit is

```text
-K × [ 1 / (A + H - (1 - c)B)  -  1 / (A + H) ]
```

which is negative for every fee, every pool and every H **as long as c is below 1**. We use 0.8. This leaves out swap fees and other traders. The tests check fees from 10 to 1,000 TAO, four pool sizes, holdings up to ten times the pool, and every share of the payout.

**The exact limits.** Planting starts to pay when any of these is true:

- the payable share plus any top-up from emission reaches 100% of the burn;
- somebody else pays more than about a fifth of the fee. The network still pays out less than was burned, but the sponsor was cheated. So a sponsor should only back an owner it trusts;
- the alpha price rises enough between the burn and the payout. Then simply buying the same alpha would have earned more, so planting is still the worse choice.

**Why not cap the reward by what the subnet paid to register?** That money is already spent. An owner with a two-year-old subnet would plant for free. Only a new burn deters.

## Why report a flaw instead of using it?

A miner on a live subnet can use the flaw quietly. Miner pay is a fixed pot, so the edge fades as others copy it, and it ends when the owner patches or somebody else reports it. Whoever reports second gets nothing.

Example: a median subnet, a flaw that earns 2.0 times ordinary work (BitMind's cheapest-tier flaw, as we measured it), and a miner with 10% of the pay. Reporting first is worth 5.89 TAO at the minimum fee. Using the flaw earns about 0.78 TAO a day.

**Reporting at once wins if the flaw is expected to last less than 7.5 days.** BitMind's lasted two days from release to fix, which is one case, not an average.

| Report at once if the flaw would last fewer days than | 5% of the pay | 10% | 25% | 50% |
| --- | ---: | ---: | ---: | ---: |
| Flaw earns 1.2x | 65.3 | 34.8 | 17.2 | 13.5 |
| 2.0x | 13.6 | 7.5 | 4.1 | 3.7 |
| 3.5x | 5.8 | 3.4 | 2.1 | 2.2 |

**Where reporting loses.** A large miner with a strong flaw that nobody else is close to finding earns more by staying quiet. If the flaw lasts 30 days on average, the miner above makes more by waiting. The owner can move the line: a burn of 30 TAO instead of 14.3 stretches 7.5 days to 16.2. And if the rule is not listed, reporting pays nothing at all. This is why the first customers are teams that have not launched, where there is nothing to exploit yet.

**Before the launch, waiting is a bet.** Why show a hole in a rule that is not live yet, and not keep it for the day it is? Because until then nobody can use it, and the reward is on offer now. Who waits gets nothing if another miner shows the hole first, or if the team changes the rule. After that the hole still has to last: in the example above more than 7.5 days, with 10% of the miner pay in hand from the first day.

## What we tried against it

| Attack | Result |
| --- | --- |
| Owner plants a hole, with one hotkey or many | Loses at least the unpayable fifth of its burn in alpha |
| Owner holds a large part of our alpha first | Still loses, by less |
| Owner lists, gets the finding, and ships a fix to avoid paying | A debt is booked in the round that judges the claim, and nothing the owner does after the commitment stops the payment |
| Owner knows a flaw and claims it first | **Works.** It takes the 40%, and the next finder gets 20% instead of 40%, [half as much](#what-a-miner-earns). The owner still loses at least a fifth of its burn |
| Owner plants a hole in a rule that a second lister also funds | **Works.** Every listing pays the finding. With 1,000 alpha of its own and 4,000 of a sponsor, three planted flaws return 3,500 |
| Owner never ships the fix, or merges two flaws into one | **Works against the second finder**, who is not paid. The owner gets nothing back. If it is also a miner, more of the budget is left for its next claim, still at most 80% in total |
| Owner sends a vague file early, then writes a pack that reads it as the move a miner found | **Works if validators accept that pack.** It gets back at most what the finding is worth, and [the pack shows it](incentive-design.md#moves-the-pack-cannot-read-yet) |
| Owner names a pack that nobody has while miners search, to stop paying | Nothing changes. The listing pays with the last pack that validators accepted. A claim may [wait up to a day](incentive-design.md#a-fix-goes-on-chain-first-and-is-shown-second), on a private rule up to a day after the embargo |
| Somebody reads the fix in the owner's next pack and claims that flaw | Earns 0 if validators accept that pack within a day. [The hash of the fix was on chain first](incentive-design.md#a-fix-goes-on-chain-first-and-is-shown-second) |
| Somebody reads the fix in the owner's own repository, before its hash is on chain | **Works.** It takes the 40%. So the hash goes first, for the price of any small burn |
| Somebody lists the same rule cheaply to capture or split a finding | Only adds money. Each listing pays its own half, so the first listing pays what it would have paid alone. The same if the stranger names a newer pack that validators have accepted: one pack judges a cycle, every listing that names an older one follows it, and [knowing more flaws never lowers a payment](incentive-design.md#limits-of-this-rule) |
| Somebody opens thousands of tiny listings | Below the minimum fee a burn opens nothing, and a rule without a funded listing is never replayed. 3,000 of them in a round cause no replay |
| A flaw is claimed again under a new listing, or on the next version of the rule | Earns 0. The ledger belongs to the rule and all its versions, not to a listing |
| Miner registers 20 hotkeys at once for tweaked copies | Costs 38.7 TAO, because each registration raises the price by 26%. The copies are one finding, so they share one reward |
| Miner sends ordinary work and hopes for a consolation prize | Earns 0, the slot is burned |
| Miner sits on a flaw | Pays only in the cases above |
| Minority of validators pays a friend | Moves nothing on our [local node test](localnet.md#three-validators-one-of-them-dishonest): a liar with 35% of the stake, or 32% at Checkpoint 2, lost all its dividends |
| Majority of validators pays a friend | **Works.** It can take the whole miner slot, listing or not. Anybody can recompute the debts and see it, but the chain follows the stake |
| Somebody lists another team's live rule as "not launched" to get it attacked | **Not solved by code.** It costs at least 10 TAO, but validators cannot recognise edited code. They read every pack before they accept it, and should refuse a pack that resembles a live rule and does not name its subnet. A live rule belongs in a [private pack](incentive-design.md#live-rules-the-team-reads-first) |
| Somebody fills the queue so that finders wait | The oldest debt is always paid first, so a later listing never delays it. To put 30 days of debt in front of a new finder somebody has to burn 110,700 alpha, more than the starting pool holds |

## Listings in the round code

A listing is a burn with a message: who burned, for which rule, the hash of the pack, TAO in, alpha burned, and the block. Each case has one rule, and [`tests/test_listings.py`](../tests/test_listings.py) tests it.

| Case | Rule |
| --- | --- |
| When a listing counts | A claim is paid only from listings burned in an earlier block than its commitment, still open at that block, whose lister has named a pack that validators accepted |
| Several commitments in one block | Ordered by a hash that includes the later seed block, so nobody can prepare a key that goes first |
| Two listings for one rule | Each pays half of what it has left |
| The lister burns again while its listing is open | A top-up of any size. It adds to the budget and does not extend the 90 days |
| The pack changes, for example because a fix was added | Its hash changes too. The team names the hash, then shows the pack, and validators [vote on it](add-your-rule.md#how-validators-accept-it). It counts from the next cycle after more than half of the stake approved it, after every pack that was named before it, and on a private rule [one embargo and 20 cycles later](incentive-design.md#live-rules-the-team-reads-first) |
| Two listings name different packs | The newest accepted one that anybody named, and that counts already, judges the whole cycle. The other listing follows |
| Below the minimum fee, and no open listing | Ignored |
| Expired, used up, or never named a pack that validators have accepted | Pays nothing. The claim is not replayed and not recorded, so a later listing can still pay for it. A miner can see this before it reveals, and should then keep its file |
| A claim made in time, settled after the 90 days | Paid, from what that listing has left |
| Debt larger than one tempo | Carried over, oldest first |
| The chain paid somebody else | The debt stays open, because only what the chain really paid to that hotkey settles it |
| The finder lost its UID | Its debt waits, and the next one is paid |

**A validator that joins late** gets the same digits if it replays the rounds in order. All of them are public. Burns, payouts, commitments and reveals are on chain, rounds follow from the block number, and the packs are in this repository. It reads them from an archive node, because a normal one drops state after 256 blocks. [`loophole/live.py`](../loophole/live.py) does this, and `python -m loophole.testnet verify` lets anybody do it without a wallet. A strategy file has to fit on chain for this, so it can have at most 480 bytes.

## What validators compute, and from what

| Rule | Public data |
| --- | --- |
| Alpha burned by a listing | [`AddStakeBurn` event](https://www.bittensor.com/docs/tx/stake-burn): TAO in. `AlphaBurned` event of the same call: the lister's coldkey and the alpha burned. The hotkey in `AddStakeBurn` is no proof of who paid, because the caller may name any |
| Which rule it pays for | Name of the rule and hash of the target pack (`pack_sha256` in every round report), in a `System.remark_with_event` signed by the same coldkey in the same transaction batch. A new hash from the same key moves its listings of that rule. [The exact rule](localnet.md#how-a-listing-is-read) |
| Minimum fee | Subnet registration cost, in chain storage |
| Owner of a live rule | Subnet owner coldkey in chain storage |
| Finding, order, seeds | Commit block, reveal, and a later block hash, as [today](incentive-design.md) |
| Debt already paid | `IncentiveAlphaEmittedToMiners` event at the end of each epoch, without the owner's hotkeys |

Amounts are whole numbers of rao, a billionth of an alpha, so no validator needs a price feed or an opinion.

## Built and not built

Built and tested, in the round code: listings, top-ups, the minimum fee, the halving rule, the expiry, claims that wait for a fix, moves that wait for a pack that reads them, debts that become weights, findings on a live rule that its team reads first and that only the subnet's owner can put up, and a new row of weights every cycle.

**Real on a chain, on our [local node](localnet.md) and since 24 December 2026 on the [public test network](testnet.md) as subnet 770:** the burn that opens a listing, its message, the registration cost behind the minimum fee, and what each epoch paid a miner. Validators read all four from the chain. **Still simulated:** in `loophole.demo` the chain keeps burns and emission in memory, and one round of weights counts as one tempo. **Missing:** a market price for our alpha. On the test network it trades only against test TAO, which is handed out by hand. Two limits come from the chain. An epoch that covers more blocks than usual overpays a little. And if the validators that set weights hold less than half of the active stake, no miner is paid at all. Our subnet turns encrypted weights off, because they would pay a tempo late and there is nothing to hide: every row follows from public data.

## Sources and assumptions

All read on 22 December 2026.

| Number | Source |
| --- | --- |
| Registration costs, alpha prices, miner pay per subnet, TAO in dollars, subnet ages | [`evidence/chain-snapshot.json`](../evidence/chain-snapshot.json), read from the public node `entrypoint-finney.opentensor.ai`. `python scripts/chain_snapshot.py` reads it again |
| 41/41/18 split, up to 1 alpha per block for participants, 360-block tempo, burned emission does not change a subnet's share | [Emissions](https://www.bittensor.com/docs/concepts/emissions) |
| Registration cost goes into the new pool, starting price is the median | [Running a subnet](https://www.bittensor.com/docs/guides/subnets) |
| Each registration raises the price by 26% | [Registration burn](https://www.bittensor.com/docs/guides/mining/burn) |

The dollar price is the value the chain's own oracle had accepted at that block. The official guide still lists a 1,000 TAO minimum registration cost. The chain itself returned 286.0, and we use the chain.

**Assumed, not measured:** Loophole's starting pool, the 0.1 TAO registration price, search cost, how often a listed rule has a hole, how many teams would list, and how long an unreported flaw survives.
