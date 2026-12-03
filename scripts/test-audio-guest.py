#!/usr/bin/env python3
"""Exercise guest lifecycle, literal arguments, and actual PCM FIFO with mocks."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
wrapper = root / "examples/audio/veykern-audio-session"
with tempfile.TemporaryDirectory() as temp:
    temp = Path(temp)
    mock = temp / "mock"
    mock.write_text(f"#!{sys.executable}\n" + r"""
import os, sys, time
from pathlib import Path
name = Path(sys.argv[0]).name
root = Path(os.environ['MOCK_ROOT'])
if name == 'dbus-uuidgen':
    assert sys.argv[1:] == ['--ensure=/run/veykern-machine-id']
elif name == 'pulseaudio':
    assert '--system' not in sys.argv and '--disallow-module-loading=yes' in sys.argv
    while True: time.sleep(0.1)
elif name == 'pactl':
    assert os.environ['PULSE_SERVER'].startswith('unix:/tmp/veykern.')
elif name == 'parec':
    if os.environ.get('FAIL_AUDIO') == '1': raise SystemExit(7)
    assert '--device=veykern.monitor' in sys.argv
    while True:
        sys.stdout.buffer.write(b'\x01\x02\x03\x04' * 480)
        sys.stdout.buffer.flush()
        time.sleep(0.01)
elif name == 'socat':
    assert sys.argv[1:] == ['-u', 'STDIN', 'VSOCK-CONNECT:2:41001']
    assert sys.stdin.buffer.read(4) == b'\x01\x02\x03\x04'
    (root / 'pcm').touch()
    while sys.stdin.buffer.read(1024): pass
elif name == 'waypipe':
    assert sys.argv[1:] == ['--no-gpu','--compress','lz4','--vsock','--socket','2:41000','--display','wayland-veykern','server','--','dbus-run-session','--','app','a; $(id)','']
    assert not any(key in os.environ for key in ('DISPLAY','WAYLAND_SOCKET','DBUS_SESSION_BUS_ADDRESS'))
    assert Path(os.environ['XDG_RUNTIME_DIR']).stat().st_mode & 0o777 == 0o700
    (root / 'runtime').write_text(os.environ['XDG_RUNTIME_DIR'])
    for _ in range(100):
        if (root / 'pcm').exists(): break
        time.sleep(0.01)
    else: raise SystemExit(99)
    raise SystemExit(42)
""")
    mock.chmod(0o700)
    for command in ('dbus-uuidgen','pulseaudio','pactl','parec','socat','waypipe'):
        (temp / command).symlink_to(mock)
    env = dict(os.environ, PATH=f"{temp}:{os.environ['PATH']}", MOCK_ROOT=str(temp), DISPLAY='fake', WAYLAND_SOCKET='9', DBUS_SESSION_BUS_ADDRESS='fake')
    command = ['/bin/bash', str(wrapper), 'app', 'a; $(id)', '']
    result = subprocess.run(command, env=env, capture_output=True, timeout=10)
    assert result.returncode == 42, result
    assert (temp/'pcm').exists()
    assert not Path((temp/'runtime').read_text()).exists()
    (temp/'pcm').unlink()
    result = subprocess.run(command, env=dict(env, FAIL_AUDIO='1'), capture_output=True, timeout=10)
    assert result.returncode == 1, result
    assert b'a guest audio service exited' in result.stderr
print('Audio guest mock: PCM FIFO, argv, cleanup, exit status, service failure passed.')
