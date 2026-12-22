"""The interface of chain.Chain, backed by a real subtensor node.

Commitments, block hashes and weights live on chain. `bittensor` is imported only
when a SubtensorChain is created, so the dependency-free demo works without it.
"""

from hashlib import blake2b
import json
from pathlib import Path
import re

from .chain import OWNER, Money
from .validator import Round


class SubtensorChain(Money):
    """`block` is the finalized block this object last looked at, not the live head.

    A round reads `block` and `block_hash` several times; pinning keeps them consistent.
    """

    def __init__(self, endpoint, netuid, validator, miners, root=Path("runs")):
        """Wallets sign for one validator and its miners. Miners are keyed by hotkey address."""
        import bittensor as bt

        super().__init__()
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
        self.block = 0
        self.advance()

    # Blocks

    def advance(self, to=None):
        """Wait until block `to` (default: any newer block) is finalized, then pin it."""
        target = self.block + 1 if to is None else to
        while (head := self.sub.finalized_block) < target:
            self.sub.wait_for_block()
        self.block = head if to is None else to
        return self.block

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
        """Hotkey -> UID, read from chain. `owner` stands for the subnet owner's hotkey."""
        owner = self.query("SubnetOwnerHotkey", self.netuid)
        return {OWNER: self.uid(owner), **{key: self.uid(key) for key in self.miners}}

    def uid(self, hotkey):
        return self.query("Uids", self.netuid, hotkey)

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

    def query(self, item, *params):
        return self.sub.query(getattr(self.bt.storage.SubtensorModule, item), list(params))

    # Extrinsics

    def record(self, call, signer, result):
        """Raise if the chain rejected the call, otherwise log where it landed."""
        result.raise_for_failure()
        block, index = map(int, result.extrinsic_id.split("-"))
        raw = self.rpc("chain_getBlock", result.block_hash)["block"]["extrinsics"][index]
        entry = {"call": call, "signer": signer, "block": block, "index": index,
                 "block_hash": result.block_hash,
                 "extrinsic_hash": "0x" + blake2b(bytes.fromhex(raw[2:]), digest_size=32).hexdigest()}
        self.extrinsics.append(entry)
        print(f"  {call:<39} block {block}-{index}  {entry['extrinsic_hash']}", flush=True)
        return entry

    def commit(self, hotkey, digest):
        """The miner's hotkey publishes the digest with Commitments.set_commitment."""
        if hotkey not in self.miners or hotkey in self.commitments:
            raise ValueError("unknown or duplicate hotkey")
        if not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("invalid commitment")
        self.publish(hotkey, bytes.fromhex(digest))
        self.commitments[hotkey] = self.read_commitment(hotkey)

    def publish(self, hotkey, data):
        """Store up to 512 bytes under the miner's hotkey, replacing what was there."""
        info = {"fields": [{f"Raw{len(data)}" if len(data) <= 128 else "BigRaw": data}]}
        call = self.bt.calls.Commitments.set_commitment(netuid=self.netuid, info=info)
        self.record("Commitments.set_commitment", hotkey,
                    self.sub.submit_call(call, self.miners[hotkey], signer="hotkey"))

    def read_commitment(self, hotkey, block=None):
        """(block, hex data) as stored on chain now, or at an earlier block."""
        view = self.sub if block is None else self.sub.at(block)
        stored = view.identity.commitment(netuid=self.netuid, hotkey_ss58=hotkey)
        if stored is None:
            return None
        # The SDK shows bytes as text when they happen to be valid UTF-8.
        text = stored.data
        return stored.block, text[2:] if text.startswith("0x") else text.encode().hex()

    def set_weights(self, netuid, weights):
        """Submit the row as the validator. `netuid` is the caller's local ID; ours is used."""
        uids = self.uids
        last = self.query("LastUpdate", self.netuid)[self.validator_uid]
        ready = last + self.query("WeightsSetRateLimit", self.netuid)
        if self.sub.block < ready:
            print(f"  waiting for block {ready} (weights rate limit)", flush=True)
            self.sub.wait_for_block(ready)
        intent = self.bt.SetWeights(netuid=self.netuid, uids=[uids[key] for key in weights],
                                    weights=list(weights.values()))
        # With commit-reveal on, the SDK sends an encrypted row that the chain opens later.
        hidden = self.query("CommitRevealWeightsEnabled", self.netuid)
        call = "commit_timelocked_mechanism_weights" if hidden else "set_mechanism_weights"
        entry = self.record("SubtensorModule." + call, self.validator.hotkey.ss58_address,
                            self.sub.execute(intent, self.validator))
        # Assumed, not read: a real validator takes this from the emission events at the end of an epoch.
        self.pay_out(entry["block"], weights)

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
