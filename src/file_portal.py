"""Bounded host service broker and guest-side requests over private VSOCK.

The guest can request a picker, never nominate a host path. A user-selected
regular file is copied over a private VM-specific stream. No mount, D-Bus
proxy, writeback, or persistent grant is created by this protocol.
"""
from pathlib import Path
import json
import html
import urllib.parse
import os
import shutil
import signal
import select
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
SERVICE_LIMIT=8192
NOTIFY=b'NOTI\n'
REMOVE=b'REMO\n'
OPEN_URI=b'URI?\n'


def send_header(conn, **fields):
    conn.sendall(json.dumps(fields,ensure_ascii=True).encode()+b'\n')


def peer_closed(conn):
    if conn is None: return False
    poll=select.poll()
    poll.register(conn,select.POLLHUP|select.POLLERR|select.POLLNVAL|getattr(select,'POLLRDHUP',0))
    return bool(poll.poll(0))


def pick(label,conn=None):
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
        deadline=time.monotonic()+120
        while not peer_closed(conn) and time.monotonic()<deadline:
            try: out,_=child.communicate(timeout=0.25); break
            except subprocess.TimeoutExpired: continue
        else: return None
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


def trusted_policy():
    # The Rust parent receives this from the host launcher, not the VM.
    raw=os.environ.get('VEYKERN_HOST_PORTAL_POLICY')
    if raw is None: return {'files':'ask','notifications':'0','open_uri':'0'}
    data=json.loads(raw)
    if set(data)!={'files','notifications','open_uri'} or any(v not in ('0','1','ask') for v in data.values()):
        raise ValueError('invalid host portal policy')
    return data


def clean(value,limit):
    if not isinstance(value,str) or len(value)>limit or any(ord(c)<32 or ord(c)==127 for c in value):
        raise ValueError('invalid service text')
    return value


def safe_url(value):
    value=clean(value,4096)
    parsed=urllib.parse.urlsplit(value)
    if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username or parsed.password or any(c.isspace() for c in value):
        raise ValueError('only HTTP(S) links without embedded credentials are accepted')
    if '\\' in value: raise ValueError('invalid URL')
    # Access is permission to ask the host browser to open a URL, not a LAN filter.
    return value


def run_host(argv,timeout=10,conn=None):
    child=subprocess.Popen(argv,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
    try:
        deadline=time.monotonic()+timeout
        while not peer_closed(conn) and time.monotonic()<deadline:
            try: out,_=child.communicate(timeout=0.25); return child.returncode,out.strip()
            except subprocess.TimeoutExpired: continue
        return 1,''
    except subprocess.TimeoutExpired:
        return 1,''
    finally:
        if child.poll() is None:
            child.terminate()
            try: child.wait(timeout=1)
            except subprocess.TimeoutExpired: child.kill(); child.wait()


def confirm(label,description,conn=None):
    label=''.join(c for c in label if c.isprintable())[:160]
    text=html.escape(f'{label} requests access to: {description}')
    kdialog=shutil.which('kdialog',path='/usr/bin:/bin')
    zenity=shutil.which('zenity',path='/usr/bin:/bin')
    if kdialog: argv=[kdialog,'--title','Veykern — Permission request','--yesno',text]
    elif zenity: argv=[zenity,'--question','--title=Veykern — Permission request','--text='+text]
    else: return False
    return run_host(argv,120,conn)[0]==0


class Services:
    def __init__(self,policy=None):
        self.policy=trusted_policy() if policy is None else policy
        self.notifications={}
        self.notification_grant=None
        self.rate={}

    def permit_request(self,request):
        limits={REQUEST:(16,2.0),OPEN_URI:(16,2.0),NOTIFY:(128,0.1),REMOVE:(128,0.1)}
        if request not in limits: return False
        count,last=self.rate.get(request,(0,0.0)); now=time.monotonic()
        maximum,interval=limits[request]
        if count>=maximum or (count and now-last<interval): return False
        self.rate[request]=(count+1,now)
        return True

    def authorized(self,label,resource,description,conn=None):
        mode=self.policy[resource]
        if mode=='0': return False
        if mode=='1': return True
        if resource=='notifications' and self.notification_grant is not None: return self.notification_grant
        allowed=confirm(label,description,conn)
        if resource=='notifications': self.notification_grant=allowed
        return allowed

    def dispatch(self,request,data,label,conn=None):
        if not isinstance(data,dict): raise ValueError('invalid request')
        if request==OPEN_URI:
            if set(data)!={'url'}: raise ValueError('invalid URI request')
            url=safe_url(data['url'])
            if not self.authorized(label,'open_uri','open this link in your host browser:\n'+url,conn) or peer_closed(conn): return False
            opener=shutil.which('xdg-open',path='/usr/bin:/bin')
            if not opener: return False
            # Spawn only the fixed host opener and a validated URL. No guest executable or local path.
            # Some browser launchers stay foreground; don't wait for their entire lifetime.
            subprocess.Popen([opener,url],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
            return True
        if request==NOTIFY:
            if set(data)!={'id','title','body'}: raise ValueError('invalid notification request')
            key=clean(data['id'],128); title=clean(data['title'],256); body=clean(data['body'],2048)
            if not self.authorized(label,'notifications','show desktop notifications for this VM session',conn) or peer_closed(conn): return False
            notifier=shutil.which('notify-send',path='/usr/bin:/bin')
            if not notifier: return False
            argv=[notifier,'--app-name=Veykern','--print-id']
            if key in self.notifications: argv.append('--replace-id='+str(self.notifications[key]))
            argv+=['--',html.escape(label[:160])+': '+html.escape(title),html.escape(body)]
            status,out=run_host(argv)
            if status or not out.isdecimal() or not 0<int(out)<2**32: return False
            self.notifications[key]=int(out)
            return True
        if request==REMOVE:
            if set(data)!={'id'}: raise ValueError('invalid removal request')
            key=clean(data['id'],128)
            notification=self.notifications.get(key)
            if notification is None: return True
            tool=shutil.which('gdbus',path='/usr/bin:/bin')
            if not tool: return False
            code,_=run_host([tool,'call','--session','--dest','org.freedesktop.Notifications','--object-path','/org/freedesktop/Notifications','--method','org.freedesktop.Notifications.CloseNotification',str(notification)])
            if code==0: self.notifications.pop(key,None)
            return code==0
        return False


def handle(conn,label,picker=pick,services=None):
    deadline=time.monotonic()+5
    request=bytearray()
    while len(request)<len(REQUEST):
        conn.settimeout(max(0.001,deadline-time.monotonic()))
        if time.monotonic()>=deadline: return
        part=conn.recv(len(REQUEST)-len(request))
        if not part: return
        request.extend(part)
    if services is not None and not services.permit_request(bytes(request)):
        send_header(conn,status='denied'); return
    if request in (NOTIFY,REMOVE,OPEN_URI):
        if services is None: send_header(conn,status='denied'); return
        raw=bytearray()
        while len(raw)<=SERVICE_LIMIT and not raw.endswith(b'\n'):
            if time.monotonic()>=deadline: return
            conn.settimeout(max(0.001,deadline-time.monotonic()))
            part=conn.recv(min(4096,SERVICE_LIMIT+1-len(raw)))
            if not part: return
            raw.extend(part)
        if len(raw)>SERVICE_LIMIT or raw.count(b'\n')!=1: send_header(conn,status='denied'); return
        conn.settimeout(5)
        try: allowed=services.dispatch(bytes(request),json.loads(raw),label,conn)
        except (ValueError,OSError,KeyError,subprocess.SubprocessError): allowed=False
        send_header(conn,status='ok' if allowed else 'denied'); return
    if request!=REQUEST or (services is not None and services.policy['files']=='0'):
        send_header(conn,status='denied'); return
    path=picker(label,conn) if picker is pick else picker(label)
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
        services=Services()
        while True:
            conn,_=listener.accept()
            with conn:
                try:
                    handle(conn,label,services=services)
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


def connect():
    conn=socket.socket(socket.AF_VSOCK,socket.SOCK_STREAM)
    try:
        conn.settimeout(5); conn.connect((socket.VMADDR_CID_HOST,PORT))
        return conn
    except BaseException: conn.close(); raise


def import_file():
    with connect() as conn: return receive(conn,'/tmp')


def service_request(request,fields):
    payload=json.dumps(fields,ensure_ascii=True).encode()+b'\n'
    if len(payload)>SERVICE_LIMIT: raise ValueError('service request too large')
    with connect() as conn:
        conn.settimeout(135); conn.sendall(request+payload)
        with conn.makefile('rb') as src: raw=src.readline(HEADER+1)
        if len(raw)>HEADER or not raw.endswith(b'\n'): raise ValueError('invalid service response')
        if json.loads(raw).get('status')!='ok': raise PermissionError('host service denied')


def client():
    print(import_file())


if __name__=='__main__':
    try:
        if len(sys.argv)==4 and sys.argv[1]=='serve': serve(sys.argv[2],sys.argv[3])
        elif sys.argv[1:]==[]: client()
        elif len(sys.argv)==3 and sys.argv[1]=='open-uri': service_request(OPEN_URI,{'url':sys.argv[2]})
        elif len(sys.argv)==4 and sys.argv[1]=='notify':
            service_request(NOTIFY,{'id':os.urandom(8).hex(),'title':sys.argv[2],'body':sys.argv[3]})
        else: raise ValueError('usage: veykern-open-file | veykern-open-uri URL | veykern-notify TITLE BODY')
    except (OSError,ValueError,KeyError) as error:
        print(f'veykern file portal: {error}',file=sys.stderr); sys.exit(1)
