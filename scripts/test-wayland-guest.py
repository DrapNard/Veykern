#!/usr/bin/env python3
"""Exercise the fixed guest bridge with real socat and a mock Waypipe peer.

This checks binary transport and argument quoting, not Wayland or Podman.
Requires Python 3 and socat. No privileged operations or network access.
"""

import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = (ROOT / "src/desktop.rs").read_text().split('r#"', 1)[1].split('"#;', 1)[0]


def main():
    if not shutil.which("socat"):
        raise SystemExit("socat is required for this test")
    with tempfile.TemporaryDirectory(prefix="veykern-guest-test-") as temp:
        mock = Path(temp) / "waypipe"
        mock.write_text(
            f"#!{sys.executable}\n"
            + '''import socket, sys
args = sys.argv[1:]
assert args[:3] == ["--no-gpu", "--oneshot", "-s"]
assert args[4:] == ["server", "--", "fake-app", "a; $(id)", ""]
with socket.socket(socket.AF_UNIX) as sock:
    sock.settimeout(3)
    sock.connect(args[3])
    sock.sendall(b"\\x00\\xffhello\\n")
    expected = b"\\x01reply\\x00"
    received = b""
    while len(received) < len(expected):
        block = sock.recv(len(expected) - len(received))
        if not block:
            raise RuntimeError("early EOF")
        received += block
    assert received == expected
print("application log")
raise SystemExit(42)
'''
        )
        mock.chmod(0o700)
        env = dict(os.environ, PATH=f"{temp}:{os.environ['PATH']}")
        peer, guest = socket.socketpair()
        with peer, guest:
            peer.settimeout(5)
            process = subprocess.Popen(
                ["/bin/sh", "-ec", BRIDGE, "veykern-wayland", "fake-app", "a; $(id)", ""],
                stdin=guest, stdout=guest, stderr=subprocess.PIPE, env=env,
            )
            guest.close()
            try:
                expected = b"\x00\xffhello\n"
                received = b""
                while len(received) < len(expected):
                    block = peer.recv(len(expected) - len(received))
                    if not block:
                        raise RuntimeError("early EOF from guest")
                    received += block
                assert received == expected
                peer.sendall(b"\x01reply\x00")
                _, errors = process.communicate(timeout=5)
                assert process.returncode == 42, (process.returncode, errors)
                assert b"application log" in errors
                assert peer.recv(1) == b"", "unexpected stdout after binary exchange"
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        print("Guest bridge binary exchange, argument preservation, stderr and status passed.")


if __name__ == "__main__":
    main()
