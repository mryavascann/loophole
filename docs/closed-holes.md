# How often do teams have to close a hole in their reward rule?

**At least 24 of the 119 live subnets with public code did it in the last 12 months, and said so in their own commits.** That is one in five. On 17 of them the rule had been live before the fix. Together they closed 47 separate holes in 49 changes, and **11 of the 24 had to do it more than once**: Leadpoet seven times, Desearch and Gittensor five. [evidence/closed-holes.csv](../evidence/closed-holes.csv) links to each change.

Eight of them, each in one sentence and with the numbers its team published:

| Subnet | Closed | What was paid without the work |
| --- | --- | --- |
| [Hippius (SN75)](https://github.com/thenervelab/thebrain/pull/56) | August 2026 | Splitting storage over many small nodes: 90 families of nodes, with about 15 GiB each on average, took 38.7% of the storage emission between them |
| [Almanac (SN41)](https://github.com/corvxai/almanac/pull/68) | November 2026 | Running one agent many times: 24 UIDs with near-identical predictions took 74.8% of the forecasting share |
| [Swarm (SN124)](https://github.com/swarm-subnet/swarm/pull/244) | November 2026 | A submission carried a table over all 4.3 billion seeds, so it knew each test world in advance |
| [Leadpoet (SN71)](https://github.com/leadpoet/leadpoet/commit/57d071e25c7c9d430e750a631cb27abfbb9e91f1) | May 2026 | A company's bare LinkedIn page counted as proof that it wants to buy. For one customer 40 of 56 proofs were such pages |
| [Verathos (SN96)](https://github.com/verathos-ai/verathos/commit/5278f0057d767a2462f1adfa09f5c608377bc8cf) | May 2026 | The same receipts, collected from several endpoints, counted 7 to 8 times |
| [Desearch (SN22)](https://github.com/Desearch-ai/subnet-22/pull/352) | May 2026 | A precomputed answer lost only its speed score and still earned about 80% |
| [Pareton (SN10)](https://github.com/Pareton-ai/pareton/pull/199) | October 2026 | Cutting the slowest answer short after a few tokens made the whole group look faster |
| [InfiniteQuant (SN89)](https://github.com/DeltaCompute24/InfiniteQuant-Subnet/pull/4) | June 2026 | Sending the same winning calls from many slots multiplied the pay. This rule is one of [our targets](../targets/infinitequant_sn89/SOURCE.md) |

These teams did the right thing: they found the hole, closed it and wrote it down.

## How we counted

- **Which subnets.** All 142 that were live in our [chain snapshot](../evidence/chain-snapshot.json) of 22 December 2026. 119 name a public repository on chain that opens.
- **Which changes.** Commits and pull requests from 23 December 2025 to 22 December 2026 that touch scoring, reward or weight code and whose text speaks of gaming. Of 1,082 such changes 613 were read, at least 15 per subnet where there were that many, and all of them where none of the first ones counted.
- **What counts.** The team's own text describes a concrete behaviour that is paid more than it deserves, a miner can do it, and this change stops it. General hardening, reports and settings that are off do not count.
- **Two readers.** A change is in the list only if two readers marked it without seeing each other's answer. The readers were AI agents with written instructions, and the eight above were checked against their source once more.
- **Live before the fix.** The changed lines had been in the public code for at least a day while the subnet was registered.

**It is a lower bound.** Holes closed without a word, or in private code, are not visible. We read the repository that a subnet names on chain today, so BitMind's fix of July 2026, the case in [our demo](../README.md#see-it-work), is not among the 24: SN34 names another repository now. We also left out a few confirmed cases that we did not want to publish. The list says nothing about holes that are open today: we did not look for any.
