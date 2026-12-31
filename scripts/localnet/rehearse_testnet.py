"""The whole test network plan on a local chain, with the commands a person would type and no root access.

    python scripts/localnet/rehearse_testnet.py --json runs/ci/rehearsal.json

Needs start_node.sh and start_archive.sh. It stops `up` half way and runs it again, kills a validator and
starts it again, lets three miners play the story of the demo, lets the team read a finding on its private rule before
anybody else can, lets the validators vote on the pack of a new customer that pays from its own wallet, and ends with
`verify`.
Only the money comes from the development account //Alice, as test TAO comes from a person on the public network.
"""

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import signal
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from loophole.accept import add  # noqa: E402
from loophole.live import CYCLE, Cycle  # noqa: E402
from loophole.localnet_demo import dev_wallet, fund  # noqa: E402
from loophole.packs import no_fix, variant  # noqa: E402
from loophole.subtensor_chain import SubtensorChain  # noqa: E402
from loophole.testnet import HOTKEYS, OWN_RULE, PRIVATE_RULE, RULE  # noqa: E402
from targets.infinitequant_sn89 import pack as customer  # noqa: E402

NODE, ARCHIVE = "ws://127.0.0.1:9944", "ws://127.0.0.1:9948"
RECORD = Path("runs/rehearsal/testnet.json")
MONEY = 1500  # TAO for the owner's wallet. A subnet costs 1,000 here
PRICE = ("--max-cost", "1050", "--max-burn", "1", "--embargo", "1")
# One file for each of the first four cycles, and what the validators have to say about it in that cycle.
SENT = [("finder-1", RULE, "square_video", "unread"),          # the first pack cannot read it
        ("copycat", RULE, "square_video_copy", "pending"),     # the second one can, and knows no fix
        ("finder-2", OWN_RULE, "search_first", "rejected"),    # our own rule: ordinary work gains nothing
        ("finder-2", PRIVATE_RULE, "fee_trim", "accepted")]
CUSTOMER_RULE, *_ = customer.RULES
PAYER = "customer"  # a wallet that `up` knows nothing about
CUSTOMER, LIST, COPIER = (RECORD.parent / name for name in ("packs/customer_1", "accepted.json", "copier.json"))
NAMED = ["any_frame", "with_fix"]  # the pack that the team names right after the first file, and after the second


def command(*words):
    """Everything goes through the archive node, because the public endpoint is one."""
    return [sys.executable, "-u", "-m", "loophole.testnet", "--dev", "--endpoint", ARCHIVE, "--record", str(RECORD),
            "--accepted", str(LIST), *words]


def run(*words, code=0):
    print(f"\n$ loophole.testnet {' '.join(map(str, words))}", flush=True)
    done = subprocess.run(command(*map(str, words)))
    if done.returncode != code:
        raise SystemExit(f"exit code {done.returncode}, expected {code}")


def interrupt(words, at):
    """Run a command and kill it without warning when it prints `at`."""
    print(f"\n$ loophole.testnet {' '.join(words)}   (killed at: {at})", flush=True)
    process = subprocess.Popen(command(*words), stdout=subprocess.PIPE, text=True)
    for line in process.stdout:
        print(line, end="", flush=True)
        if at in line:
            time.sleep(1)
            process.kill()
            process.wait()
            return
    raise SystemExit(f"it ended before {at!r}")


class Watch:
    """A validator in its own process, with its own files."""

    def __init__(self, name):
        self.name, self.log = name, Path(f"runs/ci/rehearsal-{name}.txt")
        self.start()

    def start(self):
        self.log.parent.mkdir(parents=True, exist_ok=True)
        with self.log.open("a") as log:
            self.process = subprocess.Popen(command("validate", "--as", self.name), stdout=log, stderr=subprocess.STDOUT)
        print(f"\n{self.name} started, see {self.log}", flush=True)

    def stop(self, how=9):  # SIGKILL. Windows does not know the name
        if self.process.poll() is not None:
            raise SystemExit(f"{self.name} had stopped by itself: {self.log.read_text()[-3000:]}")
        self.process.send_signal(how)
        self.process.wait()
        print(f"\n{self.name} stopped", flush=True)


def strange(netuid, payer):
    """The chain takes a lock without a file next to it, although no command of ours writes one. It may stop nobody."""
    wallet = dev_wallet("//Loophole//loophole-miners", "//Loophole//copycat")
    chain = SubtensorChain(ARCHIVE, netuid, payer, [wallet])
    lock = {"TimelockEncrypted": {"encrypted": b"\xff" * 64, "reveal_round": 2 ** 62}}
    call = chain.bt.calls.Commitments.set_commitment(netuid=netuid, info={"fields": [lock]})
    chain.record("a lock and nothing else", wallet.hotkey.ss58_address, chain.sub.submit_call(call, wallet, signer="hotkey"))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", type=Path, required=True, help="the evidence that `verify` writes")
    args = parser.parse_args()
    RECORD.parent.mkdir(parents=True, exist_ok=True)
    LIST.write_text("[]", encoding="utf-8")
    variant(customer, CUSTOMER, no_fix(CUSTOMER_RULE), run=lambda folder: None)
    add(LIST, CUSTOMER, "customer")
    COPIER.write_text(json.dumps(asdict(customer.EXAMPLES[CUSTOMER_RULE][0])), encoding="utf-8")

    run("plan", *PRICE, code=1)  # the wallet is empty
    alice = dev_wallet("//Alice", "//Alice")
    bank = SubtensorChain(NODE, None, alice, [])
    fund(bank, alice, dev_wallet(f"//Loophole//{HOTKEYS['validator-1']}", "//nobody"), MONEY)
    run("plan", *PRICE)
    interrupt(("up", *PRICE), at="now      set")          # the subnet exists, its record may not
    RECORD.unlink(missing_ok=True)                        # not even the record is needed
    interrupt(("up", *PRICE), at="now      register finder-1")
    run("up", *PRICE)
    run("up", *PRICE)                                     # nothing left to do
    payer = dev_wallet(f"//Loophole//{PAYER}", "//nobody")
    netuid, since = (json.loads(RECORD.read_text())[key] for key in ("netuid", "since"))

    listing = ("list", CUSTOMER, "--rule", CUSTOMER_RULE, "--as", f"{PAYER}/default")
    run(*listing, code=1)                                 # its wallet is empty
    fund(bank, alice, payer, 200)

    def cycle():
        return Cycle.at(bank.sub.block)

    def wait(number):
        bank.sub.wait_for_block(Cycle(number).opens)

    validators = [Watch("validator-1"), Watch("validator-2")]
    start = cycle().number + 1
    for number, (key, rule, file, _) in enumerate(SENT):
        wait(start + number)                                                  # the listings count from the first one on
        if number == 2:
            validators[1].start()
            # The fix is on chain by now, so `submit` says no before a miner pays for a claim that comes too late.
            run("submit", "strategies/square_video_copy.json", "--as", key, "--rule", RULE, code=1)
        run("submit", f"strategies/{file}.json", "--as", key, "--rule", rule)
        if number < len(NAMED):
            run("list", NAMED[number])                                        # counts from the next cycle on
        if number == 0:
            validators[1].stop()                                              # and misses the payout
            run("vote", "--as", "validator-2")                                # the smaller one: the owner's cut goes to the other
        if number == 1:
            run(*listing, code=1)                                             # so a listing would pay for nothing
            run("vote", "--as", "validator-1")
    print("\n$ loophole.testnet read", flush=True)
    told = subprocess.run(command("read"), stdout=subprocess.PIPE, text=True, check=True).stdout
    early = bank.time_at(Cycle(start + 3).seed) + CYCLE * bank.block_time - 1000 * time.time()
    print(f"{told}{early / 1000:.0f} seconds before anybody else can", flush=True)
    wait(start + 4)
    run(*listing)
    strange(netuid, alice)
    bank.wait_final(Cycle(start + 4).seed + 1)
    run("read")                                                               # it reads the strange one too
    wait(start + 5)
    run("submit", COPIER, "--as", "finder-1", "--rule", CUSTOMER_RULE)
    last = start + 8
    bank.wait_final(Cycle(last).closes + 30)
    for validator in validators:
        validator.stop(signal.SIGTERM)
    run("verify", "--json", args.json)

    evidence = json.loads(args.json.read_text())
    names = {dev_wallet("//x", f"//Loophole//{name}").hotkey.ss58_address: name for name in HOTKEYS}
    findings = [row for one in evidence["cycles"] for report in one["rounds"] for row in report["findings"]]
    decisions = {(names[row["hotkey"]], row["rule"]): row["decision"] for row in findings}
    paid = dict.fromkeys(names.values(), 0)
    for _, payout in evidence["payouts"]:
        for key, rao in payout.items():
            paid[names[key]] += rao
    awarded = dict.fromkeys(names.values(), 0)
    for one in evidence["cycles"]:
        for report in one["rounds"]:
            for row in [*report["settled"], *report["findings"]]:
                awarded[names[row["hotkey"]]] += sum(award["rao"] for award in row["awards"])
    rows = {names[key]: [one["weights"].get(key) for one in evidence["cycles"] if start <= one["cycle"] < last]
            for key in names if names[key].startswith("validator")}
    owned = [number for number, key in bank.sub.query_map(("SubtensorModule", "SubnetOwnerHotkey"))
             if names.get(key) == "validator-1"]
    checks = {
        "one subnet, although `up` was killed twice": owned == [netuid],
        "four opening burns and two that name a pack": len(evidence["burns"]) == 6,
        "the customer paid from its own wallet": [burn["lister"] for burn in evidence["burns"] if burn["rule"] == CUSTOMER_RULE]
                                                 == [payer.coldkeypub.ss58_address],
        "decisions": decisions == {(key, rule): decision for key, rule, _, decision in SENT} | {("finder-1", CUSTOMER_RULE): "accepted"},
        "the customer's pack counts from the cycle after the second vote": [[name, start < since <= start + 3] for name, since
                                                                            in evidence["approved"]] == [["customer", True]],
        "both finders got what they were awarded and no second time, nobody else got anything":
            all(0 < awarded[name] <= paid[name] <= awarded[name] * 1.05 if name.startswith("finder") else paid[name] == 0
                for name in paid),
        "the team read the private finding first": early > 0 and Path("strategies/fee_trim.json").read_text().strip() in told,
        "at most 80% of the burn was awarded": sum(awarded.values()) <= sum(burn["alpha"] for burn in evidence["burns"]) * 0.8,
        "validator-1 sent the right row every cycle": set(rows["validator-1"]) == {"same"},
        "validator-2 sent the right row in every cycle it was running":
            "differs" not in rows["validator-2"] and rows["validator-2"][2:] == ["same"] * (last - start - 2),
    }
    print(f"\nsubnet {netuid}, registered at block {since}\nrows {rows}\ndecisions {decisions}\npaid in rao {paid}, awarded {awarded}")
    for name, passed in checks.items():
        print(f"{'PASS' if passed else 'FAIL'}  {name}")
    return int(not all(checks.values()))


if __name__ == "__main__":
    raise SystemExit(main())
