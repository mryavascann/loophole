# Add your rule

A target pack is one folder: your scoring code, unchanged, and a `pack.py` that runs it. Validators find it by its folder, so nothing else has to be edited.

```console
cp -r targets/TEMPLATE targets/my_rule
python -m loophole.check_pack my_rule
```

The folder can also live outside the repository: `python -m loophole.check_pack path/to/my_rule`. The template is a small made-up rule with an obvious flaw and its fix. It passes the check as it is. A copy fails until every `REPLACE THIS` is gone.

## What you replace

| Part | What it says |
| --- | --- |
| Rule files | Your code, copied and not edited. `VENDORED` lists each file with its `git hash-object` id |
| `RULES` | Each rule and the rule that fixes it. A rule that you want to list has no known flaw yet: `{"my_rule": None}`, with `EXAMPLES = {}`. A flaw whose fix is in the pack is not paid |
| `Strategy` | What a miner can choose, as plain data. Read every move your scoring code reads, not only the ones you expect. Check every field for type and range, because strangers write these files |
| `HONEST` | The ordinary miner. Every result is measured against it, so ask first whether its habit is itself an exploit |
| `EXAMPLES` | For each fixed flaw, a strategy that shows it and nothing else |
| `Runner` | `load` the rule, draw a `world` from the given random source, and return reward `per_cost` |
| `candidates()` | Your guesses, and what our free search tries. Optional, and no limit on what miners may send |
| `SOURCE.md`, `LICENSE` | Repository, commits, what is real, what is simulated |

If one fix closes several flaws, add `FLAWS` so each can be paid once: for each flaw, the fixed version with only that flaw put back. Do the same if a fix opened a new flaw next to old ones, and let its example use that flaw alone. [BitMind's pack](../targets/bitmind_sn34/pack.py) shows how. Stub logging and network imports with `load_files(..., stubs=...)`. [InfiniteQuant's pack](../targets/infinitequant_sn89/pack.py) runs a whole validator file that way.

## Scan every change of your rule, for free

Keep the pack in your own repository and let GitHub run it on each pull request. The scan puts your present file in place of the copy in the pack, tries every strategy that `candidates()` lists, and fails if one beats ordinary work.

```yaml
on: pull_request
permissions:
  contents: read
jobs:
  loophole:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: mryavascann/loophole@main # better: pin a commit
        with:
          pack: loophole_pack
          files: |
            src/reward.py=after/rule.py
```

The result appears on the page of the run, with the strategy if there is one. It names the files it tried. Nothing is sent to us. The same on your machine, from your own repository:

```console
git clone https://github.com/mryavascann/loophole ../loophole
PYTHONPATH=../loophole python -m loophole.scan loophole_pack --with src/reward.py=after/rule.py
```

A scan that finds nothing has tried your own list. To pay miners for a move that is not on it, [list the rule](economics.md) with the pack hash the scan prints. Validators read a new pack before they accept it, and only then a new listing can open with it.

## When you have a fix

A pack with a fix shows everybody how to use the flaw. So put its hash on chain before anybody can read it:

```console
python -m loophole.testnet list path/to/my_rule --rule my_rule
```

This burns a little on your open listing. Publish the pack right after it, and only then the fix in your own repository, which shows the flaw just as well. Miners who had committed before your burn are paid for what they found. Who commits later gets nothing for what the pack closes, if validators accept it within a day. So run the check before you burn, and keep every rule of the pack before in `RULES`: a claim on one of them may still wait. If you named a wrong hash, name the right one. Otherwise burn nothing more on that listing until the pack counts: naming another pack ends the wait. [The rule](incentive-design.md#a-fix-goes-on-chain-first-and-is-shown-second).

## How validators accept it

[`accepted.json`](../accepted.json) is a log of the packs of other teams. A row accepts a pack, which it names by hash, or refuses one, and no row ever changes. So a new customer is one new row, and no code changes. This command checks the pack, refuses it if a check fails, and writes the row:

```console
python -m loophole.accept packs/my_rule_1 --target my_rule
```

Send the folder and the list in one pull request. GitHub checks every listed pack again, and we read its code: whether it is fair, and whether it does anything but compute. That puts the row on the list, but it does not count yet. Each validator reads the pack too, and then approves the list with its own key:

```console
python -m loophole.testnet vote --as YOUR_WALLET/YOUR_HOTKEY
```

The vote is on chain. A row counts from the first cycle that opens after validators with more than half of the stake have approved it, and whoever stays silent counts as a no. Only stake with a validator permit has a say, so an owner without one has none. Everybody counts the votes from the same block, so all validators start with a pack in the same cycle, also one that was off or joined later. If the others approved a row that is missing in a validator's copy of the list, it stops and says that it needs an update. It never guesses.

**Who that puts in charge.** Whoever has the stake, as with everything else on Bittensor: more than half of it decides the weights already, with or without a vote. When a subnet opens, most of the stake is its owner's. It moves to others as they stake, and no code has to change for that.

**What outlasts the stake.** Weights follow the stake of the moment, but what was approved stays, even if that stake is gone in the next block. So most of the stake could approve a hash that no list explains, and every validator would stop there. The way out is a commit that names this hash in `VOID` in [`votes.py`](../loophole/votes.py): whoever runs that commit goes on without it.

A later version of your rule goes into a folder of its own, under the same `--target`. A validator refuses to start if a folder does not match its hash, and it [runs every pack apart](incentive-design.md#a-pack-runs-apart) from its key. If a pack turns out wrong, `--refuse` writes a row against it, and that one is voted on in the same way. From then on the version before it judges again, or a later one that counts already, and the claims on record get a new look without it. What the pack had judged earlier stands, because the chain has paid for it, and no listing pays more than it burned. A file that it had turned down is not on record, so the first who sends it again is paid. A pack that hangs lets nobody finish the cycle. Then `--refuse --since 1450` names that cycle, and validators go on from there once most of the stake agrees and they have the new list. For cycles before that vote, `verify` judges as if the pack had been out already, so it shows rows as different that were right when they were sent.

## List it for the first time

A listing is what pays miners. On the test network it takes these steps, and only the first and the last are yours:

1. **You** send the pack as above, in one pull request.
2. **We** read its code and merge it. Then validators approve it, and it counts from the next cycle on, so within 72 minutes.
3. **You** burn for it with your own wallet:

```console
python -m loophole.testnet list packs/my_rule_1 --rule my_rule --as YOUR_WALLET/default
```

Only the coldkey signs. You need no hotkey, no place on our subnet and no alpha: the command buys alpha with your test TAO and burns it in the same transaction. Without `--tao` it takes the least that works, 1.1 test TAO on 31 December 2026, and refuses if validators do not use the pack yet. The listing pays from the next cycle on, for 90 days or until its money is gone. `verify` shows what is left of it and how many plans miners have tried.

Before it signs, the command reads the subnet's history: most of it from [files in this repository](testnet.md#check-us-no-wallet-needed), which it holds to what the chain says, and the rest from the public node. On 31 December 2026 this took half a minute, and each day since the newest file adds a few minutes. The node limits how much one address may read at a time, so the command may say that it waits, and then goes on by itself.

## If your rule is already live

Let your team read every finding first. Make a key and add its public half, which the command prints, to `pack.py` with an embargo and the number of your subnet. The file holds the secret half, so keep it to yourself:

```console
pip install pynacl
python -m loophole.private my-key.json
```

```python
OWNER_KEY = "what the command printed"
EMBARGO = 60  # cycles of 72 minutes, so three days
SUBNET = 34   # yours. The pack counts once the coldkey that owns this subnet has listed it
```

Once validators use the pack and you have listed it, `python -m loophole.testnet read --key my-key.json` shows a finding minutes after it was made. Everybody else sees it when the embargo ends. The miner is paid then, whether you have fixed it or not. A later version of the pack counts one embargo and a day after you name it, so that validators can compare it with the files you have read already. [How it works](incentive-design.md#live-rules-the-team-reads-first).

## When a miner sends something your pack cannot read

The round report lists it as `unread`, with the file as the miner sent it. If it is a move your scoring code would accept, let `Strategy` read it, run the check again, and [name the hash of the new pack](#when-you-have-a-fix) with any burn on your listing. Once validators use that pack, the claim is judged at its old place in the order. [The rule and its limits](incentive-design.md#moves-the-pack-cannot-read-yet).

## What the check covers

- The ordinary miner scores about 1 in every world, and different blocks give different worlds.
- Two processes with a different clock, time zone, environment, random seed and order of work get the same digits.
- About a hundred broken or extreme strategy files are refused or scored quickly. None stops a round.
- Each listed flaw is shown by an example and closed by its fix. A version with one flaw put back pays the examples of later flaws no less than the fixed version does.
- The recorded rule files are unchanged, and they really run while a strategy is scored.
- No network, no writes, no reads outside the folder, and an answer within 5 seconds.

A `NOTE` is not a failure. It marks something to look at, for example an ordinary miner that earns much less after the fix.

## What it cannot tell you

- **Whether the pack is fair.** Costs, the ordinary miner and the simulated part need a person who knows the subnet.
- **Whether the files are the real ones.** Compare the ids with GitHub: `gh api "repos/ORG/REPO/contents/PATH?ref=COMMIT" --jq .sha`
- **Whether another machine agrees.** Both processes run on yours. Use the same Python version everywhere.
- **Whether the code is honest.** On Linux on x86-64 with Landlock [the kernel](incentive-design.md#a-pack-runs-apart) keeps it away from the network and your files. But a pack that is written to fool this check can, so read a stranger's pack before you check it.

## Measure your real miners once

The check shows that `HONEST` earns the same in every world. It cannot show that your miners work like that. So take a day from your validator's log and write what each miner did as one strategy per line. With the pack in `targets/my_rule`:

```console
python -m loophole.ideas my_rule --try miners.jsonl
```

Every line gets its G, the careful low end of 20 simulated rounds. Most of them should be close to 1. If most are well above, `HONEST` is weaker than your miners and every G comes out too high. If most are well below, it is stronger than they are and a real flaw looks small. A line that is refused has a mistake in it, or it is a move that `Strategy` does not read yet.

## Did two validators run the same pack?

`check_pack` prints a pack hash, and every round report holds it as `pack_sha256`. It covers all files in the folder and the shared `targets/common.py`. Only the `.pyc` files that Python puts into `__pycache__` are left out, and a pack that reads one is stopped. The hash is the same on Windows and Linux. Any edit changes it, comments included. It does not cover Python or the rest of Loophole. A validator whose pack files change while it runs stops before it judges anything with them, also in the middle of a round.

## How long it takes

The InfiniteQuant pack was our first one made from the template. On 22 December 2026 an AI coding agent that already knew this repository needed 20 minutes, from opening the pull request to a passing check. That includes one other candidate it looked at and dropped. The result is 155 lines of `pack.py` and 76 lines of tests. No outside team has done it yet. Expect most of the time to go into the ordinary miner and the costs, not into code.
