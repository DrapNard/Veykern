#!/usr/bin/env python3
"""Mock PCM transport and X11 argv; not a real microphone or graphics test."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
wrapper = root / 'examples/audio/veykern-audio-session'
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    mock = tmp/'mock'
    mock.write_text(f'#!{sys.executable}\n' + r"""
import os, sys, time
from pathlib import Path
name = Path(sys.argv[0]).name
runtime = Path(os.environ['XDG_RUNTIME_DIR'])
if name == 'dbus-uuidgen': pass
elif name == 'pulseaudio':
    assert '--disable-shm=yes' in sys.argv and '--enable-shm=no' not in sys.argv
    assert any('module-pipe-source' in arg for arg in sys.argv)
    os.mkfifo(runtime/'microphone.fifo', 0o600)
    (runtime/'ready').touch()
    with open(runtime/'microphone.fifo', 'rb', buffering=0) as f:
        assert f.read(4) == b'abcd'
        (runtime/'capture-ok').touch()
        while True: time.sleep(0.1)
elif name == 'pactl':
    if not (runtime/'ready').exists(): sys.exit(1)
elif name == 'parec': sys.exit(99)  # forbidden in microphone-only mode
elif name == 'socat':
    assert sys.argv[1:] == ['-u', 'VSOCK-CONNECT:2:41002', 'STDOUT']
    sys.stdout.buffer.write(b'abcd'); sys.stdout.buffer.flush()
    while True: time.sleep(0.1)
elif name == 'waypipe':
    assert '--xwls' in sys.argv and os.environ['PULSE_SOURCE']=='veykern-mic'
    assert sys.argv[-3:] == ['--','app','literal;arg']
    for _ in range(200):
        if (runtime/'capture-ok').exists(): break
        time.sleep(0.01)
    else: sys.exit(99)
    sys.exit(42)
""")
    mock.chmod(0o700)
    for cmd in ('dbus-uuidgen','pulseaudio','pactl','parec','socat','waypipe'):
        (tmp/cmd).symlink_to(mock)
    env = dict(os.environ, PATH=f'{tmp}:{os.environ["PATH"]}', VEYKERN_MICROPHONE='1', VEYKERN_PLAYBACK='0', VEYKERN_XWAYLAND='1')
    result = subprocess.run(['/bin/bash', str(wrapper), 'app', 'literal;arg'], env=env, capture_output=True, timeout=10)
    assert result.returncode == 42, result
    bridge = (root / 'src/desktop.rs').read_text().split('pub const GUEST_VSOCK: &str = r#"', 1)[1].split('"#;', 1)[0]
    (tmp/'waypipe').unlink()
    (tmp/'waypipe').write_text('#!/bin/sh\n[ "$9" = --xwls ] || exit 98\nexit 42\n')
    (tmp/'waypipe').chmod(0o700)
    result = subprocess.run(['/bin/sh', '-ec', bridge, 'veykern-wayland', 'app'], env=dict(env, VEYKERN_MICROPHONE='0', VEYKERN_PLAYBACK='0'), capture_output=True, timeout=5)
    assert result.returncode == 42, result
print('Native preview mock: microphone-only PCM, XWayland argv, valid PulseAudio option.')
