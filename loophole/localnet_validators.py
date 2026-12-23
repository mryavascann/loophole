"""Three validators, one of them dishonest, judged by the chain's own Yuma consensus.

    python -m loophole.localnet_validators

Each validator is a separate process with its own ledger. It runs before the round opens, as a real
one does. It gets the block numbers of the round and reads the listing's burn, commitments, reveals
and the seed from the node. Local node and public development keys only.
"""

import argparse
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import secrets
import subprocess
import sys
from urllib.parse import urlparse

from .chain import SALT_BYTES, commitment
from .localnet_demo import create_subnet, describe_node, dev_wallet, fund, holding, open_real_listing, without_fix
from .subtensor_chain import SubtensorChain
from .validator import PACKS, Round

VALIDATORS = {"validator-1": "//Bob", "validator-2": "//Eve", "validator-3": "//Ferdie"}
LIAR = "validator-3"
# Stake per validator in percent of the alpha in the subnet's new pool, the part of its weight the liar
# moves to the copycat, and whether rows are encrypted until the chain reveals them (commit-reveal).
SCENARIOS = {
    "all-honest": ((20, 20, 20), 0.0, False),
    "one-liar": ((20, 20, 20), 1.0, False),
    "half-lie": ((20, 20, 20), 0.5, False),
    "liar-majority": ((10, 10, 30), 1.0, False),
    "one-liar-hidden": ((20, 20, 20), 1.0, True),
}
WINDOW = 40  # blocks to list the rule, then to commit, then to reveal
EPOCHS = 10  # epochs measured after the weights are in
READY = "ready"


# One validator, in its own process

class Observer(SubtensorChain):
    """A validator's view of the chain. It knows no miner in advance and holds no miner key."""

    def __init__(self, endpoint, netuid, validator, root, since, submit_after, lie, friend):
        super().__init__(endpoint, netuid, validator, [], root, since)
        self.submit_after, self.lie, self.friend = submit_after, lie, friend
        hotkeys = [self.query("Keys", netuid, uid) for uid in range(self.query("SubnetworkN", netuid))]
        self.miners = dict.fromkeys(hotkeys)

    def set_weights(self, netuid, weights):
        if self.lie:
            weights = {key: weight * (1 - self.lie) for key, weight in weights.items()}
            weights[self.friend] += self.lie
        self.submitted = {key: weight for key, weight in weights.items() if weight}
        # All validators start right after the same epoch, so one epoch sees all their rows.
        self.sub.wait_for_block(self.submit_after)
        self.sub.wait_for_epoch(self.netuid)
        super().set_weights(netuid, weights)


class ObservedRound(Round):
    """A Round rebuilt from chain storage by a validator that took no part in it."""

    def __init__(self, chain, round_id, pack, seed_block, reveal_block):
        chain.advance(seed_block)
        super().__init__(chain, round_id, pack, 1)
        self.phase = "reveal"
        committed = [key for key in chain.miners if self.load(key, seed_block)]
        chain.wait_final(reveal_block)
        for key in committed:
            block, data = chain.read_commitment(key, reveal_block)
            raw = bytes.fromhex(data)
            if block > seed_block:
                try:
                    self.reveal(key, raw[:SALT_BYTES], raw[SALT_BYTES:])
                except ValueError as error:
                    print(f"  {key}: {error}")

    def load(self, key, seed_block):
        """Accept a commitment only if it was on chain before the seed block."""
        stored = self.chain.read_commitment(key, seed_block)
        if stored is None or stored[0] >= seed_block or len(stored[1]) != 64:
            return False
        self.chain.commitments[key] = stored
        return True


def validate(args):
    """Say when this process can follow the chain, get the blocks of the round, then run it.

    A node forgets a block's state after 256 more blocks, 64 seconds here. Loading the packs from a
    slow disk can take that long, so it has to happen before the round and not inside it.
    """
    import bittensor  # noqa: F401  (loaded now for the same reason)

    name = args.validator
    wallet = dev_wallet(VALIDATORS[name], VALIDATORS[name] + "//loophole")
    pack = without_fix(args.pack, (args.root / name / "pack").resolve())
    print(READY, flush=True)
    first_block, seed_block, reveal_block, submit_after = json.loads(sys.stdin.readline())
    chain = Observer(args.endpoint, args.netuid, wallet, args.root / name, first_block, submit_after,
                     args.lie, args.friend)
    with holding(pack, args.pack):
        report = ObservedRound(chain, "round-1", args.pack, seed_block, reveal_block).finish()
    entry = chain.extrinsics[-1]
    while not (row := chain.read_weights()) and chain.sub.block < entry["block"] + 100:
        chain.sub.wait_for_block()
    if not row:
        raise RuntimeError("the chain never revealed the weights")
    (chain.root / "result.json").write_text(json.dumps(
        {"computed": {key: weight for key, weight in report["weights"].items() if weight},
         "burns": [asdict(burn) for burn in chain.burns], "submitted": chain.submitted,
         "stored_row": row, "visible_block": chain.sub.block, "extrinsic": entry}), encoding="utf-8")


# The experiment around them

def stake(chain, wallet, alpha):
    """Buy enough subnet alpha to hold about `alpha` rao, at the pool's constant-product price. Nobody
    else trades here, and three purchases of this size do move the price."""
    bt, key = chain.bt, wallet.hotkey.ss58_address
    need = alpha - chain.query("TotalHotkeyAlpha", key, chain.netuid)
    tao, pool = chain.query("SubnetTAO", chain.netuid), chain.query("SubnetAlphaIn", chain.netuid)
    amount = tao * need / (pool - need) / 10**9
    intent = bt.AddStake(hotkey_ss58=key, netuid=chain.netuid, amount_tao=round(amount, 6),
                         slippage_protection=False)
    chain.record(f"add_stake {amount:.0f} TAO", wallet.coldkey.ss58_address,
                 chain.sub.execute(intent, wallet))


def unstake(chain, wallet):
    """Sell everything again. A new pool starts at the median price of all subnets, so purchases that
    stay would leave the next case a pool with less alpha."""
    chain.record("remove_stake all", wallet.coldkey.ss58_address, chain.sub.execute(chain.bt.RemoveStake(
        hotkey_ss58=wallet.hotkey.ss58_address, netuid=chain.netuid, amount_alpha="all",
        slippage_protection=False), wallet))


def liar_share(epoch):
    held = {name: epoch["uids"][name]["alpha_rao"] for name in VALIDATORS}
    return held[LIAR] / sum(held.values())


def snapshot(chain, names, block):
    """What the chain stores about every UID at one block. Shares are of 65535."""
    view, module = chain.sub.at(block), chain.bt.storage.SubtensorModule
    columns = {label: view.query(getattr(module, item), [chain.netuid]) for label, item in {
        "active": "Active", "permit": "ValidatorPermit", "consensus": "Consensus",
        "incentive": "Incentive", "validator_trust": "ValidatorTrust", "dividends": "Dividends",
        "emission_rao": "Emission"}.items()}
    rows = {}
    for uid in range(len(columns["incentive"])):
        key = view.query(module.Keys, [chain.netuid, uid])
        rows[names[key]] = {
            "uid": uid, "alpha_rao": view.query(module.TotalHotkeyAlpha, [key, chain.netuid]),
            **{label: values[uid] for label, values in columns.items()}}
    return {"block": block, "uids": rows}


def show(epoch):
    held = sum(row["alpha_rao"] for name, row in epoch["uids"].items() if name in VALIDATORS)
    print(f"  epoch at block {epoch['block']}\n"
          "    name         uid  stake   trust   dividends  consensus  incentive  alpha this epoch")
    for name, row in epoch["uids"].items():
        share = f"{row['alpha_rao'] / held:6.1%}" if name in VALIDATORS else "     -"
        print(f"    {name:<11} {row['uid']:>4} {share} {row['validator_trust'] / 65535:7.3f} "
              f"{row['dividends'] / 65535:10.1%} {row['consensus'] / 65535:10.3f} "
              f"{row['incentive'] / 65535:10.1%} {row['emission_rao'] / 1e9:13.3f}")


def experiment(args, scenario):
    targets, lie, hidden = SCENARIOS[scenario]
    targets = dict(zip(VALIDATORS, targets))
    print(f"\n{scenario}: stake {'/'.join(map(str, targets.values()))}% of the pool, "
          + (f"{LIAR} moves {lie:.0%} of its weight to the copycat" if lie else "everybody honest")
          + (", rows encrypted until revealed" if hidden else ""))
    owner = dev_wallet("//Alice", "//Alice//loophole")
    validators = {name: dev_wallet(uri, uri + "//loophole") for name, uri in VALIDATORS.items()}
    miners = {"finder": dev_wallet("//Charlie", "//Charlie//loophole"),
              "copycat": dev_wallet("//Dave", "//Dave//loophole")}
    # create_subnet stakes and waits for one validator, and what an epoch pays before the others stake goes
    # to that one. So it is the one with the largest target. The others stake right after it.
    order = sorted(VALIDATORS, key=lambda name: -targets[name])
    first, *others = (validators[name] for name in order)
    chain = SubtensorChain(args.endpoint, None, first, [*others, *miners.values()])
    team = dev_wallet("//Team", "//Team//loophole")
    for wallet in (*list(validators.values())[1:], team):  # //Bob has enough
        fund(chain, owner, wallet, 1000)
    settings = create_subnet(chain, owner)
    pool = chain.query("SubnetAlphaIn", chain.netuid)
    for name in order:
        stake(chain, validators[name], pool * targets[name] // 100)
    root = Path("runs") / f"validators-{chain.extrinsics[0]['block_hash'][2:14]}"
    root.mkdir(parents=True)
    names = {wallet.hotkey.ss58_address: name
             for name, wallet in {"owner": owner, **validators, **miners}.items()}

    if hidden:
        chain.record("owner commit_reveal_weights_enabled=1", owner.coldkey.ss58_address,
                     chain.sub.execute(chain.bt.SetHyperparameter(
                         netuid=chain.netuid, name="commit_reveal_weights_enabled", value=True), owner))
        settings["owner"]["commit_reveal_weights_enabled"] = True

    children = {}
    for name in validators:
        command = [sys.executable, "-m", "loophole.localnet_validators", "--endpoint", args.endpoint,
                   "--validator", name, "--netuid", str(chain.netuid), "--pack", args.pack, "--root", str(root)]
        if name == LIAR and lie:
            command += ["--lie", str(lie), "--friend", miners["copycat"].hotkey.ss58_address]
        children[name] = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          stderr=subprocess.STDOUT, text=True)
    for name, child in children.items():
        if (line := child.stdout.readline().strip()) != READY:
            raise RuntimeError(f"{name} did not start: {line}\n{child.communicate()[0]}")

    # All validators follow the chain now. A window to list the rule, one to commit, one to reveal.
    first_block = chain.advance()
    seed_block = first_block + 2 * WINDOW + 1
    reveal_block = seed_block + WINDOW
    ready = max(chain.query("LastUpdate", chain.netuid)) + chain.query("WeightsSetRateLimit", chain.netuid)
    submit_after = max(ready, reveal_block + WINDOW)
    for child in children.values():
        child.stdin.write(json.dumps([first_block, seed_block, reveal_block, submit_after]) + "\n")
        child.stdin.flush()
    print(f"  validators read the chain from block {first_block}, seed block is {seed_block}")

    # A real burn, before the commitments. Nobody tells the validators about it. The first finding earns
    # 40% of it, which fills an epoch, so the finder's incentive shows the consensus and not the debt.
    with holding(without_fix(args.pack, (root / "pack").resolve()), args.pack):  # the version everybody runs
        listing = open_real_listing(chain, team, args.pack, alpha=3 * chain.slot)
    secret = {}
    for name, path in (("finder", args.finder), ("copycat", args.copycat)):
        key = miners[name].hotkey.ss58_address
        secret[key] = secrets.token_bytes(SALT_BYTES), path.read_bytes()
        chain.commit(key, commitment(key, *secret[key]))
    chain.advance(seed_block)
    print(f"  seed block {seed_block}  0x{chain.block_hash}")
    for key, (salt, data) in secret.items():
        chain.publish(key, salt + data)

    results, digests = {}, {}
    for name, child in children.items():
        output, _ = child.communicate(timeout=300)
        print(f"  {name} (process {child.pid})\n  {output.rstrip()}")
        if child.returncode:
            raise RuntimeError(f"{name} failed")
        results[name] = json.loads((root / name / "result.json").read_text(encoding="utf-8"))
        digests[name] = sha256((root / name / "round-1/findings.json").read_bytes()).hexdigest()
        for step in ("computed", "submitted"):
            results[name][step] = {names.get(key, key): w for key, w in results[name][step].items()}
            print(f"    {step:<9} {results[name][step]}")
        for burn in results[name]["burns"]:
            print(f"    burn      block {burn['block']}-{burn['index']}, {burn['alpha'] / 1e9:,.2f} alpha "
                  f"for {burn['rule']}")
        print(f"    report    sha256 {digests[name]}")
    if len(set(digests.values())) != 1:
        raise RuntimeError("the validators did not reach the same report")
    print("  all three wrote the same report, byte for byte")

    landed = max(result["visible_block"] for result in results.values())
    if hidden:
        print(f"  the last row became readable at block {landed}")
    epochs = []
    while len(epochs) < EPOCHS:
        block = chain.sub.wait_for_epoch(chain.netuid).block
        if block > landed:
            epochs.append(snapshot(chain, names, block))
    show(epochs[0])
    show(epochs[-1])
    if any((liar_share(epoch) > 0.5) != (scenario == "liar-majority") for epoch in (epochs[0], epochs[-1])):
        raise RuntimeError("the stakes did not stay on the side of one half that this case is about")
    for wallet in validators.values():
        unstake(chain, wallet)
    return {"scenario": scenario, "netuid": chain.netuid, "stake_targets_percent_of_pool": targets, "lie": lie,
            "commit_reveal": hidden, "changed_settings": settings, "listing": asdict(listing),
            "first_block": first_block, "seed_block": seed_block, "reveal_block": reveal_block,
            "yuma3": chain.query("Yuma3On", chain.netuid), "kappa": chain.query("Kappa", chain.netuid),
            "validators": results, "report_sha256": digests, "epochs": epochs,
            "extrinsics": chain.extrinsics}


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--endpoint", default="ws://127.0.0.1:9944")
    parser.add_argument("--pack", default="bitmind_before_fix", choices=sorted(PACKS))
    parser.add_argument("--finder", type=Path, default=Path("strategies/square_video.json"))
    parser.add_argument("--copycat", type=Path, default=Path("strategies/square_video_copy.json"))
    parser.add_argument("--scenario", action="append", choices=list(SCENARIOS),
                        help="run only this one; may be repeated")
    parser.add_argument("--json", type=Path, help="also write the result here")
    child = parser.add_argument_group("used when the script starts a validator process")
    child.add_argument("--validator", choices=list(VALIDATORS))
    child.add_argument("--netuid", type=int)
    child.add_argument("--root", type=Path)
    child.add_argument("--lie", type=float, default=0.0)
    child.add_argument("--friend")
    args = parser.parse_args()
    if urlparse(args.endpoint).hostname not in ("127.0.0.1", "localhost", "::1"):
        parser.error("development keys are only for a node on this machine")
    if args.validator:
        return validate(args)

    node = describe_node(SubtensorChain(args.endpoint, None, None, []), args.endpoint)
    runs = []
    for scenario in args.scenario or SCENARIOS:
        runs.append(experiment(args, scenario))
        if args.json:  # after every case, so that a later failure loses nothing
            args.json.parent.mkdir(parents=True, exist_ok=True)
            args.json.write_text(json.dumps({"node": node, "scenarios": runs}, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
