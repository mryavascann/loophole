"""Weeks of a chain in minutes, without trusting whoever kept the data.

A public node opens the state of only so many old blocks a minute, so reading every cycle of the subnet takes hours. But it
tells at once which hash a block has and which state root is in its header. A state root is one hash over everything that
the chain stores. So the values can come from a file, with the pieces that lead from each value up to that root.

`Light` stands between the SDK and the node. It asks the node for hashes and headers, always live, and answers questions
about stored values itself: it walks from the state root down to the value and takes only pieces that have the hash it
looks for. A file with a wrong byte has no piece with that hash. Then the piece is missing, and the node is asked.
"""

from bisect import bisect_left
from functools import lru_cache
from hashlib import blake2b
from itertools import count
import json
import lzma
from pathlib import Path
from threading import RLock, Thread
import time

from .live import changes

AT_ONCE = 200       # headers on their way at the same time
HASHES = 1000       # block hashes in one question
SUFFIX = ".xz"
NEWEST = "chain_getFinalizedHead", "chain_getFinalisedHead", "chain_getHead"  # all of them are one block here
AT = {"chain_getHeader": 0, "state_getRuntimeVersion": 0, "state_getStorageAt": 1, "state_queryStorageAt": 1, "state_getKeysPaged": 3,
      "chain_getBlock": 0, "state_getMetadata": 0, "state_getStorageHash": 1, "state_call": 2}  # which parameter names the block
TIMELESS = "system_", "rpc_"  # what these ask has nothing to do with a block


def digest(data):
    return blake2b(data, digest_size=32).digest()


# The tree of all stored values, as Substrate writes it. A key is a path of hex digits, and each piece has some of them.

KINDS = [(0xC0, 0x40, False, "here"), (0xC0, 0x80, True, None), (0xC0, 0xC0, True, "here"),
         (0xE0, 0x20, False, "apart"), (0xF0, 0x10, True, "apart")]  # mask, sign, has it branches, where is the value


def compact(data, at):
    """(a whole number, where it ends)."""
    size = (1, 2, 4)[data[at] & 3]  # a length of 2^30 bytes or more has another form, and no piece is that long
    return int.from_bytes(data[at:at + size], "little") >> 2, at + size


@lru_cache(1 << 16)
def unpack(piece):
    """(its part of the key, its value, is that only the hash of the value, {hex digit: the piece below or its hash})."""
    if piece == b"\0":
        return "", None, False, {}
    mask, _, branches, value = next(kind for kind in KINDS if piece[0] & kind[0] == kind[1])
    digits, at = piece[0] & ~mask, 1
    if digits == 255 - mask:
        while True:
            digits, at = digits + piece[at], at + 1
            if piece[at - 1] < 255:
                break
    part = piece[at:at + (digits + 1) // 2].hex()[digits % 2:]
    at += (digits + 1) // 2
    below = int.from_bytes(piece[at:at + 2], "little") if branches else 0
    at += 2 * branches
    found = None
    if value:
        size, at = (32, at) if value == "apart" else compact(piece, at)
        found, at = piece[at:at + size], at + size
    under = {}
    for digit in range(16):
        if below >> digit & 1:
            size, at = compact(piece, at)
            under["%x" % digit], at = piece[at:at + size], at + size
    return part, found, value == "apart", under


class Missing(Exception):
    """A piece that is needed is not at hand."""


class State:
    """Everything the chain had stored after one block, as far as the pieces at hand show it. `used` collects their hashes."""

    def __init__(self, pieces, root, used):
        self.pieces, self.root, self.used = pieces, root, used

    def piece(self, name):
        """The bytes with this hash. The table was made by hashing them, so nothing else can be here."""
        if name not in self.pieces:
            raise Missing(name.hex())
        self.used[name] = None
        return self.pieces[name]

    def below(self, child):
        return unpack(self.piece(child) if len(child) == 32 else child)  # a short piece is written out in the one above

    def get(self, key):
        """The stored bytes, or None if the tree shows that nothing is stored there."""
        path, (part, value, apart, under) = key.hex(), self.below(self.root)
        while path != part:
            if not path.startswith(part) or path[len(part)] not in under:
                return None
            path, (part, value, apart, under) = path[len(part) + 1:], self.below(under[path[len(part)]])
        return self.piece(value) if apart else value

    def keys(self, prefix):
        """(every key that starts like this, in order, and a key behind each missing piece). Without missing pieces no key
        can be left out, because the tree says where another one begins."""
        start, waiting, found, gaps = prefix.hex(), [("", self.root)], [], []
        while waiting:
            path, child = waiting.pop()
            try:
                part, value, _, under = self.below(child)
            except Missing:
                gaps.append(bytes.fromhex(path + "0" * (len(path) % 2)) if len(path) > len(start) else prefix)
                continue
            path += part
            if value is not None and path.startswith(start):
                found.append(bytes.fromhex(path))
            waiting += [(path + digit, under[digit]) for digit in sorted(under, reverse=True)
                        if (path + digit).startswith(start) or start.startswith(path + digit)]
        return found, gaps


# Files

def write(path, about, pieces):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(about).encode() + b"\n" + b"".join(len(piece).to_bytes(4, "little") + piece for piece in pieces)
    path.write_bytes(lzma.compress(data, preset=9 | lzma.PRESET_EXTREME))


def read(path):
    """(what the file says it is about, its pieces). None of it is believed."""
    line, _, data = lzma.decompress(path.read_bytes()).partition(b"\n")
    pieces, at = [], 0
    while at < len(data):
        size = int.from_bytes(data[at:at + 4], "little")
        pieces.append(data[at + 4:at + 4 + size])
        at += 4 + size
    return json.loads(line), pieces


# The stand-in for a node

class Refused(Exception):
    """What the node said instead of an answer."""


class Node:
    """One connection to the real node. A lost one is made again."""

    def __init__(self, endpoint):
        self.endpoint, self.socket = endpoint, None

    def ask(self, calls):
        """The answers to [(method, params)], all sent at once."""
        from websockets.sync.client import connect  # comes with bittensor
        for wait in (1, 5, 20, None):
            try:
                self.socket = self.socket or connect(self.endpoint, max_size=None)
                for number, (method, params) in enumerate(calls):
                    self.socket.send(json.dumps({"jsonrpc": "2.0", "id": number, "method": method, "params": params}))
                answers = sorted((json.loads(self.socket.recv(timeout=60)) for _ in calls), key=lambda answer: answer["id"] or 0)
                break
            except Exception:
                self.close()
                if wait is None:
                    raise
                time.sleep(wait)
        for answer in answers:
            if "error" in answer:
                self.close()  # one that was refused goes silent at times
                raise Refused(answer["error"])
        return [answer["result"] for answer in answers]

    def close(self):
        if self.socket:
            self.socket.close()
        self.socket = None


class Light:
    """Answers the questions of an SDK at `endpoint`, a port of this machine. `first` is the oldest block that anybody will
    ask about. "Now" is one block that does not change: stop(the newest final block, where the files end or None)."""

    def __init__(self, node, first, stop, files=()):
        self.node, self.first, self.stop, self.lock = node if hasattr(node, "ask") else Node(node), first, stop, RLock()
        self.pieces, self.used, self.headers, self.hashes, self.names = {}, {}, {}, {}, {}
        self.versions, self.searched, self.head, self.final, self.server = {}, False, None, None, None
        self.listed = {}  # the keys that were last found under a prefix
        self.opened = set()  # blocks whose state the node had to open
        self.told = 0  # answers of the node that nothing here can prove
        self.blocks, self.upgrades, self.until = set(), set(), None
        for path in files:
            try:
                about, pieces = read(path)
                blocks, upgrades, until = {*map(int, about["blocks"])}, {*map(int, about["upgrades"])}, int(about["until"])
            except Exception as error:
                print(f"{path} cannot be read, so the node is asked for what it had: {type(error).__name__}")
                continue
            # What a file says about itself only tells what to ask the node for first, and where to stop.
            self.blocks |= blocks
            self.upgrades |= upgrades
            self.until = max(self.until or 0, until)
            self.pieces |= {digest(piece): piece for piece in pieces}
        self.kept = frozenset(self.pieces)

    # What is always live

    def open(self):
        """Take the newest final block, then the hashes and headers of all blocks in the files. Returns how many. If the
        node refuses in between, the next call goes on from there."""
        if self.head is not None:
            return len(self.headers)
        self.final = self.final or int(self.node.ask([("chain_getHeader", self.node.ask([(NEWEST[0], [])]))])[0]["number"], 16)
        head = self.stop(self.final, self.until)
        blocks = sorted({block for block in self.blocks if self.first <= block <= head} | {head})
        numbers = sorted({number for block in blocks for number in (block - 1, block) if number >= 0} - {*self.hashes})
        for at in range(0, len(numbers), HASHES):
            asked = numbers[at:at + HASHES]
            self.hashes.update(zip(asked, self.node.ask([("chain_getBlockHash", [asked])])[0]))
        wanted = [self.hashes[block] for block in blocks if self.hashes[block] not in self.headers]
        for at in range(0, len(wanted), AT_ONCE):
            for name, header in zip(wanted[at:at + AT_ONCE], self.node.ask([("chain_getHeader", [name]) for name in wanted[at:at + AT_ONCE]])):
                self.know(name, header)
        self.head = head
        return len(self.headers)

    def prepare(self):
        """`open`, and which runtime each block has. An SDK asks for one while it connects, and then it cannot wait."""
        wait = 5
        while True:
            try:
                blocks = self.open()
                self.version(self.hash_of(self.head))
                return blocks
            except Refused as error:
                if "limit" not in str(error) or wait > 600:
                    raise
                print(f"  the node has looked up enough old blocks for now, waiting {wait} seconds", flush=True)
                time.sleep(wait)
                wait *= 2

    def know(self, name, header):
        number = int(header["number"], 16)
        self.headers[name], self.names[name], self.names[header["parentHash"]] = header, number, number - 1
        return header

    def hash_of(self, number):
        if number not in self.hashes:
            self.hashes[number] = self.node.ask([("chain_getBlockHash", [number])])[0]
        return self.hashes[number]

    def header(self, name):
        return self.headers.get(name) or self.know(name, self.node.ask([("chain_getHeader", [name])])[0])

    def number_of(self, name):
        if name not in self.names:
            self.header(name)
        return self.names[name]

    def version(self, name):
        """The runtime of a block. Its number only grows, so between two blocks with the same one there is no other."""
        if not self.searched:
            cuts = sorted({self.first, self.head} | {block for one in self.upgrades for block in (one - 1, one) if self.first < block < self.head})
            for low, high in zip(cuts, cuts[1:]):
                changes(lambda block: self.runtime(block)["specVersion"], low, high)
            self.searched = True
        number, known = self.number_of(name), sorted(self.versions)
        at = bisect_left(known, number)
        if 0 < at < len(known) and self.versions[known[at - 1]]["specVersion"] == self.versions[known[at]]["specVersion"]:
            return self.versions[known[at]]
        return self.runtime(number)

    def runtime(self, number):
        if number not in self.versions:
            self.versions[number] = self.node.ask([("state_getRuntimeVersion", [self.hash_of(number)])])[0]
            self.told += 1
        return self.versions[number]

    # What is proven

    def state(self, name):
        header = self.header(name)
        return State(self.pieces, bytes.fromhex(header["stateRoot"][2:]), self.used.setdefault(int(header["number"], 16), {}))

    def prove(self, name, keys):
        """Ask the node for the pieces that lead to these keys."""
        self.opened.add(self.number_of(name))
        for piece in self.node.ask([("state_getReadProof", [[f"0x{key.hex()}" for key in keys], name])])[0]["proof"]:
            piece = bytes.fromhex(piece[2:])
            self.pieces[digest(piece)] = piece

    def values(self, name, keys):
        """The stored bytes of each key after the block with this hash."""
        state, missing = self.state(name), []
        for key in keys:
            try:
                state.get(key)
            except Missing:
                missing.append(key)
        if missing:
            self.prove(name, missing)
        return [state.get(key) for key in keys]

    def keys(self, name, prefix):
        """Every key that starts like this after the block with this hash. The node is not asked for a list, because the tree
        shows it, and also whether anything is missing. What was there at another block is a good guess."""
        state, asked = self.state(name), None
        while (listed := state.keys(prefix))[1]:
            wanted = listed[1] if asked else dict.fromkeys(listed[1] + self.listed.get(prefix, []))
            if [*wanted] == asked:
                raise Missing(f"the node does not show what is stored under {prefix.hex()}")
            self.prove(name, asked := [*wanted])
        self.listed[prefix] = listed[0]
        return listed[0]

    # Questions

    def answer(self, method, params):
        """Nothing goes to the node without the name of a block, because its "now" is a later one than ours. The SDK would
        read our blocks with a runtime that came after them, and keep that on disk for every other program."""
        self.open()
        now = self.hash_of(self.head)
        if method in NEWEST or method == "chain_getBlockHash" and params in ([], [None]):
            return now
        if method == "chain_getBlockHash" and len(params) == 1 and isinstance(params[0], int):
            return self.hash_of(params[0])
        if method in AT:
            params = [*params, *[None] * (AT[method] + 1 - len(params))]
            name = params[AT[method]] = params[AT[method]] or now
        elif not method.startswith(TIMELESS):
            raise Refused({"code": -32601, "message": f"{method} is not for reading old blocks"})
        if method == "chain_getHeader":
            return self.header(name)
        if method == "state_getRuntimeVersion":
            return self.version(name)
        if method == "state_getStorageAt":
            value = self.values(name, [bytes.fromhex(params[0][2:])])[0]
            return None if value is None else f"0x{value.hex()}"
        if method == "state_queryStorageAt":
            values = self.values(name, [bytes.fromhex(key[2:]) for key in params[0]])
            return [{"block": name, "changes": [[key, None if value is None else f"0x{value.hex()}"] for key, value in zip(params[0], values)]}]
        if method == "state_getKeysPaged":
            prefix, most, start = params[:3]
            after = bytes.fromhex(start[2:]) if start else b""
            found = [key for key in self.keys(name, bytes.fromhex(prefix[2:])) if key > after or not after]
            return [f"0x{key.hex()}" for key in found[:most]]
        told = self.node.ask([(method, params)])[0]
        self.told += 1
        return told

    def reply(self, question):
        try:
            with self.lock:
                return {"jsonrpc": "2.0", "id": question["id"], "result": self.answer(question["method"], question.get("params") or [])}
        except Refused as error:
            return {"jsonrpc": "2.0", "id": question["id"], "error": error.args[0]}
        except Exception as error:
            return {"jsonrpc": "2.0", "id": question["id"], "error": {"code": -32000, "message": f"{type(error).__name__}: {error}"}}

    def talk(self, socket):
        from websockets.exceptions import ConnectionClosed
        try:
            for text in socket:
                question = json.loads(text)
                socket.send(json.dumps([self.reply(one) for one in question] if isinstance(question, list) else self.reply(question)))
        except ConnectionClosed:
            pass  # the SDK hung up while the node was thinking, and asks again

    def __enter__(self):
        from websockets.sync.server import serve
        self.server = serve(self.talk, "127.0.0.1", 0, max_size=None, compression=None)
        Thread(target=self.server.serve_forever, daemon=True).start()
        self.endpoint = f"ws://127.0.0.1:{self.server.socket.getsockname()[1]}"
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.node.close()

    # Afterwards

    def counts(self):
        """(blocks whose state was looked into, pieces that this took from the files, pieces that came from the node)."""
        used = {name for pieces in self.used.values() for name in pieces}
        return len(self.used), len(used & self.kept), len(used - self.kept)

    def save(self, folder, finished=True):
        """Write every piece that was used and is in no file yet to a new file. Returns (its path, how many pieces), and
        no path if the files already hold everything."""
        blocks = sorted(self.used)
        pieces = dict.fromkeys(name for block in blocks for name in self.used[block] if name not in self.kept)
        if not pieces and self.until == self.head:
            return None, 0
        known = sorted(self.versions)
        upgrades = [new for old, new in zip(known, known[1:]) if self.versions[old]["specVersion"] != self.versions[new]["specVersion"]]
        path = next(path for number in count(1) if not (path := Path(folder) / f"{self.head}{f'-{number}' * (number > 1)}{SUFFIX}").exists())
        write(path, {"until": self.head if finished else 0, "blocks": [block for block in blocks if block not in self.blocks], "upgrades": upgrades},
              [self.pieces[name] for name in pieces])
        return path, len(pieces)
