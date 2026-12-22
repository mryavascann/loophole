"""Commit a salted, hotkey-bound digest, then reveal the exact bytes over loopback."""

import argparse
from http.client import HTTPConnection
from pathlib import Path
import secrets
import time
from urllib.parse import quote

from .chain import SALT_BYTES, commitment


def request(port, method, path, data=None):
    conn = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request(method, path, body=data)
        response = conn.getresponse()
        body = response.read()
        if response.status != 200:
            raise RuntimeError(body.decode())
        return body
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hotkey", required=True)
    parser.add_argument("--strategy", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    key = quote(args.hotkey, safe="")
    data = args.strategy.read_bytes()
    salt = secrets.token_bytes(SALT_BYTES)
    request(args.port, "POST", "/commit/" + key, commitment(args.hotkey, salt, data).encode())
    deadline = time.monotonic() + 30
    while request(args.port, "GET", "/phase") != b"reveal":
        if time.monotonic() >= deadline:
            raise TimeoutError("commit phase did not close")
        time.sleep(0.05)
    request(args.port, "POST", "/reveal/" + key, salt + data)


if __name__ == "__main__":
    main()
