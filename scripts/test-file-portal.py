#!/usr/bin/env python3
"""Exercise the complete file protocol over real Unix streams, with a mock picker."""
import importlib.util
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('file_portal',ROOT/'src/file_portal.py')
p=importlib.util.module_from_spec(spec); spec.loader.exec_module(p)

class PortalTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup); self.home=Path(temp.name)
        env=patch.dict(os.environ,{'HOME':str(self.home)}); env.start(); self.addCleanup(env.stop)
        self.out=self.home/'out'; self.out.mkdir()
        self.data=self.home/'document.txt'; self.data.write_bytes(b'\x00hello\xff'*10000)
    def transfer(self,picker):
        a,b=socket.socketpair(); errors=[]
        def server():
            try:
                with a: p.handle(a,'trusted label',picker)
            except BaseException as e: errors.append(e)
        thread=threading.Thread(target=server); thread.start()
        try:
            with b: return p.receive(b,self.out)
        finally:
            thread.join(3); self.assertFalse(thread.is_alive()); self.assertFalse(errors)
    def test_selected_file(self):
        f=self.transfer(lambda label: self.data)
        self.assertEqual(f.read_bytes(),self.data.read_bytes()); self.assertEqual(f.stat().st_mode&0o777,0o600)
    def test_cancel_does_not_create_file(self):
        with self.assertRaises(PermissionError): self.transfer(lambda _:None)
        self.assertFalse(list(self.out.iterdir()))
    def test_symlink_hidden_and_outside_denied(self):
        link=self.home/'link'; link.symlink_to(self.data)
        hidden=self.home/'.secret'; hidden.write_text('secret')
        for path in (link,hidden,Path('/etc/passwd'),self.home):
            with self.assertRaises(PermissionError): self.transfer(lambda _,path=path:path)
        self.assertFalse(list(self.out.iterdir()))
    def test_arbitrary_operation_denied_before_picker(self):
        a,b=socket.socketpair()
        def server():
            with a: p.handle(a,'trusted',lambda _:self.fail('unexpected picker'))
        t=threading.Thread(target=server); t.start()
        with b:
            b.sendall(b'PATH\n'); self.assertEqual(json.loads(b.recv(4096))['status'],'denied')
        t.join(3); self.assertFalse(t.is_alive())
    def test_truncated_transfer_removed(self):
        a,b=socket.socketpair()
        def server():
            with a:
                a.recv(5); p.send_header(a,status='ok',name='x',size=10); a.sendall(b'a')
        t=threading.Thread(target=server); t.start()
        with b,self.assertRaises(ValueError): p.receive(b,self.out)
        t.join(3); self.assertFalse(list(self.out.iterdir()))
    def test_oversize_denied(self):
        with self.data.open('wb') as f: f.truncate(p.LIMIT+1)
        with self.assertRaises(PermissionError): self.transfer(lambda _:self.data)

if __name__=='__main__': unittest.main(verbosity=2)
