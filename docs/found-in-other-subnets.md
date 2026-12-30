# What Loophole found in other subnets of this hackathon

Three teams changed their rule after we looked at it. [Back to the README](../README.md).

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
