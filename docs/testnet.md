# Loophole on the public test network

The same rounds as in the demo, with nobody in charge of the clock. Commitments, reveals, listings and weights are on Bittensor's test network, and the block number says whose turn it is.

You need Linux or WSL, Python 3.13 and `pip install bittensor==11.3.16 pynacl==1.6.2`. Our subnet is number 770, registered at block 8,729,040 on 24 December 2026. The commands read the number from `testnet.json`.

## Check us. No wallet needed

```console
mkdir -p runs
python -m loophole.testnet verify --json runs/check.json
```

It reads the chain from the subnet's first block, replays every claim on the target's own code and computes who is owed what. Then it compares that with the weights each validator sent: `same`, `differs` or `sent nothing`. It asks no validator for anything. At the end it says for each listed rule what is still on offer, how many different plans miners opened and how far the best one got. So a rule that nobody tried does not look like one that held. It is a lower bound: whoever searched and found nothing need not send anything.

On 31 December 2026 this took half a minute for 148 cycles, and 50 seconds when the last five of them were read live. Installing the packages took another half a minute.

**It does not ask you to trust our files.** A public node opens only so many old blocks a minute, and reading 145 cycles from it took 76 minutes. So what the chain stored is kept in [`evidence/testnet-770`](../evidence/testnet-770), together with the hashes that lead from every value to the state root of its block. A state root is one hash over everything that the chain stores. The command reads the state roots live and uses a value only if its hashes lead to one of them. A damaged file cannot be opened, and one that somebody changed and packed again no longer fits. Both times the command says so and asks the node instead. [A test](../tests/test_light.py) flips a bit in every piece of a real record, one after the other, and never gets another answer.

The last lines say what was read live, what came from files and which finished cycles this check did not look at. With no option it reads up to five cycles after the files live. You can choose:

```console
python -m loophole.testnet verify --newer 20
python -m loophole.testnet verify --from-chain
python -m loophole.testnet verify --save
```

The first reads up to 20 newer cycles live. The second uses no file at all. The third reads everything that is new and writes it to one more file. When the node has opened enough old blocks for now, the command says so, waits and goes on by itself. GitHub runs it every six hours with `--save` and keeps the result and the new file: [the last runs](https://github.com/mryavascann/loophole/actions/workflows/check.yml).

The hashes and state roots come from the node, so name another one with `--endpoint` before `verify` if you do not trust ours.

## One cycle

A cycle is 360 blocks, 72 minutes. Its number is the block number divided by 360.

| Blocks | What happens |
| --- | --- |
| 0 to 239 | Miners commit a digest of their salted file and the name of the rule |
| 240 | The hash of this block makes the worlds. Nobody could know it before |
| 240 to 300 | Miners reveal the file |
| after 300 | Every validator replays the claims, updates its ledger and sends one row of weights |

A burn counts from the next cycle on, and packs count one after the other, in the order in which they were named. So a team that sees a commitment cannot change the pack under it.

The newest accepted pack that a listing has named judges the whole cycle. A claim that was committed after the hash of a newer one [waits for it](incentive-design.md#a-fix-goes-on-chain-first-and-is-shown-second), for about a day at most. On a private rule a new pack [waits longer](incentive-design.md#live-rules-the-team-reads-first).

## Take part as a miner

You need no server, no open port and no public address. Your computer connects to a public node and sends two transactions. A place on the subnet earns nothing by itself, and there is no need to send a plan that does the honest work: only a finding is paid. You can take a place before you have one.

Three listings are open on 31 December 2026. We opened all of them, and what they pay is alpha of the test network:

| Rule | What is known |
| --- | --- |
| `loophole_v3`, [the code that decides who is paid here](../targets/loophole_payout/SOURCE.md) | No hole. A strategy says when a miner commits, what it sends, from how many hotkeys, and whether it opens a listing itself. If you find a plan that beats honest searching, this subnet pays you for it |
| `taoshi_before_fix`, a rule of Taoshi (SN8) that its team [fixed in April 2024](../targets/taoshi_sn8/SOURCE.md) | One hole, paid on 27 December to a miner from outside our team, in block 8,752,390. Its fix is not on chain yet, so a later claim is recorded and [waits for it](incentive-design.md#claims-that-wait-for-a-fix) |
| `bitmind_derived_only_shape_open`, an old rule of BitMind (SN34) | One hole, paid on 24 December. Its fix is on chain, so `submit` holds back a file that uses it |

Start with `loophole_v3`. A new claim on `taoshi_before_fix` is paid only if it uses another hole, and only the fix can show that. Find a strategy, then register a hotkey and submit it. A place costs 0.0005 test TAO (31 December 2026), and 0.0017 with the fees (26 December). We asked for our test TAO in the Telegram group of the hackathon and had it the next morning.

```console
python -m loophole.ideas loophole_v3
python -m loophole.ideas loophole_v3 --try runs/ideas.jsonl --out found.json
btcli subnets register --netuid 770 -n test -w YOUR_WALLET -H YOUR_HOTKEY
python -m loophole.testnet submit found.json --rule loophole_v3 --as YOUR_WALLET/YOUR_HOTKEY
```

`ideas` first says what to read, what a strategy looks like and what counts. Do it yourself, or give the task to a coding agent. With `--try` it tests a file of ideas, one strategy per line, and answers each: a finding, below the bar, lucky in one draw only, or why the pack refuses it. It writes `found.json` only if there is a finding. `python -m loophole.search` needs no idea, but it only tries numbers from a list or at random, and on `loophole_v3` it finds nothing.

Only the registration needs the password of your wallet. `submit` signs with the hotkey, which `btcli` stores without one. To register without a terminal, add `--yes`, write the password as one line into a file that only you can read, and put the path of that file into `BT_WALLET_PASSWORD_FILE`. If your wallets are in another folder than the one `btcli` uses by itself, add `--wallet-path FOLDER` to both commands.

On Linux on x86-64, WSL included, you never need `--without-walls`: the kernel keeps the packs of others away from your files and keys. Other systems have no such wall. An outside miner did all of this on macOS with `--without-walls` before `submit`. We have not tried it ourselves, and it is only for a computer that holds no valuable key.

`taoshi_before_fix` plays a rule that is live, so there `submit` seals your file: [the team reads it first](incentive-design.md#live-rules-the-team-reads-first), everybody else 20 cycles later, and only then it is judged and paid. That is about a day. On the other two rules everybody can read it once it is revealed, and it is judged when the cycle closes. The file must fit on chain, so it can have 480 bytes, and 432 if it is sealed.

`submit` first looks whether a listing pays for this rule in this cycle, and sends nothing if none does. Then it commits, waits for the seed block and reveals. Before the commitment it reads the subnet's history. The [files that `verify` uses](#check-us-no-wallet-needed) hold most of it, so this took half a minute on 31 December 2026. What is newer than the files comes from the node, and each day of it adds a few minutes. After that everything takes 80 minutes at most. It may have to wait for the next cycle first, so it can be silent for half an hour. If it stops in between, run the same command again: the salt is on your disk before the digest is on chain, and what is stored already keeps its place in the order. `submit` holds back a file that validators would probably not pay, because everybody could read it. That is the case if a pack that closes the hole was on chain first, or if your hotkey has an open claim already: one per rule that waits for a new pack, one per version that waits for its fix, and one file that the pack cannot read yet. For more, use another hotkey. You know better? `--anyway` sends it. Hotkeys that belong to the subnet's owner cannot win, because the chain burns what they earn.

## Run a validator

```console
python -m loophole.testnet validate --as YOUR_WALLET/YOUR_HOTKEY
```

Every pack runs [in a process of its own](incentive-design.md#a-pack-runs-apart), away from your key. The packs of other teams are in [`accepted.json`](add-your-rule.md#how-validators-accept-it), and one counts once validators with more than half of the stake have approved it. Read the new ones, then add your vote with `python -m loophole.testnet vote --as YOUR_WALLET/YOUR_HOTKEY`. `validate` never votes for you. Without Linux on x86-64 with Landlock (`cat /sys/kernel/security/lsm` names it) no command loads those, unless you put `--without-walls` before the command, for example to `verify` on a machine that holds no key. A validator needs that kernel and up to 2 GB of memory for each of four packs at a time.

It needs a permit, which the chain gives by stake at the end of an epoch. It also needs an archive node, because it looks back 20 cycles to the findings on the private rule. The public endpoint, which it uses by default, is one. It can be stopped at any time. When it comes back, or when it starts weeks late, it rebuilds the missed cycles from the chain and reaches the same ledger. After an update of this repository it reads all cycles again, because newer code may judge an old claim differently.

While something keeps it from judging, for example a drand beacon that does not answer, it tries again and still sends a row with what it owed after the last finished cycle. Otherwise the chain would pay the old row again at every epoch. `verify` can call such a row `differs`, because it knows the cycles that were judged later. A validator that has to read all cycles again, for example after an update, sends nothing until it has finished, and the chain keeps paying its old row. So do not update while the beacon is silent.

## How we run it

`plan` shows every missing step, its price and how much test TAO one wallet needs for all of it. `up` does these steps. It looks at the chain before each one, so it can be stopped and started again without paying for anything twice.

```console
python -m loophole.testnet plan
python -m loophole.testnet up
python -m loophole.testnet list any_frame
python -m loophole.testnet read
```

`up` also makes the key of our example team. Its public half goes into `testnet.json`, the secret half stays in `runs/`. `read` opens what miners sealed for that team. Any other team uses `read --key` with [its own key file](add-your-rule.md#if-your-rule-is-already-live).

## What differs from mainnet

| | Test network | Mainnet plan |
| --- | --- | --- |
| Smallest listing | 1 TAO, because test TAO is handed out by hand | 10 TAO |
| Who lists | We, with our own payout rule, and an example team of ours, with old rules of BitMind and Taoshi | Teams with their own rule, and we with ours |
| Weights | In the open. They follow from public data, so hiding them would protect nothing | The same |

The commands refuse to sign anything on mainnet.

## The rehearsal

[`scripts/localnet/rehearse_testnet.py`](../scripts/localnet/rehearse_testnet.py) plays all of this on a private node with these same commands, and without root access to the chain. It kills `up` twice and a validator once. It lists the rule of a new customer, which `list` refuses until validators with more than half of the stake have voted for its pack. It fails if a second subnet appears, a burn is repeated, a row differs from the ledger, one vote of two is enough, or the team cannot read a finding before everybody else. [How to start the node](localnet.md).

It passed [on GitHub](https://github.com/mryavascann/loophole/actions/runs/51462710590) on 23 December 2026 (UTC), on the official `v602` node. In eleven cycles six burns took 206.0 alpha, two finders were paid 61.1, one of them for a hole in the new customer's rule, and the copycat got nothing. `verify` found every row that the two validators sent to be the right one. The team read the private finding 83 seconds before it opened for everybody else. This is [what the run printed](../evidence/testnet-rehearsal.txt), and [what `verify` read from the chain](../evidence/testnet-rehearsal.json).
