# What we found in other subnets of this hackathon

Five teams changed their rule after they heard from us, four of them the same day. On a sixth, Quench, the search found nothing new, and a weakness that we saw by reading is fixed. Stoa kept its reward formula and fixed how it runs rounds, also the same day. [Back to the README](../README.md).

## Three holes, closed the day they were found

[Assay](https://github.com/AncungAulia/assay), another subnet in this hackathon, pays miners to catch wrong answers from data APIs. Aulia, who owns it, asked us to test its scoring. On 26 December 2026 Loophole's search ran on the real scoring code, in a simulation of its sellers, prices and rival miners. An ordinary miner wins 18 of 48 rounds there.

In version 4, one wrong price counted again for each spelling, such as `ETH` and `eth`. A right price could pass as an error through its time stamp. We had guessed both from the code and let the search try them. All 7 runs used the first, one also the second, and their plans won 36 to 48 rounds. [Version 5](https://github.com/AncungAulia/assay/commit/6ccfbff57d0a28bfd47abc519f03af937678027d) closed both.

In version 5, an error that Assay had planted to check its miners could count twice: once by its field name, once with the name left empty. For version 4 we had guessed that two fields might do that, but not the empty one. The search found it in all 4 long runs and none of the 5 short ones, before we read the new code. Those plans won 31 to 34 rounds. [Version 6](https://github.com/AncungAulia/assay/commit/fe392ab96928fd8b50eb294d06b6f1aafa9513d3) closed it.

[What the searches printed](../evidence/assay-runs.txt), with every plan and the rounds it won.

## ClearNet changed its rule

In our offline simulation, Loophole's search found that one operator could take about two thirds of the weights in [ClearNet](https://github.com/koredeve/clearnet-subnet), another subnet in this hackathon, by sending different solver settings from six hotkeys. Reading the code, we then saw that a single coldkey was enough. ClearNet confirmed it and closed the single-coldkey case [the same day](https://github.com/koredeve/clearnet-subnet/commit/4cf6618c990522ec8bb930d15580b37f4e934bb5): only the best plan from each coldkey now enters scoring. Separate coldkeys remain a limit that ClearNet documents.

## Closed before the first live scoring

[Clearance](https://github.com/OoJae/clearance-subnet), another subnet in this hackathon, pays the miner with the best forecasts. We read its public rule on 25 December 2026. A leader that lost the crown was still paid for some weeks, so it could lose on purpose to its own second hotkey, again and again, and refill that pay.

OoJae, who owns Clearance, tested this in a simulation with the real code. A beaten leader that had done this, and then came back to within 2% of the better miner, kept about 41% of the pay over the next 13 weekly results. An honest one kept about 4%. The same evening [the rule changed](https://github.com/OoJae/clearance-subnet/commit/0580aa26e2d919ad6ba0568d429526bf76fd80d8): only the current leader is paid.

We found this one by reading. Then we wrote [a short version of the rule](../evidence/clearance/SOURCE.md) as a pack, and Loophole's own search found the hole too, in [11 of 11 runs](../evidence/clearance-runs.txt). With the new rule it finds none in the same 11. The short version is our text, not Clearance's code, and its miners are simulated.

## Edar: who registered first goes first

[Edar](https://github.com/PugarHuda/edar) pays miners for better orbit forecasts. Our search played 24,000 plans on our own version of its rule and found nothing. Reading the code afterwards, we found one hole by hand: a lottery put accounts that started in the same round in order, so four accounts had four tickets. Edar [closed it](https://github.com/PugarHuda/edar/commit/e703c83cb2f3e0335c7f003d7989e992437c9dc5) the same day: who registered first goes first. [Its own notes](https://github.com/PugarHuda/edar/blob/main/TESTED.md), with its numbers for both results. Our simulation is not public.

## Proof-of-Quote: the same gaps for every miner

[Proof-of-Quote](https://github.com/Emart29/proof-of-quote) pays for answers with quotes from a document. Each miner's document had its own gaps, so an owner with several keys could compare them and see which lines were true. We had this idea while reading, and gave it to the search as one move. One of six searches found that it pays with three keys. Proof-of-Quote [shared the gaps between its miners](https://github.com/Emart29/proof-of-quote/commit/a5af9ac5bbdf6fcefb1f0327ca0427f0f6b86f70) the day after we sent the result, and wrote [its own notes](https://github.com/Emart29/proof-of-quote#readme). Our simulation is not public.

## Stoa: a slow answer could delete lost rounds

[Stoa](https://github.com/Zerox1001/stoa-prediction-subnet), testnet subnet 794 and another entry in this hackathon, pays miners to forecast whether a crypto price will move more than usual in the next hour. Its owner, Zerox, agreed to a check.

**The search found no hole.** In 17,600 tries on our own version of the scoring rule, no plan reliably earned 1.2 times as much as Stoa's own reference miner at the time. In the same simulation, a key that never looks at prices and always says 0.42 still earned about a third as much as that miner, and Stoa [lists this as a known limit](https://github.com/Zerox1001/stoa-prediction-subnet#known-limitations).

**We saw the problem by reading the code.** At each new hour the validator first asked every miner for a new forecast, and only then scored the finished rounds. A round that waited more than 60 seconds was deleted. So a miner that had lost could send its next answer very slowly, until the lost rounds were gone. In our simulation, one key that did this took about 90% of the pay. The search could not have found it, because slow answers were not among its moves.

Stoa [closed it](https://github.com/Zerox1001/stoa-prediction-subnet/commit/48042b94e0d71cb9a437008360032d6df9ab1c9b) on 30 December 2026, the day we told it. Finished rounds are scored first now, all miners together get at most 15 seconds, and a late round can still be scored for up to 24 hours. The reward formula did not change.

While reading that fix we noted three smaller things. Stoa [changed all three](https://github.com/Zerox1001/stoa-prediction-subnet/commit/0a1ed87cb88a9124b0a7e1a1c2d56a434da138eb) on 1 January 2027: its miner answers only validators that it trusts and that hold a permit, its validator refuses compressed answers, and it no longer stops at 100 open connections.

We only read Stoa's code. We did not run it, and we sent nothing to its network. Our simulation is not public.

## Quench: one old hole, then nothing new

[Quench](https://github.com/fexx301/quench), testnet subnet 692 and another entry in this hackathon, pays miners to translate C to safe Rust. The translators of a round share one slot, and copies of the same work are meant to be paid once. Its owner asked us to test that. We wrote [a short version of the rule](../evidence/quench/SOURCE.md) from the public text. None of Quench's code ran, and nothing was sent to its network. The same search ran on three versions, with 7 runs and 6,000 tries on each:

- **Version 3: an old hole, in 7 of 7 runs.** One translation under five padded keys earned 1.6 times as much for its cost as an honest miner. Quench's owner had already found and closed this hole, and had told us about it. So it checks our search and is not a find of ours.
- **Version 5: nothing over our bar of 1.2.** The best plan earned 1.04 times as much for its cost as an honest miner, on average.
- **An early version 6: nothing.** All 7 runs ended at a single key, paid the same as an honest miner. We searched [`e5487e4a8b`](https://github.com/fexx301/quench/commit/e5487e4a8b17a31d926c08ee7b9ff1c98cdf30f4) on 30 December 2026. Quench changed the rule five more times before the release on 31 December, and we did not search the released version.

**One weakness came from reading, not from the search.** Version 5 took the size of the work from the C. Good Rust can be much shorter than its C, and then padding still hid copies. We measured that by hand: for 2 of our 16 translations, six padded keys were paid like two honest miners, which about breaks even after the cost of the keys. On the early version 6 they are paid like less than one honest miner.

Quench then [measured it with its own code](https://github.com/fexx301/quench/blob/main/docs/copying.md). On five of its live tasks, with Rust written as short as possible, the best disguise for six wallets was paid like 3.72 honest translations on average under version 5, and like 1.02 under the released version 6. The same page lists what version 6 does not stop.

[What the searches printed](../evidence/quench-runs.txt), with the best plan of every run. Our version is small: four C programs, three honest rivals, and no breakers or proofs.
