# Loophole on a local subtensor chain

`python -m loophole.demo` uses a small in-process stand-in for the chain. This page
runs the same validator against a real subtensor node: a listing paid by a real burn, real
registrations, commitments and weights, and miner pay read from the chain's own events.

**This is a private development chain on one machine. It is not Bittensor testnet or
mainnet, its TAO has no value, and nothing here has been deployed publicly.**

## Versions

| Part | Version |
| --- | --- |
| Node | [opentensor/subtensor](https://github.com/opentensor/subtensor) tag `v601`, commit `26b0fa5537fa93668b3292f3f00563fcc9e291f3`, built from source |
| Node features | `pow-faucet metadata-hash fast-runtime`, as in upstream `scripts/localnet.sh` |
| SDK | `bittensor` 11.3.16 from PyPI |
| Tested on | Ubuntu 24.04 in WSL 2, Rust 1.89 (pinned by subtensor), Python 3.12 |

## Reproduce

You need rustup, `protoc`, a C++ compiler and libclang. No root and no Docker. Run these
from the repository root in Linux or WSL. Node and SDK go to `~/loophole-chain`.

```bash
bash scripts/localnet/build_node.sh    # once; took 62 minutes on 16 cores
bash scripts/localnet/setup_sdk.sh
bash scripts/localnet/start_node.sh    # stays in the foreground, Ctrl+C stops it
```

In a second terminal:

```bash
~/loophole-chain/venv/bin/python -m loophole.localnet_demo --json runs/localnet.json
```

A run takes about four minutes. Every start of the node begins a new chain, and every run
of the demo creates a new subnet, so it can be repeated on the same chain. `--pack`, `--finder`, `--second-finder` and `--copycat`
choose the rule and the strategy files. If Ctrl+C is not available, `bash scripts/localnet/stop_node.sh`
stops the node.

## Run it on GitHub

The [localnet workflow](../.github/workflows/localnet.yml) runs `localnet_demo` and the five cases of
`localnet_validators`, and [the rehearsal of our test network](testnet.md#the-rehearsal), each on its own GitHub machine with its own new chain. Nothing has to be built, and it
needs no secret. Fork this repository, enable workflows under **Actions**, choose **localnet** and press
**Run workflow**. Every case leaves its output, the JSON file and the node's log on the page of the run. A case
that stops with an error turns red.

It takes the node from the image that subtensor's own workflow
[published](https://github.com/RaoFoundation/subtensor/actions/runs/51187415940) for `v602`, the release mainnet
moved to on 22 December 2026, pinned by digest and with the same features as above.
`scripts/localnet/fetch_node.sh` unpacks the binary and checks the commit written in it, and `start_node.sh`
starts the four authorities. With Docker it also replaces `build_node.sh` on your own machine, and it names the
image for `v601`. All seven passed in [this run](https://github.com/mryavascann/loophole/actions/runs/51448861925) on 23 December 2026 (UTC): the six in under four minutes each, the rehearsal in 22.

## What one run does

It is the case of a customer that does not know its flaws yet.

1. `//Alice` registers a subnet. A validator (`//Bob`) and three miners register hotkeys. Then the subnet
   starts, and the validator stakes 50 TAO and waits for the validator permit the chain grants at the
   end of an epoch.
2. `//Team` lists its rule. One transaction buys alpha, burns it and names the rule and the pack.
   The pack is a copy without BitMind's fix, so its hash is not the hash of the pack in this repository.
3. Round 1: the two finders and a copycat sign `Commitments.set_commitment` with salted, 32-byte
   commitments. After a window of 40 blocks, the hash of the next finalized block seeds the
   test worlds. The validator verifies all three. Without a fix nobody can tell two flaws apart, so
   the first claim is paid and the other two wait.
4. After every epoch the validator reads what the chain paid and sends the next row, until nothing is
   owed. What nobody is owed goes to the subnet owner's UID. Subtensor burns miner emission assigned to it.
5. The fix arrives. The team names the new pack hash with a burn of 1 TAO. The validator judges the
   old claims again: the second finder used another flaw and is paid, the copycat did not and gets nothing.
6. After each round the script reads `Commitments.CommitmentOf` and
   `SubtensorModule.Weights` back and stops with an error if they differ from the round.

An unedited run is in [evidence/localnet-run.txt](../evidence/localnet-run.txt), with every
extrinsic hash in [evidence/localnet-run.json](../evidence/localnet-run.json).

## How a listing is read

A listing is one signed `Utility.batch_all` with exactly two calls, in this order:

| Call | Why |
| --- | --- |
| `SubtensorModule.add_stake_burn(hotkey, netuid, amount, limit)` | Buys alpha and burns it. Any account may call it, there is no rate limit, and the least amount is the chain's minimum stake plus the swap fee. `limit` is the highest price in rao per alpha. With it the call spends everything or fails |
| `System.remark_with_event("loophole:list:<rule>:<pack hash>")` | The message. Any account may send it. `Commitments.set_commitment` needs a hotkey registered on the subnet and keeps only the last message, and the burn is signed by a coldkey |

A validator goes through the finalized blocks in order. In a block with an `AddStakeBurn` event for
its subnet it looks at the transactions. [`loophole/burns.py`](../loophole/burns.py) has the one rule:
anything that is not exactly this batch is only a burn. That covers a malformed message, two listings in
one batch, a plain `batch`, and a call through a proxy or a multisig. A message without a burn, a batch
that failed and another subnet's burn leave no event to look at. The tests run on
[real blocks](../tests/recorded_blocks.json) recorded for each case.

- **Who listed** is the coldkey in the `AlphaBurned` event. The hotkey in `AddStakeBurn` proves nothing,
  because the caller may name anybody's.
- **How much** is the TAO in `AddStakeBurn` and the alpha in `AlphaBurned`.
- **The registration cost** is what the chain's own `get_network_registration_cost` returns for the state of
  that block.

## What the chain pays

At the end of an epoch the chain emits `IncentiveAlphaEmittedToMiners` with an amount in rao for every
UID. An epoch runs before the transactions of its block, so the UIDs belong to the hotkeys of the block
before. The amounts for the subnet owner's hotkeys are left out, because the chain burns them. A debt is
settled only with these amounts.

Measured in the recorded runs and by watching single epochs of another subnet:

- The miners' part is 0.41 alpha per block: 4.10 for a 10-block epoch and 49.20 for a 120-block epoch.
  At the 360 blocks of a public network that would be 147.6. We did not measure that one.
- In every payment the amount in the event is exactly what the miner's stake grew by in that block.
- After a change of `tempo` one epoch covered 121 blocks, and the first finder got 0.28 alpha more than
  it was owed. The validator knows the size of an epoch's payment only afterwards. A longer epoch overpays,
  a shorter one leaves a rest for the next row.
- **An epoch can pay no miner at all.** That happens when the hotkeys that set weights hold less than half
  of the active stake. A hotkey counts as active for 13.9 epochs after its registration or its last weights:
  1,667 blocks here, 5,000 on a public network. In an earlier run the owner's hotkey, which collects the
  owner's 18% and sets no weights, outgrew a validator with 10 TAO in that time. The debt stayed open, as it
  should, but nobody was paid.

Weights are whole steps of 1/65535. The validator rounds a miner's part up, because a rest smaller than
one step would never be paid. The last payment of a debt can be too high by up to two steps.

A row stays until it is replaced, and the chain takes a new one every 100 blocks. So the validator first
waits for that limit, reads what was paid meanwhile, and only then adds up the debts.

## How far back a validator can read

The node keeps the state of the last 256 finalized blocks, about 64 seconds here and 51 minutes at
12 seconds per block. The SDK also needs the state of the block before, so 255 blocks back is the limit for
burns and 254 for payments. Blocks and their transactions stay, but events are state and go away. A
validator that asks too late gets an error and stops. It never skips a block.

So a validator has to follow the chain without longer gaps, or use an archive node (the SDK takes
`archive_endpoints`). `localnet_demo` and `localnet_validators` keep burns and payments in memory only.
`loophole.testnet validate` saves them with its ledger after every cycle, so a restart within those 51 minutes
needs no archive node. After a longer stop it does. Bittensor's public test endpoint is one: on 23 December 2026
it still answered for the state of a million blocks earlier.

## Three validators, one of them dishonest

```bash
~/loophole-chain/venv/bin/python -m loophole.localnet_validators --json runs/localnet-validators.json
```

This takes about 15 minutes for all five cases; `--scenario one-liar` runs a single one.
Each case gets a new subnet, so no validator carries over dividends from an earlier case.

1. Three validators (`//Bob`, `//Eve`, `//Ferdie`) stake and get permits. Two miners commit,
   and after the seed block they publish salt and strategy on chain, in the same storage.
   Before that a team lists the rule with a real burn, large enough that the debt to the finder fills an
   epoch. The stakes are shares of the subnet's new pool, because its size depends on the chain's prices.
   After each case the validators sell their stake, so that the next one starts at similar prices.
2. Each validator is a separate process with its own ledger folder. It runs before the round
   opens, because loading the packs can take longer than the node keeps a block's state. It is told the subnet and the block numbers, never the listing, the miners or their files. It
   reads the burn from the chain's events, commitments as of the seed
   block, reveals as of the reveal block, and the seed hash from the node, and runs its own
   round. The three reports must be identical byte for byte, or the script stops.
3. Validator 3 reaches the same decision. In the dishonest cases it is also told the copycat's
   address and submits another row.
4. The script waits for the chain's epoch and prints what the chain stored. Consensus runs
   with what a new subnet gets at this version: Yuma, `kappa` 0.5 and Yuma3 bonds. Except for
   the stake share, the numbers are the chain's own.

First epoch measured after all rows were in, from
[evidence/localnet-validators.txt](../evidence/localnet-validators.txt):

| Case | Liar's stake | Finder's incentive | Copycat's incentive | Liar's validator trust | Liar's dividends | Honest validators' dividends |
| --- | --- | --- | --- | --- | --- | --- |
| All honest | 35.5% | 100% | 0% | 1.00 | 35.5% | 64.5% |
| One liar, whole weight | 35.2% | 100% | 0% | 0.00 | 0.0% | 100.0% |
| One liar, half the weight | 33.2% | 100% | 0% | 0.50 | 19.9% | 80.1% |
| Liar with most of the stake | 60.4% | 0% | 100% | 1.00 | 100.0% | 0.0% |
| One liar, encrypted rows (`v602`) | 32.3% | 100% | 0% | 0.00 | 0.0% | 100.0% |

Stake is the share of the three validators' alpha at that epoch. The JSON file has ten
epochs per case and every extrinsic hash. The last row is from
[a run on GitHub](https://github.com/mryavascann/loophole/actions/runs/51269897352) with the same code on the official `v602` node.

- **A lying minority moves nothing.** The copycat's incentive is 0 and the finder keeps all of
  it. A validator that gives its whole weight to the copycat also earns no dividends.
- **A partial lie costs only part of the dividends.** With half the weight on the copycat, the
  liar keeps a reduced share. The copycat still gets nothing.
- **The liar's stake is not slashed.** It loses the income, not the principal.
- **A lying majority wins.** With more than half of the stake behind the liar, consensus
  follows the lie: the copycat takes all the incentive and the honest validators earn
  nothing. Yuma protects against a minority only. Anyone can still rerun the round
  from the chain data and see that the row is wrong, but the chain does not act on that.

In the encrypted case commit-reveal was turned back on before the validators submitted, so each
row was encrypted until the chain opened it with a public drand pulse. Encrypted weights need
a node that can reach the public drand service, or no row is ever opened. The node knows five relays of it, and the workflow leaves out those
that do not answer. It hides rows while they could be copied; this run shows that it
works with our rounds, not that it stops weight copying.

Not shown: validators run by different people, validators that disagree by accident, and
reveals above 512 bytes, the most one commitment field holds. The two files here fit. Larger
strategies need the HTTP path that `loophole.validator` already has.

## Real and local

| On the chain | Still local |
| --- | --- |
| Subnet, UIDs, stake and validator permit | One operator runs all accounts |
| The listing: alpha bought and burned, rule and pack hash named, all signed by the lister | The packs themselves, and which rule a round is about |
| What an epoch pays each miner | The debts that follow from it |
| Commitments, signed by each miner's hotkey | Reveals: in memory in `localnet_demo`, on chain in `localnet_validators` |
| Block numbers and the block hash that seeds a round | Verification and the ledger of past findings run off chain, as validators do |
| Weights, signed by each validator's hotkey | `localnet_demo` has a single validator; consensus is tested in `localnet_validators` |

## Settings we changed

| Setting | Value | Who | Why |
| --- | --- | --- | --- |
| `commit_reveal_weights_enabled` | off (default on) | subnet owner | The weights can be read back at once instead of after a drand reveal |
| `min_allowed_weights` | 1 (default 1024) | subnet owner | A round pays one winner, or burns |
| `network_rate_limit` | 0 (default 7200 blocks) | root | A second run can create its own subnet |
| `lock_reduction_interval` | 1 while the subnet registers, then the default 100800 blocks again | root | Every registration doubles the price of the next. A second run costs the same as the first |
| `tempo` | 120 in `localnet_demo` (10 in this build) | root | The weights rate limit is 100 blocks. Every epoch gets its own row, as with the 360 blocks of a public network |
| `admin_freeze_window` | 0 (default 10 blocks) | root | With 10-block epochs the owner would otherwise be locked out of settings |

The fast runtime makes blocks every 0.25 seconds instead of 12 and epochs 10 blocks long
instead of 360. The weights rate limit keeps its default, which is why the script waits
before it submits. On a public network the root settings are not ours to change.

## Notes for reading the output

- `burned_register ... not included, sending again` is expected. The SDK sends registrations
  only in encrypted form, for one coming block author, and they live for 8 blocks. At
  0.25 seconds per block that is 2 seconds, and some expire. The script sends them again. A `v601` author could
  not open them after a skipped slot, which [`v602` fixes](https://github.com/RaoFoundation/subtensor/pull/3499).
- Alice also sends the team and the second and third validator 1,000 TAO each, and one finder 10.
- `set_mechanism_weights` is the call SDK v11 uses for `SetWeights`.
- The SDK leaves zero weights out of the row, so the copycat's 0 appears as an absent UID.
- The node discards state older than 256 blocks, about a minute. The commitments and
  weights are therefore read back right after each round. See
  [how far back a validator can read](#how-far-back-a-validator-can-read).
- Up to `v601`, `scripts/localnet/start_node.sh` adds the fourth genesis authority to the three that
  upstream `scripts/localnet.sh` starts. Without it the SDK sometimes refuses to encrypt.

The demo keys are the public Substrate development accounts. The script refuses any
endpoint that is not on this machine.
