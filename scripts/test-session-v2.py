#!/usr/bin/env python3
"""Local session tests. No guest mount, UID switch, PipeWire, or KVM is implied."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
sys.path.insert(0,str(ROOT/'examples/runtime'))
import microphone
import portal_backend


class SessionTests(unittest.TestCase):
    def test_source_output_detection(self):
        def rows(kind):
            return ['7\tveykern-mic\tdriver\ts16le 1ch 48000Hz\tRUNNING','8\tveykern.monitor\tdriver\tformat\tRUNNING'] if kind=='sources' else ['22\t7\t1\tdriver\tformat']
        with patch.object(microphone,'pactl',side_effect=rows): self.assertTrue(microphone.wants_capture())
        with patch.object(microphone,'pactl',side_effect=lambda kind: rows(kind) if kind=='sources' else ['22\t8\t1\tdriver\tformat']): self.assertFalse(microphone.wants_capture())

    def test_mic_demand_starts_and_stops_without_retry_while_active(self):
        from unittest.mock import Mock
        events=iter([False,True,True,False,True,False])
        child=Mock(); child.poll.return_value=None
        connect=Mock(return_value=child)
        with self.assertRaises(StopIteration): microphone.monitor('/fifo',demand=lambda:next(events),connect=connect,delay=lambda _:None)
        self.assertEqual(connect.call_count,2); self.assertEqual(child.terminate.call_count,2)

    def test_portal_single_file_contract(self):
        self.assertTrue(portal_backend.supported_open({}))
        self.assertFalse(portal_backend.supported_open({'multiple':True}))
        self.assertFalse(portal_backend.supported_open({'directory':True}))
        self.assertFalse(portal_backend.supported_open({'choices':[('a',)]}))
        self.assertNotEqual(portal_backend.notification_key('app','1'),portal_backend.notification_key('app2','1'))

    def test_headless_guest_session_argv_and_bus(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); runner=root/'session'; script=root/'launch.sh'; mock=root/'bin'; mock.mkdir()
            # Run the actual guest script with only fixed guest paths redirected.
            text=(ROOT/'examples/runtime/veykern-session').read_text().replace('/usr/local/bin/veykern-session',str(runner)).replace('/opt/veykern/launch/control/launch.sh',str(script)).replace('/tmp/veykern-session.',str(root/'session.'))
            runner.write_text(text); runner.chmod(0o700)
            script.write_text('''#!/bin/sh
set -eu
[ "$VEYKERN_SESSION_READY" = 1 ]
[ -n "$DBUS_SESSION_BUS_ADDRESS" ]
[ -d "$XDG_RUNTIME_DIR" ]
[ "$1" = 'a; $(id)' ]
[ "$2" = '' ]
printf 'headless-session-ok\\n'
exit 42
''')
            env=dict(os.environ,HOME=tmp,PATH=f'{mock}:/usr/bin:/bin')
            result=subprocess.run([str(runner),'0','0','0','-','2048',str(script),'a; $(id)',''],env=env,capture_output=True,text=True,timeout=10)
            self.assertEqual(result.returncode,42,result.stderr); self.assertIn('headless-session-ok',result.stdout)

    def test_invalid_overlay_and_uid_fail_before_application(self):
        runner=ROOT/'examples/runtime/veykern-session'; target='/opt/veykern/launch/control/launch.sh'
        for uid,lower in [('1','-'),('0','/etc')]:
            result=subprocess.run([str(runner),'0',uid,'0',lower,'2048',target],capture_output=True,text=True,timeout=5)
            self.assertEqual(result.returncode,2,result.stderr)


if __name__=='__main__': unittest.main(verbosity=2)
