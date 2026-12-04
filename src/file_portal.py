"""Minimal on-demand file import, not a transparent XDG Desktop Portal.

The guest can request a picker, never nominate a host path. A user-selected
regular file is copied over a private VM-specific stream. No mount, D-Bus
proxy, writeback, or persistent grant is created by this protocol.
"""
from pathlib import Path
import json
import os
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time

PORT=41003
LIMIT=64*1024*1024
HEADER=4096
REQUEST=b'OPEN\n'


def send_header(conn, **fields):
    conn.sendall(json.dumps(fields,ensure_ascii=True).encode()+b'\n')


def pick(label):
    # The label is taken from the host plan, never the incoming request.
    label=''.join(c if c.isprintable() else ' ' for c in label)[:160]
    title=f'Veykern — {label} requests a host file'
    path=os.environ.get('HOME','/')
    kdialog=shutil.which('kdialog',path='/usr/bin:/bin')
    zenity=shutil.which('zenity',path='/usr/bin:/bin')
    if kdialog: argv=[kdialog,'--title',title,'--getopenfilename',path]
    elif zenity: argv=[zenity,'--file-selection','--title='+title,'--filename='+path.rstrip('/')+'/']
    else: return None
    # No shell; a closed dialog or unavailable GUI is a denial.
    child=subprocess.Popen(argv,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    try:
        out,_=child.communicate(timeout=120)
        if child.returncode!=0: return None
        value=os.fsdecode(out).rstrip('\n')
        if not value or '\n' in value or '\r' in value: return None
        return Path(value)
    except subprocess.TimeoutExpired:
        return None
    finally:
        if child.poll() is None:
            child.terminate()
            try: child.wait(timeout=1)
            except subprocess.TimeoutExpired: child.kill(); child.wait()


def selected_file(path):
    # User consent is for the selected regular file, never a device, symlink,
    # special filesystem or directory. The descriptor stays open for transfer.
    home=Path(os.environ['HOME']).resolve(strict=True)
    if not path.is_absolute(): raise ValueError('not an absolute selection')
    real=path.resolve(strict=True)
    if not real.is_relative_to(home) or real==home or path!=real:
        raise ValueError('selection must be a regular, non-symlink file below HOME')
    if any(p.startswith('.') for p in real.relative_to(home).parts): raise ValueError('hidden selection denied')
    fd=os.open(real,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    try:
        st=os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size>LIMIT: raise ValueError('unsupported file or size')
        # Linux descriptor path confirms the final object remains below HOME.
        actual=Path(os.readlink(f'/proc/self/fd/{fd}'))
        if actual!=real: raise ValueError('selection changed before open')
        return os.fdopen(fd,'rb'),st.st_size,real.name
    except BaseException:
        os.close(fd); raise


def handle(conn,label,picker=pick):
    conn.settimeout(5)
    request=bytearray()
    while len(request)<len(REQUEST):
        part=conn.recv(len(REQUEST)-len(request))
        if not part: return
        request.extend(part)
    if request!=REQUEST:
        send_header(conn,status='denied'); return
    path=picker(label)
    if path is None:
        send_header(conn,status='denied'); return
    try: stream,size,name=selected_file(path)
    except (OSError,ValueError):
        send_header(conn,status='denied'); return
    with stream:
        conn.settimeout(10)
        send_header(conn,status='ok',name=name,size=size)
        left=size
        while left:
            chunk=stream.read(min(left,65536))
            if not chunk: return  # Guest detects truncated transfer.
            conn.sendall(chunk); left-=len(chunk)


def serve(endpoint,label):
    def stop(signum,frame): raise SystemExit(0)
    signal.signal(signal.SIGTERM,stop); signal.signal(signal.SIGINT,stop)
    # This directory was created mode 0700 by the Rust desktop bridge.
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
        listener.bind(endpoint); os.chmod(endpoint,0o600); listener.listen(1)
        last=0.0; count=0
        while True:
            conn,_=listener.accept()
            with conn:
                try:
                    now=time.monotonic()
                    if count>=16 or now-last<2:
                        conn.settimeout(1); send_header(conn,status='denied'); continue
                    last=now; count+=1
                    handle(conn,label)
                except (OSError,ValueError): pass


def receive(conn,root):
    conn.sendall(REQUEST); conn.settimeout(135)
    with conn.makefile('rb') as src:
        raw=src.readline(HEADER+1)
        if len(raw)>HEADER or not raw.endswith(b'\n'): raise ValueError('invalid portal response')
        header=json.loads(raw)
        if header.get('status')!='ok': raise PermissionError('file selection denied')
        name,size=header.get('name'),header.get('size')
        if not isinstance(name,str) or not name or Path(name).name!=name or name in ('.','..') or any(ord(c)<32 for c in name):
            raise ValueError('invalid filename')
        if type(size) is not int or not 0<=size<=LIMIT: raise ValueError('invalid file size')
        directory=Path(tempfile.mkdtemp(prefix='veykern-import-',dir=root)); path=directory/name
        try:
            fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'wb') as out:
                left=size
                while left:
                    data=src.read(min(left,65536))
                    if not data: raise ValueError('truncated file transfer')
                    out.write(data); left-=len(data)
            return path
        except BaseException:
            shutil.rmtree(directory); raise


def client():
    with socket.socket(socket.AF_VSOCK,socket.SOCK_STREAM) as conn:
        conn.settimeout(5); conn.connect((socket.VMADDR_CID_HOST,PORT))
        print(receive(conn,'/tmp'))


if __name__=='__main__':
    try:
        if len(sys.argv)==4 and sys.argv[1]=='serve': serve(sys.argv[2],sys.argv[3])
        elif sys.argv[1:]==[]: client()
        else: raise ValueError('usage: veykern-open-file')
    except (OSError,ValueError,KeyError) as error:
        print(f'veykern file portal: {error}',file=sys.stderr); sys.exit(1)
