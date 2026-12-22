"""Read the public mainnet values that docs/economics.md and loophole/economics.py use.

    python scripts/chain_snapshot.py > evidence/chain-snapshot.json

Read-only, no key and no account: plain storage reads from the public Bittensor RPC, all
at one finalized block. Storage names and types are from the subtensor source,
https://www.bittensor.com/code/pallets/subtensor/src/lib.rs
"""

import json
from datetime import datetime, timezone
from statistics import median
from urllib.request import Request, urlopen

RPC = "https://entrypoint-finney.opentensor.ai"
MASK = 2 ** 64 - 1
P1, P2, P3, P4, P5 = (0x9E3779B185EBCA87, 0xC2B2AE3D27D4EB4F, 0x165667B19E3779F9,
                      0x85EBCA77C2B2AE63, 0x27D4EB2F165667C5)
RAO = 1e9
BLOCKS_PER_DAY = 7200


def rotl(x, r):
    return ((x << r) | (x >> (64 - r))) & MASK


def xxh64(data, seed):
    """The hash Substrate builds storage keys from."""
    step = lambda acc, lane: rotl((acc + lane * P2) & MASK, 31) * P1 & MASK
    length, at = len(data), 0
    if length >= 32:
        acc = [(seed + P1 + P2) & MASK, (seed + P2) & MASK, seed, (seed - P1) & MASK]
        while at + 32 <= length:
            for i in range(4):
                acc[i] = step(acc[i], int.from_bytes(data[at:at + 8], "little"))
                at += 8
        h = sum(rotl(a, r) for a, r in zip(acc, (1, 7, 12, 18))) & MASK
        for a in acc:
            h = ((h ^ step(0, a)) * P1 + P4) & MASK
    else:
        h = (seed + P5) & MASK
    h = (h + length) & MASK
    while at + 8 <= length:
        h = (rotl(h ^ step(0, int.from_bytes(data[at:at + 8], "little")), 27) * P1 + P4) & MASK
        at += 8
    if at + 4 <= length:
        h = (rotl(h ^ (int.from_bytes(data[at:at + 4], "little") * P1 & MASK), 23) * P2 + P3) & MASK
        at += 4
    while at < length:
        h = rotl(h ^ (data[at] * P5 & MASK), 11) * P1 & MASK
        at += 1
    h = (h ^ (h >> 33)) * P2 & MASK
    h = (h ^ (h >> 29)) * P3 & MASK
    return h ^ (h >> 32)


def twox128(text):
    data = text.encode()
    return b"".join(xxh64(data, seed).to_bytes(8, "little") for seed in (0, 1))


def rpc(method, params):
    body = json.dumps({"id": 1, "jsonrpc": "2.0", "method": method, "params": params}).encode()
    with urlopen(Request(RPC, body, {"Content-Type": "application/json"}), timeout=60) as response:
        answer = json.load(response)
    if "error" in answer:
        raise RuntimeError(answer["error"])
    return answer["result"]


class Reader:
    def __init__(self, at):
        self.at = at

    def value(self, name):
        raw = rpc("state_getStorage", ["0x" + (twox128("SubtensorModule") + twox128(name)).hex(), self.at])
        return bytes.fromhex(raw[2:]) if raw else None

    def map(self, name, netuids):
        """A map keyed by netuid (Identity hasher, u16). Missing keys are left out."""
        prefix = twox128("SubtensorModule") + twox128(name)
        keys = {"0x" + (prefix + n.to_bytes(2, "little")).hex(): n for n in netuids}
        changes = rpc("state_queryStorageAt", [list(keys), self.at])[0]["changes"]
        return {keys[key]: bytes.fromhex(raw[2:]) for key, raw in changes if raw}


def u(raw):
    return int.from_bytes(raw, "little")


def spread(values):
    values = sorted(values)
    pick = lambda q: round(values[round(q * (len(values) - 1))], 6)
    return {"min": pick(0), "p25": pick(.25), "median": round(median(values), 6), "p75": pick(.75), "max": pick(1)}


def main():
    at = rpc("chain_getFinalizedHead", [])
    block = int(rpc("chain_getHeader", [at])["number"], 16)
    read = Reader(at)
    nets = sorted(n for n, raw in read.map("NetworksAdded", range(1, 1024)).items() if raw[0])
    price = {n: u(raw) / 2 ** 32 for n, raw in read.map("SubnetMovingPrice", nets).items()}
    burn = {n: u(raw) / RAO for n, raw in read.map("Burn", nets).items()}
    out = {n: u(raw) / RAO for n, raw in read.map("SubnetAlphaOutEmission", nets).items()}
    born = {n: u(raw) for n, raw in read.map("NetworkRegisteredAt", nets).items()}
    age = [(block - at_block) / BLOCKS_PER_DAY for at_block in born.values()]
    weights = {}
    for n, raw in read.map("SubnetEmissionWeights", nets).items():
        slots = raw[1:] if len(raw) == 41 else raw  # a five-item vector carries one length byte
        weights[n] = [u(slots[i:i + 8]) / MASK for i in range(0, 40, 8)]
    miner_day = {n: out[n] * BLOCKS_PER_DAY * weights[n][4] * price[n] for n in nets if n in weights and n in out}
    lock = rpc("state_call", ["SubnetRegistrationRuntimeApi_get_network_registration_cost", "0x", at])
    usd = read.value("TaoUsdPrice")
    print(json.dumps({
        "source": RPC, "block": block, "block_hash": at,
        "read_at": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "runtime": rpc("state_getRuntimeVersion", [at])["specVersion"],
        "subnets": len(nets),
        "subnet_registration_cost_tao": u(bytes.fromhex(lock[2:])) / RAO,
        "alpha_price_tao": spread(price.values()),
        "neuron_registration_cost_tao": spread(burn.values()),
        "alpha_out_per_block": spread(out.values()),
        "subnets_on_default_split_18_41_41": sum(
            [round(x, 2) for x in w] == [0, 0, .18, .41, .41] for w in weights.values()),
        "miner_slot_value_tao_per_day": spread(miner_day.values()),
        "tao_usd": u(usd[:8]) / 1e9 if usd else None,
        "live_subnets_registered_in_last_days": {d: sum(a <= d for a in age) for d in (30, 60, 90)},
    }, indent=1))


if __name__ == "__main__":
    main()
