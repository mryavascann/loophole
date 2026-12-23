"""Record the product at work for the demo video: the web page in a browser, and commands in a terminal.

    python scripts/video/record.py page runs/video/page
    python scripts/video/record.py terminal runs/video/demo "python -m loophole.demo"
    python scripts/video/record.py replay runs/video/chain runs/ci/testnet-rehearsal-verify

Nothing is drawn here. The page is the site of this repository, clicked by a script. The terminal is xterm.js on a real
shell, and the commands run while it records. `replay` shows what `script` saved on another machine, with its times: the
node runs on Linux. Every picture is saved with its time, so the video plays at true speed.
Needs Playwright, and on Windows pywinpty; the product does not.
"""

import base64
from contextlib import contextmanager
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import queue
import shutil
import sys
import threading
import time

from playwright.sync_api import sync_playwright

WIDTH, HEIGHT = 1776, 714  # the window in the video
XTERM = "https://cdn.jsdelivr.net/npm/@xterm/xterm@6.0.0"
TERMINAL = f"""<!doctype html><link rel="stylesheet" href="{XTERM}/css/xterm.css"><script src="{XTERM}/lib/xterm.js"></script>
<style>body {{ margin: 0; background: #171e24; }} #t {{ padding: 18px 28px; }} .xterm .scrollbar {{ display: none !important; }}</style><div id="t"></div>
<script>
window.term = new Terminal({{ cols: 112, rows: 20, fontFamily: "Cascadia Mono, Consolas, monospace", fontSize: 26, lineHeight: 1.18,
  cursorBlink: false, scrollback: 2000, theme: {{ background: "#171e24", foreground: "#eef2f4", cursor: "#f2b84b", green: "#5cc8a4", red: "#ef7d6b", yellow: "#f2b84b" }} }});
term.open(document.getElementById("t"));
</script>"""


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


@contextmanager
def browser(folder):
    """A page that saves every picture it shows, with its time."""
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    times = []
    with sync_playwright() as playwright:
        chrome = playwright.chromium.launch()
        page = chrome.new_context(viewport={"width": WIDTH, "height": HEIGHT}).new_page()
        camera = page.context.new_cdp_session(page)

        def keep(shot):
            (folder / f"{len(times):05}.png").write_bytes(base64.b64decode(shot["data"]))
            times.append(shot["metadata"]["timestamp"])
            camera.send("Page.screencastFrameAck", {"sessionId": shot["sessionId"]})
        camera.on("Page.screencastFrame", keep)

        def film():
            camera.send("Page.startScreencast", {"format": "png"})
        marks = []
        yield page, film, lambda name: marks.append((time.time(), name))
        page.wait_for_timeout(1500)
        camera.send("Page.stopScreencast")
        end = time.time()
        chrome.close()
    (folder / "times.json").write_text(json.dumps({"start": times[0], "end": end, "frames": times, "marks": marks}), encoding="utf-8")
    print(f"{folder}: {len(times)} pictures, {end - times[0]:.1f} s")


def record_page(folder, site="docs"):
    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=site))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with browser(folder) as (page, film, mark):
        page.goto(f"http://127.0.0.1:{server.server_port}/")
        # Larger letters, and room below the answer, so that the form stands at the top and nothing else is in the picture.
        page.evaluate("document.documentElement.style.zoom = 1.3; document.getElementById('video').style.marginTop = '100vh'; "
                      "document.getElementById('try').scrollIntoView()")
        film()

        def send():
            page.click("#go")
            page.wait_for_function("!document.getElementById('go').disabled && document.querySelector('.verdict')", timeout=60000)
            mark(page.locator("#answer").inner_text() + "\n")
        page.wait_for_timeout(1000)
        send()
        page.wait_for_timeout(3000)
        for name in ("width", "height"):
            page.click(f"[name={name}]", click_count=3)
            page.wait_for_timeout(250)
            page.keyboard.type("640", delay=160)
            page.wait_for_timeout(250)
        page.wait_for_timeout(400)
        send()
        page.wait_for_timeout(3000)
    server.shutdown()


def shell():
    """A shell with a short prompt, so no path of this machine gets into the picture."""
    env = {**os.environ, "PS1": "$ ", "TERM": "xterm-256color", "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    if os.name == "nt":
        from winpty import PtyProcess
        bash = next(path for folder in Path(shutil.which("git")).parents if (path := folder / "bin" / "bash.exe").exists())
        return PtyProcess.spawn([str(bash), "--norc", "--noprofile", "-i"],
                                env=env, dimensions=(20, 112))
    from ptyprocess import PtyProcessUnicode
    return PtyProcessUnicode.spawn(["bash", "--norc", "--noprofile", "-i"], env=env, dimensions=(20, 112))


def record_replay(folder, saved):
    """Play the two files that `script -O saved.tty -T saved.time` wrote."""
    output = Path(f"{saved}.tty").read_bytes().split(b"\n", 1)[1]  # the first line is not from the terminal
    with browser(folder) as (page, film, mark):
        page.set_content(TERMINAL)
        page.wait_for_function("window.term")
        film()
        due = time.time() + 1
        for line in Path(f"{saved}.time").read_text(encoding="ascii").splitlines():
            delay, size = line.split()
            due += float(delay)
            page.wait_for_timeout(max(0, 1000 * (due - time.time())))
            text, output = output[:int(size)].decode("utf-8", "replace"), output[int(size):]
            page.evaluate("text => term.write(text)", text)
            mark(text)


def record_terminal(folder, commands):
    terminal, output = shell(), queue.Queue()

    def read():
        try:
            while True:
                output.put(terminal.read(4096))
        except EOFError:
            pass
    threading.Thread(target=read, daemon=True).start()
    with browser(folder) as (page, film, mark):
        page.set_content(TERMINAL)
        page.wait_for_function("window.term")
        seen = ""

        def pump(seconds=0.0, until=None):
            nonlocal seen
            stop = time.time() + seconds
            while time.time() < stop or (until and not seen.endswith(until)):
                while not output.empty():
                    text = output.get()
                    seen = (seen + text)[-400:]
                    page.evaluate("text => term.write(text)", text)
                    mark(text)
                page.wait_for_timeout(15)
        pump(1.5)
        terminal.write("clear\r")
        pump(0.8)
        film()
        for command in commands:
            pump(0.6)
            for letter in command:
                terminal.write(letter)
                pump(0.035)
            pump(0.3)
            seen = ""
            terminal.write("\r")
            pump(0.5, until="$ ")
        pump(1)
    terminal.terminate(force=True)


if __name__ == "__main__":
    kind, folder, *rest = sys.argv[1:]
    if kind == "terminal":
        record_terminal(Path(folder), rest)
    else:
        {"page": record_page, "replay": record_replay}[kind](Path(folder), *rest)
