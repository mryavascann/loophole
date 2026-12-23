"""The page runs a pack of this repository in the visitor's browser. It has to say what Python says."""

import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import unittest

from targets.bitmind_sn34 import pack

ROOT = Path(__file__).resolve().parent.parent
PAGE = (ROOT / "docs/index.html").read_text(encoding="utf-8")
BLOCK = "ab" * 32
FRAMES = [(1280, 720), (854, 480), (640, 640), (480, 480), (1920, 1080), (720, 720), (1, 1)]
BROWSER = os.environ.get("LOOPHOLE_BROWSER")  # "chrome", "msedge" or "chromium". It loads Python for the browser from the net


def expected(width, height):
    """The same three facts, from the pack itself."""
    plan = pack.Strategy("yours", dict.fromkeys(pack.TIERS, [width, height]))
    before, after, *flaws = (pack.Runner("try", BLOCK, rule).evaluate(plan).lower_bound for rule in
                             ("bitmind_before_fix", "bitmind_after_fix", *pack.FLAWS["bitmind_before_fix"].values()))
    return {"before": before, "after": after,
            "holes": [name for name, gain in zip(pack.FLAWS["bitmind_before_fix"], flaws, strict=True) if gain >= 1.2]}


class Page(unittest.TestCase):
    def test_the_files_and_lines_of_the_page_are_enough_and_agree_with_the_pack(self):
        files = ["common.py", *(f"bitmind_sn34/{name}" for name in json.loads(re.search(r"\.\.\.(\[.*?\])\.map", PAGE).group(1)))]
        code = re.search(r"runPython\(`(.*?)\nreplay`\)", PAGE, re.S).group(1)
        with TemporaryDirectory() as folder:
            for name in files:
                target = Path(folder, "targets", name)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / "targets" / name, target)
            code = code.replace('"/repo"', repr(folder)).replace("${HOLE}", re.search(r"const HOLE = ([\d.]+);", PAGE).group(1))
            code += f"\nfor frame in {[*FRAMES, (0, 640), (4000, 4000)]}: print(replay(*frame, {BLOCK!r}))"
            told = subprocess.run([sys.executable, "-I", "-B", "-c", code], cwd=folder, capture_output=True, text=True, timeout=120)
        self.assertEqual(told.returncode, 0, told.stderr)
        *answers, zero, large = map(json.loads, told.stdout.splitlines())
        self.assertEqual(answers, [expected(*frame) for frame in FRAMES])
        self.assertEqual([zero, large], [{"refused": "a frame is [width, height] in positive integers"},
                                         {"refused": "frame has more pixels than 1080p"}])

    def test_the_frames_that_the_page_and_the_video_name(self):
        ordinary, small, square = (expected(*frame) for frame in FRAMES[:3])
        self.assertLess(ordinary["before"], 1)
        self.assertEqual(small["holes"], ["cheapest tier pays best"])
        self.assertEqual(square["holes"], list(pack.FLAWS["bitmind_before_fix"]))
        self.assertGreater(square["before"], 3)
        self.assertLess(max(small["after"], square["after"]), 1.2)

    def test_the_numbers_of_the_readme_are_those_of_the_video(self):
        recorded, readme = ((ROOT / name).read_text(encoding="utf-8") for name in ("evidence/video.txt", "README.md"))
        shown = re.search(r"You earn ([\d.]+ times) what ordinary work earns", recorded).group(1)
        self.assertIn(f"a 640 x 640 frame earns {shown} what ordinary work earns", readme)
        table = readme[readme.index("| Step | What happens |"):readme.index("These are the numbers of")]
        self.assertEqual(re.findall(r"(?<!\d)\d\.\d\d(?!\d)", table), re.findall(r"G (\d\.\d\d)", recorded))

    def test_what_the_page_shows_is_in_the_repository(self):
        for name in re.findall(r'(?:src|href|poster)="((?:images|media)/[^"]+)"', PAGE):
            self.assertTrue((ROOT / "docs" / name).is_file(), name)

    def test_an_older_video_says_that_it_is_older(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for text in (PAGE, readme) if "loophole-cp2.mp4" in PAGE else ():
            self.assertRegex(text, r"(?i)checkpoint 2 video")


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


@unittest.skipUnless(BROWSER, "set LOOPHOLE_BROWSER to run the page in a real browser")
class InTheBrowser(unittest.TestCase):
    def setUp(self):
        from playwright.sync_api import sync_playwright
        server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=ROOT / "docs"))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        playwright = sync_playwright().start()
        self.addCleanup(playwright.stop)
        browser = playwright.chromium.launch(channel=None if BROWSER == "chromium" else BROWSER)
        self.addCleanup(browser.close)
        self.page = browser.new_page(viewport={"width": 390, "height": 800})
        self.url = f"http://127.0.0.1:{server.server_port}/"

        def file(route):  # this commit, not what is on GitHub
            route.fulfill(path=ROOT / "targets" / route.request.url.split("/targets/")[1], headers={"Access-Control-Allow-Origin": "*"})
        self.page.route("https://raw.githubusercontent.com/**", file)

    def chain(self, answers):
        """The node that the page asks for the newest block. Here it always has the same answers."""
        def answer(socket):
            socket.on_message(lambda message: socket.send(json.dumps(
                {"jsonrpc": "2.0", "id": json.loads(message)["id"], **answers[json.loads(message)["method"]]})))
        self.page.route_web_socket(re.compile("entrypoint-finney"), answer)

    def send(self, width, height, wait=".bar"):
        self.page.fill("[name=width]", str(width))
        self.page.fill("[name=height]", str(height))
        self.page.evaluate("document.getElementById('answer').replaceChildren()")
        self.page.click("#go")
        self.page.wait_for_selector(wait, timeout=90_000)
        return self.page.inner_text("#answer")

    def test_a_real_browser_shows_the_numbers_that_python_computes(self):
        self.chain({"chain_getBlockHash": {"result": f"0x{BLOCK}"}, "chain_getHeader": {"result": {"number": "0x7b"}}})
        self.page.goto(self.url)
        for width, height in FRAMES:
            told, want = self.send(width, height), expected(width, height)
            shown = self.page.evaluate("[...document.querySelectorAll('[data-gain]')].map(number => [Number(number.dataset.gain), number.textContent])")
            self.assertEqual(shown, [[want[key], f"{want[key]:.2f}x"] for key in ("before", "after")], (width, height))
            self.assertEqual([name for name in pack.FLAWS["bitmind_before_fix"] if name in told], want["holes"])
            self.assertIn("Bittensor block 123.", told)

    def test_a_node_that_answers_with_an_error_holds_nobody_up(self):
        busy = {"error": {"code": -32000, "message": "too many requests"}}
        for hash in (busy, {"result": f"0x{BLOCK}"}):
            with self.subTest(hash):
                self.chain({"chain_getBlockHash": hash, "chain_getHeader": busy})
                self.page.goto(self.url)
                self.assertNotIn("Bittensor block", self.send(640, 640))

    def test_the_button_works_again_after_a_failed_download(self):
        self.chain({"chain_getBlockHash": {"result": f"0x{BLOCK}"}, "chain_getHeader": {"result": {"number": "0x7b"}}})
        python, held = "https://cdn.jsdelivr.net/**", []
        self.addCleanup(lambda: [route.abort() for route in held])
        for name, fail in (("no connection", lambda route: route.abort()), ("no answer", lambda route: held.append(route))):
            with self.subTest(name):
                self.page.clock.install()
                self.page.route(python, fail)
                self.page.goto(self.url)
                self.page.click("#go")
                self.page.wait_for_timeout(500)
                self.page.clock.fast_forward(61_000)
                self.page.wait_for_selector("#go:enabled", timeout=5_000)
                self.assertIn("could not load", self.page.inner_text("#answer"))
                self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth"), 390)
                self.page.unroute(python)
                self.assertIn("You broke it", self.send(640, 640))


if __name__ == "__main__":
    unittest.main()
