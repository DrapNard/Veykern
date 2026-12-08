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

    def request(self,services,command,fields=None,picker=None):
        a,b=socket.socketpair(); errors=[]
        def server():
            try:
                with a: p.handle(a,'trusted label',picker or (lambda _:self.fail('unexpected picker')),services)
            except BaseException as e: errors.append(e)
        t=threading.Thread(target=server); t.start()
        with b:
            b.sendall(command+(json.dumps(fields).encode()+b'\n' if fields is not None else b''))
            with b.makefile('rb') as f: answer=json.loads(f.readline())
        t.join(3); self.assertFalse(t.is_alive()); self.assertFalse(errors)
        return answer['status']

    def test_file_policy_is_host_authoritative(self):
        service=p.Services({'files':'0','notifications':'1','open_uri':'1'})
        self.assertEqual(self.request(service,p.REQUEST),'denied')

    def test_uri_denial_never_launches_host_process(self):
        service=p.Services({'files':'ask','notifications':'0','open_uri':'0'})
        with patch.object(p.subprocess,'Popen',side_effect=AssertionError('unauthorized process')):
            self.assertEqual(self.request(service,p.OPEN_URI,{'url':'https://example.org'}),'denied')

    def test_uri_allow_and_invalid_schemes(self):
        for url in ('file:///etc/passwd','javascript:alert(1)','mailto:test@example.org','https://user:pass@example.org','https://example.org/\ntext','https://example.org/\\x'):
            service=p.Services({'files':'ask','notifications':'0','open_uri':'1'})
            with patch.object(p.subprocess,'Popen',side_effect=AssertionError('invalid process')):
                self.assertEqual(self.request(service,p.OPEN_URI,{'url':url}),'denied')
        service=p.Services({'files':'ask','notifications':'0','open_uri':'1'})
        with patch.object(p.shutil,'which',return_value='/usr/bin/xdg-open'),patch.object(p.subprocess,'Popen') as start:
            self.assertEqual(self.request(service,p.OPEN_URI,{'url':'https://example.org/a?x=1&y=2'}),'ok')
            self.assertEqual(start.call_args.args[0],['/usr/bin/xdg-open','https://example.org/a?x=1&y=2'])

    def test_notification_ids_are_vm_scoped_and_plain_text(self):
        service=p.Services({'files':'ask','notifications':'ask','open_uri':'0'})
        with patch.object(p,'confirm',return_value=True) as consent,patch.object(p.shutil,'which',side_effect=lambda name,**kw:'/usr/bin/'+name),patch.object(p,'run_host',return_value=(0,'42')) as run:
            self.assertEqual(self.request(service,p.NOTIFY,{'id':'one','title':'<test>','body':'<body>'}),'ok')
            self.assertIn('&lt;body&gt;',run.call_args.args[0]); self.assertEqual(service.notifications,{'one':42})
            self.assertEqual(self.request(service,p.REMOVE,{'id':'arbitrary-host-id'}),'ok')
            self.assertEqual(run.call_count,1)
            service.rate.clear()
            self.assertEqual(self.request(service,p.REMOVE,{'id':'one'}),'ok')
            self.assertEqual(run.call_args.args[0][-1],'42'); self.assertEqual(service.notifications,{})
            self.assertEqual(consent.call_count,1)

    def test_service_rate_and_size_limit(self):
        service=p.Services({'files':'ask','notifications':'1','open_uri':'1'})
        self.assertTrue(service.permit_request(p.OPEN_URI)); self.assertFalse(service.permit_request(p.OPEN_URI))
        self.assertTrue(service.permit_request(p.NOTIFY))
        service.rate.clear()
        # Bounds checked before decoding and before launching a host process.
        with patch.object(p.subprocess,'Popen',side_effect=AssertionError('oversized process')):
            self.assertEqual(self.request(service,p.NOTIFY,{'id':'a','title':'x'*9000,'body':''}),'denied')

if __name__=='__main__': unittest.main(verbosity=2)
