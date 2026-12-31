# Quench's pay for translators: scoring 3, scoring 5 and an early scoring 6

[Quench](https://github.com/fexx301/quench) is subnet 692 on Bittensor's test network. MIT License. Its miners translate C functions to safe Rust.

| Rule here | Commit | What is the same work |
| --- | --- | --- |
| `quench_v3` | `eef9181501`, 25 December 2026 | Two translations are compared by how much of the smaller one is inside the larger |
| `quench_v5` | `f6d60d900a`, 29 December 2026 | The size of the C says how much code the work needs, and code beyond it does not count. This came with scoring 4 |
| `quench_v6` | `e5487e4a8b`, 30 December 2026, not released yet then | Of the compiled code, only what the hidden tests need is compared |

**The released scoring 6 is not here.** Quench changed the rule five more times after `e5487e4a8b`, before the release on 31 December 2026, and we did not search that version.

**This is our text, not Quench's code.** We read its files on GitHub and wrote the translators' side of the rule again. Unlike the packs in `targets/`, nothing here is a byte-for-byte copy. None of Quench's code was run, and nothing was tried on its network.

## What the search did

The hole in scoring 3 is one translation under several keys, each copy padded with useless code of another kind. **Quench's owner found and closed it before we looked, and told us about it.** So this run checks our search. It is not a find of ours.

Tries, seeds and the 1.2 bar were fixed before the first run on 30 December 2026: 7 runs and 6,000 tries for each rule. The early scoring 6 got the same tries and the same bar later that day. G is reward per cost against a miner with one key, in the fourth-worst of 20 worlds.

| | Scoring 3 | Scoring 5 | Early scoring 6 |
| --- | ---: | ---: | ---: |
| Runs that found a hole | 7 of 7 | 0 of 7 | 0 of 7 |
| Best plan, on three new sets of worlds | 1.63 to 1.64 | 0.97 to 1.00 | 1.00 |
| The same plan with every copy really compiled | 1.59 | 0.97 | one key, no copies |

The best plan on scoring 3 earns 0.74 on scoring 5. [What the runs printed](../quench-runs.txt), and `python scripts/quench_runs.py` repeats all 21 in two or three minutes.

The searches ran on this pack before we named scoring 5 as the fix of scoring 3 and added the example. The rule, the moves and the numbers are the same.

## Short Rust: by hand, not by the search

Scoring 5 took the size of the work from the C. Reading it, we expected that padding would still hide copies of Rust that is much shorter than its C. After the search we measured that by hand, with every copy really compiled. For 2 of our 16 translations, six padded keys were paid like 2.04 and 1.97 honest miners. Next to three rivals that is 1.53 times one honest reward, and 1.02 times after the cost of the keys, which is under our bar. On the early scoring 6 the same copies are paid like 0.88 and 0.92.

The search uses one recipe for all programs, so it never tried to copy only where the Rust is short.

Quench then wrote Rust as short as it could and [measured the case with its own code](https://github.com/fexx301/quench/blob/main/docs/copying.md). On five live tasks, the best disguise for six wallets was paid like 3.72 honest translations on average under scoring 5, and like 1.02 under the released scoring 6. The same page lists what scoring 6 does not stop.

## Real and simulated

| Real | Simulated or simplified |
| --- | --- |
| The two measures of likeness and their lines, the split of the slot, the marks for speed and size | Four C programs of ours and four translations of each, in [`programs/`](programs). Each gave the same answers as its C on 6,000 inputs |
| Every count in `pieces.json`, compiled with zig 0.17.1 and rustc 1.100.1 and run for its cost. The tests count the source again, the compiled half needs both compilers. `needed.json` comes from a small reader of ours that switches operations off, and it ran on our own programs only | Quench uses rustc 1.95.0, and its own programs come from a generator |
| What each move does to a copy, alone and next to seven others | Added parts are summed, not compiled for every plan. In 120 random plans the pay was off by more than 10% in 1 on scoring 3 and in 4 on scoring 5, so the best plan of each was compiled for real. In another 120, none was that far off on the early scoring 6 |

- **We chose the moves:** more keys, unused source, compiled code that never runs, and lines between statements. Finding nothing on scoring 5 or 6 says nothing about others.
- **One recipe for all programs.** A plan cannot copy one translation and leave the next alone.
- **Not here:** breakers, canaries, proofs, the 20-round window and the audit. So this tests how copies share a slot, not what scoring 5 and 6 changed for proofs.
- **Cost:** one unit for the translation and 0.1 for each further key. That is our assumption. For the best plan on scoring 3, free keys give 2.30 and a cost of 0.5 gives 0.77.
