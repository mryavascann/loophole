"""What `verify` takes from files has to be proven. So here files lie in every way we could think of."""

from contextlib import redirect_stdout
from importlib.util import find_spec
import io
import json
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

from loophole.light import Light, Missing, Refused, State, digest, read, unpack, write

REAL = Path(__file__).with_name("recorded_state.xz")  # what the test network said about three blocks of our subnet


# A tree with every kind of piece, written the way Substrate writes it

def nibbles(count, room):
    first, rest = min(count, room), b""
    if count >= room:
        rest = b"\xff" * ((count - room) // 255) + bytes([(count - room) % 255])
    return first, rest


def packed(size):
    return bytes([size << 2]) if size < 64 else (size << 2 | 1).to_bytes(2, "little") if size < 1 << 14 else (size << 2 | 2).to_bytes(4, "little")


def grow(stored, pieces):
    """The root over {path in hex digits: bytes}."""
    def put(piece, always=False):
        if len(piece) < 32 and not always:
            return piece
        pieces[digest(piece)] = piece
        return digest(piece)

    def make(entries):
        part = min(entries)
        for path in entries:
            while not path.startswith(part):
                part = part[:-1]
        value = entries.pop(part, None)
        apart = value is not None and len(value) > 32
        room, sign = {(False, False): (63, 0x40), (True, None): (63, 0x80), (True, False): (63, 0xC0), (False, True): (31, 0x20),
                      (True, True): (15, 0x10)}[bool(entries), None if value is None else apart]
        first, rest = nibbles(len(part), room)
        piece = bytes([sign | first]) + rest + bytes.fromhex("0" * (len(part) % 2) + part)
        groups = {}
        for path, data in entries.items():
            groups.setdefault(int(path[len(part)], 16), {})[path[len(part) + 1:]] = data
        if groups:
            piece += sum(1 << digit for digit in groups).to_bytes(2, "little")
        if value is not None:
            piece += put(value, True) if apart else packed(len(value)) + value
        for digit in sorted(groups):
            child = put(make(groups[digit]))
            piece += packed(len(child)) + child
        return piece
    return put(make(dict(stored)) if stored else b"\0", True)


def plant(draw):
    """Keys like those of a chain: long common beginnings, and some that end where others go on."""
    starts = [draw.randbytes(draw.choice((1, 2, 16, 150))) for _ in range(4)]
    keys = {draw.choice(starts) + draw.randbytes(draw.choice((0, 1, 1, 2, 32))) for _ in range(draw.randrange(1, 60))}
    return {key: draw.randbytes(draw.choice((0, 1, 8, 32, 33, 200, 20000) if draw.random() < 0.2 else (1, 8, 40))) for key in keys}


class Trees(unittest.TestCase):
    def test_every_value_and_every_gap(self):
        draw, kinds = random.Random(5), set()
        for _ in range(300):
            stored, pieces = plant(draw), {}
            root = grow({key.hex(): value for key, value in stored.items()}, pieces)
            state = State(pieces, root, {})
            kinds |= {piece[0] >> 4 for piece in pieces.values() if len(piece) > 1}
            for key, value in stored.items():
                self.assertEqual(state.get(key), value)
            for key in [draw.randbytes(3), b"", *(key[:-1] for key in stored if key), *(key + b"\1" for key in stored)]:
                self.assertEqual(state.get(key), stored.get(key))
            for prefix in [b"", *(key[:draw.randrange(len(key) + 1)] for key in stored), draw.randbytes(2)]:
                self.assertEqual(state.keys(prefix), (sorted(key for key in stored if key.startswith(prefix)), []))
        self.assertGreater(len(kinds), 12)

    def test_an_empty_tree(self):
        state = State(pieces := {}, grow({}, pieces), {})
        self.assertEqual((state.get(b"a"), state.keys(b"")), (None, ([], [])))


class Offline:
    """A node that nobody can reach."""

    def ask(self, calls):
        raise ConnectionError(str(calls)[:200])

    def close(self):
        pass


def light(headers, pieces, node=None):
    made = Light(node or Offline(), 0, lambda final, kept: final)
    made.head = 0
    made.hashes[0] = "0x00"
    for name, header in headers.items():
        made.know(name, header)
    made.pieces = {digest(piece): piece for piece in pieces}
    made.kept = frozenset(made.pieces)
    return made


class WhatTheTestNetworkSaid(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        about, cls.pieces = read(REAL)
        cls.headers, cls.asked = about["headers"], about["asked"]

    def answers(self, pieces):
        """What each question gets from these pieces alone. None stands for "ask the node"."""
        made, found = light(self.headers, pieces), []
        for method, params, _ in self.asked:
            try:
                found.append(made.answer(method, params))
            except ConnectionError:
                found.append("not proven")
        return found

    def test_the_pieces_give_the_same_answers(self):
        self.assertGreater(len(self.asked), 15)
        self.assertEqual(self.answers(self.pieces), [answer for *_, answer in self.asked])

    def test_a_wrong_bit_anywhere_never_gives_another_answer(self):
        """Not one of a sample: every piece, one after the other. Whatever it carried is asked live."""
        draw, right = random.Random(3), [answer for *_, answer in self.asked]
        for number, piece in enumerate(self.pieces):
            at = draw.randrange(len(piece))
            wrong = piece[:at] + bytes([piece[at] ^ 1 << draw.randrange(8)]) + piece[at + 1:]
            found = self.answers([*self.pieces[:number], wrong, *self.pieces[number + 1:]])
            self.assertIn("not proven", found)
            self.assertTrue(all(one in (answer, "not proven") for one, answer in zip(found, right)))

    def test_a_missing_piece_never_reads_as_nothing_stored(self):
        right = [answer for *_, answer in self.asked]
        for number in range(len(self.pieces)):
            found = self.answers(self.pieces[:number] + self.pieces[number + 1:])
            self.assertIn("not proven", found)
            self.assertTrue(all(one in (answer, "not proven") for one, answer in zip(found, right)))


class Real(Offline):
    """A node with three stored states, one per block, and a runtime that changed twice."""

    def __init__(self, states, versions=((0, 1),)):
        self.pieces, self.stored, self.headers, self.versions = {}, {}, {}, versions
        for number, stored in enumerate(states):
            root = grow({key.hex(): value for key, value in stored.items()}, self.pieces)
            self.stored[self.name(number)] = stored
            self.headers[self.name(number)] = {"number": hex(number), "parentHash": self.name(number - 1), "stateRoot": f"0x{root.hex()}"}
        self.asked = []

    def name(self, number):
        return f"0x{number + 1:064x}"

    def ask(self, calls):
        self.asked += calls
        return [self.one(method, params) for method, params in calls]

    def one(self, method, params):
        if method == "chain_getFinalizedHead":
            return self.name(len(self.headers) - 1)
        if method == "chain_getBlockHash":
            assert min(params[0] if isinstance(params[0], list) else params) >= 0, params
            return [self.name(number) for number in params[0]] if isinstance(params[0], list) else self.name(params[0])
        if method == "chain_getHeader":
            return self.headers[params[0]]
        if method == "state_getRuntimeVersion":
            number = int(params[0], 16) - 1
            return {"specVersion": max(version for since, version in self.versions if since <= number)}
        if method == "state_getReadProof":
            state = State(self.pieces, bytes.fromhex(self.headers[params[1]]["stateRoot"][2:]), {})
            for key in params[0]:
                state.get(bytes.fromhex(key[2:]))
            return {"proof": [f"0x{self.pieces[name].hex()}" for name in state.used]}
        raise AssertionError(method)

    def values(self):
        return sum(len(params[0]) for method, params in self.asked if method == "state_getReadProof")


class Files(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        draw = random.Random(8)
        self.keys = [b"map" + bytes([number]) * 5 for number in range(9)]
        self.states = [{key: draw.randbytes(40) for key in self.keys if draw.random() < 0.8} | {b"x": bytes([number])} for number in range(6)]

    def check(self, node, files, upto=5):
        """Everything stored under `map` in each block before the last one, as an SDK asks for it."""
        made, found = Light(node, 0, lambda final, kept: final, files), []
        for number in range(upto):
            name = node.name(number)
            keys = made.answer("state_getKeysPaged", ["0x6d6170", 100, "0x6d6170", name])
            found.append({key: value for one in made.answer("state_queryStorageAt", [keys, name]) for key, value in one["changes"]})
            found.append(made.answer("state_getStorageAt", [f"0x{self.keys[number].hex()}", name]))
        return found, made

    def saved(self, states=None):
        found, made = self.check(Real(states or self.states), [])
        return found, made.save(self.folder)[0]

    def test_what_was_saved_need_not_be_asked_again(self):
        right, path = self.saved()
        for number, stored in enumerate(self.states[:5]):
            self.assertEqual(right[2 * number], {f"0x{key.hex()}": f"0x{stored[key].hex()}" for key in self.keys if key in stored})
        node = Real(self.states)
        found, made = self.check(node, [path])
        self.assertEqual(found, right)
        self.assertEqual((node.values(), made.opened), (0, set()))
        self.assertEqual({method for method, _ in node.asked}, {"chain_getFinalizedHead", "chain_getHeader", "chain_getBlockHash"})
        self.assertEqual(made.counts(), (5, len(read(path)[1]), 0))

    def test_a_second_file_holds_only_what_is_new(self):
        right, made = self.check(Real(self.states), [], 3)
        one, _ = made.save(self.folder)
        found, made = self.check(Real(self.states), [one])
        other, _ = made.save(self.folder)  # up to the same block, and yet it replaces nothing
        self.assertEqual((found[:6], one.name, other.name), (right, "5.xz", "5-2.xz"))
        (old, first), (new, second) = read(one), read(other)
        self.assertEqual((old["blocks"], new["blocks"]), ([0, 1, 2], [3, 4]))
        self.assertFalse(set(first) & set(second))
        node = Real(self.states)
        again, made = self.check(node, sorted(self.folder.iterdir()))
        self.assertEqual((again, node.values(), made.save(self.folder), len([*self.folder.iterdir()])), (found, 0, (None, 0), 2))

    def test_a_file_of_another_history_changes_nothing(self):
        """Whoever writes a whole tree of their own, with all the right hashes in it, still has the wrong one at the top."""
        lie = [{**stored, self.keys[2]: b"we were paid less than this", self.keys[5]: b"nobody was here"} for stored in self.states]
        right, _ = self.saved()
        lied, path = self.saved(lie)
        self.assertNotEqual(lied, right)
        node = Real(self.states)
        found, made = self.check(node, [path])
        self.assertEqual(found, right)
        self.assertGreater(node.values(), 0)
        self.assertEqual(made.opened, {0, 1, 2, 3, 4})
        self.assertGreater(made.counts()[2], 5)

    def test_a_wrong_byte_is_told_by_its_block(self):
        right, path = self.saved()
        about, pieces = read(path)
        draw = random.Random(9)
        for number, piece in enumerate(pieces):
            at = draw.randrange(len(piece))
            write(path, about, [*pieces[:number], piece[:at] + bytes([piece[at] ^ 1 << draw.randrange(8)]) + piece[at + 1:], *pieces[number + 1:]])
            found, made = self.check(Real(self.states), [path])
            self.assertEqual(found, right)
            self.assertTrue(made.opened)

    def test_a_file_that_is_no_file(self):
        right, path = self.saved()
        data = path.read_bytes()
        for broken in (b"", b"hello", data[:len(data) // 2], data[:-20] + bytes(20)):
            path.write_bytes(broken)
            with redirect_stdout(io.StringIO()) as said:
                self.assertEqual(self.check(Real(self.states), [path])[0], right)
            self.assertIn("cannot be read", said.getvalue())
        write(path, {"until": 5, "blocks": [0, 99999, -7], "upgrades": [2, 77, -1]}, [b"", b"\0", bytes(40)])  # it only wastes some questions
        self.assertEqual(self.check(Real(self.states), [path])[0], right)

    def test_a_list_costs_one_question_per_key(self):
        """The first time the node is asked once per level of the tree, later only once."""
        draw = random.Random(6)
        for _ in range(50):
            stored = plant(draw)
            prefix = draw.choice(sorted(stored))[:draw.randrange(4)]
            there = sorted(key for key in stored if key.startswith(prefix))
            node = Real([stored, {**stored, prefix + b"new": b"1"}, {key: value for key, value in stored.items() if key != there[0]}])
            made = Light(node, 0, lambda final, kept: final)
            self.assertEqual(made.keys(node.name(0), prefix), there)
            self.assertLessEqual(node.values(), 3 * len(there) + 1)
            before = node.values()
            self.assertEqual(made.keys(node.name(1), prefix), sorted({*there, prefix + b"new"}))
            self.assertEqual(made.keys(node.name(2), prefix), there[1:])
            self.assertLessEqual(node.values() - before, 2 * len(there) + 6)

    def test_a_node_that_does_not_show_a_piece(self):
        class Short(Real):
            def one(self, method, params):
                answer = super().one(method, params)
                return {"proof": answer["proof"][:-1]} if method == "state_getReadProof" else answer
        with self.assertRaises(Missing):
            self.check(Short(self.states), [])

    def test_a_stopped_run_keeps_what_it_has_and_no_end(self):
        _, made = self.check(Real(self.states), [], 2)
        path, _ = made.save(self.folder, finished=False)
        ends = []
        Light(Real(self.states), 0, lambda final, kept: ends.append(kept) or final, [path]).open()
        self.assertEqual(ends, [0])


class Published(unittest.TestCase):
    """The files in this repository. Whether they show the real chain, only `verify` can tell, because it has the live roots."""

    def test_every_piece_hangs_on_a_root(self):
        """One root per block, and no loose ends: after a wrong byte there are more tops than blocks."""
        for folder in Path("evidence").glob("testnet-*/"):
            with self.subTest(folder.name):
                pieces, blocks, ends = set(), [], []
                for path in folder.glob("*.xz"):
                    about, some = read(path)
                    self.assertFalse(pieces & {*some}, "a piece is in two files")
                    pieces |= {*some}
                    blocks += about["blocks"]
                    ends.append(about["until"])
                tops = self.tops(pieces)
                self.assertEqual(len(blocks), len({*blocks}))
                self.assertEqual(len(tops), len(blocks))
                self.assertIn(max(ends), blocks)
                victim = random.Random(1).choice(sorted(piece for piece in pieces if digest(piece) not in tops))
                self.assertGreater(len(self.tops(pieces - {victim} | {victim[:-1] + bytes([victim[-1] ^ 1])})), len(blocks))

    def tops(self, pieces):
        below = set()
        for piece in pieces:
            try:
                _, value, apart, under = unpack(piece)
            except (StopIteration, IndexError):
                continue  # not a part of the tree, but a long value
            below |= {child if len(child) == 32 else None for child in under.values()} | ({value} if apart else set())
        return {digest(piece) for piece in pieces} - below


class Versions(unittest.TestCase):
    def test_the_runtime_of_every_block_with_few_questions(self):
        draw = random.Random(2)
        for _ in range(40):
            size = draw.randrange(3, 300)
            since = sorted(draw.sample(range(1, size), min(size - 1, draw.randrange(4))))
            node = Real([{b"x": b"y"}] * size, ((0, 1), *((block, number) for number, block in enumerate(since, 2))))
            for hints in ((), since, draw.sample(range(size + 50), 2)):
                made = Light(node, 0, lambda final, kept: final)
                made.upgrades, node.asked = set(hints), []
                made.open()
                for number in draw.sample(range(size), min(size, 40)):
                    self.assertEqual(made.version(node.name(number)), node.one("state_getRuntimeVersion", [node.name(number)]))
                asked = sum(method == "state_getRuntimeVersion" for method, _ in node.asked)
                self.assertLessEqual(asked, 2 + 2 * len(since) if hints is since else 6 + 20 * len(since))


class Now(unittest.TestCase):
    def test_now_is_one_block_until_the_end_and_nobody_can_send(self):
        node = Real([{b"x": bytes([number])} for number in range(4)])
        made = Light(node, 0, lambda final, kept: final - 1)
        for params in (["0x78", None], ["0x78", node.name(2)]):
            self.assertEqual(made.answer("state_getStorageAt", params), "0x02")
        for params in ([], [None], [node.name(2)]):
            self.assertEqual(made.answer("chain_getHeader", params)["number"], "0x2")
        for method in ("chain_getFinalizedHead", "chain_getHead"):
            self.assertEqual((made.head, made.final, made.answer(method, [])), (2, 3, node.name(2)))
        for method in ("author_submitExtrinsic", "transaction_v1_broadcast", "chain_subscribeNewHeads", "state_getReadProof", "archive_v1_storage"):
            self.assertEqual(made.reply({"id": 7, "method": method, "params": ["0x"]})["error"]["code"], -32601)

    def test_no_question_reaches_the_node_without_the_name_of_a_block(self):
        """The node would answer for its own newest block. If the runtime changed since ours, the SDK reads "Held" where "Paid"
        is stored, and keeps the wrong runtime on disk for every other program."""
        node = Real([{b"x": b"y"}] * 9)
        made, asked = Light(node, 0, lambda final, kept: final - 3), []
        made.open()
        with patch.object(node, "ask", lambda calls: asked.extend(calls) or ["told"]):
            for method, params in (("state_call", ["Metadata_metadata_at_version", "0x0f"]), ("state_getMetadata", []), ("chain_getBlock", []),
                                   ("state_getStorageHash", ["0x78"])):
                for name, meant in ((None, node.name(5)), (node.name(2), node.name(2))):
                    self.assertEqual(made.answer(method, [*params, name]), "told")
                    self.assertEqual(asked.pop(), (method, [*params, meant]))
                made.answer(method, params)
                self.assertEqual(asked.pop(), (method, [*params, node.name(5)]))
            for params in ([], [None]):
                self.assertEqual(made.answer("chain_getBlockHash", params), node.name(5))
            made.answer("system_chainType", [])
        self.assertEqual((asked, made.told), ([("system_chainType", [])], 13))

    def test_a_node_that_refuses_in_the_middle_is_asked_only_for_the_rest(self):
        node, waits, headers = Real([{b"x": b"y"}] * 500), [], []
        made, one, left = Light(node, 0, lambda final, kept: final), node.one, [2, 1]
        made.blocks = {*range(0, 500, 2), 900}

        def busy(method, params):
            if method == "chain_getHeader":
                if left and len(headers) == 100 * (3 - len(left)):
                    raise Refused({"code": -32004, "message": f"rate limit exceeded {left.pop()}"})
                headers.append(params[0])
            return one(method, params)
        with patch.object(node, "one", busy), patch("time.sleep", waits.append), patch("loophole.light.AT_ONCE", 10), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(made.prepare(), 251)
        self.assertEqual((waits, made.head), ([5, 10], 499))
        self.assertLessEqual(len(headers), 252 + 2 * 10)

    def test_a_node_that_has_no_time_yet_is_asked_again_before_the_sdk_connects(self):
        node, waits = Real([{b"x": b"y"}] * 9, ((0, 1), (4, 2))), []
        made, one, left = Light(node, 0, lambda final, kept: final), node.one, [2, 1]

        def busy(method, params):
            if method == "state_getRuntimeVersion" and left:
                raise Refused({"code": -32004, "message": f"Historical work rate limit exceeded {left.pop()}"})
            return one(method, params)
        with patch.object(node, "one", busy), patch("time.sleep", waits.append), redirect_stdout(io.StringIO()):
            made.prepare()
        self.assertEqual(waits, [5, 10])
        self.assertEqual([made.version(node.name(number))["specVersion"] for number in range(9)], [1] * 4 + [2] * 5)
        with patch.object(node, "one", side_effect=Refused("no such method")), self.assertRaises(Refused):
            Light(node, 0, lambda final, kept: final).prepare()

    def test_what_the_node_refuses_is_passed_on_as_it_is(self):
        """The SDK knows from the code that it has to wait."""
        node, refusal = Real([{b"x": b"y"}]), {"code": -32004, "message": "Historical work rate limit exceeded"}
        made = Light(node, 0, lambda final, kept: final)
        made.open()

        def refuse(calls):
            raise Refused(refusal)
        node.ask = refuse
        self.assertEqual(made.reply({"id": 3, "method": "state_getStorageAt", "params": ["0x78", None]}), {"jsonrpc": "2.0", "id": 3, "error": refusal})


@unittest.skipUnless(find_spec("websockets"), "needs websockets, which comes with bittensor")
class Port(unittest.TestCase):
    def test_a_program_that_connects_gets_answers_to_one_question_and_to_a_list(self):
        from websockets.sync.client import connect
        with Light(Real([{b"x": b"y"}]), 0, lambda final, kept: final) as made, connect(made.endpoint) as socket:
            socket.send(json.dumps({"id": 1, "method": "state_getStorageAt", "params": ["0x78"]}))
            self.assertEqual(json.loads(socket.recv())["result"], "0x79")
            socket.send(json.dumps([{"id": number, "method": "chain_getBlockHash", "params": [0]} for number in (4, 5)]))
            self.assertEqual([answer["id"] for answer in json.loads(socket.recv())], [4, 5])


if __name__ == "__main__":
    unittest.main()
