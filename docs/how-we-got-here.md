# How we got here

We spent two weeks sharpening the axe before cutting: deciding what deserved to be built, and trying to kill it before anyone else could. This page is the record, including the parts where we were wrong.

## In numbers (4 to 20 December 2026)

| | |
| --- | --- |
| Idea cards written | 147, holding at least 100 distinct ideas |
| Days on which idea rounds ran | 4, 8, 15 and 19 December |
| Gallery entries browsed | 316: 149 from the earlier Subnet Ideathon, 167 from this event |
| Subnets read from the chain | 133, every subnet live on 5 December |
| Subnets whose scoring code we opened at random | 15, and 10 of them already carried visible anti-gaming measures |

Most of the reading and arguing was done by separate AI model runs that shared no context: one wrote ideas, another only looked for the flaw that kills them, a third had to explain the product back after reading a few lines. We decided what to do with the results.

## What we threw away, and why

- **Someone already does it well.** An explainer for miners who earn nothing: [Preflight](https://github.com/Adwaitbytes/preflight) covers it with 27 rules.
- **The data said no.** A tool that corrects outdated settings in subnet documentation: none of the 15 subnet READMEs we opened stated those settings in the first place.
- **It did not need Bittensor.** A dubbing tool whose own card admitted it would work the same without the network.
- **The race was unnecessary.** Hunting sandwich trades on chain: finding one costs no more than checking one, so a validator needs no miners. A reward rule is the opposite. Checking one strategy takes seconds, while the space of strategies has no fixed list.

## Why Loophole stayed

On 5 December we drew 15 subnets by lot, from the 120 that named a repository, and read their scoring code. 10 already carried their own measures against gaming. Teams talk about it in public:

- BitMind changed its video rewards two days after release, because the top two miner groups were submitting only square video ([commit](https://github.com/BitMind-AI/bitmind-subnet/commit/922689a052c476fdce6d6821acea016431e04d1c)).
- ORO rebuilt its competition after agents hid answers in their code ([post](https://oroagents.com/blog/how-we-stop-miners-from-abusing-our-incentive-mechanism)).
- InfiniteQuant added a penalty for copying one winning trade across many slots ([PR](https://github.com/DeltaCompute24/InfiniteQuant-Subnet/pull/4)).
- Gittensor closed a way to escape collateral by adding a label just before a merge ([PR](https://github.com/entrius/gittensor/pull/121)).
- Macrocosmos put it plainly: "Miners are incentivized to break your system to obtain the largest rewards" ([post](https://macrocosmosai.substack.com/p/how-do-you-build-a-robust-subnet)).

Today that search happens on mainnet, with real emissions. Tools that replay a fixed list of attacks exist. [Bitsec](https://github.com/Bitsec-AI/subnet) (SN60) runs a contest for agents that find code vulnerabilities, and has [reviewed subnets](https://github.com/Bitsec-AI/subnet-reports) with them. We did not find a subnet whose miners compete on reward rules, with each claim replayed on the target's scoring code.

## The finding we had to take back

On 8 December our own measurement said that splitting one GPU across three identities on REAX earned about 2.7 times what an ordinary miner earns. It became our favourite example, and the first version of this prototype accepted it.

While reviewing the code on 20 December we read the rest of REAX's validator. It measures each identity's speed and pays in proportion, so three identities on one GPU split one GPU's pay. With that pay formula included, and the GPU's speed split evenly between the three, the number drops to **0.90**. The shared-GPU claim was wrong: REAX's pay rule already accounts for it. The mistake was in our simplified copy.

Two rules came out of this and are now part of the product:

1. A claim is judged by the target's own scoring functions, unmodified, and a pack must say which payout checks it assumes instead of running.
2. The false claim stays in the demo as a permanent test. Round 4 has to reject it, every time.

## Other corrections

- We discarded our first blind comparison of ideas. One card presented a paper calculation as a measurement, and all six AI readers ranked it first. After the correction all six ranked it last.
- "Nobody has built this" was wrong once. A project we had missed turned up the next day, and the idea we had ranked first was dropped.
- Our first BitMind baseline was wrong. It was a miner that sends 480p to every challenge, and that habit was itself a second flaw BitMind fixed in the same commit, so we showed square video at 1.8x and missed the other flaw. Against a miner that sends what was asked, square video earns about 3.6x and always sending 480p about 2.0x. Our payout rule also treated the two as one finding, and it now pays per flaw.
- A separate AI code review on 22 December found that a pending commitment could be copied and cashed in by someone else, and that one absurd number could crash a round. Both are fixed, and both are now tests.
- Our payout rule forgot verified claims that it did not pay. A fresh review, by an AI judge that had not seen our notes, played the real customer's case, where no fix is known yet: the finder of a second flaw got nothing, and after the fix a copycat could be paid for its work. Such claims are now recorded and settled in commit order. The self-audit was at 9 of 9 at Checkpoint 2 and is at 17 of 17 now.
- Our packs decided what a miner was allowed to find. A file the pack could not read was thrown away as invalid, although an unlisted move is what a team pays for. We saw it when we asked why a team would not simply run our search itself. Such files now keep their place and are judged once the pack reads them.
- Our packs taught the reader how to cheat. A pack with a fix holds a working example of the flaw, and a fresh review showed that whoever sent the example back was paid for it. The hash of a fix now goes on chain before anybody can read the pack, and only earlier commitments are paid for what it closes.
- "One flaw is paid once" was true for a fix that came in one piece. A fresh review closed BitMind's two flaws one after the other and saw three payments for them in half of its runs. A file is now judged against every fix, and the test plays random orders of claims and fixes against the rule in one sentence.
- Drop conditions are written down before a measurement starts, so a disappointing result cannot be explained away afterwards.

The public history of this repository starts on 22 December. Code from 20 December was cleaned up and imported in one commit.
