"""The interface of chain.Chain, backed by a real subtensor node.

Commitments, block hashes, listing burns, weights and miner pay live on chain. `bittensor` is
imported only when a SubtensorChain is created, so the dependency-free demo works without it.
"""

from hashlib import blake2b
import json
from math import ceil, floor
from pathlib import Path
import re

from .budget import MIN_FEE
from .burns import has_burn, listings, message, miner_pay
from .chain import OWNER
from .validator import Round

COST = ("SubnetRegistrationRuntimeApi", "get_network_registration_cost")
PRICE = ("SwapRuntimeApi", "current_alpha_price")
ERA = 130  # blocks after which a transaction that did not land never will. The SDK signs them for 128


def steps(row):
    """Weights as the chain stores them: whole numbers, the largest is 65535. A miner's part is rounded
    up and the owner's down, or a debt smaller than one step would never be settled."""
    largest = max(row.values())
    return {key: (floor if key == OWNER else ceil)(weight / largest * 65535) for key, weight in row.items()}


def stored_bytes(text):
    """What a commitment holds. The SDK shows it as text, or as 0x and hex if it is no valid UTF-8. Anybody can
    store text that starts with 0x, so only hex that could not be shown as text is taken for hex."""
    if text.startswith("0x"):
        try:
            data = bytes.fromhex(text[2:])
            data.decode("utf-8")
        except UnicodeDecodeError:
            return data
        except ValueError:
            pass
    return text.encode("utf-8")


def raw(data):
    """One field of a commitment that holds these bytes as they are."""
    return {f"Raw{len(data)}" if len(data) <= 128 else "BigRaw": data}


class SubtensorChain:
    """`block` is the finalized block this object last looked at, not the live head.

    A round reads `block` and `block_hash` several times; pinning keeps them consistent.
    `burns` and `payouts` hold what the chain's events said in every block from `since` on.
    """

    floor = MIN_FEE  # rao, no listing costs less

    def __init__(self, endpoint, netuid, validator, miners, root=Path("runs"), since=None):
        """Wallets sign for one validator and its miners. Miners are keyed by hotkey address.

        `since` is the first block to read events from, by default the next one this object pins.
        """
        import bittensor as bt

        self.bt = bt
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.endpoint = endpoint
        self.netuid = netuid
        self.validator = validator
        self.miners = {wallet.hotkey.ss58_address: wallet for wallet in miners}
        self.sub = bt.Subtensor(endpoint)
        self.commitments = {}
        self.extrinsics = []
        self.burns = []      # every listing burn, as budget.py expects it
        self.payouts = []    # (block, {hotkey: rao}) for every epoch that paid miners
        self.unread = since  # the first block whose events were not read yet
        self.block = 0
        self.advance()

    # Blocks

    def advance(self, to=None):
        """Wait until block `to` (default: any newer block) is finalized, pin it and read the events up to it."""
        head = self.wait_final(self.block + 1 if to is None else to)
        self.block = head if to is None else to
        if self.netuid is not None:
            self.unread = self.unread or self.block
            for block in self.eventful(self.unread, self.block):
                self.read_events(block)
                self.unread = block + 1
            self.unread = max(self.unread, self.block + 1)
        return self.block

    def eventful(self, first, last):
        """The blocks to read events from. Here all of them."""
        return range(first, last + 1)

    def wait_final(self, block):
        """Wait until a block is final, so that its number means the same block to everybody. Returns the newest one."""
        while (head := self.sub.finalized_block) < block:
            self.sub.wait_for_block()
        return head

    def read_events(self, block):
        """Add the listings and the miner pay of one block. Every validator that reads it gets the same."""
        events = self.sub.query(("System", "Events"), block=block)
        if has_burn(events, self.netuid):
            self.burns += listings(block, self.sub.block_info(block).extrinsics, events, self.netuid,
                                   self.sub.runtime(COST, [], block=block))
        pay = miner_pay(events, self.netuid)
        if any(pay):
            # An epoch runs before the transactions of its block, so the UIDs are those of the block before.
            keys = {uid: self.query("Keys", self.netuid, uid, block=block - 1) for uid, rao in enumerate(pay) if rao}
            # The chain burns what goes to any hotkey of the subnet owner.
            owner = self.query("SubnetOwner", self.netuid, block=block)
            self.payouts.append((block, {key: pay[uid] for uid, key in keys.items()
                                         if self.query("Owner", key, block=block) != owner}))

    @property
    def slot(self):
        """Alpha the chain sets aside for miners in one tempo, at its present rate. Only shares the row out:
        debts are settled with what an epoch really paid."""
        burned, recycled, owner, validators, miners = self.query("SubnetEmissionWeights", self.netuid, block=self.block)
        per_block = (self.query("SubnetAlphaOutEmission", self.netuid, block=self.block) * miners
                     // (burned + recycled + owner + validators + miners))
        return max(1, per_block * self.query("Tempo", self.netuid, block=self.block))

    @property
    def block_hash(self):
        return self.rpc("chain_getBlockHash", self.block).removeprefix("0x")

    def rpc(self, method, *params):
        """One plain JSON-RPC call, independent of the SDK's decoding."""
        from websockets.sync.client import connect

        with connect(self.endpoint, max_size=None) as socket:
            socket.send(json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                                    "params": params}))
            answer = json.loads(socket.recv())
        if "error" in answer:
            raise RuntimeError(f"{method}: {answer['error']}")
        return answer["result"]

    # Accounts

    @property
    def uids(self):
        """Hotkey -> UID at the pinned block. `owner` stands for the subnet owner's hotkey."""
        return self.uids_at(self.block)

    def uids_at(self, block):
        owner = self.query("SubnetOwnerHotkey", self.netuid, block=block)
        return {OWNER: self.uid(owner, block), **{key: self.uid(key, block) for key in self.miners}}

    def uid(self, hotkey, block=None):
        return self.query("Uids", self.netuid, hotkey, block=block)

    @property
    def validator_uid(self):
        return self.uid(self.validator.hotkey.ss58_address)

    def wait_for_permit(self, blocks=400):
        """The chain grants validator permits at epoch ends, from stake."""
        for _ in range(blocks):
            permits = self.query("ValidatorPermit", self.netuid)
            if len(permits) > self.validator_uid and permits[self.validator_uid]:
                return
            self.sub.wait_for_block()
        raise RuntimeError("the validator never received a permit")

    def query(self, item, *params, block=None):
        return self.sub.query(("SubtensorModule", item), list(params), block=block)

    # Extrinsics

    def wait_out(self, result):
        """The SDK may lose sight of a transaction that still lands. After ERA blocks it no longer can."""
        if (result.data or {}).get("submission_outcome_unknown"):
            print(f"  no answer about the last transaction, waiting {ERA} blocks to see whether it lands", flush=True)
            self.sub.wait_for_block(self.sub.block + ERA)

    def record(self, call, signer, result):
        """Raise if the chain rejected the call, otherwise log where it landed."""
        self.wait_out(result)
        result.raise_for_failure()
        block, index = map(int, result.extrinsic_id.split("-"))
        raw = self.rpc("chain_getBlock", result.block_hash)["block"]["extrinsics"][index]
        entry = {"call": call, "signer": signer, "block": block, "index": index,
                 "block_hash": result.block_hash,
                 "extrinsic_hash": "0x" + blake2b(bytes.fromhex(raw[2:]), digest_size=32).hexdigest()}
        self.extrinsics.append(entry)
        print(f"  {call:<39} block {block}-{index}  {entry['extrinsic_hash']}", flush=True)
        return entry

    def list_rule(self, wallet, rule, pack_sha256, tao):
        """What a team does: buy alpha, burn it and name the rule and pack, in one transaction that
        happens completely or not at all. Any account can do it, no hotkey or registration is needed."""
        price, pool = self.sub.runtime(PRICE, [self.netuid]), self.query("SubnetTAO", self.netuid)
        calls = [
            self.bt.calls.SubtensorModule.add_stake_burn(
                hotkey=self.query("SubnetOwnerHotkey", self.netuid),  # any existing one, it keeps nothing
                netuid=self.netuid, amount=tao,
                # The most a rao of alpha may cost at the end of the purchase: its own price move plus 5%.
                limit=price * (pool + tao) ** 2 * 105 // (pool ** 2 * 100)),
            self.bt.calls.System.remark_with_event(remark=message(rule, pack_sha256).encode())]
        call = self.bt.calls.Utility.batch_all(calls=[self.sub.compose(call) for call in calls])
        return self.record("batch_all(add_stake_burn, remark)", wallet.coldkey.ss58_address,
                           self.sub.submit_call(call, wallet))

    def commit(self, hotkey, digest):
        """The miner's hotkey publishes the digest with Commitments.set_commitment."""
        if hotkey not in self.miners or hotkey in self.commitments:
            raise ValueError("unknown or duplicate hotkey")
        if not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("invalid commitment")
        self.publish(hotkey, bytes.fromhex(digest))
        self.commitments[hotkey] = self.read_commitment(hotkey)

    def publish(self, hotkey, data):
        """Store up to 512 bytes, or a lock, under the miner's hotkey. It replaces what was there."""
        fields = [raw(data)] if isinstance(data, bytes) else [
            raw(data.copy), {"TimelockEncrypted": {"encrypted": data.locked, "reveal_round": data.round}}]
        call = self.bt.calls.Commitments.set_commitment(netuid=self.netuid, info={"fields": fields})
        self.record("Commitments.set_commitment", hotkey,
                    self.sub.submit_call(call, self.miners[hotkey], signer="hotkey"))

    def read_commitment(self, hotkey, block=None):
        """(block, hex data) as stored on chain now, or at an earlier block."""
        view = self.sub if block is None else self.sub.at(block)
        stored = view.identity.commitment(netuid=self.netuid, hotkey_ss58=hotkey)
        if stored is None:
            return None
        return stored.block, stored_bytes(stored.data).hex()

    def read_lock(self, hotkey, block):
        """(block, lock) as stored at a block, or None if the hotkey stored anything else."""
        from .private import Lock  # needs PyNaCl, which open rules do without
        stored = self.sub.at(block).identity.commitment(netuid=self.netuid, hotkey_ss58=hotkey)
        fields = [item for field in stored.fields if isinstance(field, dict) for item in field.items()] if stored else []
        if [name.rstrip("0123456789") for name, _ in fields] not in (["Raw", "TimelockEncrypted"], ["BigRaw", "TimelockEncrypted"]):
            return None
        (_, copy), (_, lock) = fields
        copy, locked = (stored_bytes(data) if isinstance(data, str) else bytes(data) for data in (copy, lock["encrypted"]))
        return stored.block, Lock(copy, locked, int(lock["reveal_round"]))

    def unlock(self, lock):
        from .private import unlock
        return unlock(lock)

    def subnet_owner(self, netuid, block):
        """The coldkey that owned a subnet at a block."""
        return self.query("SubnetOwner", netuid, block=block)

    def time_at(self, block):
        """When a block was made, in milliseconds."""
        return self.sub.query(("Timestamp", "Now"), block=block)

    @property
    def block_time(self):
        """Milliseconds from one block to the next, if none is missed."""
        return 2 * self.sub.constant(("Timestamp", "MinimumPeriod"))

    def wait_for_weights(self):
        """Wait until the chain takes a new row, and read what happened meanwhile. Call this before the
        debts are added up, or the row asks again for what an epoch paid during the wait."""
        last = self.query("LastUpdate", self.netuid)[self.validator_uid]
        ready = last + self.query("WeightsSetRateLimit", self.netuid)
        if self.sub.block < ready:
            print(f"  waiting for block {ready} (weights rate limit)", flush=True)
            self.advance(ready)

    def set_weights(self, netuid, weights):
        """Submit the row as the validator. `netuid` is the caller's local ID; ours is used."""
        self.wait_for_weights()
        uids = self.uids_at(None)
        weights = steps(weights)
        intent = self.bt.SetWeights(netuid=self.netuid, uids=[uids[key] for key in weights],
                                    weights=list(weights.values()))
        # With commit-reveal on, the SDK sends an encrypted row that the chain opens later.
        hidden = self.query("CommitRevealWeightsEnabled", self.netuid)
        call = "commit_timelocked_mechanism_weights" if hidden else "set_mechanism_weights"
        self.record("SubtensorModule." + call, self.validator.hotkey.ss58_address,
                    self.sub.execute(intent, self.validator))

    def read_weights(self):
        """The validator's row as stored on chain: [(uid, u16 weight), ...]."""
        return [tuple(pair) for pair in self.query("Weights", self.netuid, self.validator_uid)]


class ChainRound(Round):
    """A Round whose commit window is a number of real blocks.

    The in-process chain moves one block per commit. A real one moves by itself, so
    only the way the window closes differs; reveal and scoring are inherited.
    """

    def __init__(self, chain, round_id, pack, window):
        chain.advance()
        super().__init__(chain, round_id, pack, window)

    def commit(self, key, digest):
        if self.phase != "commit":
            raise ValueError("commit window closed")
        self.chain.commit(key, digest)
        if self.chain.commitments[key][0] > self.deadline:
            del self.chain.commitments[key]
            raise ValueError("commit landed after the window")

    def close_commits(self):
        """Pin the first block after the window. Its hash, unknown to committers, seeds the round."""
        self.chain.advance(self.deadline + 1)
        self.phase = "reveal"
