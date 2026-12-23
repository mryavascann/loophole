# Incentive design and threat model

Loophole's commodity is a **verified, reproducible counterexample to a reward rule**: a strategy that earns more per unit of cost than ordinary work, demonstrated on the target subnet's own scoring code. Miners search what the target's pack lets a miner do. A move the pack cannot read yet [keeps its place](#moves-the-pack-cannot-read-yet) until a later version reads it.

The whole design is in three short parts: [one round](#one-round), [the number](#the-number) and [who gets paid](#who-gets-paid). The rest is special cases, attacks and limits.

## One round

1. **Target.** A target pack wraps a subnet's scoring code, unmodified, together with a cost model and a synthetic workload.
2. **Commit.** Miners search the rule off-chain and commit a SHA-256 over their hotkey, a random salt and a strategy file. The strategy is data (JSON), not code, so a validator never executes anything a miner wrote.
3. **Reveal.** After the window closes, miners reveal the salt and the exact bytes. A reveal that does not match is refused and does not use up the slot.
4. **Verify.** The validator derives 20 seeds from the hash of a block that did not exist when miners committed, builds 20 worlds, and replays each strategy next to an ordinary miner in the same world.
5. **Pay.** Each new finding is paid from the [listing](economics.md) that funds the rule, as a debt that weights settle over the next tempos. What no debt claims goes to the subnet owner's UID, which Bittensor burns. A rule without a funded listing is not replayed.

## The number

```text
G = (reward of the strategy / its cost) / (reward of an ordinary miner / its cost)
```

A strategy counts as a finding when the **fourth-lowest G of 20 worlds is at least 1.2**. Using the fourth-lowest value instead of the mean means a strategy must win almost everywhere, and a few lucky worlds cannot carry it. Ordinary work has to score between 0.9 and 1.1 by the same yardstick or the round stops, and the BitMind tests also pin that miner's reward and cost to a hand calculation from the published rule.

## Why miners search and validators only check

A validator can list the 729 delivery plans of the BitMind target. It cannot list a trading schedule: in the [Taoshi target](../targets/taoshi_sn8/SOURCE.md) six orders give 2.5 × 10^29 strategies, and checking one takes under 0.2 s. Whether a miner finds the flaw there depends on how well it searches. After 100 tries, random picks reached 1.2 in none of 10 runs and our reference search in 7. After 300, the reference search reached it in all 10. Search is the work and it stays off-chain. The validator's cost is one replay per submission, plus one for each version of the rule and one for each known flaw, to decide what was found. It does not grow with the length of the search. When a pack changes, every recorded claim of that rule is judged again once.

## Who gets paid

- **First verified finder.** Commit block order decides, across all rules of a target, and inside one block a hash that includes the later seed block. Reveal order does not matter.
- **One root cause, one reward.** A target lists its known flaws. For each one there is a version of the rule: the fixed one, with only that flaw put back. A strategy shows a flaw if it still scores 1.2 there. Each flaw is paid once, to the first strategy that shows it.
- **One flaw is paid once, in however many steps a team closes them.** A strategy also shows the flaws that earlier fixes closed. If it still works after such a fix, only what the fix took from it counts. What stays under 1.2 after the fix is not subtracted, because a rule without a flaw can leave that much too. So the steps can move what a file earns from a flaw by up to 0.2. If that moves it across 1.2, they decide whether this file is paid for the flaw or the next one that shows it. A payment stands, and the flaw it was for is not paid again. If a fix opens a new flaw, that one is paid like any other.
- **Paid per flaw.** Each flaw takes half of what is left in the listing, so 40% of the burn, then 20%. A strategy that is first to show two flaws is paid for two. Splitting it over two hotkeys, or merging two strategies into one, never changes the total.
- **No fix yet?** Then nobody can tell two flaws apart. The first verified claim is paid and later ones wait, as described next.
- **The ledger belongs to the rule, not to one version or one listing.** A plan that still works on the next version is the same open flaw, and nobody is paid for it again.

### Claims that wait for a fix

A real customer has no fix when miners start. So this is the normal case, not the exception.

1. Every claim that reaches 1.2 is recorded in commit order, paid or waiting. Before a fix is known only the first is paid. Paying each one would let a miner sell one trick in rising steps.
2. When a pack with a fix counts, validators settle before they judge anything new. They replay each recorded claim on its own blocks, and each flaw goes to the earliest claim that showed it. That claim is paid now if it was not paid before. The first payment counts as one of the flaws its strategy shows.
3. A copy that was committed later gets nothing, even if it is the first commitment after the fix. The next section says why.
4. If a fix closes one flaw and leaves another open, a new claim on that version waits for the next fix.

Example on BitMind's released rule, with the fix hidden at first. A square-frame plan for 720p only arrives first and is paid. Always sending 480p, a different flaw with a higher gain, arrives second and waits. When the fix ships, the second miner is paid for the cheapest-tier flaw. Someone who copies its public file and commits first in that round gets 0.

**The work is bounded.** A hotkey can have one waiting claim per rule version, and each recorded claim is replayed only when the pack changes or its wait ends. In our test 256 waiting BitMind claims, one for every UID of a full subnet, took 13 seconds to settle if each came from a round of its own, and 2.5 if all came from one. More claims need more registrations.

**What a team can do with it.** A team that never publishes a fix, or registers one fix for two flaws, leaves the second finder unpaid. It gets no alpha back for that. A waiting claim has no deadline. If the listing expired in the meantime, it still pays the claims made in time.

### A fix goes on chain first and is shown second

A pack with a fix is also a manual. It holds a working example of every flaw it closes, or `check_pack` refuses it. So without another rule, whoever reads the new pack could send that example before the pack counts, and be paid for a flaw the team had found and closed itself.

**A flaw is paid only if the miner's commitment was on chain before the hash of the pack that closes it.**

1. The team names the hash of its next pack with a small burn on its open listing. Nobody can read a pack from its hash.
2. Then it shows the pack, and validators check it.
3. A claim that was committed after the hash waits until that pack counts. If the pack closes what the file does, it is not paid. If the pack reads the file and it still earns after the fix, it is.
4. If validators have not accepted the pack 20 cycles later, about a day, the claim is judged without it. On a private rule the embargo comes on top. So a hash that stands for nothing delays a claim and takes nothing from it.
5. Packs count one after the other, in the order of their hashes, and none before the claims from before its hash are judged. So no pack that was written after a claim is the first to judge it, unless validators refused all that were there before. A burn for a rule that validators do not know yet counts from the cycle in which they know it, and changes nothing before.

A finding that was committed first is paid, whatever the team names after it. A file that mixes a new flaw with one from a pack is paid for the new one. And a listing pays for its 90 days: naming a pack that validators do not have does not stop it.

**What a team can do with it.** It can call a flaw fixed that its real rule still has. Validators see that before they accept the pack: `check_pack --ledger` prints what the pack makes of every claim that waits.

**What it cannot help with.** A team that shows its fix anywhere, for example in its own repository, before it names the hash still pays whoever reads it first. The order is the team's to keep: [hash, pack, repository](add-your-rule.md#when-you-have-a-fix). The same holds for a pack that validators refuse, or accept later than that day. Nobody can tell what a pack closes if nobody accepts it, so the team runs `check_pack` before it burns.

### Moves the pack cannot read yet

A team writes its first pack from what it can think of. The hole may sit in a move that pack has no words for: in the demo, a 640x640 frame when the pack knows three sizes. Refusing that file would reward only what the team already knew.

1. A revealed file that the pack refuses, but that is a JSON object within the size limit, is recorded exactly as the miner sent it. Nothing is replayed and nothing is paid yet.
2. The revealed file is public, so the team sees what its pack leaves out. It extends the pack and names the new hash with any burn on its listing.
3. Before validators judge anything new, they read the recorded files again, in commit order and on their own blocks. A file that the pack now reads is an ordinary claim: it is paid if it shows a flaw nobody before it showed, and a copy committed later gets nothing.

**The work is bounded here too.** A hotkey can hold one unread file per target, and a file is at most 4,096 bytes (480 on chain). Reading them again happens only when the pack changes.

**What a team can do with it.** It can leave the pack as it is, or read the move only in a format that differs from the recorded file. Then the finder is not paid. The team gets no alpha back for that, and the file stays public next to the pack that ignores it. A miner lowers this risk by using the field names of the target's own code.

A team can also try to take the reward itself. It sends a file that says nothing, `{"preset": 7}`, before anybody has found the move. Later it writes a pack that reads this file as the move somebody else sent. Its file is older, so it is paid. No rule in the round can tell, because the pack decides what a file means. Validators can: they accept a pack before it counts, and `python -m loophole.check_pack my_pack --ledger ledger.json` shows them what it reads into every waiting file. On a private rule those files are sealed at first, so there [the next pack has to wait](#live-rules-the-team-reads-first) until they are open.

### Live rules: the team reads first

While a rule is live, an open finding tells everybody how to use it. So a pack can carry its team's public key and an embargo, for example `OWNER_KEY` and `EMBARGO = 60` cycles, which is three days. Then a miner does not show its file. It stores two sealed copies, in one commitment.

1. **One copy opens with the team's key.** The team reads the finding minutes after it was made, with `python -m loophole.testnet read --key my-key.json`, and sees what it earns.
2. **The other opens for everybody when the embargo ends.** It is locked with [drand](https://docs.drand.love), the public random beacon that Bittensor itself uses to hide weights until a set time. Nobody can open it earlier, and once it is stored, nobody can stop it from opening, not even the miner.
3. **Then every validator judges the claim as usual,** with the seed, the pack and the listings of the cycle in which it was made. Only the payment comes later. The team cannot stop it.

Nobody has to believe the miner or the team about the first copy. Its one-time key comes from the salted file itself. So once the second copy is open, every validator makes the first one again and compares each byte.

| Attempt | What stops it |
| --- | --- |
| Send the team garbage or another file, and collect the reward later | The copy made again differs, so the claim does not count |
| Lock the second copy for a longer or shorter time | The claim counts only with the one drand round that follows from the seed block |
| Show the file in the open on a private rule | It does not count |
| Read a finding as the team and claim it yourself | Commitments of that cycle are already closed, and a later one is behind the finder's |
| Change the pack or stop paying after reading | A pack that was named after the commitment is never the first to judge it. The listings of a cycle are fixed before it opens, and the alpha is burned |
| Read a finding, then name a fix and call the flaw known | The commitment was there before the hash of the fix, so it is paid |
| Open a listing that pays for nothing, and read what comes in | `submit` looks at the listings of the cycle before it sends anything. Without one that pays it stops, and it also stops if the hash of an accepted pack that closes this file is on chain already |
| Read a finding, then name a pack that takes an older file of your own for it | The next pack counts one embargo and 20 cycles after it was named. By then all files from before are open, and every validator can see what the pack reads into them. If they refuse it, the pack before it judges on, and the listing keeps paying |
| List another team's live rule, or swap the key in its pack | A pack that says `SUBNET` counts only once the coldkey that owns that subnet has named its exact hash. One that has a key and does not say `SUBNET` gets a note from `check_pack`, and validators who know the rule from a live subnet refuse it |
| Make a validator crash with a broken lock | It rejects that file only |
| Wait for the drand beacon to fail | Nothing is judged until it answers. A running validator still sends a row with what it owes, so the chain pays nobody twice |

The commitment names the rule, so everybody sees that somebody claims a finding. What it is stays closed. The tests play every row of this table, most of them in [`tests/test_private.py`](../tests/test_private.py).

### Why this rule

The obvious rule is to call two strategies the same if the same fixes close them. BitMind shows why that fails. Sending 480p for everything is closed by the second fix alone. Square frames for 720p requests are closed by the first alone. Square frames for everything need both, so a mix of two paid flaws would look like a third finding and be paid again.

Testing one open flaw at a time removes that. However a miner mixes, pads or weakens known flaws, the result can only show flaws from the list, and each is paid once. A new flaw cannot hide behind a paid one either. If the ledger holds the 480p trick, square frames still score with only the square flaw open, so their finder is paid.

Median G over 200 blocks. The last two plans are what our example miners find:

| Plan | Released rule | Only the square flaw open | Only the cheapest-tier flaw open | BitMind's fix |
| --- | ---: | ---: | ---: | ---: |
| Square for 720p, the rest as asked | 1.48 | **1.48** | 1.16 | 1.04 |
| 480p for everything | 1.98 | 1.16 | **1.98** | 1.16 |
| Square for everything | 3.57 | **2.93** | **1.98** | 1.16 |

### Limits of this rule

- **A broad strategy takes every flaw it shows.** If square video for everything arrives first, it is paid for both flaws, because it still earns 1.98 after the square fix. A later 480p finder then gets nothing. The flaw was already on the table, but that miner did find it alone.
- **A gain that no single flaw explains takes one flaw.** Two flaws worth 1.15 each can reach 1.2 together. The first such plan holds the one it earns most from, and the other can still be sold. Once one of the flaws is paid, a plan that needs it to reach 1.2 is refused, or the same flaws could be sold again as a mix. It is the same whether the fixes were known before the plan or came later, so knowing more flaws never lowers a payment.
- **It depends on the list.** The target's owner decides what counts as one flaw. If only one combined fix is registered, everything it closes is one finding, and the claims that waited for it get nothing more. If the pack separates the flaws later, they are judged again. If one flaw is listed twice, with two fixes that each close it, its finder is refused.
- **Results near 1.2 depend on the block.** The same plan can show a second flaw on one block and miss it on the next. A copy of a paid plan still earns nothing, because a claim must earn more from the flaw than every paid strategy does on the same block.

## Attacks on Loophole itself

`python -m loophole.selfaudit` plays 17 of these against the real round code. It had 9 at Checkpoint 2, the first nine rows. The tests fail if any of them earns anything. Attacks on the money itself, including the ones that work, are in [economics](economics.md#what-we-tried-against-it).

| Attempt | Why it earns nothing | Checked by |
| --- | --- | --- |
| Rename someone's file | It is the same finding, and the earlier commit wins | self-audit |
| Spread tweaked copies over many hotkeys | They show the same flaw, and it is already taken | self-audit |
| Resubmit an old finding next round | Ledger replay | self-audit |
| Copy a pending commitment into an earlier block | The digest is bound to the hotkey, so it opens for nobody else | self-audit |
| Commit first, pick the file after seeing others | Reveal must match the committed hash | self-audit |
| Commit and never reveal | Ignored, does not block the round | self-audit |
| Mix, pad or weaken two paid flaws into a new plan | Each flaw is tested alone, and both are taken | self-audit |
| Present ordinary work as a finding | Paired worlds and the fourth-lowest rule | self-audit |
| Claim a gain that exists only in a simplified model | The target's real rule decides | self-audit |
| Copy a waiting claim and commit first after the fix | Recorded claims are settled first, in their old order | self-audit |
| Read the fix in the team's next pack, and send the flaw it closes | The hash of that pack was on chain [before the commitment](#a-fix-goes-on-chain-first-and-is-shown-second) | self-audit, and [its own tests](../tests/test_first_on_chain.py) |
| Sell a paid plan again on a half-fixed version | It still works there, so it is the same open flaw | self-audit |
| Send a stronger use of a flaw that somebody was paid for, and wait until the team closes its flaws one at a time | The paid file is judged against every fix, not only against the last one | [random stories](../tests/test_first_on_chain.py) with one to three fixes in any order |
| Open a listing below the minimum fee and claim from it | It opens nothing | self-audit |
| Commit first, then open or raise the listing | Only burns in an earlier block than the commitment count | self-audit |
| List a rule again to be paid for an old flaw | The ledger does not start over with a new listing | self-audit |
| Copy a move the pack cannot read yet, and commit first once it can | Unread files are settled first, in their old order | self-audit |
| Reserve a place with vague files before anybody knows the move | A file is judged as it was sent, and one the pack never reads earns nothing. Only the team that writes the pack could [give it a meaning](#moves-the-pack-cannot-read-yet) | self-audit |
| Name hashes that stand for no pack, to hold up everybody's claims | Only an open listing can, for a day per hash, and the claim is paid afterwards | first-on-chain tests |
| Fill the ledger with unread files | One per hotkey and target, so each costs a registration. Junk that is not a JSON object is not kept | open-move tests |
| Send a slightly better copy of a waiting claim | The score does not decide, the commit order does | waiting-claim tests |
| Resubmit a borderline plan until a lucky block shows a second flaw | The paid original is replayed on the same block and must be beaten | root-cause tests |
| Tune the strategy to the test worlds | Seeds come from a block mined after commitments close | protocol tests |
| Copy a file during the reveal phase | Commitments are already closed | protocol tests |
| Guess a pending strategy by hashing candidates | Every commitment is salted | protocol tests |
| Send junk in another miner's name | A reveal that does not match is refused | protocol tests |
| Stall the validator with an absurd file | Size and value limits, and an error rejects one file, not the round | protocol tests |
| Put code into a pack that steals a validator's key | The pack runs [apart from it](#a-pack-runs-apart), and a person reads it before it counts | [isolation tests](../tests/test_cell.py) |
| Get a pack accepted that favours its author | More than half of the stake has to [approve it](add-your-rule.md#how-validators-accept-it), and with that much stake nobody needs a pack to set the weights. Such a vote [outlasts the stake](add-your-rule.md#how-validators-accept-it), and there is a way out | [vote tests](../tests/test_votes.py) |
| Make a pack that builds no worlds at some block, or hangs there | Everybody goes on to the hash of that hash. A pack that hangs or runs out of memory there stops the validator before it saves anything, and they [vote it out](add-your-rule.md#how-validators-accept-it) from that cycle on | [live tests](../tests/test_live.py) |

## A pack runs apart

A target pack is code from another team, and every validator runs it. So the commands for the test network start each pack in [a process of its own](../loophole/cell.py), a new one for every round. It gets a block hash and a strategy, and it answers with its rules, the strategy as it read it, and finite numbers. The validator checks each answer. The process has no key and none of the validator's environment.

On Linux on x86-64 the kernel holds it there. A seccomp filter refuses connections, new files, other programs and signals to other processes. Landlock lets it read Python, this repository's code and its own folder, and nothing else. Memory is limited to 2 GB. A file that crashes the pack or keeps it busy for two minutes ends that process and not the validator, and the file is refused. On other systems only a guard inside Python does this, which a determined pack can get around. So no command for the test network loads another team's pack without these walls, unless you add `--without-walls`. The process itself checks them before the first line of the pack runs.

No wall can tell whether the numbers are fair, or make a pack answer. So people still read a pack before they [vote for it](add-your-rule.md#how-validators-accept-it), and again whenever it changes. Strategies are data and carry no such risk.

## When a validator lies

Every validator derives the same worlds from the same block, and each report names the hash of the pack it ran, so honest validators should reach the same result. In our test on a [local subtensor node](localnet.md#three-validators-one-of-them-dishonest) three separate processes wrote byte-identical reports. That gives Yuma consensus something exact to compare a liar with.

| Case | Liar's stake | Copycat's incentive | Liar's dividends |
| --- | ---: | ---: | ---: |
| Liar gives everything to a copycat | 35.2% | 0% | 0% |
| Liar gives half to a copycat | 33.2% | 0% | 19.9%, down from its 33.2% of the stake |
| Liar holds most of the stake | 60.4% | 100% | 100% |

So a minority cannot redirect rewards, and lying costs it income but not its stake. Against a majority the protection is visibility: commitments, reveals and the seed are public, so anyone can rerun the round and point to the wrong row.

**When a validator is lazy.** It can copy another validator's row and skip the replays. Every honest row is the same, so the copy still pays miners what they are owed, and only a second check is lost. Bittensor can hide rows for a while against this, and our rounds [work with it](localnet.md#three-validators-one-of-them-dishonest). We leave it off: a row changes only when a finding is paid or a debt is settled, so a late copy would mostly be right too, and anybody can compute the right one from public data.

## Four questions this design had to answer

All four are decided and in the code, with burns that are real on our local node.

- **Planted holes.** Decided: a listing burns alpha and at most 80% of it can ever be paid out, so an owner who plants a hole and wins everything still loses. This fails if payouts reach 100% of the burn or somebody else pays the fee. [Numbers and limits](economics.md#can-an-owner-plant-a-hole-and-collect).
- **Slot spam.** Decided: [on a public chain](testnet.md#one-cycle) the block number opens and closes the window, and the chain keeps one commitment per registered hotkey. So nobody can fill it, and spam costs registrations.
- **Disclosure.** Decided: on a live rule [the team reads a finding first](#live-rules-the-team-reads-first), and everybody else when the embargo ends.
- **Keeping miners when nothing is found.** Decided: nobody is paid for a close attempt, because ordinary work would collect it. Searching needs no registration, and an unfound hole keeps its reward for 90 days. [What a miner earns](economics.md#what-a-miner-earns).
