from contextlib import redirect_stdout
from hashlib import sha256
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

from loophole.chain import Chain
from loophole.validator import PACKS, Round, commitment, open_listing, run_round
from tests.test_root_causes import CLAIMS_CAME_FIRST


FINDING = Path("strategies/square_video.json")
COPY = Path("strategies/square_video_copy.json")
RULE = "bitmind_before_fix"
SALT = b"s" * 32


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        # Inherit the checkout's permissions on Windows (Python 3.13 sets
        # a private ACL on TemporaryDirectory that can exclude a sandbox).
        self.root = Path(f"test-{uuid4().hex}")
        self.root.mkdir()
        self.addCleanup(shutil.rmtree, self.root)
        self.chain = Chain(self.root)
        for rule in (RULE, "reax_s1_no_capacity_probe"):  # large enough for one finding to fill the first tempo
            open_listing(self.chain, "team", rule, 15 * 10**9, 4000 * 10**9)
        self.output = io.StringIO()
        self.enterContext(redirect_stdout(self.output))
        self.enterContext(patch.object(Round, *CLAIMS_CAME_FIRST))

    def test_miners_and_persistent_ledger(self):
        report = run_round(self.chain, "first", RULE, {"A": FINDING, "B": COPY})
        first, second = report["findings"]
        self.assertEqual((first["hotkey"], first["decision"]), ("A", "accepted"))
        self.assertEqual(second["block"], first["block"] + 1)
        self.assertEqual(second["decision"], "duplicate")
        self.assertNotEqual(first["commitment"], second["commitment"])
        self.assertGreaterEqual(second["lower_bound"], 1.2)
        self.assertEqual(report["weights"], {"owner": 0.0, "A": 1.0, "B": 0.0})
        saved = json.loads((self.root / "first/findings.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, report)
        self.assertEqual(len(saved["seeds"]), 20)
        restarted = Chain(self.root)  # the same chain, read by a validator that kept only its ledger file
        restarted.block, restarted.uids = self.chain.block, self.chain.uids
        restarted.burns, restarted.payouts = self.chain.burns, self.chain.payouts
        again = run_round(restarted, "second", RULE, {"C": FINDING})
        self.assertIn("ledger", again["findings"][0]["reason"])
        self.assertEqual(again["findings"][0]["awards"], [])
        # A is still being paid for the first round: 1600 + 800 alpha minus one tempo.
        self.assertEqual(again["weights"], {"owner": 0.0, "C": 0.0, "A": 1.0})
        self.assertEqual(sum(rao for _, rao in again["owed"]), 2400 * 10**9 - Chain.slot)
        ledger = json.loads((self.root / "ledger.json").read_text(encoding="utf-8"))
        self.assertEqual(len(ledger), 1)
        lines = (self.root / "weights.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(json.loads(lines[0])["weights"], [0.0, 1.0, 0.0])

    def test_worlds_do_not_exist_until_commitments_close(self):
        audit = Round(self.chain, "late", RULE, 1)
        before = self.chain.block_hash
        audit.commit("A", sha256(b"{}").hexdigest())
        self.assertNotEqual(self.chain.block_hash, before)
        report = audit.finish()
        self.assertGreater(report["block"], report["findings"][0]["block"])
        other = Chain(self.root / "other")
        other.advance()
        other.advance()
        self.assertEqual(other.block, self.chain.block)
        self.assertNotEqual(other.block_hash, self.chain.block_hash)

    def play(self, name, files, rule=RULE):
        """Commit in order, reveal in reverse order."""
        audit = Round(self.chain, name, rule, len(files))
        for key, data in files.items():
            audit.commit(key, commitment(key, SALT, data))
        for key, data in reversed(files.items()):
            audit.reveal(key, SALT, data)
        return audit.finish()

    def test_bad_files_cost_only_their_sender(self):
        shared = json.loads(Path("strategies/shared_gpu.json").read_text(encoding="utf-8"))
        bad = [b"{}", b"\xff", b"[" * 4000, *(json.dumps({**shared, **change}).encode() for change in
               ({"identities": 10**400}, {"gpus": 10**400}, {"identities": 1000}))]
        files = {f"bad-{i}": data for i, data in enumerate(bad)}
        report = self.play("bad", {**files, "good": json.dumps(shared).encode()}, "reax_s1_no_capacity_probe")
        self.assertEqual(report["weights"], {"owner": 0.0, **dict.fromkeys(files, 0.0), "good": 1.0})

    def test_deadline_and_reveals_that_do_not_match(self):
        audit = Round(self.chain, "bad", RULE, 2)
        data = FINDING.read_bytes()
        audit.commit("A", commitment("A", SALT, data))
        with self.assertRaises(ValueError):
            audit.reveal("A", SALT, data)
        audit.commit("B", commitment("B", SALT, data))
        with self.assertRaises(ValueError):
            audit.commit("C", commitment("C", SALT, data))
        for salt, body in ((SALT, data + b" "), (b"x" * 32, data), (b"", data), (SALT, b"junk")):
            with self.assertRaises(ValueError):
                audit.reveal("B", salt, body)
        audit.reveal("B", SALT, data)  # junk sent in B's name did not use up B's reveal
        result = audit.finish()
        self.assertEqual(result["findings"][0]["reason"], "no valid reveal")
        self.assertEqual(result["weights"], {"owner": 0.0, "A": 0.0, "B": 1.0})

    def test_copied_commitment_is_worthless(self):
        audit = Round(self.chain, "theft", RULE, 2)
        data = FINDING.read_bytes()
        digest = commitment("finder", SALT, data)
        audit.commit("thief", digest)
        audit.commit("finder", digest)
        audit.reveal("finder", SALT, data)
        with self.assertRaises(ValueError):
            audit.reveal("thief", SALT, data)
        self.assertEqual(audit.finish()["weights"], {"owner": 0.0, "thief": 0.0, "finder": 1.0})

    def test_silent_miner_does_not_block_the_round(self):
        script = ("import sys; from loophole.miner import request; "
                  "request(int(sys.argv[1]), 'POST', '/commit/silent', b'0' * 64)")
        start = subprocess.Popen

        def popen(args):
            if "silent" in args:
                args = [sys.executable, "-c", script, args[args.index("--port") + 1]]
            return start(args)

        with patch("loophole.validator.subprocess.Popen", popen):
            report = run_round(self.chain, "silent", RULE, {"silent": FINDING, "B": FINDING})
        self.assertEqual(report["weights"], {"owner": 0.0, "silent": 0.0, "B": 1.0})

    def test_variants_of_one_finding_pay_once(self):
        """Commit order decides, reveal order does not, and a tweaked copy earns nothing."""
        data = FINDING.read_bytes()
        variant = json.dumps({"name": "v", "deliver": dict.fromkeys(("480p", "720p", "1080p"), [656, 624])}).encode()
        report = self.play("split", {"Z": data, "A": COPY.read_bytes(), "C": variant})
        self.assertEqual(report["weights"], {"owner": 0.0, "Z": 1.0, "A": 0.0, "C": 0.0})

    def test_a_rule_without_a_known_fix_pays_once(self):
        """Releasing one trick in rising steps, or registering a fix later, earns nothing extra."""
        rule = "reax_s1_no_capacity_probe"
        shared = json.loads(Path("strategies/shared_gpu.json").read_text(encoding="utf-8"))
        steps = {f"step-{n}": json.dumps({**shared, "identities": n}).encode() for n in (2, 3, 4)}
        with patch.dict(PACKS[rule].RULES, {rule: None}):
            first = self.play("first", steps, rule)
            self.assertEqual([f["decision"] for f in first["findings"]], ["accepted", "pending", "pending"])
            self.assertEqual(self.play("second", {"A": steps["step-4"]}, rule)["findings"][0]["awards"], [])
        self.assertEqual(self.play("third", {"A": steps["step-4"]}, rule)["findings"][0]["awards"], [])
