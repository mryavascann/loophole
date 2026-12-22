# Loophole on a local subtensor chain

`python -m loophole.demo` uses a small in-process stand-in for the chain. This page
runs the same validator against a real subtensor node: real registration, real
commitment extrinsics, real weight extrinsics, and values read back from chain storage.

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

A run takes about two minutes. Every start of the node begins a new chain, and every run
of the demo creates a new subnet, so it can be repeated on the same chain. `--pack`, `--finder` and `--copycat` choose the
rule and the strategy files. If Ctrl+C is not available, `bash scripts/localnet/stop_node.sh`
stops the node.

## What one run does

1. `//Alice` registers a subnet and starts it. A validator (`//Bob`) and two miners
   (`//Charlie`, `//Dave`) register hotkeys. The validator stakes 10 TAO and waits for the
   validator permit the chain grants at the end of an epoch.
2. Round 1: each miner's hotkey signs `Commitments.set_commitment` with its salted, 32-byte
   commitment. After a window of 40 blocks, the hash of the next finalized block seeds the
   test worlds. The miners reveal, the validator verifies and submits the weights.
3. Round 2: the same strategy against the fixed rule. There is no finding, so the whole
   weight goes to the subnet owner's UID. Subtensor burns miner emission assigned to it.
4. After each round the script reads `Commitments.CommitmentOf` and
   `SubtensorModule.Weights` back and stops with an error if they differ from the round.

An unedited run is in [evidence/localnet-run.txt](../evidence/localnet-run.txt), with every
extrinsic hash in [evidence/localnet-run.json](../evidence/localnet-run.json).

## Real and local

| On the chain | Still local |
| --- | --- |
| Subnet, UIDs, stake and validator permit | One operator runs all accounts, in one process |
| Commitments, signed by each miner's hotkey | Reveals are passed in memory, not over a network |
| Block numbers and the block hash that seeds a round | Verification and the ledger of past findings run off chain, as validators do |
| Weights, signed by the validator's hotkey | A single validator, so there is no consensus between validators |

## Settings we changed

| Setting | Value | Who | Why |
| --- | --- | --- | --- |
| `commit_reveal_weights_enabled` | off (default on) | subnet owner | The weights can be read back at once instead of after a drand reveal |
| `min_allowed_weights` | 1 (default 1024) | subnet owner | A round pays one winner, or burns |
| `network_rate_limit` | 0 (default 7200 blocks) | root | A second run can create its own subnet |
| `admin_freeze_window` | 0 (default 10 blocks) | root | With 10-block epochs the owner would otherwise be locked out of settings |

The fast runtime makes blocks every 0.25 seconds instead of 12 and epochs 10 blocks long
instead of 360. The weights rate limit keeps its default, which is why the script waits
before it submits. On a public network the two root settings are not ours to change, and
commit-reveal should stay on.

## Notes for reading the output

- `burned_register ... not included, sending again` is expected. The SDK sends registrations
  only in encrypted form, for one coming block author, and they live for 8 blocks. At
  0.25 seconds per block that is 2 seconds, and some expire. The script sends them again.
- `set_mechanism_weights` is the call SDK v11 uses for `SetWeights`.
- The SDK leaves zero weights out of the row, so the copycat's 0 appears as an absent UID.
- The node discards state older than 256 blocks, about a minute. The commitments and
  weights are therefore read back right after each round. The extrinsics stay in the blocks.
- `scripts/localnet/start_node.sh` adds the fourth genesis authority to the three that
  upstream `scripts/localnet.sh` starts. Without it the SDK sometimes refuses to encrypt.

The demo keys are the public Substrate development accounts. The script refuses any
endpoint that is not on this machine.
