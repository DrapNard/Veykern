#!/usr/bin/env python3
"""Test fixed guest shell wrapper with a mock Waypipe, not real VSOCK."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
bridge = (root / "src/desktop.rs").read_text().split('pub const GUEST_VSOCK: &str = r#"', 1)[1].split('"#;', 1)[0]
with tempfile.TemporaryDirectory() as temp:
    mock = Path(temp) / "waypipe"
    mock.write_text(f"#!{sys.executable}\n" + """import os, sys
from pathlib import Path
assert sys.argv[1:] == ['--no-gpu', '--compress', 'lz4', '--vsock', '--socket', '2:41000', '--display', 'wayland-veykern', 'server', '--', 'app', 'a; $(id)', '']
assert not any(k in os.environ for k in ('DISPLAY', 'WAYLAND_SOCKET', 'WAYLAND_DISPLAY'))
p = Path(os.environ['XDG_RUNTIME_DIR'])
assert p.stat().st_mode & 0o777 == 0o700
print(p)
print('guest stderr', file=sys.stderr)
raise SystemExit(42)
""")
    mock.chmod(0o700)
    env = dict(os.environ, PATH=f"{temp}:{os.environ['PATH']}", DISPLAY='fake', WAYLAND_SOCKET='9', WAYLAND_DISPLAY='fake')
    run = subprocess.run(['/bin/sh', '-ec', bridge, 'veykern-wayland', 'app', 'a; $(id)', ''], env=env, capture_output=True, text=True, timeout=5)
    assert run.returncode == 42, run
    assert 'guest stderr' in run.stderr
    assert not Path(run.stdout.strip()).exists()
print('VSOCK guest wrapper: argv, environment, cleanup, stdout/stderr and exit status passed.')
