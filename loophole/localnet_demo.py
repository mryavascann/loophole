"""One customer on a local subtensor node: a real burn lists a rule, and the chain pays who broke it.

    python -m loophole.localnet_demo

Creates a new subnet each time. It signs with the public //Alice-style development
keys, so it refuses any endpoint that is not on this machine.
"""

import argparse
from contextlib import contextmanager
from dataclasses import asdict
from importlib.metadata import version
import json
from pathlib import Path
import secrets
import shutil
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlparse

from . import validator
from .budget import ALPHA, TAO, minimum_fee
from .chain import SALT_BYTES, commitment
from .packs import fingerprint, load, no_fix
from .subtensor_chain import COST, ChainRound, SubtensorChain
from .validator import owed, pack_hash, pay

TEMPO = 120  # blocks per epoch. The weights rate limit is 100, so every epoch can get its own row, as on mainnet.


def dev_wallet(coldkey, hotkey):
    from bittensor.keyfiles import Keypair

    cold = Keypair.create_from_uri(coldkey)
    return SimpleNamespace(coldkey=cold, coldkeypub=Keypair(ss58_address=cold.ss58_address),
                           hotkey=Keypair.create_from_uri(hotkey))


def register(chain, wallet, attempts=20):
    """Register a hotkey. The SDK only sends this call encrypted, for one coming block author.

    With 0.25-second blocks that author can miss the 8 blocks the call lives for. It then
    expires unused, so it is sent again once those blocks have passed.
    """
    label = "burned_register (shielded)"
    for _ in range(attempts):
        result = chain.sub.execute(chain.bt.BurnedRegister(netuid=chain.netuid), wallet)
        if not result.success:
            chain.sub.wait_for_block(chain.sub.block + 8)
            if chain.uid(wallet.hotkey.ss58_address) is None:
                print(f"  {label:<39} not included, sending again")
                continue
        chain.record(label, wallet.coldkey.ss58_address, result)
        return
    raise RuntimeError("registration was never included")


def create_subnet(chain, owner, tempo=None, tao=10):
    """Register a subnet, its validator and its miners. Returns every setting we changed."""
    bt, sub = chain.bt, chain.sub
    if sub.query(bt.storage.Sudo.Key) != owner.coldkey.ss58_address:
        raise SystemExit("not a development chain: //Alice is not the root key")

    def execute(label, intent, wallet):
        result = sub.execute(intent, wallet)
        chain.record(label, wallet.coldkey.ss58_address, result)
        return result

    admin, root_settings = bt.calls.AdminUtils, {}

    def as_root(name, value, call):
        call = bt.calls.Sudo.sudo(call=sub.compose(call))
        chain.record(f"sudo {name}={value}", owner.coldkey.ss58_address, sub.submit_call(call, owner))
        root_settings[name] = value

    # Chain-wide limits that would otherwise make a second run wait for hours.
    as_root("network_rate_limit", 0, admin.sudo_set_network_rate_limit(rate_limit=0))
    as_root("admin_freeze_window", 0, admin.sudo_set_admin_freeze_window(window=0))
    # Every registration doubles the price of the next one. Let it fall to its minimum first, so that a
    # repeated run costs the same, then put the interval back: the fee of a listing follows this price.
    interval = chain.query("NetworkLockReductionInterval")
    for value in (1, interval):
        as_root("lock_reduction_interval", value, admin.sudo_set_lock_reduction_interval(interval=value))
        if value == 1:
            netuid = execute("register_network", bt.RegisterSubnet(), owner).data["netuid"]
    chain.netuid = netuid
    owner_settings = {"commit_reveal_weights_enabled": False, "min_allowed_weights": 1}
    for name, value in owner_settings.items():
        execute(f"owner {name}={int(value)}",
                bt.SetHyperparameter(netuid=chain.netuid, name=name, value=value), owner)
    for wallet in (chain.validator, *chain.miners.values()):
        register(chain, wallet)
    # Emission starts here, and with it the owner's cut. The owner sets no weights, but its hotkey counts as
    # active for its first 14 epochs. If it holds more stake than the validators by then, an epoch pays no
    # miner. So the validator stakes right after.
    execute("start_call", bt.StartCall(netuid=chain.netuid), owner)
    execute(f"add_stake {tao} TAO", bt.AddStake(hotkey_ss58=chain.validator.hotkey.ss58_address,
                                                netuid=chain.netuid, amount_tao=tao,
                                                rate_tolerance=0.9), chain.validator)
    chain.wait_for_permit()
    if tempo:
        as_root("tempo", tempo, admin.sudo_set_tempo(netuid=netuid, tempo=tempo))
    root_settings["lock_reduction_interval"] = f"1 while the subnet registers, then {interval} again"
    return {"root": root_settings, "owner": owner_settings}


def fund(chain, owner, wallet, tao):
    chain.record(f"transfer {tao} TAO", owner.coldkey.ss58_address, chain.sub.execute(
        chain.bt.Transfer(dest_ss58=wallet.coldkey.ss58_address, amount_tao=tao), owner))


def open_real_listing(chain, team, rule, alpha=0):
    """Burn a tenth more than the minimum fee at this moment, or what buys `alpha` rao if that is more."""
    chain.advance()
    fee = minimum_fee(chain.sub.runtime(COST, [], block=chain.block)) * 11 // 10
    tao, pool = chain.query("SubnetTAO", chain.netuid), chain.query("SubnetAlphaIn", chain.netuid)
    return burn(chain, team, rule, pack_hash(rule), max(fee, tao * alpha // (pool - alpha)))


def burn(chain, team, rule, pack_sha256, tao):
    entry = chain.list_rule(team, rule, pack_sha256, tao)
    chain.advance(entry["block"])
    found = chain.burns[-1]
    if (found.block, found.index) != (entry["block"], entry["index"]):
        raise RuntimeError("the burn cannot be read back as a listing")
    print(f"    {found.tao / TAO:,.2f} TAO bought and burned {found.alpha / ALPHA:,.2f} alpha, "
          f"for {rule}, pack {pack_sha256[:12]}")
    return found


def without_fix(rule, folder):
    """The same pack before anybody knows a fix. Its files differ, so its hash does too."""
    ignore = shutil.ignore_patterns("after", "__pycache__")
    shutil.copytree(Path(validator.PACKS[rule].__file__).parent, folder, ignore=ignore)
    with (folder / "pack.py").open("a", encoding="utf-8", newline="\n") as file:
        file.write("\n\n# No fix is known yet.\n" + no_fix(rule))
    return load(folder)


@contextmanager
def holding(pack, rule):
    """Judge with this version of the pack."""
    known = {rule: fingerprint(Path(pack.__file__).parent)}
    with patch.dict(validator.PACKS, {rule: pack}), patch.dict(validator.FINGERPRINTS, known):
        yield


def show(report, names):
    for row in report["findings"]:
        print(f"  {names[row['hotkey']]:<9} uid {row['uid']}  G {row['median']:.2f}  {row['decision']}: {row['reason']}")
    for row in [*report["settled"], *report["findings"]]:
        for award in row["awards"]:
            print(f"  {names[row['hotkey']]:<9} is owed {award['rao'] / ALPHA:,.6f} alpha for: {award['flaw']}")


def check_storage(chain, report, digests, names):
    """Compare what the chain stores with what the validator meant."""
    stored = {key: chain.read_commitment(key) for key in digests}
    print("  read back from chain storage:")
    for key, (block, digest) in stored.items():
        print(f"    CommitmentOf[{chain.netuid}, {names[key]}] = {digest} (block {block})")
    row, uids = chain.read_weights(), chain.uids
    print(f"    Weights[{chain.netuid}, validator] = {row}  (uid, u16)")
    if {key: digest for key, (_, digest) in stored.items()} != digests or \
            {uid for uid, weight in row if weight} != {uids[key] for key, weight in report["weights"].items() if weight}:
        raise RuntimeError("chain storage does not match the round")
    return {"round_id": report["round_id"], "rule": report["pack"], "pack_sha256": report["pack_sha256"],
            "seed_block": report["block"], "seed_block_hash": "0x" + report["block_hash"],
            "findings": [{k: r.get(k) for k in ("hotkey", "uid", "block", "commitment", "median", "lower_bound",
                                                "decision", "reason", "awards")} for r in report["findings"]],
            "settled": report["settled"], "slot": report["slot"], "intended_weights": report["weights"],
            "stored_commitments": {k: {"block": b, "digest": d} for k, (b, d) in stored.items()},
            "stored_weights": row}


def play(chain, round_id, rule, files, names, window):
    """One full round: commit, seed block, reveal, verify, set weights."""
    audit = ChainRound(chain, round_id, rule, window)
    print(f"  commit window is blocks {chain.block + 1} to {audit.deadline}")
    secret = {key: (secrets.token_bytes(SALT_BYTES), path.read_bytes()) for key, path in files.items()}
    digests = {key: commitment(key, *pair) for key, pair in secret.items()}
    for key, digest in digests.items():
        audit.commit(key, digest)
    audit.close_commits()
    print(f"  seed block {chain.block}  0x{chain.block_hash}")
    for key, pair in secret.items():
        audit.reveal(key, *pair)
    report = audit.finish(on_report=lambda report: show(report, names))
    return check_storage(chain, report, digests, names)


def pay_debts(chain, names):
    """Wait for the chain to pay, one epoch at a time, and send the next row until nothing is owed."""
    epochs = []
    while debts := owed(chain):
        before, patience = len(chain.payouts), chain.block + 4 * TEMPO
        while len(chain.payouts) == before:
            if chain.advance() > patience:
                raise RuntimeError("no epoch paid a miner. Does the validator hold most of the stake?")
        chain.wait_for_weights()
        for block, paid in chain.payouts[before:]:
            for key, rao in paid.items():
                grew = chain.query("TotalHotkeyAlpha", key, chain.netuid, block=block) \
                    - chain.query("TotalHotkeyAlpha", key, chain.netuid, block=block - 1)
                print(f"  epoch at block {block} paid {names[key]} {rao / ALPHA:,.6f} alpha, "
                      f"its stake grew by {grew / ALPHA:,.6f}")
                epochs.append({"block": block, "hotkey": key, "paid_rao": rao, "stake_grew_rao": grew,
                               "owed_before": debts})
        pay(chain)
        print(f"  still owed {sum(rao for _, rao in owed(chain)) / ALPHA:,.6f} alpha, "
              f"weights are now {chain.read_weights()}")
    return epochs


def describe_node(chain, endpoint):
    node = {"endpoint": endpoint, "chain": chain.rpc("system_chain"),
            "node_version": chain.rpc("system_version"),
            "runtime_spec": chain.rpc("state_getRuntimeVersion")["specVersion"],
            "genesis_hash": chain.rpc("chain_getBlockHash", 0),
            "bittensor_sdk": version("bittensor")}
    for name, value in node.items():
        print(f"{name:<14} {value}")
    return node


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--endpoint", default="ws://127.0.0.1:9944")
    parser.add_argument("--pack", default="bitmind_before_fix",
                        choices=sorted(rule for rule, pack in validator.PACKS.items() if pack.RULES[rule]),
                        help="a rule with a known fix, which is hidden at first")
    parser.add_argument("--finder", type=Path, default=Path("strategies/always_480p.json"))
    parser.add_argument("--second-finder", type=Path, default=Path("strategies/square_video.json"),
                        help="should use another flaw")
    parser.add_argument("--copycat", type=Path, default=Path("strategies/square_video_copy.json"))
    parser.add_argument("--window", type=int, default=40, help="commit window in blocks")
    parser.add_argument("--json", type=Path, help="also write the result here")
    args = parser.parse_args()
    if urlparse(args.endpoint).hostname not in ("127.0.0.1", "localhost", "::1"):
        parser.error("development keys are only for a node on this machine")

    owner, team = dev_wallet("//Alice", "//Alice//loophole"), dev_wallet("//Team", "//Team//loophole")
    validator = dev_wallet("//Bob", "//Bob//loophole")
    miners = {"finder-1": dev_wallet("//Charlie", "//Charlie//loophole"),
              "finder-2": dev_wallet("//Eve", "//Eve//loophole"),
              "copycat": dev_wallet("//Dave", "//Dave//loophole")}
    chain = SubtensorChain(args.endpoint, None, validator, miners.values())
    node = describe_node(chain, args.endpoint)

    print("\nSubnet setup")
    for wallet, tao in ((team, 1000), (miners["finder-2"], 10)):
        fund(chain, owner, wallet, tao)
    settings = create_subnet(chain, owner, tempo=TEMPO, tao=50)
    # Every fresh chain has the same genesis and netuids, so name the folder by a block hash.
    chain.root = Path("runs") / f"localnet-{chain.extrinsics[0]['block_hash'][2:14]}"
    chain.root.mkdir(parents=True)
    miners = {name: wallet.hotkey.ss58_address for name, wallet in miners.items()}
    names = {owner.hotkey.ss58_address: "owner", validator.hotkey.ss58_address: "validator",
             **{key: name for name, key in miners.items()}}
    accounts = {name: {"uid": chain.uid(key), "hotkey": key} for key, name in names.items()}
    print(f"  netuid {chain.netuid}")
    for name, account in accounts.items():
        print(f"  {name:<9} uid {account['uid']}  {account['hotkey']}")
    print(f"  {'team':<9} no uid {team.coldkey.ss58_address}")

    files = dict(zip(miners.values(), (args.finder, args.second_finder, args.copycat)))
    unfixed = without_fix(args.pack, (chain.root / f"{args.pack}_unfixed").resolve())
    with holding(unfixed, args.pack):
        print(f"\nThe team lists its rule {args.pack}. No fix is known, so the pack has none")
        open_real_listing(chain, team, args.pack)
        print("\nround-1: " + ", ".join(f"{names[key]} = {path.name}" for key, path in files.items()))
        rounds = [play(chain, "round-1", args.pack, files, names, args.window)]
        epochs = pay_debts(chain, names)

    print("\nThe team has a fix. The pack that holds it has a new hash, named with a burn of 1 TAO")
    burn(chain, team, args.pack, pack_hash(args.pack), TAO)
    fixed = validator.PACKS[args.pack].RULES[args.pack]
    print(f"\nround-2: no new claims, the old ones are judged again with {fixed}")
    chain.wait_for_weights()
    report = ChainRound(chain, "round-2", fixed, 0).finish(on_report=lambda report: show(report, names))
    rounds.append(check_storage(chain, report, {}, names))
    epochs += pay_debts(chain, names)

    burned = sum(burn.alpha for burn in chain.burns)
    paid = {name: sum(pay.get(key, 0) for _, pay in chain.payouts) for name, key in miners.items()}
    print(f"\nThe team burned {burned / ALPHA:,.6f} alpha. The chain paid "
          + ", ".join(f"{name} {rao / ALPHA:,.6f}" for name, rao in paid.items())
          + f". Together {sum(paid.values()) / burned:.1%} of the burn.")
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(
            {"node": node, "netuid": chain.netuid, "changed_settings": settings, "accounts": accounts,
             "burns": [asdict(burn) for burn in chain.burns], "rounds": rounds, "epochs": epochs,
             "paid_rao": paid, "extrinsics": chain.extrinsics}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
