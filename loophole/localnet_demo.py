"""Commit, reveal, verify and set weights on a local subtensor node.

    python -m loophole.localnet_demo

Creates a new subnet each time. It signs with the public //Alice-style development
keys, so it refuses any endpoint that is not on this machine.
"""

import argparse
from importlib.metadata import version
import json
from pathlib import Path
import secrets
from types import SimpleNamespace
from urllib.parse import urlparse

from .chain import SALT_BYTES, commitment
from .subtensor_chain import ChainRound, SubtensorChain
from .validator import PACKS, open_listing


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


def create_subnet(chain, owner):
    """Register a subnet, its validator and its miners. Returns every setting we changed."""
    bt, sub = chain.bt, chain.sub
    if sub.query(bt.storage.Sudo.Key) != owner.coldkey.ss58_address:
        raise SystemExit("not a development chain: //Alice is not the root key")

    def execute(label, intent, wallet):
        result = sub.execute(intent, wallet)
        chain.record(label, wallet.coldkey.ss58_address, result)
        return result

    # Chain-wide limits that would otherwise make a second run wait for hours.
    admin = bt.calls.AdminUtils
    root_settings = {"network_rate_limit": admin.sudo_set_network_rate_limit(rate_limit=0),
                     "admin_freeze_window": admin.sudo_set_admin_freeze_window(window=0)}
    for name, call in root_settings.items():
        call = bt.calls.Sudo.sudo(call=sub.compose(call))
        chain.record(f"sudo {name}=0", owner.coldkey.ss58_address, sub.submit_call(call, owner))

    chain.netuid = execute("register_network", bt.RegisterSubnet(), owner).data["netuid"]
    owner_settings = {"commit_reveal_weights_enabled": False, "min_allowed_weights": 1}
    for name, value in owner_settings.items():
        execute(f"owner {name}={int(value)}",
                bt.SetHyperparameter(netuid=chain.netuid, name=name, value=value), owner)
    execute("start_call", bt.StartCall(netuid=chain.netuid), owner)
    for wallet in (chain.validator, *chain.miners.values()):
        register(chain, wallet)
    execute("add_stake 10 TAO", bt.AddStake(hotkey_ss58=chain.validator.hotkey.ss58_address,
                                             netuid=chain.netuid, amount_tao=10), chain.validator)
    chain.wait_for_permit()
    return {"root": dict.fromkeys(root_settings, 0), "owner": owner_settings}


def declare_listing(chain, rule):
    """A listing that no extrinsic paid for. Its first two findings are worth exactly one row of weights.

    Block 0, so that validators in separate processes agree on it without reading an event.
    """
    open_listing(chain, "localnet-script", rule, tao=15 * 10**9, alpha=chain.slot * 5 // 3, block=0)


def play(chain, round_id, pack, files, names, window):
    """One full round, then compare what the chain stores with what the validator meant."""
    print(f"\n{round_id}: rule {pack}, "
          + ", ".join(f"{names[key]} = {path.name}" for key, path in files.items()))
    audit = ChainRound(chain, round_id, pack, window)
    print(f"  commit window is blocks {chain.block + 1} to {audit.deadline}")
    secret = {key: (secrets.token_bytes(SALT_BYTES), path.read_bytes())
              for key, path in files.items()}
    digests = {key: commitment(key, *pair) for key, pair in secret.items()}
    for key, digest in digests.items():
        audit.commit(key, digest)
    audit.close_commits()
    print(f"  seed block {chain.block}  0x{chain.block_hash}")
    for key, pair in secret.items():
        audit.reveal(key, *pair)
    report = audit.finish()
    for row in report["findings"]:
        print(f"  {names[row['hotkey']]:<8} uid {row['uid']}  G {row['median']:.2f}  "
              f"{row['decision']}: {row['reason']}")

    print("  read back from chain storage:")
    stored = {key: chain.read_commitment(key) for key in files}
    for key, (block, digest) in stored.items():
        print(f"    CommitmentOf[{chain.netuid}, {names[key]}] = {digest} (block {block})")
    row = chain.read_weights()
    print(f"    Weights[{chain.netuid}, validator] = {row}  (uid, u16)")
    uids = chain.uids
    paid = {uid for uid, weight in row if weight}
    if {k: digest for k, (_, digest) in stored.items()} != digests or \
            paid != {uids[key] for key, weight in report["weights"].items() if weight}:
        raise RuntimeError("chain storage does not match the round")
    return {"round_id": round_id, "rule": pack, "seed_block": report["block"],
            "seed_block_hash": "0x" + report["block_hash"],
            "findings": [{k: r.get(k) for k in ("hotkey", "uid", "block", "commitment", "median",
                                                "lower_bound", "decision", "reason")}
                         for r in report["findings"]],
            "intended_weights": report["weights"],
            "stored_commitments": {k: {"block": b, "digest": d} for k, (b, d) in stored.items()},
            "stored_weights": row}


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
    parser.add_argument("--pack", default="bitmind_before_fix", choices=sorted(PACKS))
    parser.add_argument("--finder", type=Path, default=Path("strategies/square_video.json"))
    parser.add_argument("--copycat", type=Path, default=Path("strategies/square_video_copy.json"))
    parser.add_argument("--burn-pack", default="bitmind_after_fix", choices=sorted(PACKS),
                        help="second round, expected to end without a finding")
    parser.add_argument("--window", type=int, default=40, help="commit window in blocks")
    parser.add_argument("--json", type=Path, help="also write the result here")
    args = parser.parse_args()
    if urlparse(args.endpoint).hostname not in ("127.0.0.1", "localhost", "::1"):
        parser.error("development keys are only for a node on this machine")

    owner = dev_wallet("//Alice", "//Alice//loophole")
    validator = dev_wallet("//Bob", "//Bob//loophole")
    finder = dev_wallet("//Charlie", "//Charlie//loophole")
    copycat = dev_wallet("//Dave", "//Dave//loophole")
    chain = SubtensorChain(args.endpoint, None, validator, [finder, copycat])
    node = describe_node(chain, args.endpoint)

    print("\nSubnet setup")
    settings = create_subnet(chain, owner)
    # Every fresh chain has the same genesis and netuids, so name the folder by a block hash.
    chain.root = Path("runs") / f"localnet-{chain.extrinsics[0]['block_hash'][2:14]}"
    chain.root.mkdir(parents=True)
    finder, copycat = finder.hotkey.ss58_address, copycat.hotkey.ss58_address
    names = {owner.hotkey.ss58_address: "owner", validator.hotkey.ss58_address: "validator",
             finder: "finder", copycat: "copycat"}
    accounts = {name: {"uid": chain.uid(key), "hotkey": key} for key, name in names.items()}
    print(f"  netuid {chain.netuid}")
    for name, account in accounts.items():
        print(f"  {name:<9} uid {account['uid']}  {account['hotkey']}")

    for rule in {args.pack: None, args.burn_pack: None}:
        declare_listing(chain, rule)
    print("  listings are declared by this script, no alpha was burned for them")
    rounds = [play(chain, "round-1", args.pack,
                   {finder: args.finder, copycat: args.copycat}, names, args.window),
              play(chain, "round-2", args.burn_pack, {finder: args.finder}, names, args.window)]
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(
            {"node": node, "netuid": chain.netuid, "changed_settings": settings,
             "accounts": accounts, "rounds": rounds, "extrinsics": chain.extrinsics},
            indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
