"""Loophole on Bittensor's public test network. Every job is one command:

    python -m loophole.testnet plan                        what is missing and what it costs. Sends nothing
    python -m loophole.testnet up                          do what is missing. After a stop, run it again
    python -m loophole.testnet validate --as validator-1   judge every round and pay for it, until stopped
    python -m loophole.testnet vote --as validator-1       approve the packs in `accepted.json`, after reading them
    python -m loophole.testnet submit FILE --rule RULE --as finder-1   commit a strategy, then reveal it
    python -m loophole.testnet list any_frame              list the rule, or name another pack for it
    python -m loophole.testnet read                        what miners sent the team about its private rules
    python -m loophole.testnet verify                      rebuild every round from the chain, without a wallet

Instead of our own names, --as takes any wallet of yours as wallet/hotkey. It signs for the test network only.
With --dev it uses public development keys on a node on this machine.
"""

import argparse
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from functools import cache, cached_property, partial
from itertools import pairwise
import json
import os
from pathlib import Path
import random
import secrets
import tempfile
import time
import traceback
from types import SimpleNamespace
from typing import Callable
from urllib.parse import urlparse

from targets.taoshi_sn8 import pack as taoshi
from .accept import LIST
from .budget import ALPHA, MIN_FEE, TAO, Budget, minimum_fee
from .cell import KERNEL, Cell, NoWalls
from .chain import MAX_OPEN, MAX_SEALED, OWNER, SALT_BYTES, commitment
from .demo import CLOSED_480P as RULE
from .live import (CYCLE, NOTICE, Cycle, Validator, audit, changes, embargo_of, has_sent, in_force, named, naming,
                   on_offer, opening)
from .light import SUFFIX, Light
from .localnet_demo import dev_wallet
from .packs import fingerprint, load, privacy
from .private import key_file, owner_copy, read_copy, seal, time_of
from .story import OWN_RULE, story
from .subtensor_chain import COST, PRICE, SubtensorChain
from .validator import Attribution, _save, is_move, read_ledger
from .votes import Approved, Outdated, ballot

ENDPOINT = "wss://test.finney.opentensor.ai:443"
TESTNET = "0x8f9cf856bf558a14440e75569c9e58594757048d7b3a84b5d25f6bd978263105"  # the first block of each network
MAINNET = "0x2f0555cc76fc2840a25a6ea3b9637146806f1f44b090c175ffde2a7e5ab36c03"
RECORD = Path("testnet.json")  # which subnet is ours. Public facts only
HOTKEYS = {"validator-1": "loophole-owner", "validator-2": "loophole-validator",  # hotkey -> its wallet
           "finder-1": "loophole-miners", "finder-2": "loophole-miners", "copycat": "loophole-miners"}
TEAM = "loophole-team"  # the example customer
PRIVATE = "private"
PRIVATE_RULE = "taoshi_before_fix"  # plays a rule that is live, so its team reads every finding first
OWN = "own"  # the rule by which this subnet pays its miners. We list it ourselves, so there is always one to search
OWN_2 = "own_2"  # its next pack
NAMES = {"bitmind": ("first_draft", "any_frame", "with_fix"), "loophole": (OWN, OWN_2), "taoshi": (PRIVATE,)}  # by target
VERSIONS = [name for names in NAMES.values() for name in names]
RULES = {PRIVATE: PRIVATE_RULE, OWN: OWN_RULE, OWN_2: OWN_RULE}  # the others are versions of RULE
TEAM_KEY = Path("runs/testnet-team-key.json")  # the secret half, for `read`
SETTINGS = {"tempo": ("Tempo", CYCLE), "min_allowed_weights": ("MinAllowedWeights", 1),
            # A row follows from public data, so there is nothing to hide, and hidden rows would pay a tempo late.
            "commit_reveal_weights_enabled": ("CommitRevealWeightsEnabled", 0)}
STAKE = TAO                # for each validator
CHEAP = TAO // 50          # wait until a hotkey costs no more than this. The price of a new subnet falls for hours
TRIES = 100
SPARE = TAO // 2           # for the fees of one wallet
RENAME = TAO // 100        # burned to name another pack for an open listing
SETTLED = 30               # blocks after a cycle closes, by then every validator has sent its row
NEWER = 5                  # cycles that `verify` reads after its files. A public node allows about six at once
SYMBOLS = "BTCLI_TOKEN_SYMBOLS_CACHE"  # where the SDK keeps the symbols of all tokens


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


def positive(text):
    if int(text) < 1:
        raise argparse.ArgumentTypeError("at least 1")
    return int(text)


def count(text):
    if int(text) < 0:
        raise argparse.ArgumentTypeError("not below 0")
    return int(text)


class Patient:
    """A client whose reads wait when a public node says that it has looked up enough old blocks for now.

    Then it connects anew, because after such waits the old connection once stopped answering without a word.
    Transactions are not tried again here, because one that was refused may have landed all the same."""

    READS = ("query", "query_map", "query_batch", "runtime", "block_info")

    def __init__(self, sub, connect, refused):
        self.sub, self.connect, self.refused = sub, connect, refused

    def __getattr__(self, name):
        if name in self.READS:
            return partial(self.read, lambda *what, **where: getattr(self.sub, name)(*what, **where))
        return getattr(self.sub, name)

    def at(self, block):
        """The one thing we ask a view for: what a hotkey had stored by then."""
        stored = partial(self.read, lambda **asked: self.sub.at(block).identity.commitment(**asked))
        return SimpleNamespace(identity=SimpleNamespace(commitment=stored))

    def read(self, call, *args, **kwargs):
        wait, waited = 30, 0
        while True:
            try:
                return call(*args, **kwargs)
            except self.refused as error:
                if error.status_code == 403 or waited >= 3600:
                    raise
                seconds = int(error.retry_after) if str(error.retry_after).isdecimal() else wait
            print(f"  the node has looked up enough old blocks for now, waiting {seconds} seconds", flush=True)
            self.sub.close()
            time.sleep(seconds)
            self.sub = self.connect()
            wait, waited = min(2 * wait, 600), waited + max(1, seconds)


class PublicChain(SubtensorChain):
    """The subnet as anybody can read it: no miner is known in advance, and a week of blocks takes minutes."""

    earlier = None  # reads the first part of the history from files, see `from_files`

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

    def electorate(self, block):
        """{hotkey: stake} of every validator with a permit, as the last epoch before this block left both. Yuma weighs their rows with the same numbers, and the chain clears both when a UID changes hands."""
        stakes, permits = (self.query(item, self.netuid, block=block) or [] for item in ("StakeWeight", "ValidatorPermit"))
        return {key: stakes[uid] for key, uid in self.keys(block).items()
                if uid < min(len(stakes), len(permits)) and permits[uid]}

    def ballots(self, block):
        """(stake, what it stores) for each of them, voting or not."""
        stakes = self.electorate(block)
        stored = {key: self.read_commitment(key, block) for key in stakes}
        return [(stake, bytes.fromhex(stored[key][1]) if stored[key] else None) for key, stake in stakes.items()]

    @property
    def permitted(self):
        return self.validator.hotkey.ss58_address in self.voters(None)

    def alpha_value(self, hotkey):
        """Rao of TAO that the stake of a hotkey is worth at the present price."""
        return self.query("TotalHotkeyAlpha", hotkey, self.netuid) * self.sub.runtime(PRICE, [self.netuid]) // 10**9


class CheckedChain(PublicChain):
    """The subnet for `verify`, which reads all of its cycles up to one final block. It finds the same events in fewer
    blocks, because each cycle is searched as a whole and epochs are a tempo apart."""

    since = None  # nothing is read before this is set

    def __init__(self, *given):
        self.moved_in, self.epoch = {}, 0
        super().__init__(*given)

    @cached_property
    def final(self):
        return self.sub.finalized_block

    def eventful(self, first, last):
        if self.since is None:
            return []
        return [block for number in range(first // CYCLE, last // CYCLE + 1) for block in self.moved(Cycle(number)) if first <= block <= last]

    def moved(self, cycle):
        """The blocks of a cycle in which a counter moved. The epoch of the last cycle says where to look first."""
        if cycle not in self.moved_in:
            low, high = max(self.since, cycle.opens) - 1, min(cycle.opens + CYCLE - 1, self.final)
            counters = cache(self.counters)
            cuts = sorted({low, high} | {block for block in (cycle.opens + self.epoch - 1, cycle.opens + self.epoch) if low < block < high})
            self.moved_in[cycle] = [block for first, last in pairwise(cuts) for block in changes(counters, first, last)]
            if self.moved_in[cycle]:
                self.epoch = self.moved_in[cycle][-1] - cycle.opens
        return self.moved_in[cycle]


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
        yield self.listing(OWN)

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
        wallet, payer = (self.owner, HOTKEYS["validator-1"]) if name == OWN else (self.wallets[TEAM], TEAM)
        rule, lister = RULES.get(name, RULE), wallet.coldkeypub.ss58_address
        return Step(f"list {rule} with the pack {name}", payer, lambda: burn_for(self.chain, lister, rule)[0],
                    # The hash too: without its record `up` may have built another pack, which no listing names yet.
                    self.on_subnet(lambda: any((burn.lister, burn.rule, burn.pack_sha256) == (lister, *self.args.listed[name])
                                               for burn in self.chain.burns)),
                    lambda: self.chain.list_rule(wallet, *self.args.listed[name], burn_for(self.chain, lister, rule)[0]))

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
            # Not the same pause each time. A fast local node takes settings in one block of eleven, which it could miss for ever.
            self.chain.sub.wait_for_block(self.chain.sub.block + random.randint(5, 15))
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
            chain.advance()  # reads the burns of the earlier run

    def adopt(self, netuid):
        chain = self.chain
        chain.netuid = netuid
        since = chain.query("NetworkRegisteredAt", netuid)
        _, public = key_file(self.args.team_key)
        record = {"genesis": chain.genesis, "netuid": netuid, "since": since, "team_key": public.hex(), "embargo": self.args.embargo}
        self.args.accept(record)
        # Burns name packs by hash, so a later start has to find the same ones.
        _save(self.args.record, {**record, "packs": [digest for _, digest in self.args.listed.values()]})
        chain.unread = since


def burn_for(chain, lister, rule):
    """(rao to burn, whether that adds to an open listing of this wallet or opens one)."""
    budget = Budget(chain.burns, floor=chain.floor)
    budget.at(chain.block + 1)
    if (listing := budget.latest.get((lister, rule))) and listing.open_at(chain.block):
        return RENAME, True
    # A tenth above the minimum, because the price may move before the burn lands.
    return minimum_fee(chain.sub.runtime(COST, []), floor=chain.floor) * 11 // 10, False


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

    Whatever fails after a first row is tried again until somebody stops the command.
    """
    worked, wait = has_sent(args.root), 30
    while True:
        try:
            chain = connect()
            validator = Validator(chain, args.approved, since)
            while True:
                permitted = chain.permitted
                show(validator.catch_up(submit=permitted))
                worked, wait = True, 30
                print(f"block {chain.block}: {'row sent' if permitted else 'no permit yet, nothing sent'}, "
                      f"cycle {validator.next.number} closes at {validator.next.closes}", flush=True)
                if args.once:
                    return
                while (final := chain.final) < validator.next.closes:
                    # Often enough for a node that forgets old blocks, if no rule is private.
                    chain.advance(min(final + 100, validator.next.closes))
                    validator.update()  # reads the votes, too. A refusal for past cycles changes what is owed at once
                    validator.save()
        except Exception:
            if args.once or not worked:
                raise
            traceback.print_exc()
            print(f"trying again in {wait} seconds", flush=True)
            time.sleep(wait)
            wait = min(2 * wait, 600)


def vote(chain, args, wallet):
    """Approve the rows of the list in this checkout, all of them or the first few. Nothing here reads their code for you."""
    key, rows = wallet.hotkey.ss58_address, args.approved.rows[:args.rows]
    if not rows:
        raise SystemExit(f"{args.accepted} has no rows, so there is nothing to vote on")
    if chain.uid(key) is None:
        raise SystemExit(f"{key} has no place on the subnet: btcli subnets register --netuid {chain.netuid} -n test")
    chain.miners = {key: wallet}
    chain.advance()
    counting = len(args.approved.approved(chain, Cycle.at(chain.block).number))
    for number, row in enumerate(rows, 1):
        what = f"accept {row['pack']} for {row['target']}" if "pack" in row else f"refuse {row['refuse']}"
        print(f"  {number}. {what}{'  (counts already)' if number <= counting else ''}")
    stored = chain.read_commitment(key, chain.sub.block)
    if stored and stored[1] == ballot(rows).hex():
        return print("this hotkey has approved exactly these rows before")
    chain.publish(key, ballot(rows))
    print("approved. A row counts from the first cycle before which validators with more than half of the stake say the same"
          + ("" if key in chain.electorate(None) else ". This hotkey has no permit yet, so until then its vote decides nothing"))


def target_of(chain, args, number):
    """(name, versions) of the target that has this rule, as validators have it in cycle `number`."""
    targets = args.approved(chain, number)
    rules = {rule: name for name, versions in targets.items() for version in versions if version.runs for rule in version.pack.RULES}
    if args.rule not in rules:
        raise SystemExit(f"validators accept no rule {args.rule!r}. There are {', '.join(rules)}")
    return rules[args.rule], targets[rules[args.rule]]


def kept_files(netuid):
    """(the folder with the files of `verify`, those files)."""
    folder = Path("evidence") / f"testnet-{netuid}"
    return folder, sorted(folder.glob(f"*{SUFFIX}"))


def from_files(chain, connect, endpoint):
    """Take the listings and the pay up to the end of the files of `verify`. They are held to state roots that the node
    tells live, so a wrong file changes nothing. If this fails, the node is asked for all of it."""
    folder, files = kept_files(chain.netuid)
    first = chain.unread
    if not files:
        return
    try:
        with Light(endpoint, first - 2, lambda final, kept: min(final, settled(kept or 0)), files) as light, no_symbols(light.endpoint):
            roots = light.prepare()
            if light.head <= first:
                return
            early = connect(CheckedChain, light.endpoint)
            early.since = first
            early.advance(light.head)
    except Exception as error:
        print(f"{folder.as_posix()} was no help, so the node is asked for everything: {type(error).__name__}: {error}", flush=True)
        return
    chain.burns, chain.payouts, chain.unread = chain.burns + early.burns, chain.payouts + early.payouts, light.head + 1
    print(f"the history up to block {light.head:,} comes from {folder.as_posix()}, held to {roots:,} state roots read live", flush=True)


def read_up(chain):
    """Read all blocks up to now, in twenty parts, and say after each how far it is. Without files this takes minutes."""
    if chain.earlier:
        chain.earlier()
    first, head, start = chain.unread, chain.final, time.monotonic()
    if (total := head - first) > CYCLE:
        print(f"reading {total} blocks of the subnet's history first, nothing is sent before that is done", flush=True)
        for part in range(1, 21):
            chain.advance(first + total * part // 20)
            passed = round(time.monotonic() - start)
            print(f"  read {part * 5}% of {total} blocks, {passed // 60} min {passed % 60} s", flush=True)
    chain.advance()


def submit(chain, args, wallet):
    """Both halves of a miner's round. The salt is on disk before the digest is on chain, and nothing is stored
    twice, so whoever stops this only has to start it again."""
    key, data = wallet.hotkey.ss58_address, args.file.read_bytes()
    name, versions = target_of(chain, args, Cycle.at(chain.final).number)
    embargo = embargo_of(versions)
    most = MAX_SEALED if embargo else MAX_OPEN
    if len(data) > most:
        raise SystemExit(f"{args.file} has {len(data)} bytes, and {most} fit on chain")
    if chain.uid(key) is None:
        raise SystemExit(f"{key} has no place on the subnet: btcli subnets register --netuid {chain.netuid} -n test")
    chain.miners = {key: wallet}
    read_up(chain)
    cycle = Cycle.at(chain.sub.block)
    if chain.sub.block > cycle.seed - 10 and not (chain.root / f"{key}-{cycle.number}.json").exists():
        cycle = Cycle(cycle.number + 1)
    chain.sub.wait_for_block(cycle.opens)
    chain.wait_final(cycle.opens - 1)  # the last votes about the packs of this cycle
    chain.advance(cycle.opens)
    name, versions = target_of(chain, args, cycle.number)
    # Known from the first block of the cycle on. Without this a team could stop paying and still read what comes in.
    version, burns, _ = in_force(chain, versions, cycle)
    if version is None or args.rule not in on_offer(version, burns, cycle.seed, chain.floor)[1]:
        raise SystemExit(f"no listing pays for {args.rule} in cycle {cycle.number}, so nothing was sent")
    path = chain.root / f"{key}-{cycle.number}.json"
    if path.exists():
        secret = json.loads(path.read_text(encoding="utf-8"))
        if secret["rule"] != args.rule:
            raise SystemExit(f"cycle {cycle.number} was started with --rule {secret['rule']}")
        salt, data = bytes.fromhex(secret["salt"]), bytes.fromhex(secret["data"])
        print(f"resuming cycle {cycle.number} with the file chosen before")
    else:
        chain.advance()
        order = in_force(chain, versions, cycle)[2]
        judged = max(cycle.number, order.judged_from(cycle.seed))
        if why := doubt(chain, name, versions, order, judged, key, data, args):
            if not args.anyway:
                raise SystemExit(f"{why}, and everybody could read it. Nothing was sent. This is as much as one can tell before the "
                                 "worlds are drawn. --anyway sends it all the same")
            print(f"{why}. Sent all the same")
        if judged > cycle.number:
            print(f"a listing named a pack that does not count yet. This claim waits for it, at most until cycle {judged}")
        salt = secrets.token_bytes(SALT_BYTES)
        _save(path, {"rule": args.rule, "salt": salt.hex(), "data": data.hex()})
    digest = naming(commitment(key, salt, data), args.rule)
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
    if chain.sub.block > cycle.closes - 5:  # what lands too late is public or read by the team, and not paid
        raise SystemExit(f"the cycle closes at block {cycle.closes}. Nothing was revealed, so try the next one")
    _save(path, {"rule": args.rule, "salt": salt.hex(), "data": data.hex(), "block": stored[0]})  # from here on it may be a claim
    chain.publish(key, seal(privacy(version.pack)[0], salt, data, opening(chain, cycle, embargo)) if embargo else salt + data)
    if (shown := chain.extrinsics[-1]["block"]) > cycle.closes:
        raise SystemExit("the reveal landed after the cycle had closed")
    judged = Cycle(cycle.number + embargo)
    print(f"the reveal is on chain in block {shown} and counts for cycle {cycle.number}. Validators judge it at the earliest "
          f"when cycle {judged.number} closes, at block {judged.closes}")


def read(chain, args, since):
    """Every finding that nobody but the owner of this key can read yet, and what it earns. For a team.

    It shows what validators will judge later, as far as anybody can tell before the locks for the others open.
    All of it comes from strangers.
    """
    secret, public = key_file(args.team_key) if args.team_key.exists() else (None, None)
    if secret is None:
        raise SystemExit(f"{args.team_key} does not exist")
    head = chain.advance()
    for name, versions in args.targets.items():
        embargo = embargo_of(versions)
        for cycle in map(Cycle, range(max(Cycle.at(since).number, Cycle.at(head).number - embargo), Cycle.at(head).number + 1)):
            if not embargo or cycle.seed > head:
                continue
            chain.advance(cycle.seed)
            chain.refresh()  # who was there at that moment. Some may have left since
            version, burns, _ = in_force(chain, versions, cycle)
            if version is None or privacy(version.pack)[0] != public:
                continue
            due = opening(chain, cycle, embargo)
            for key in chain.miners:
                rule, block, file = sealed_finding(chain, key, cycle, min(cycle.closes, head), due, secret, public)
                if file is not None and rule in on_offer(version, burns, block, chain.floor)[1]:
                    print(f"{key}  cycle {cycle.number}  {rule}  {worth(chain, version, f'{name}-{cycle.number}', rule, file)}\n"
                          f"  {ascii(file.decode('utf-8', 'replace').strip())[1:-1]}\n  everybody else can read it from "
                          f"{datetime.fromtimestamp(time_of(due) / 1000, UTC):%Y-%m-%d %H:%M} UTC on")


CHECK = "check", "check-block-0"  # the worlds of `check_pack`, for what has to be known before the real ones exist


def closes(pack, data, rule):
    """Does this pack know a fix for what a file does to a rule?"""
    return Attribution(pack).closes(data.decode("utf-8", "replace"), rule, *CHECK)


def doubt(chain, name, versions, order, judged, key, data, args):
    """Why validators would probably not pay this file, or None. They decide with the whole ledger. A miner has only its
    own files, the burns and the packs, so this holds a file back and leaves the last word to the miner."""
    number, first = order.cycle.number, {burn.pack_sha256: burn.block for burn in reversed(order.named)}
    pack, reasons = order.in_force().pack, []
    for before in range(number):
        path = chain.root / f"{key}-{before}.json"
        sent = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if "block" in sent and "shown" not in sent:  # still on chain, because this comes before what replaces it
            at, _ = chain.read_commitment(key, chain.sub.block) or (0, None)
            _save(path, sent := {**sent, "shown": Cycle(before).seed <= at <= Cycle(before).closes})
        judge = sent.get("shown") and in_force(chain, versions, Cycle(before))[0]
        if judge and (why := in_the_way(pack, judge.pack, own_worlds(chain, name, Cycle(before)), order, sent, data, args.rule)):
            reasons.append(f"what this hotkey sent in cycle {before} {why}. So validators would refuse this file, except from another hotkey")
    for known in versions:  # also one that is accepted for a later cycle, if this claim waits for it
        # One that will be out can only turn it down at once. A claim that waits gets a new look when that pack is out.
        stays = known.refused is None or order.counts.get(known, known.refused) <= number < known.refused
        if known.digest in first and known.runs and known.since <= judged and stays and closes(known.pack, data, args.rule):
            reasons.append(f"a pack that closes what {args.file} does is on chain since block {first[known.digest]}, so it would not be paid")
    return reasons[-1] if reasons else None


def own_worlds(chain, name, cycle):
    """What the worlds of a past cycle were drawn from."""
    return f"{name}-{cycle.number}", chain.rpc("chain_getBlockHash", cycle.seed).removeprefix("0x")


def in_the_way(pack, judge, worlds, order, sent, data, rule):
    """Why validators would refuse a file because of one that the same hotkey has shown, or None. `judge` is the pack
    that was in force when it was shown, and `worlds` are those in which it was judged."""
    if sent["rule"] not in pack.RULES or sent["rule"] not in judge.RULES:
        return None

    def beats(pack, data, rule, worlds=CHECK):
        """The latest version of the rule that a file beats, None if it earns nothing, or False if the pack cannot read it."""
        try:
            pack.Strategy.parse(data)
        except Exception:
            return False if is_move(data) else None
        flaws = Attribution(pack)
        return flaws.latest(data.decode("utf-8"), flaws.find_worlds(rule, *worlds) or worlds, rule)

    shown, waits = bytes.fromhex(sent["data"]), order.judged_from(sent["block"]) > order.cycle.number
    then, today = (beats(which, shown, sent["rule"], worlds) for which in (judge, pack))
    new = beats(pack, data, rule)
    if then is None:  # turned down, so it is no claim. A new pack may see it differently
        return None
    if then is False and today is False:
        return "cannot be read yet" if new is False else None
    if waits:
        return "still waits" if sent["rule"] == rule and new is not False and (then or today) else None
    if today is False and order.judged_from(sent["block"]) <= Cycle.at(sent["block"]).number:
        today = then  # it was judged at once, and keeps what it had while no pack can read it
    return "waits for a fix" if today and today == new and pack.RULES[today] is None else None


def sealed_finding(chain, key, cycle, until, due, secret, public):
    """(rule, block of the commitment, file) that this miner sent to the owner of the key in a cycle. Without a file
    if validators will not count it."""
    nothing = None, None, None
    stored, promised = chain.read_lock(key, until), chain.read_commitment(key, cycle.seed - 1)
    if not stored or stored[1].round != due or not promised or promised[0] < cycle.opens:
        return nothing
    if not (names := named(bytes.fromhex(promised[1]))) or not (opened := read_copy(secret, stored[1].copy)):
        return nothing
    if names[0] != commitment(key, *opened) or owner_copy(public, *opened) != stored[1].copy:
        return nothing
    return names[1], promised[0], opened[1]


def measure(version, round_id, block_hash, rule, file):
    """The G of a stranger's file in the worlds of its round, or None if this pack cannot read it."""
    try:
        worlds = Attribution(version.pack).find_worlds(rule, round_id, block_hash)
        return version.pack.Runner(*worlds, rule).evaluate(version.pack.Strategy.parse(file)).lower_bound
    except Exception:
        return None


def worth(chain, version, round_id, rule, file):
    gain = measure(version, round_id, chain.block_hash, rule, file)
    return "the pack cannot read it" if gain is None else f"G {gain:.2f}"


def pack_to_list(args):
    """(rule, pack hash) for one of our packs, or for a folder with somebody's own."""
    if args.pack in args.listed:
        return args.listed[args.pack]
    folder = Path(args.pack)
    if not (folder / "pack.py").is_file():
        raise SystemExit(f"no pack.py in {folder}. Our own packs are {', '.join(args.listed)}")
    if args.rule not in (rules := load(folder).RULES):
        raise SystemExit(f"--rule has to name the rule that the listing is for: {', '.join(rules)}")
    return args.rule, fingerprint(folder)


def list_rule(chain, args, wallet):
    """Open a listing, or add to the open one of this wallet and name the pack to use from now on.

    An open listing may name a pack before validators have it. A pack with a fix shows everybody how to use the flaw,
    so its hash goes on chain first and the pack is published afterwards.
    """
    rule, digest = pack_to_list(args)
    if digest in args.refused:
        raise SystemExit("validators have refused this pack, so a burn that names it would pay for the pack before it, if there is one")
    payer = wallet.coldkeypub.ss58_address
    has = chain.sub.balances.get(payer).rao
    if has < RENAME:
        raise SystemExit(f"{payer} has {has / TAO:g} TAO, and a listing burns more than that")
    read_up(chain)
    counts, since = Cycle.at(chain.block).number + 1, args.since.get(digest)
    fee, is_open = burn_for(chain, payer, rule)
    early = since is None or since > counts
    if early and not is_open:
        known = "have not approved this pack" if since is None else f"use this pack from cycle {since} on"
        raise SystemExit(f"validators {known}, and a burn made now counts from cycle {counts}. A listing that opens with it "
                         "would pay for nothing until then")
    fee = round(args.tao * TAO) if args.tao else fee
    if has < fee:
        raise SystemExit(f"{payer} has {has / TAO:g} TAO, and this burns {fee / TAO:g} plus a small fee. Nothing was sent")
    entry = chain.list_rule(wallet, rule, digest, fee)
    print(f"{'added to the open listing' if is_open else 'opened a listing'}, pack {digest}")
    if early:
        print(f"validators do not run it yet, so the listing pays as before. Publish the pack now: what miners commit after "
              f"block {entry['block']} waits for it, for {NOTICE} cycles at most and on a private rule its embargo longer")
    else:
        print(f"it counts from block {Cycle(Cycle.at(entry['block']).number + 1).opens}")


def searched(chain, ledger, cycles, targets):
    """What the chain shows of the search: what is on offer for each listed rule, and for that rule and its fixes how
    many different plans miners opened and how far the best one got."""
    cycle, lines = Cycle(cycles[-1]["cycle"] + 1), []
    for name, versions in sorted(targets.items()):
        version, burns, _ = in_force(chain, versions, cycle)
        if version is None:
            continue
        tries = {}
        for report in (report for each in cycles for report in each["rounds"] if report["round_id"].rpartition("-")[0] == name):
            for row in report["findings"]:
                if plan := row.get("strategy") or json.loads(row.get("unread", "null")):
                    # A later pack may read what this one kept, and the reports do not say what it saw.
                    gain = row["lower_bound"] if "strategy" in row else measure(
                        version, report["round_id"], report["block_hash"], row["rule"], row["unread"].encode())
                    tries.setdefault(row["rule"], []).append((json.dumps({**plan, "name": ""}, sort_keys=True), row["hotkey"], gain))
        listings = on_offer(version, burns, cycle.opens, chain.floor, ledger)[0]
        for rule in sorted({listing.rule for listing in listings}):
            left = sum(listing.left for listing in listings if listing.rule == rule and listing.open_at(cycle.opens))
            lines.append(f"{rule}, {left / ALPHA:,.3f} alpha on offer")
            about = ""
            while rule:
                lines.append(f"  {about}{opened(tries.get(rule, ()))}")
                rule = version.pack.RULES[rule]
                about = f"with its fix, {rule}: "
    return lines


def opened(tries):
    if not tries:
        return "no plan opened yet"
    plans, keys, gains = map(set, zip(*tries))
    best = max(gains - {None}, default=None)
    return (f"{len(plans)} {'plan' if len(plans) == 1 else 'different plans'} opened by {len(keys)} hotkey{'s' * (len(keys) > 1)}, "
            + ("none that the pack can read" if best is None else f"best G {best:.2f}"))


def verify(chain, args, since):
    """Rebuild every finished cycle and compare. Exit code 1 if any row differs from what the ledger says."""
    evidence, wrong = [], []
    for cycle, reports, verdicts in audit(chain, args.approved, since):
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
        approved = [(row.get("target", "refused"), cycle) for row, cycle in args.approved.approved(chain)]
        _save(args.json, {"genesis": chain.genesis, "netuid": chain.netuid, "since": since, "approved": approved, "cycles": evidence,
                          "burns": [asdict(burn) for burn in chain.burns], "payouts": chain.payouts})
    if chain.burns and evidence:
        print("\nWhat miners have tried on the listed rules:")
        for line in searched(chain, read_ledger(chain), evidence, args.approved(chain, evidence[-1]["cycle"])):
            print(f"  {line}")
        print("G is what a plan reaches in all but its three worst worlds, and a finding needs 1.2. Sealed files count once they\n"
              "open. One hotkey can open many plans, and whoever searched and found nothing need not send anything. So the chain\n"
              "cannot show how many have looked.")
    if wrong:
        print("Rows that differ from the ledger: " + ", ".join(wrong))
    return int(bool(wrong))


def settled(block):
    """The last block up to this one at which a cycle had closed SETTLED blocks before."""
    return block - (block - SETTLED - Cycle(0).closes) % CYCLE


@contextmanager
def no_symbols(endpoint):
    """While it connects, the SDK reads the symbol of every token and keeps them on disk under the address of the node.
    Nothing here shows a symbol, and the port of a check is a new address each time."""
    with tempfile.TemporaryDirectory() as folder:
        (path := Path(folder) / "symbols.json").write_text(json.dumps({endpoint: {"fetched_at": int(time.time()), "symbols": {}}}))
        before = os.environ.get(SYMBOLS)
        os.environ[SYMBOLS] = str(path)
        try:
            yield
        finally:
            if before is None:
                del os.environ[SYMBOLS]
            else:
                os.environ[SYMBOLS] = before


def check(connect, args, netuid, since):
    """`verify`, with the files that spare it nearly all questions a public node answers slowly."""
    folder, files = kept_files(netuid)
    if args.from_chain:
        files = []

    def start(kept):
        """Where the live part starts. What a file says about its end is only a wish, so it is moved to the end of a cycle."""
        return max(settled(kept or 0), settled(since - 1) + CYCLE)

    def stop(final, kept):
        """The block to stop at: SETTLED blocks after a cycle, or the newest one if nothing says where to stop."""
        if not kept and not args.save and args.newer is None or final < start(kept):
            return final
        newer = (final - start(kept)) // CYCLE
        if args.newer is not None or not args.save:
            newer = min(newer, NEWER if args.newer is None else args.newer)
        return start(kept) + CYCLE * newer

    # An SDK decodes a block with the runtime of the one before it, and the first counters are those before the subnet.
    with Light(args.endpoint, since - 2, stop, files) as light, no_symbols(light.endpoint):
        blocks, finished = light.prepare(), False
        if files:
            print(f"{blocks:,} state roots read live. What the chain stored then is proven against them", flush=True)
        try:
            chain = connect(CheckedChain, light.endpoint)
            chain.since = since
            code, finished = verify(chain, args, since), True
        except Outdated as error:
            raise SystemExit(str(error)) from None
        finally:
            if args.save and light.head:  # also after a stop, so that the next try need not ask for the same again
                path, pieces = light.save(folder, finished)
                print(f"\n{pieces:,} new pieces written to {path.as_posix()}" if path else "\nNothing is new, so no file was written")
        sources(light, folder, start(light.until))
        return code


def sources(light, folder, start):
    """What of a check was read live, what came from files, and which cycles after block `start` nobody looked at."""
    blocks, kept, new = light.counts()
    print(f"\nWhere this comes from\n  read live: {blocks:,} state roots up to block {light.head:,}, one hash each over all that the chain stored then")
    if light.kept:
        print(f"  from {folder.as_posix()}: {kept:,} pieces that lead from those roots to the values. Each has the hash that the one above it\n"
              "    names, so a file with a wrong byte can make this slower, but it cannot change what you read here")
    if light.opened:
        print(f"  read live too: {new:,} piece{'s' * (new != 1)} at {len(light.opened):,} block{'s' * (len(light.opened) > 1)}, held to the same roots")
    print(f"  read live, and taken as the node says it: {light.told} answers, for example the blocks with a listing burn")
    if unfit := [block for block in light.opened if block in light.blocks or block <= (light.until or 0)]:
        print(f"The files lack something at {len(unfit)} block{'s' * (len(unfit) > 1)}, the first is {min(unfit)}. It is missing or wrong there, "
              "so it was asked live")
    if (missed := (settled(light.final) - light.head) // CYCLE) > 0:
        print(f"Not looked at: the newest {missed} cycle{'s' * (missed > 1)}. `--newer {(settled(light.final) - start) // CYCLE}` reads "
              f"{'them' if missed > 1 else 'it'} live too, and may have to wait for the node")
    if light.head < (closed := settled(light.final + SETTLED) - SETTLED) and closed + SETTLED > light.final:
        print(f"Not looked at: the cycle that closed at block {closed}. The validators have until block {closed + SETTLED} to send their rows")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--endpoint", default=ENDPOINT)
    parser.add_argument("--record", type=Path, default=RECORD, help="where the number of our subnet is kept")
    parser.add_argument("--dev", action="store_true", help="public development keys, for a node on this machine")
    parser.add_argument("--accepted", type=Path, default=LIST, help="the packs of other teams that validators use")
    parser.add_argument("--without-walls", action="store_true",
                        help="run the packs of other teams where the kernel cannot keep them from your files and keys")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "up"):
        command = commands.add_parser(name)
        command.add_argument("--max-cost", type=float, default=3, help="most TAO to pay for the subnet (default %(default)s)")
        command.add_argument("--max-burn", type=lambda text: round(float(text) * TAO), default=CHEAP, metavar="TAO",
                             help="wait until a hotkey costs no more than this (default 0.02)")
        command.add_argument("--embargo", type=positive, default=20,
                             help="cycles of 72 minutes that only the team can read a finding on its private rule (default 20)")
    command = commands.add_parser("validate")
    command.add_argument("--as", dest="signer", type=signer, required=True, metavar="NAME")
    command.add_argument("--once", action="store_true", help="judge what is over, send one row and stop")
    command = commands.add_parser("vote")
    command.add_argument("--as", dest="signer", type=signer, required=True, metavar="NAME")
    command.add_argument("--rows", type=positive, help="only the first rows of the list (default: all)")
    command = commands.add_parser("submit")
    command.add_argument("file", type=Path)
    command.add_argument("--as", dest="signer", type=signer, required=True, metavar="NAME")
    # Nothing is assumed here: a finding on a private rule that goes to an open one is public for good.
    command.add_argument("--rule", required=True, help="the rule that the file is for")
    command.add_argument("--anyway", action="store_true", help="send a file that this command would hold back")
    command = commands.add_parser("list")
    command.add_argument("pack", help=f"a folder with your own pack, or one of ours: {', '.join(VERSIONS)}")
    command.add_argument("--rule", help="for your own pack: the rule that the listing is for")
    command.add_argument("--tao", type=float, help="how much to burn, by default the least that works")
    command.add_argument("--as", dest="signer", type=signer, metavar="NAME",
                         help="your wallet as wallet/hotkey. Its coldkey pays, and the hotkey need not exist (default: our own)")
    for name in ("validate", "vote", "submit", "list"):
        commands.choices[name].add_argument("--wallet-path", type=Path, metavar="FOLDER",
                                            help="where the wallets are, if not in the folder that btcli uses by itself")
    command = commands.add_parser("read")
    command.add_argument("--key", type=Path, default=TEAM_KEY, dest="team_key", metavar="FILE",
                         help="made with `python -m loophole.private FILE` (default: the key of our example team)")
    command = commands.add_parser("verify")
    command.add_argument("--json", type=Path, help="also write everything here")
    which = command.add_mutually_exclusive_group()
    which.add_argument("--from-chain", action="store_true",
                       help="use no file and ask the node for every value. A public one then makes this wait, for hours in all")
    which.add_argument("--newer", type=count, metavar="CYCLES",
                       help=f"go on after the files and read so many cycles live (default {NEWER}, or all of them with --save)")
    command.add_argument("--save", action="store_true", help="keep what was read live in a new file, for the next check")
    args = parser.parse_args(argv)

    def wallet(coldkey, hotkey="default"):
        if args.dev:
            return dev_wallet(f"//Loophole//{coldkey}", f"//Loophole//{hotkey}")
        import bittensor
        folder = getattr(args, "wallet_path", None)
        return bittensor.Wallet(coldkey, hotkey, **({"path": str(folder.expanduser())} if folder else {}))

    record = json.loads(args.record.read_text(encoding="utf-8")) if args.record.exists() else None
    if record is None and args.command not in ("plan", "up"):
        parser.error(f"{args.record} is missing: `up` writes it")
    netuid, since = (record["netuid"], record["since"]) if record else (None, None)
    name = "-".join(args.signer) if getattr(args, "signer", None) else args.command
    # `since` tells apart two subnets that once had the same number.
    root = Path(tempfile.mkdtemp()) if args.command == "verify" else Path("runs") / f"testnet-{netuid}-{since}" / name
    args.team_key = getattr(args, "team_key", TEAM_KEY)

    def accept(record):
        # Each command has its own copies, or `submit` would replace the files of a running validator.
        ours = story((root / f"packs-{args.command}").resolve(), record.get("team_key"), record.get("embargo"), Cell)
        args.listed = {name: (RULES.get(name, RULE), version.digest) for target, names in NAMES.items()
                       for name, version in zip(names, ours.get(target, ()))}
        args.approved = Approved(args.accepted, since, partial(Cell, needs=() if args.without_walls else KERNEL), ours)
        args.walls = [wall for versions in ours.values() for version in versions for wall in getattr(version.pack, "WALLS", ())]
        if args.approved.rows and not args.without_walls:  # tried with a pack of our own, before validators approve another
            try:
                args.walls += Cell(Path(taoshi.__file__).parent, needs=KERNEL).WALLS
            except NoWalls as error:
                raise SystemExit(f"{error}. Or put --without-walls before the command, if no key of value is on this machine") from None
        if both := ours.keys() & {row.get("target") for row in args.approved.rows}:
            raise SystemExit(f"{args.accepted} uses a name of ours: {', '.join(both)}")
        if set(record.get("packs", ())) - {version.digest for versions in ours.values() for version in versions}:
            raise SystemExit(f"the packs in this checkout are not those that {args.record} names. Go back to the commit "
                             "that wrote it. A change of a pack goes next to the old one, as a new pack")

    args.accept, args.root = accept, root
    accept(record or {})

    def connect(kind=PublicChain, endpoint=args.endpoint):
        chain = kind(endpoint, netuid, wallet(*args.signer) if args.command == "validate" else None, root)
        if record and chain.genesis != record["genesis"]:
            raise SystemExit(f"{args.record} is about another network")
        if args.command not in ("plan", "verify", "read") and (reason := refusal(chain.genesis, args.endpoint, args.dev)):
            raise SystemExit(f"refused: {reason}")
        chain.unread = since or chain.unread
        if args.command in ("submit", "list") and kind is PublicChain:
            chain.earlier = partial(from_files, chain, connect, endpoint)
        if args.command != "validate":  # that one says what it owes before it tries again, see Validator.repeat
            chain.sub = Patient(chain.sub, partial(chain.bt.Subtensor, endpoint), chain.bt.RpcPolicyError)
        return chain

    if args.command == "validate":
        print(f"every pack runs in a process of its own, held there by: {', '.join(dict.fromkeys(args.walls))}", flush=True)
        return validate(connect, args, since)
    if args.command == "verify":
        return check(connect, args, netuid, since)
    chain = connect()
    try:
        if args.command == "vote":
            return vote(chain, args, wallet(*args.signer))
        if args.command == "submit":
            return submit(chain, args, wallet(*args.signer))
        if args.command in ("read", "list"):
            args.targets = args.approved(chain, Cycle.at(chain.final).number)
            versions = [version for each in args.targets.values() for version in each]
            args.since = {version.digest: version.since for version in versions if version.refused is None}
            args.refused = {version.digest for version in versions} - args.since.keys()
            if args.command == "read":
                return read(chain, args, since)
            ours = (HOTKEYS["validator-1"] if args.pack in NAMES["loophole"] else TEAM,)
            return list_rule(chain, args, wallet(*(args.signer or ours)))
    except Outdated as error:
        raise SystemExit(str(error)) from None
    setup = Setup(chain, args, {**{key: wallet(coldkey, key) for key, coldkey in HOTKEYS.items()}, TEAM: wallet(TEAM)})
    if args.command == "up":
        return up(chain, setup)
    if chain.netuid is None:
        setup.find()
    else:
        chain.advance()
    return int(not plan(chain, setup))


if __name__ == "__main__":
    raise SystemExit(main())
