"""Loophole on Bittensor's public test network. Every job is one command:

    python -m loophole.testnet plan                        what is missing and what it costs. Sends nothing
    python -m loophole.testnet up                          do what is missing. After a stop, run it again
    python -m loophole.testnet validate --as validator-1   judge every round and pay for it, until stopped
    python -m loophole.testnet submit FILE --as finder-1   commit a strategy, then reveal it
    python -m loophole.testnet list any_frame              list the rule, or name another pack for it
    python -m loophole.testnet read                        what miners sent the team about its private rule
    python -m loophole.testnet verify                      rebuild every round from the chain, without a wallet

Instead of our own names, --as takes any wallet of yours as wallet/hotkey. It signs for the test network only.
With --dev it uses public development keys on a node on this machine.
"""

import argparse
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
import json
from pathlib import Path
import secrets
import tempfile
import time
import traceback
from typing import Callable
from urllib.parse import urlparse

from .budget import ALPHA, MIN_FEE, TAO, Budget, minimum_fee
from .chain import OWNER, SALT_BYTES, commitment
from .demo import CLOSED_480P as RULE
from .live import CYCLE, Cycle, Validator, audit, changes, naming, opening, story
from .localnet_demo import dev_wallet
from .packs import privacy
from .private import MAX_FILE, new_key, read_copy, seal, time_of
from .subtensor_chain import COST, PRICE, SubtensorChain
from .validator import _save

ENDPOINT = "wss://test.finney.opentensor.ai:443"
TESTNET = "0x8f9cf856bf558a14440e75569c9e58594757048d7b3a84b5d25f6bd978263105"  # the first block of each network
MAINNET = "0x2f0555cc76fc2840a25a6ea3b9637146806f1f44b090c175ffde2a7e5ab36c03"
RECORD = Path("testnet.json")  # which subnet is ours. Public facts only
HOTKEYS = {"validator-1": "loophole-owner", "validator-2": "loophole-validator",  # hotkey -> its wallet
           "finder-1": "loophole-miners", "finder-2": "loophole-miners", "copycat": "loophole-miners"}
TEAM = "loophole-team"  # the example customer
PRIVATE = "private"
PRIVATE_TARGET, PRIVATE_RULE = "taoshi", "taoshi_before_fix"  # plays a rule that is live, so its team reads every finding first
VERSIONS = ("first_draft", "any_frame", "with_fix", PRIVATE)
TEAM_KEY = Path("runs/testnet-team-key.json")  # the secret half, for `read`
SETTINGS = {"tempo": ("Tempo", CYCLE), "min_allowed_weights": ("MinAllowedWeights", 1),
            # A row follows from public data, so there is nothing to hide, and hidden rows would pay a tempo late.
            "commit_reveal_weights_enabled": ("CommitRevealWeightsEnabled", 0)}
STAKE = TAO                # for each validator
CHEAP = TAO // 50          # wait until a hotkey costs no more than this. The price of a new subnet falls for hours
TRIES = 60
SPARE = TAO // 2           # for the fees of one wallet
RENAME = TAO // 100        # burned to name another pack for an open listing
CHAIN_FIELD = 512          # bytes in one commitment


def refusal(genesis, endpoint, dev):
    """Why this program must not sign anything on this chain, or None."""
    if genesis == MAINNET:
        return "this is mainnet"
    if dev:
        local = urlparse(endpoint).hostname in ("127.0.0.1", "localhost", "::1")
        return None if local else "development keys are public, so they are only for a node on this machine"
    return None if genesis == TESTNET else "this is not Bittensor's public test network"


def signer(text):
    """(wallet, hotkey) behind one of our names, or behind wallet/hotkey."""
    if text in HOTKEYS:
        return HOTKEYS[text], text
    parts = tuple(text.split("/"))
    if len(parts) != 2 or not all(parts):
        raise argparse.ArgumentTypeError(f"{text!r} is neither wallet/hotkey nor one of {', '.join(HOTKEYS)}")
    return parts


class PublicChain(SubtensorChain):
    """The subnet as anybody can read it: no miner is known in advance, and a week of blocks takes minutes."""

    def __init__(self, endpoint, netuid, validator=None, root=Path("runs")):
        super().__init__(endpoint, netuid, validator, [], root)
        self.genesis = self.rpc("chain_getBlockHash", 0)
        self.floor = MIN_FEE if self.genesis == MAINNET else TAO  # test TAO is handed out by hand

    @property
    def final(self):
        return self.sub.finalized_block

    def counters(self, block):
        """Alpha burned on this subnet and its epochs, both ever growing. While neither moves, nobody listed or was paid."""
        return (self.sub.query(("AlphaAssets", "AlphaBurned"), [self.netuid], block=block) or 0,
                self.query("SubnetEpochIndex", self.netuid, block=block) or 0)

    def eventful(self, first, last):
        return changes(self.counters, first - 1, last)

    def keys(self, block):
        """{hotkey: uid} of the whole subnet."""
        return {key: uid for uid, key in self.sub.query_map(("SubtensorModule", "Keys"), [self.netuid], block=block)}

    def uids_at(self, block):
        keys = self.keys(block)
        return {OWNER: keys[self.query("SubnetOwnerHotkey", self.netuid, block=block)], **keys}

    def refresh(self):
        """Everybody who can win at the pinned block. The chain burns the miner pay of all hotkeys that belong to
        the subnet owner, so a debt to one of them would never end and keep the others waiting."""
        keys = list(self.keys(self.block))
        owners = self.sub.query_batch(("SubtensorModule", "Owner"), [[key] for key in keys], block=self.block)
        subnet_owner = self.query("SubnetOwner", self.netuid, block=self.block)
        self.miners = {key: None for key, owner in zip(keys, owners) if owner != subnet_owner}

    def rows(self, block):
        """{hotkey: (block of its last row, {uid: weight})} for everybody whose weights are on chain."""
        names = {uid: key for key, uid in self.keys(block).items()}
        sent = self.query("LastUpdate", self.netuid, block=block)
        stored = self.sub.query_map(("SubtensorModule", "Weights"), [self.netuid], block=block)
        return {names[uid]: (sent[uid], {to: weight for to, weight in row if weight})
                for uid, row in stored if row and uid in names}

    def voters(self, block):
        """Hotkeys whose rows count. The chain gives permits at the end of an epoch, and the owner needs none."""
        uids, permits = self.uids_at(block), self.query("ValidatorPermit", self.netuid, block=block) or []
        return {key for key, uid in uids.items() if key != OWNER
                and (uid == uids[OWNER] or uid < len(permits) and permits[uid])}

    @property
    def permitted(self):
        return self.validator.hotkey.ss58_address in self.voters(None)

    def alpha_value(self, hotkey):
        """Rao of TAO that the stake of a hotkey is worth at the present price."""
        return self.query("TotalHotkeyAlpha", hotkey, self.netuid) * self.sub.runtime(PRICE, [self.netuid]) // 10**9


# Setting the subnet up

@dataclass
class Step:
    name: str
    payer: str               # name of the wallet. All of them get their TAO from the owner's
    cost: Callable           # rao, as far as it is known now
    done: Callable
    do: Callable             # returns whether the chain accepted it


class Setup:
    """The way to a running subnet as steps that look at the chain first, so nothing is ever paid for twice."""

    def __init__(self, chain, args, wallets):
        self.chain, self.args, self.wallets = chain, args, wallets
        self.owner = wallets["validator-1"]

    def steps(self):
        chain = self.chain
        later = [*(self.registration(name) for name in list(HOTKEYS)[1:]), self.stake("validator-2"),
                 self.listing(VERSIONS[0]), self.listing(PRIVATE)]
        yield Step("register the subnet", HOTKEYS["validator-1"], lambda: chain.sub.runtime(COST, []),
                   lambda: chain.netuid is not None, self.register_subnet)
        for name, (item, value) in SETTINGS.items():
            yield Step(f"set {name} to {value}", HOTKEYS["validator-1"], lambda: 0,
                       self.on_subnet(lambda item=item, value=value: int(chain.query(item, chain.netuid)) == value),
                       lambda name=name, value=value: self.send(
                           f"owner {name}={value}", chain.bt.SetHyperparameter(netuid=chain.netuid, name=name, value=value)))
        yield Step("start emission", HOTKEYS["validator-1"], lambda: 0,
                   self.on_subnet(lambda: chain.query("FirstEmissionBlockNumber", chain.netuid) is not None),
                   lambda: self.send("start_call", chain.bt.StartCall(netuid=chain.netuid)))
        yield Step("publish name and repository", HOTKEYS["validator-1"], lambda: 0,
                   self.on_subnet(lambda: bool(chain.query("SubnetIdentitiesV3", chain.netuid))),
                   lambda: self.send("set_subnet_identity", chain.bt.SetSubnetIdentity(
                       netuid=chain.netuid, subnet_name="Loophole", github_repo="https://github.com/mryavascann/loophole",
                       subnet_url="https://mryavascann.github.io/loophole/",
                       description="Find the hole in your subnet's reward rule before miners do.")))
        yield self.stake("validator-1")
        for payer in dict.fromkeys(step.payer for step in later):
            yield self.funding(payer, [step for step in later if step.payer == payer])
        yield from later

    def on_subnet(self, read):
        return lambda: self.chain.netuid is not None and read()

    def balance(self, address):
        return self.chain.sub.balances.get(address).rao

    def funding(self, payer, steps):
        """What a wallet lacks for its steps. A wallet that can pay for them is left alone."""
        address = next(wallet for key, wallet in self.wallets.items() if HOTKEYS.get(key, key) == payer).coldkeypub.ss58_address

        def lacks(spare):
            return sum(step.cost() for step in steps if not step.done()) + spare - self.balance(address)

        return Step(f"send TAO to {payer}", HOTKEYS["validator-1"], lambda: lacks(SPARE), lambda: lacks(SPARE // 10) <= 0,
                    lambda: self.send(f"transfer to {payer}", self.chain.bt.Transfer(
                        dest_ss58=address, amount_tao=lacks(SPARE) / TAO)))

    def registration(self, name):
        key = self.wallets[name].hotkey.ss58_address
        return Step(f"register {name}", HOTKEYS[name], lambda: self.args.max_burn,
                    self.on_subnet(lambda: self.chain.uid(key) is not None), lambda: self.register_hotkey(name))

    def listing(self, name):
        team = self.wallets[TEAM]
        rule = PRIVATE_RULE if name == PRIVATE else RULE
        return Step(f"list {rule} with the pack {name}", TEAM, self.listing_fee,
                    self.on_subnet(lambda: any(burn.lister == team.coldkeypub.ss58_address and burn.rule == rule
                                               for burn in self.chain.burns)),
                    lambda: self.chain.list_rule(team, *self.args.listed[name], self.listing_fee()))

    def listing_fee(self):
        return listing_fee(self.chain)

    def stake(self, name):
        wallet, chain = self.wallets[name], self.chain
        key = wallet.hotkey.ss58_address
        return Step(f"stake {STAKE / TAO:g} TAO on {name}", HOTKEYS[name], lambda: STAKE,
                    # What it earned counts too. Half is enough, or a small price move would buy again.
                    self.on_subnet(lambda: chain.alpha_value(key) >= STAKE // 2),
                    lambda: self.send(f"add_stake on {name}", chain.bt.AddStake(
                        hotkey_ss58=key, netuid=chain.netuid, amount_tao=STAKE / TAO, slippage_protection=False), wallet))

    def send(self, label, intent, wallet=None):
        """A refusal is normal: owner calls are closed in the last blocks before an epoch, and an encrypted
        registration can miss its block. So wait a little, and let `up` look again."""
        wallet = wallet or self.owner
        result = self.chain.sub.execute(intent, wallet)
        if result.success:
            self.chain.record(label, wallet.coldkeypub.ss58_address, result)
        else:
            print(f"  {label}: refused, {getattr(result, 'message', '')}")
            self.chain.wait_out(result)
            self.chain.sub.wait_for_block(self.chain.sub.block + 10)
        return result.success

    def register_subnet(self):
        cost = self.chain.sub.runtime(COST, [])
        if cost > self.args.max_cost * TAO:
            raise SystemExit(f"a subnet costs {cost / TAO:g} TAO now, more than --max-cost {self.args.max_cost:g}")
        # Not through send(): another try after an unclear failure could buy a second subnet.
        result = self.chain.sub.execute(self.chain.bt.RegisterSubnet(), self.owner)
        self.chain.record("register_network", self.owner.coldkeypub.ss58_address, result)
        self.adopt(result.data["netuid"])
        return True

    def register_hotkey(self, name):
        chain, wallet = self.chain, self.wallets[name]
        while (price := chain.query("Burn", chain.netuid)) > self.args.max_burn:
            print(f"  a hotkey costs {price / TAO:.4f} TAO, waiting for {self.args.max_burn / TAO:g}", flush=True)
            chain.sub.wait_for_block(chain.sub.block + 25)
        return self.send(f"register {name}", chain.bt.BurnedRegister(
            netuid=chain.netuid, max_burn_tao=self.args.max_burn / TAO), wallet)

    def find(self):
        """The subnet from an earlier run, even if that run stopped before it could write the record."""
        address, chain = self.owner.hotkey.ss58_address, self.chain
        ours = [netuid for netuid, key in chain.sub.query_map(("SubtensorModule", "SubnetOwnerHotkey")) if key == address
                and chain.query("SubnetOwner", netuid) == self.owner.coldkeypub.ss58_address]
        if ours:
            self.adopt(max(ours, key=lambda netuid: chain.query("NetworkRegisteredAt", netuid)))

    def adopt(self, netuid):
        chain = self.chain
        chain.netuid = netuid
        since = chain.query("NetworkRegisteredAt", netuid)
        path = self.args.team_key
        secret, public = new_key(bytes.fromhex(json.loads(path.read_text(encoding="utf-8"))["secret"]) if path.exists() else None)
        path.parent.mkdir(parents=True, exist_ok=True)
        _save(path, {"secret": secret.hex()})
        record = {"genesis": chain.genesis, "netuid": netuid, "since": since, "team_key": public.hex(), "embargo": self.args.embargo}
        self.args.accept(record)
        # Burns name packs by hash, so a later start has to find the same ones.
        _save(self.args.record, {**record, "packs": [digest for _, digest in self.args.listed.values()]})
        chain.unread = since


def listing_fee(chain):
    """A tenth above the minimum, because the price may move before the burn lands."""
    return minimum_fee(chain.sub.runtime(COST, []), floor=chain.floor) * 11 // 10


def plan(chain, setup):
    """Print every step and what it costs. Returns whether the owner's wallet can pay for all of it."""
    need, address = SPARE, setup.owner.coldkeypub.ss58_address
    print(f"\n{'step':<44} {'paid by':<19} {'TAO':>8}")
    for step in setup.steps():
        cost = 0 if step.done() else step.cost()
        if step.payer == HOTKEYS["validator-1"]:
            need += cost
        print(f"{step.name:<44} {step.payer:<19} " + (f"{cost / TAO:>8.3f}" if cost else f"{'done' if step.done() else 'free':>8}"))
    has = setup.balance(address)
    print(f"\nThe wallet {HOTKEYS['validator-1']} pays for everything. It needs {need / TAO:g} TAO and has {has / TAO:g}.\n{address}")
    return has >= need


def up(chain, setup):
    # A transaction sent just before an earlier run stopped may still be on its way.
    chain.advance(chain.sub.block + 2)
    if chain.netuid is None:
        setup.find()
    for step in setup.steps():
        tries = 0
        while not step.done():
            if tries == TRIES:
                raise SystemExit(f"gave up: {step.name}")
            tries += 1
            print(f"now      {step.name}", flush=True)
            accepted = step.do()
            chain.advance(chain.sub.block)
            if accepted and not step.done():  # never pay again for something we only cannot see
                raise SystemExit(f"the chain accepted this, but it does not show: {step.name}")
        print(f"done     {step.name}", flush=True)
    print(f"\nSubnet {chain.netuid} is running. {setup.args.record.as_posix()} says so to everybody else.")


# Taking part

def show(reports):
    for report in reports:
        print(f"{report['round_id']}  pack {report['pack_sha256'][:12]}  seed block {report['block']}")
        for row in [*report["settled"], *report["findings"]]:
            paid = sum(award["rao"] for award in row["awards"]) / ALPHA
            print(f"  {row['hotkey']}  {row.get('decision', 'settled')}"
                  + (f": {row['reason']}" if "reason" in row else "") + (f"  {paid:,.3f} alpha" if paid else ""))


def validate(connect, args, since):
    """Judge, pay, wait for the next cycle. Lost connections are normal over days; the state is on disk.

    Whatever fails after a first good cycle is tried again until somebody stops the command.
    """
    worked, wait = False, 30
    while True:
        try:
            chain = connect()
            validator = Validator(chain, args.targets, since)
            while True:
                permitted = chain.permitted
                show(validator.catch_up(submit=permitted))
                worked, wait = True, 30
                print(f"block {chain.block}: {'row sent' if permitted else 'no permit yet, nothing sent'}, "
                      f"cycle {validator.next.number} closes at {validator.next.closes}", flush=True)
                if args.once:
                    return
                while (final := chain.final) < validator.next.closes:
                    # Often enough for a node that forgets old blocks.
                    chain.advance(min(final + 100, validator.next.closes))
                    validator.save()
        except Exception:
            if args.once or not worked:
                raise
            traceback.print_exc()
            print(f"trying again in {wait} seconds", flush=True)
            time.sleep(wait)
            wait = min(2 * wait, 600)


def submit(chain, args, wallet):
    """Both halves of a miner's round. The salt is on disk before the digest is on chain, and nothing is stored
    twice, so whoever stops this only has to start it again."""
    key, data = wallet.hotkey.ss58_address, args.file.read_bytes()
    team_key, embargo = next((privacy(versions[-1].pack) for versions in args.targets.values()
                              if args.rule in versions[-1].pack.RULES), (None, 0))
    most = MAX_FILE if team_key else CHAIN_FIELD - SALT_BYTES
    if len(data) > most:
        raise SystemExit(f"{args.file} has {len(data)} bytes, and {most} fit on chain")
    if chain.uid(key) is None:
        raise SystemExit(f"{key} has no place on the subnet: btcli subnets register --netuid {chain.netuid} -n test")
    chain.miners = {key: wallet}
    cycle = Cycle.at(chain.sub.block)
    if chain.sub.block > cycle.seed - 10 and not (chain.root / f"{key}-{cycle.number}.json").exists():
        cycle = Cycle(cycle.number + 1)
    path = chain.root / f"{key}-{cycle.number}.json"
    if path.exists():
        secret = json.loads(path.read_text(encoding="utf-8"))
        salt, data = bytes.fromhex(secret["salt"]), bytes.fromhex(secret["data"])
        print(f"resuming cycle {cycle.number} with the file chosen before")
    else:
        salt = secrets.token_bytes(SALT_BYTES)
        _save(path, {"salt": salt.hex(), "data": data.hex()})
    digest = naming(commitment(key, salt, data), args.rule)
    chain.sub.wait_for_block(cycle.opens)
    stored = chain.read_commitment(key, chain.sub.block)
    if chain.sub.block < cycle.seed and not (stored and stored[0] >= cycle.opens and stored[1] == digest.hex()):
        chain.publish(key, digest)
    print(f"cycle {cycle.number}: the seed is block {cycle.seed}, reveals count up to {cycle.closes}", flush=True)
    chain.wait_final(cycle.seed)
    stored = chain.read_commitment(key, cycle.seed - 1)
    if not stored or stored[0] < cycle.opens or stored[1] != digest.hex():
        raise SystemExit("the commitment did not land in time. Nothing was revealed, so try the next cycle")
    if chain.read_commitment(key, chain.sub.block)[0] >= cycle.seed:
        return print("it is revealed already")
    chain.publish(key, seal(team_key, salt, data, opening(chain, cycle, embargo)) if team_key else salt + data)
    if chain.extrinsics[-1]["block"] > cycle.closes:
        raise SystemExit("the reveal landed after the cycle had closed")


def read(chain, args, since):
    """Every finding on the private rule that nobody else can read yet, and what it earns there. For the team."""
    secret = bytes.fromhex(json.loads(args.team_key.read_text(encoding="utf-8"))["secret"])
    version, = args.targets[PRIVATE_TARGET]
    head = chain.advance()
    chain.refresh()
    last = Cycle.at(head).number
    for cycle in map(Cycle, range(max(Cycle.at(since).number, last - privacy(version.pack)[1]), last + 1)):
        for key in chain.miners if head >= cycle.seed else ():
            stored = chain.read_lock(key, min(cycle.closes, head))
            file = read_copy(secret, stored[1].copy) if stored and stored[0] >= cycle.seed else None
            if file is None:
                continue
            chain.advance(cycle.seed)
            runner = version.pack.Runner(f"{PRIVATE_TARGET}-{cycle.number}", chain.block_hash, PRIVATE_RULE)
            try:
                gain = f"G {runner.evaluate(version.pack.Strategy.parse(file[1])).lower_bound:.2f}"
            except Exception:
                gain = "the pack cannot read it"
            opens = datetime.fromtimestamp(time_of(stored[1].round) / 1000, UTC)
            print(f"{key}  cycle {cycle.number}  {gain}\n  {file[1].decode('utf-8', 'replace').strip()}\n"
                  f"  everybody else can read it from {opens:%Y-%m-%d %H:%M} UTC on")


def list_rule(chain, args, wallet):
    """Open a listing, or add to the open one of this wallet and name the pack to use from now on."""
    chain.advance()
    rule, digest = args.listed[args.pack]
    counts = Cycle.at(chain.block).number + 1
    if args.since[digest] > counts:
        raise SystemExit(f"validators use this pack from cycle {args.since[digest]} on, and a burn made now counts from "
                         f"cycle {counts}. Until then the listing would pay for nothing, so name the pack later")
    budget = Budget(chain.burns, floor=chain.floor)
    budget.at(chain.block + 1)
    is_open = any(listing.lister == wallet.coldkeypub.ss58_address and listing.rule == rule and listing.open_at(chain.block)
                  for listing in budget.listings.values())
    fee = RENAME if is_open else listing_fee(chain)
    entry = chain.list_rule(wallet, rule, digest, round(args.tao * TAO) if args.tao else fee)
    print(f"{'added to the open listing' if is_open else 'opened a listing'}, pack {digest}\n"
          f"it counts from block {Cycle(Cycle.at(entry['block']).number + 1).opens}")


def verify(chain, args, since):
    """Rebuild every finished cycle and compare. Exit code 1 if any row differs from what the ledger says."""
    evidence, wrong = [], []
    for cycle, reports, verdicts in audit(chain, args.targets, since):
        print(f"\ncycle {cycle.number}, blocks {cycle.opens} to {cycle.closes}")
        show(reports)
        for key, verdict in verdicts.items():
            print(f"  weights of {key}: {verdict}")
            wrong += [f"{key} in cycle {cycle.number}"] * (verdict == "differs")
        evidence.append({"cycle": cycle.number, "seed_block": cycle.seed, "rounds": reports, "weights": verdicts})
    burned, paid = sum(burn.alpha for burn in chain.burns), sum(sum(pay.values()) for _, pay in chain.payouts)
    print(f"\n{len(evidence)} cycles on subnet {chain.netuid}. {len(chain.burns)} listing burns took {burned / ALPHA:,.3f} alpha, "
          f"and miners were paid {paid / ALPHA:,.3f}.")
    if args.json:
        _save(args.json, {"genesis": chain.genesis, "netuid": chain.netuid, "since": since, "cycles": evidence,
                          "burns": [asdict(burn) for burn in chain.burns], "payouts": chain.payouts})
    if wrong:
        print("Rows that differ from the ledger: " + ", ".join(wrong))
    return int(bool(wrong))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--endpoint", default=ENDPOINT)
    parser.add_argument("--record", type=Path, default=RECORD, help="where the number of our subnet is kept")
    parser.add_argument("--dev", action="store_true", help="public development keys, for a node on this machine")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "up"):
        command = commands.add_parser(name)
        command.add_argument("--max-cost", type=float, default=3, help="most TAO to pay for the subnet (default %(default)s)")
        command.add_argument("--max-burn", type=lambda text: round(float(text) * TAO), default=CHEAP, metavar="TAO",
                             help="wait until a hotkey costs no more than this (default 0.02)")
        command.add_argument("--embargo", type=int, default=20,
                             help="cycles of 72 minutes that only the team can read a finding on its private rule (default 20)")
    command = commands.add_parser("validate")
    command.add_argument("--as", dest="signer", type=signer, required=True, metavar="NAME")
    command.add_argument("--once", action="store_true", help="judge what is over, send one row and stop")
    command = commands.add_parser("submit")
    command.add_argument("file", type=Path)
    command.add_argument("--as", dest="signer", type=signer, required=True, metavar="NAME")
    command.add_argument("--rule", default=RULE)
    command = commands.add_parser("list")
    command.add_argument("pack", choices=VERSIONS)
    command.add_argument("--tao", type=float, help="how much to burn, by default the least that works")
    commands.add_parser("read")
    command = commands.add_parser("verify")
    command.add_argument("--json", type=Path, help="also write everything here")
    args = parser.parse_args(argv)

    def wallet(coldkey, hotkey="default"):
        if args.dev:
            return dev_wallet(f"//Loophole//{coldkey}", f"//Loophole//{hotkey}")
        import bittensor
        return bittensor.Wallet(coldkey, hotkey)

    record = json.loads(args.record.read_text(encoding="utf-8")) if args.record.exists() else None
    if record is None and args.command not in ("plan", "up"):
        parser.error(f"{args.record} is missing: `up` writes it")
    netuid, since = (record["netuid"], record["since"]) if record else (None, None)
    name = "-".join(args.signer) if "signer" in args else args.command
    # `since` tells apart two subnets that once had the same number.
    root = Path(tempfile.mkdtemp()) if args.command == "verify" else Path("runs") / f"testnet-{netuid}-{since}" / name
    args.team_key = TEAM_KEY

    def accept(record):
        # Each command has its own copies, or `submit` would replace the files of a running validator.
        args.targets = story((root / f"packs-{args.command}").resolve(), record.get("team_key"), record.get("embargo"))
        private = args.targets.get(PRIVATE_TARGET, [])
        args.listed = {name: (PRIVATE_RULE if name == PRIVATE else RULE, version.digest)
                       for name, version in zip(VERSIONS, args.targets["bitmind"] + private)}
        args.since = {version.digest: version.since for version in args.targets["bitmind"] + private}
        if set(record.get("packs", ())) - set(args.since):
            raise SystemExit(f"the packs in this checkout are not those that {args.record} names. Go back to the commit "
                             "that wrote it. A change of a pack goes next to the old one, as a new pack")

    args.accept = accept
    accept(record or {})

    def connect():
        chain = PublicChain(args.endpoint, netuid, wallet(*args.signer) if args.command == "validate" else None, root)
        if record and chain.genesis != record["genesis"]:
            raise SystemExit(f"{args.record} is about another network")
        if args.command not in ("plan", "verify", "read") and (reason := refusal(chain.genesis, args.endpoint, args.dev)):
            raise SystemExit(f"refused: {reason}")
        chain.unread = since or chain.unread
        return chain

    if args.command == "validate":
        return validate(connect, args, since)
    chain = connect()
    if args.command == "verify":
        return verify(chain, args, since)
    if args.command == "read":
        return read(chain, args, since)
    if args.command == "submit":
        return submit(chain, args, wallet(*args.signer))
    if args.command == "list":
        return list_rule(chain, args, wallet(TEAM))
    setup = Setup(chain, args, {**{key: wallet(coldkey, key) for key, coldkey in HOTKEYS.items()}, TEAM: wallet(TEAM)})
    if args.command == "up":
        return up(chain, setup)
    if chain.netuid is None:
        setup.find()
    if chain.netuid is not None:
        chain.advance()
    return int(not plan(chain, setup))


if __name__ == "__main__":
    raise SystemExit(main())
