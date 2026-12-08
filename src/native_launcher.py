"""Host-side native application launcher. No application code runs on the host.

The Rust OCI backend remains the isolation boundary. This frontend prepares a
private read-only application mount plan, resolves explicit permissions, and delegates
execution to that backend. It is not an XDG portal implementation.
"""
from __future__ import annotations

import configparser
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import tomllib

GUEST = '/opt/veykern/launch'
SYSTEM_PATH = '/usr/bin:/bin:/usr/sbin:/sbin'
LIMIT_MOUNTS = 512
CONTROL = GUEST + "/control"
PRIVATE_PARTS = {".ssh", ".gnupg", ".aws", ".kube", ".password-store", ".config"}
BOOL = {'1': True, '0': False, 'true': True, 'false': False}
DEFAULTS = {'display': 'auto', 'audio': '1', 'microphone': 'ask', 'network': 'ask',
            'gpu': 'auto', 'opengl': 'auto', 'xwayland': 'auto', 'cpu': 'auto',
            'ram': 'auto', 'persist': '1', 'cwd': 'ask', 'files': 'ask',
            'source': 'host', 'image': 'localhost/veykern-runtime:dev', 'runtime': '',
            'forward_env': '', 'package_assets': '1', 'loader': 'guest', 'file_portal': 'auto', 'bundle': '', 'appimage_extract': '0',
            'auto_bundle': '1', 'cow': '0', 'cow_mib': '2048', 'guest_uid': '0',
            'notifications': 'ask', 'open_uri': 'ask', 'xdg_portals': '0', 'session_v2': '1'}
GUEST_ENV = {'LANG', 'LANGUAGE', 'TZ', 'TERM', 'COLORTERM', 'GDK_BACKEND',
             'QT_QPA_PLATFORM', 'QT_SCALE_FACTOR', 'QT_AUTO_SCREEN_SCALE_FACTOR',
             'SDL_VIDEODRIVER', 'SDL_AUDIODRIVER', 'MOZ_ENABLE_WAYLAND', 'GDK_SCALE',
             'GDK_DPI_SCALE', 'XCURSOR_SIZE', 'XCURSOR_THEME'}
# Keep graphics/DRM userspace paired with the guest's virtual devices. Do not
# export vendor ICDs or host GL drivers as part of the ELF closure.
GUEST_LIB = re.compile(r'^lib(?:GL(?:X|dispatch|U)?|OpenGL|EGL|GLESv[12]|vulkan|drm(?:_[\w]+)?|gbm|glapi|MesaOpenCL)\.so(?:\.|$)')
GUEST_GLIBC = re.compile(r'^lib(?:c|m|mvec|pthread|dl|rt|resolv|util|anl|BrokenLocale|thread_db|nss_[A-Za-z0-9_]+)\.so(?:\.|$)|^ld-linux')
BLOCK_ENV = re.compile(r'^(?:LD_.*|DYLD_.*|PYTHONPATH|PYTHONHOME|BASH_ENV|ENV|HOME|PATH|DISPLAY|WAYLAND_.*|XAUTHORITY|DBUS_.*|PULSE_.*|PIPEWIRE_.*|XDG_.*|VEYKERN_.*|VK_.*|MESA_.*|GALLIUM_.*|LIBGL_.*)$')

class LaunchError(Exception):
    pass

def require(condition, message):
    if not condition:
        raise LaunchError(message)

def host_env():
    allowed = {'HOME', 'USER', 'LOGNAME', 'SHELL', 'DISPLAY', 'WAYLAND_DISPLAY',
               'XAUTHORITY', 'DBUS_SESSION_BUS_ADDRESS', 'XDG_RUNTIME_DIR',
               'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_CACHE_HOME', 'XDG_STATE_HOME',
               'XDG_CURRENT_DESKTOP', 'XDG_SESSION_TYPE', 'LANG', 'LANGUAGE', 'TERM'}
    result = {k: v for k, v in os.environ.items() if k in allowed or k.startswith('LC_')}
    result['PATH'] = SYSTEM_PATH
    return result

def tool(name):
    return shutil.which(name, path=SYSTEM_PATH)

def capture(argv, *, check=True):
    return subprocess.run([str(x) for x in argv], env={**host_env(), 'LC_ALL': 'C'},
                          stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          errors='replace', timeout=30, check=check)

def home():
    h = Path(os.environ['HOME']).resolve(strict=True)
    require(h.is_dir() and h != Path('/'), 'invalid HOME')
    return h

def private_dir(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    st = path.lstat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o077,
            f'expected private user-owned directory: {path}')
    return path

def config_dir():
    return Path(os.environ.get('XDG_CONFIG_HOME', home()/'.config'))/'veykern'

def settings():
    name = os.environ.get('VEYKERN_PROFILE', 'default')
    require(re.fullmatch(r'[A-Za-z0-9_-]{1,48}', name), 'invalid profile name')
    result = dict(DEFAULTS)
    for path in [config_dir()/'config.toml', config_dir()/'profiles'/f'{name}.toml']:
        if path.exists():
            directory=config_dir()
            st=directory.lstat()
            require(stat.S_ISDIR(st.st_mode) and st.st_uid==os.getuid() and not st.st_mode&0o077, 'configuration directory must be private (0700)')
            if path.parent!=directory:
                st=path.parent.lstat()
                require(stat.S_ISDIR(st.st_mode) and st.st_uid==os.getuid() and not st.st_mode&0o022, 'unsafe profiles directory')
            fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
            with os.fdopen(fd,'rb') as f:
                st=os.fstat(f.fileno())
                require(stat.S_ISREG(st.st_mode) and st.st_uid==os.getuid() and not st.st_mode&0o022, 'unsafe profile file')
                values = tomllib.load(f)
            require(set(values) <= {'launch'}, f'unknown configuration section in {path}')
            launch = values.get('launch', {})
            require(isinstance(launch, dict), f'expected [launch] table in {path}')
            for k, v in launch.items():
                require(k in DEFAULTS and isinstance(v, (str, bool, int)), f'invalid launch setting: {k}')
                result[k] = ('1' if v else '0') if isinstance(v, bool) else str(v)
    for k in DEFAULTS:
        if 'VEYKERN_'+k.upper() in os.environ:
            result[k] = os.environ['VEYKERN_'+k.upper()]
    for k in ('audio','microphone','network','persist','files','notifications','open_uri'):
        require(result[k] in ('0','1','ask'), f'{k} must be 0, 1 or ask')
    for k in ('display','xwayland','file_portal'):
        require(result[k] in ('0','1','auto'), f'{k} must be 0, 1 or auto')
    require(result['cwd'] in ('ask','ro','rw','0'), 'cwd must be ask, ro, rw or 0')
    require(result['source'] in ('host','guest'), 'source must be host or guest')
    require(result['opengl'] in ('auto','zink','software','off'), 'opengl must be auto, zink, software or off')
    require(result['package_assets'] in ('0','1'), 'package_assets must be 0 or 1')
    require(result['appimage_extract'] in ('0','1'), 'appimage_extract must be 0 or 1')
    require(result['loader'] in ('guest','host'), 'loader must be guest or host')
    for k in ('auto_bundle','cow','xdg_portals','session_v2'):
        require(result[k] in ('0','1'), f'{k} must be 0 or 1')
    require(result['guest_uid'] in ('0','1000'), 'guest_uid must be 0 or 1000 in this preview')
    require(result['cow_mib'].isascii() and result['cow_mib'].isdecimal() and 16<=int(result['cow_mib'])<=65536, 'cow_mib must be 16..65536')
    for k, low, high in [('cpu',1,16),('ram',128,1048576),('gpu',0,2**32-1)]:
        val=result[k]
        require(val=='auto' or (val.isascii() and val.isdecimal() and low<=int(val)<=high), f'invalid {k} value')
    return result

def resolve_command(argv):
    """Handle literal env assignments, never evaluate a shell command on host."""
    args=list(argv); overrides={}
    require(bool(args), 'missing application command')
    if Path(args[0]).name=='env':
        args.pop(0)
        while args and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*=.*',args[0], re.S):
            key,val=args.pop(0).split('=',1)
            require(not BLOCK_ENV.fullmatch(key), f'{key} cannot be forwarded from an env wrapper')
            overrides[key]=val
        if args and args[0]=='--': args.pop(0)
        require(args and not args[0].startswith('-'), 'unsupported env wrapper; use literal KEY=value assignments')
    require(args and not args[0].startswith('-'), 'missing executable; use veykern -- PROGRAM ARG...')
    return args, overrides

def executable(name):
    found = shutil.which(name) if '/' not in name else str(Path(name).absolute())
    require(found, f'host executable not found: {name}')
    path=Path(found).resolve(strict=True)
    st=path.stat()
    require(stat.S_ISREG(st.st_mode) and st.st_mode & 0o111 and not st.st_mode & 0o6000,
            f'not an ordinary executable: {path}')
    return path

def simple_exec_target(path):
    """Recognize only a literal shell exec trampoline; never evaluate shell code."""
    with path.open('rb') as f:
        data=f.read(4097)
    match=re.fullmatch(rb'#![ \t]*/(?:usr/)?bin/(?:ba|da)?sh[ \t]*\r?\n[ \t\r\n]*exec[ \t]+(/[A-Za-z0-9_./+@-]+)[ \t]+"\$@"[ \t\r\n]*',data)
    if not match: return path
    target=executable(os.fsdecode(match[1]))
    if target==path: return path
    with target.open('rb') as f:
        if f.read(4)!=b'\x7fELF': return path
    return target

def mount_path(path):
    require(path.is_absolute() and '..' not in path.parts and not any(c in str(path) for c in (':', ',', '\n', '\r')),
            f'unsupported mount path: {path}')
    require(not any(ord(c)<32 or ord(c)==127 for c in str(path)), 'mount path contains control characters')
    return path

def bundle_path(path):
    path=mount_path(path.resolve(strict=True))
    require(path.is_dir(), 'application bundle must be a directory')
    h=home()
    if path.is_relative_to(h):
        rel=path.relative_to(h)
        require(rel.parts and not PRIVATE_PARTS.intersection(rel.parts), 'invalid or restricted application bundle')
        require(str(rel) not in ('.local', '.local/share', '.steam', '.steam/steam', '.local/share/Steam'), 'select the individual application, not its library or home')
    else:
        require(any(path.is_relative_to(base) and len(path.relative_to(base).parts)>=depth
                    for base,depth in ((Path('/opt'),1),(Path('/mnt'),2),(Path('/media'),2),(Path('/run/media'),3))),
                'bundle must be a selected application subdirectory of HOME, /opt or a mounted game drive')
    return path

def detect_bundle(path):
    """Only recognize conventional per-application directories, never a library root."""
    if path is None: return None
    path=path.resolve(strict=True)
    parts=path.parts
    candidates=[]
    for i in range(len(parts)-2):
        if parts[i:i+2]==('steamapps','common'):
            candidates.append(Path(*parts[:i+3]))
    for base in (home()/'Games', Path('/opt')):
        if path.is_relative_to(base):
            rel=path.relative_to(base).parts
            if len(rel)>=2: candidates.append(base/rel[0])
    # Most-specific root wins; no heuristic based only on the executable parent.
    for candidate in sorted(candidates,key=lambda x:len(x.parts),reverse=True):
        try: return bundle_path(candidate)
        except (LaunchError,OSError): continue
    return None


def selected_bundle(cfg,path,target):
    if cfg['bundle']:
        raw=Path(cfg['bundle']).expanduser()
        require(raw.is_absolute(),'VEYKERN_BUNDLE requires an absolute directory')
        require(path is not None,'bundle requires a host application')
        bundle=bundle_path(raw)
        require(path.is_relative_to(bundle) and target.is_relative_to(bundle),'executable and wrapper target must be inside the selected bundle')
        return bundle,False
    if path is not None and cfg['auto_bundle']=='1':
        bundle=detect_bundle(target)
        if bundle and path.is_relative_to(bundle): return bundle,True
    return None,False


def file_identity(path):
    st=path.stat()
    return (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns,st.st_mode)

def desktop_identity(name, path):
    """Read desktop metadata only; never execute its Exec or TryExec field."""
    base=Path(name).name
    fallback={'name': base,'app_id':base,'icon':base,'desktop_file':None}
    if path is None:
        return fallback
    roots=[Path(os.environ.get('XDG_DATA_HOME',home()/'.local/share'))/'applications']
    roots.extend(Path(p)/'applications' for p in os.environ.get('XDG_DATA_DIRS','/usr/local/share:/usr/share').split(':') if p.startswith('/'))
    target=simple_exec_target(path)
    for root in roots:
        if not root.is_dir(): continue
        for f in sorted(root.glob('*.desktop')):
            if not f.is_file() or f.stat().st_size>262144: continue
            try:
                cfg=configparser.ConfigParser(interpolation=None, strict=False)
                cfg.optionxform=str
                cfg.read(f,encoding='utf-8')
                entry=cfg['Desktop Entry']
                if entry.get('Type')!='Application' or entry.get('Hidden')=='true': continue
                command=shlex.split(entry.get('Exec',''))
                if not command: continue
                command,_=resolve_command(command)
                candidate=executable(command[0])
                if candidate!=path and simple_exec_target(candidate)!=target: continue
                return {'name':entry.get('Name',base),'app_id':f.stem,
                        'icon':entry.get('Icon',base),'desktop_file':str(f)}
            except (OSError,ValueError,KeyError,configparser.Error,LaunchError): continue
    return fallback

def identity(path, name, source, image):
    key=f'{source}:{path or name}' + (f':{image}' if source=='guest' else '')
    stable=hashlib.sha256(key.encode()).hexdigest()
    # Guest image identity is resolved separately before storing any grants.
    return stable, key

def permission_path():
    return private_dir(config_dir())/'permissions.json'

def permissions_transaction(change=None):
    file=permission_path()
    fd=os.open(file.with_suffix('.lock'),os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'r+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if file.exists():
            fd=os.open(file,os.O_RDONLY|os.O_NOFOLLOW)
            with os.fdopen(fd) as f:
                st=os.fstat(f.fileno())
                require(stat.S_ISREG(st.st_mode) and st.st_uid==os.getuid() and not st.st_mode&0o077,'unsafe permission store')
                data=json.load(f)
            require(isinstance(data,dict),'invalid permission store')
        else: data={}
        if change:
            change(data)
            with tempfile.NamedTemporaryFile('w',dir=file.parent,delete=False) as f:
                tmp=Path(f.name)
                json.dump(data,f,indent=2,sort_keys=True); f.flush(); os.fsync(f.fileno())
            try: os.replace(tmp,file)
            finally: tmp.unlink(missing_ok=True)
        return data

def clean_text(value):
    return ''.join(c if c.isprintable() else ' ' for c in value)[:500]

MIC_GATE_ACTIVE=False

def gate_disconnected():
    if not MIC_GATE_ACTIVE: return False
    import select
    poll=select.poll()
    poll.register(sys.stdout.fileno(),select.POLLHUP|select.POLLERR|select.POLLNVAL|getattr(select,'POLLRDHUP',0))
    return bool(poll.poll(0))


def dialog_run(argv):
    child=subprocess.Popen(argv,env=host_env(),stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
    try:
        import time
        deadline=time.monotonic()+120
        while not gate_disconnected() and time.monotonic()<deadline:
            try:
                out,_=child.communicate(timeout=0.25)
                return subprocess.CompletedProcess(argv,child.returncode,out)
            except subprocess.TimeoutExpired: continue
        return subprocess.CompletedProcess(argv,1,'')
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(argv,1,'')
    finally:
        if child.poll() is None:
            child.terminate()
            try: child.wait(timeout=1)
            except subprocess.TimeoutExpired: child.kill(); child.wait()


def prompt_permission(app, path, resource):
    # Dialog title/name/path are presentation only, not the authorization key.
    import html
    message=f'{clean_text(app["name"])} ({clean_text(str(path))})\n\nRequests access to: {clean_text(resource)}'
    choices=['Deny once','Always deny','Allow once','Always allow']
    choice=''
    if os.environ.get('WAYLAND_DISPLAY') or os.environ.get('DISPLAY'):
        if tool('kdialog'):
            args=[tool('kdialog'),'--title','Veykern — Permission request','--menu',html.escape(message)]
            for i,label in enumerate(choices): args.extend([str(i),label])
            p=dialog_run(args)
            if p.returncode==0 and p.stdout.strip() in ('0','1','2','3'): choice=choices[int(p.stdout.strip())]
        elif tool('zenity'):
            p=dialog_run([tool('zenity'),'--list','--title=Veykern — Permission request','--text='+html.escape(message),'--column=Decision',*choices])
            if p.returncode==0: choice=p.stdout.strip()
    if not choice and not (os.environ.get('WAYLAND_DISPLAY') or os.environ.get('DISPLAY')) and sys.stdin.isatty():
        print(message+'\n[1] Deny once [2] Always deny [3] Allow once [4] Always allow',file=sys.stderr)
        value=input('Decision [1]: ').strip()
        if value in ('1','2','3','4'): choice=choices[int(value)-1]
    return choice in choices[2:], choice in (choices[1],choices[3])

class Policy:
    def __init__(self, app, path, stable, fingerprint, preview=False):
        self.app,self.path,self.stable,self.fingerprint,self.preview=app,path,stable,fingerprint,preview
        self.decisions={}
    def allow(self, resource, mode, description):
        if mode in BOOL:
            allowed=BOOL[mode]
        elif self.preview:
            # Dry run never reads/writes grants, opens dialogs, or implies authorization.
            self.decisions[resource]='ask'; return False
        else:
            record=permissions_transaction().get(self.stable,{})
            saved=record.get('permissions',{}).get(resource) if record.get('fingerprint')==self.fingerprint else None
            if type(saved) is bool: allowed=saved
            else:
                allowed,remember=prompt_permission(self.app,self.path,description)
                if remember:
                    def update(data):
                        entry=data.get(self.stable,{})
                        if entry.get('fingerprint')!=self.fingerprint:
                            entry={'path':str(self.path),'fingerprint':self.fingerprint,'permissions':{}}
                        entry['permissions'][resource]=allowed
                        data[self.stable]=entry
                    permissions_transaction(update)
        self.decisions[resource]='allow' if allowed else 'deny'
        return allowed

def eligible_file(path):
    resolved=path.resolve(strict=True)
    relative=resolved.relative_to(home()) if resolved.is_relative_to(home()) else None
    require(relative is not None and relative.parts and not any(p.startswith('.') for p in relative.parts),
            f'host data exports require a non-hidden path below HOME: {path}')
    require(not any(c in str(resolved) for c in (':',',','\n','\r')), 'unsupported mount delimiter')
    require(resolved.is_file() or resolved.is_dir(),f'not a regular file or directory: {path}')
    return resolved

def guest_environment(cfg, overrides):
    keys=GUEST_ENV | {k for k in os.environ if k.startswith('LC_')}
    for key in cfg['forward_env'].split(','):
        key=key.strip()
        if not key: continue
        require(re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',key) and not BLOCK_ENV.fullmatch(key),f'forbidden forwarded variable: {key}')
        keys.add(key)
    env={k:os.environ[k] for k in keys if k in os.environ and not BLOCK_ENV.fullmatch(k)}
    env.update(overrides)
    return env

class Tree:
    """Resolve selected live read-only exports; no payload bytes are staged."""
    def __init__(self, root, loader='guest', application=None, bundle=None):
        self.root=root; self.loader=loader; self.application=application; self.bundle=bundle; self.files={}; self.size=0; self.scanned=set(); self.libdirs=set(); self.unresolved=set(); self.graphics=set()
        self.readelf=tool('readelf'); self.cache={}; self.meta={}; self.package_libs={}; self.bundle_inventory={}
        require(self.readelf,'readelf (binutils) is required for host application loading')
        if tool('ldconfig'):
            result=capture([tool('ldconfig'),'-p'],check=False)
            for line in result.stdout.splitlines():
                match=re.match(r'\s*(\S+)\s+\(.*\)\s+=>\s+(\S+)',line)
                if match: self.cache.setdefault(match[1],[]).append(Path(match[2]))
    def guest(self, path):
        return GUEST+'/root'+str(path)
    def guest_library(self,name):
        return bool(GUEST_LIB.match(name) or name.startswith(('libnvidia-', 'libGLX_nvidia', 'libEGL_nvidia', 'libcuda.so'))
                    or (self.loader=='guest' and GUEST_GLIBC.match(name)))
    def allowed_dependency(self,path):
        resolved=path.resolve(strict=True)
        roots=[Path('/usr'),Path('/lib').resolve(),Path('/lib64').resolve(),Path('/opt')]
        if self.application and self.application.is_relative_to(home()):
            relative=self.application.relative_to(home())
            if relative.parts and not PRIVATE_PARTS.intersection(relative.parts):
                roots.append(self.application.parent if self.application.parent!=home() else self.application)
        if self.bundle: roots.append(self.bundle)
        return any(resolved.is_relative_to(r) for r in roots)
    def register(self, path):
        path=mount_path(Path(path))
        if path in self.files: return
        src=mount_path(path.resolve(strict=True)); st=src.stat()
        require(self.allowed_dependency(src),f'unsupported application export: {src}')
        require(stat.S_ISREG(st.st_mode) and not st.st_mode&0o6000,f'cannot export privileged or special file: {path}')
        self.files[path]=src; self.size+=st.st_size

    def mounts(self):
        # Never overlap a bundle directory with individual children.
        options=[]
        if self.bundle: options+=['--mount-bundle-ro',str(self.bundle)]
        for path in sorted(self.files,key=str):
            if self.bundle and path.is_relative_to(self.bundle): continue
            options+=['--mount-app-ro',str(path)]
        require(len(options)//2<=LIMIT_MOUNTS,'too many individual application mounts; select an application directory with VEYKERN_BUNDLE')
        require(sum(len(os.fsencode(x)) for x in options)<196608,'application mount arguments too large; use an explicit bundle')
        return options

    def info(self,path):
        path=path.resolve(strict=True)
        if path in self.meta: return self.meta[path]
        with path.open('rb') as f: magic=f.read(4)
        if magic!=b'\x7fELF': self.meta[path]=None; return None
        result=capture([self.readelf,'-W','-h','-l','-d',path])
        output=result.stdout
        cls=re.search(r'^\s*Class:\s*(\S+)',output,re.M)
        machine=re.search(r'^\s*Machine:\s*(.*?)\s*$',output,re.M)
        require(cls and machine,f'invalid ELF metadata: {path}')
        interp=re.search(r'Requesting program interpreter:\s*([^\]]+)\]',output)
        needed=re.findall(r'\(NEEDED\).*?\[([^\]]+)\]',output)
        runpath=re.findall(r'\((?:RUNPATH|RPATH)\).*?\[([^\]]+)\]',output)
        info=(cls[1],machine[1],Path(interp[1]) if interp else None,needed,runpath)
        self.meta[path]=info; return info
    def resolve_lib(self, name, origin, info):
        # No ldd or dlopen on the host. This is a conservative static closure.
        require('/' not in name and name not in ('.','..'),f'unsupported DT_NEEDED path: {name}')
        paths=[]
        for item in info[4]:
            for directory in item.split(':'):
                directory=directory.replace('${ORIGIN}',str(origin)).replace('$ORIGIN',str(origin))
                if directory.startswith('/') and '$' not in directory: paths.append(Path(directory)/name)
        private=self.package_libs.get(name,[])
        paths.extend(p for p in private if p.parent==origin)
        paths.extend(self.cache.get(name,[]))
        paths.extend(Path(p)/name for p in ('/usr/lib','/usr/lib32','/lib','/lib64','/usr/local/lib'))
        paths.extend(private)
        for candidate in paths:
            if not candidate.is_file() or not self.allowed_dependency(candidate): continue
            try: meta=self.info(candidate)
            except (OSError,subprocess.SubprocessError,LaunchError): continue
            if meta and meta[:2]==info[:2]: return candidate
        return None
    def scan(self,path):
        path=Path(path)
        if path in self.scanned: return
        self.scanned.add(path); self.register(path)
        info=self.info(path)
        if info is None: return
        if info[2] and self.loader=='host':
            require(self.allowed_dependency(info[2]),f'unsupported ELF interpreter: {info[2]}')
            self.register(info[2]); self.libdirs.add(info[2].parent)
        for name in info[3]:
            if self.guest_library(name): self.graphics.add(name); continue
            dep=self.resolve_lib(name,path.resolve().parent,info)
            if dep is None: self.unresolved.add(name); continue
            self.libdirs.add(dep.parent); self.scan(dep)
    def portable_bundle(self):
        """One directory mount; inspect metadata and candidate shared objects only."""
        require(self.bundle and self.bundle.is_dir(),'invalid application bundle')
        libs=[]; device=self.bundle.stat().st_dev
        def fail(error): raise error
        for directory,dirs,files in os.walk(self.bundle,followlinks=False,onerror=fail):
            base=Path(directory)
            self.bundle_inventory[base]=file_identity(base)
            for name in dirs+files:
                path=base/name; st=path.lstat()
                require(name not in PRIVATE_PARTS, f'restricted directory in bundle: {path}')
                require(st.st_dev==device, f'nested filesystem in bundle: {path}')
                if stat.S_ISLNK(st.st_mode):
                    link=os.readlink(path)
                    require(not os.path.isabs(link) and path.resolve(strict=True).is_relative_to(self.bundle),f'unsupported external or absolute bundle symlink: {path}')
                else:
                    require(stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode),f'special file in bundle: {path}')
                    require(not st.st_mode&0o6000,f'privileged entry in bundle: {path}')
                self.bundle_inventory[path]=(st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns,st.st_mode)
                if path.is_file() and re.search(r'\.so(?:\.|$)',name) and not self.guest_library(name):
                    self.package_libs.setdefault(name,[]).append(path)
                    libs.append(path)
            dirs[:]=[d for d in dirs if not (base/d).is_symlink()]
        # Resolve only the executable closure. Bundled plugins and assets are
        # already visible through the one directory mount, not copied or hashed.
        for lib in libs:
            if lib.parent==self.application.parent:
                self.libdirs.add(lib.parent)

    def package(self,path):
        pacman=tool('pacman')
        if not pacman: return None
        result=capture([pacman,'-Qoq',str(path)],check=False)
        if result.returncode or len(result.stdout.splitlines())!=1: return None
        pkg=result.stdout.strip()
        require(re.fullmatch(r'[A-Za-z0-9@._+\-]+',pkg),'invalid package name')
        files=capture([pacman,'-Qlq',pkg]).stdout.splitlines()
        selected=[]
        for name in files:
            p=Path(name)
            if not p.is_absolute() or '..' in p.parts or not p.is_file(): continue
            if not any(p.is_relative_to(Path(x)) for x in ('/usr/bin','/usr/lib','/usr/lib32','/usr/share','/opt')): continue
            if p.is_relative_to(Path('/usr/share/doc')) or p.is_relative_to(Path('/usr/share/man')): continue
            # Only stage ordinary installed package content; never follow aliases outside installed trees.
            real=p.resolve(strict=True)
            if not any(real.is_relative_to(Path(x)) for x in ('/usr','/opt')): continue
            if self.guest_library(p.name) or '/dri/' in str(p) or '/vulkan/icd.d/' in str(p): continue
            selected.append(p)
            if re.search(r'\.so(?:\.|$)',p.name):
                self.package_libs.setdefault(p.name,[]).append(p)
        # Index the entire package before resolving the first ELF.
        for p in selected: self.scan(p)
        return pkg
    def fingerprint(self):
        h=hashlib.sha256(b'veykern-live-mount-v1\0')
        for path,src in sorted(self.files.items(),key=lambda x:str(x[0])):
            h.update(repr((str(path),str(src),file_identity(src))).encode()+b'\n')
        for path,entry in sorted(self.bundle_inventory.items(),key=lambda x:str(x[0])):
            h.update(repr((str(path),entry)).encode()+b'\n')
        return h.hexdigest()

    def command(self,path):
        with path.open('rb') as f: header=f.read(4096)
        meta=self.info(path)
        dest=self.guest(path)
        libpath=':'.join(self.guest(p) for p in sorted(self.libdirs,key=str))
        if header[:4]==b'\x7fELF':
            if header[8:11]==b'AI\x02':
                # The AppImage runtime executes inside the guest; no silent extraction.
                extra={} # direct guest FUSE execution; extraction is opt-in in launch()
                if libpath: extra['LD_LIBRARY_PATH']=libpath
                return [dest],extra
            if meta[2]:
                require('ld-linux' in meta[2].name,'only the glibc dynamic loader is supported in this preview')
                if self.loader=='host':
                    return [self.guest(meta[2]),'--inhibit-cache','--library-path',libpath,dest],{}
                return [dest],{'LD_LIBRARY_PATH':libpath} if libpath else {}
            return [dest],{}
        require(header.startswith(b'#!'),'unsupported application format (expected ELF or shebang script)')
        line=header.split(b'\n',1)[0][2:].decode('utf-8').strip()
        parts=line.split(maxsplit=1)
        require(parts and parts[0].startswith('/'),'unsupported shebang')
        # Kernel shebang semantics: a single optional argument; /usr/bin/env -S
        # is evaluated only by the guest env binary. Scripts with absolute host
        # resource references may need a package-specific guest image.
        return [*parts,dest],{'LD_LIBRARY_PATH':libpath} if libpath else {}

def image_id(image):
    podman=tool('podman'); require(podman,'podman is required')
    require(image and not image.startswith('-') and not any(c.isspace() for c in image),'invalid runtime image')
    result=capture([podman,'--remote=false','image','inspect','--format','{{.Id}}',image],check=False)
    require(result.returncode==0,f'local runtime image not found: {image}; build it first')
    value=result.stdout.strip(); require(re.fullmatch(r'(?:sha256:)?[0-9a-f]{64}',value),'invalid runtime image ID')
    return value

def runtime_path(cfg):
    path=cfg['runtime']
    if not path:
        candidates=[home()/'.local/libexec/veykern/krun',home()/'Dev/crun-veykern/krun']
        path=next((str(p) for p in candidates if p.is_file() and os.access(p,os.X_OK)),'')
    require(path and Path(path).is_absolute() and os.access(path,os.X_OK),'set VEYKERN_RUNTIME to the absolute path of patched krun')
    return path

def create_guest_wrapper(root, command, env, cwd, gpu, opengl):
    lines=['#!/bin/sh','set -eu','umask 077',
           'if [ "${VEYKERN_SESSION_READY:-0}" != 1 ] && [ "${HOME:-}" != /var/lib/veykern ]; then',
           '    HOME=$(mktemp -d /tmp/veykern-home.XXXXXX); export HOME',
           '    export XDG_CONFIG_HOME="$HOME/.config" XDG_DATA_HOME="$HOME/.local/share" XDG_STATE_HOME="$HOME/.local/state" XDG_CACHE_HOME="$HOME/.cache"',
           'fi', 'mkdir -p "$HOME"',
           'export PATH='+shlex.quote(GUEST+'/root/usr/bin:'+GUEST+'/root/usr/local/bin:')+'"$PATH"',
           'export XDG_DATA_DIRS='+shlex.quote(GUEST+'/root/usr/share:/usr/local/share:/usr/share'),
           'export XDG_CACHE_HOME="${XDG_CACHE_HOME:-/tmp/veykern-cache}"',
           'mkdir -p "$XDG_CACHE_HOME"']
    if gpu:
        lines+=['if [ -r /usr/share/vulkan/icd.d/virtio_icd.json ]; then',
                '    export VK_DRIVER_FILES=/usr/share/vulkan/icd.d/virtio_icd.json', 'fi',
                'export MESA_VK_WSI_DEBUG=sw']
    if opengl=='software': lines+=['export LIBGL_ALWAYS_SOFTWARE=1','export GALLIUM_DRIVER=llvmpipe']
    lines.append('cd '+shlex.quote(cwd) if cwd else 'cd "$HOME"')
    # Apply application-specific variables only after the guest D-Bus helper starts.
    target=shlex.join(['/usr/bin/env',*(k+'='+v for k,v in sorted(env.items())),*command])+' "$@"'
    lines += ['if [ -z "${DBUS_SESSION_BUS_ADDRESS:-}" ] && [ -L /etc/machine-id ] && [ -x /usr/bin/dbus-run-session ]; then',
              '    /usr/bin/dbus-uuidgen --ensure=/run/veykern-machine-id',
              '    exec /usr/bin/dbus-run-session -- '+target, 'fi', 'exec '+target]
    path=root/'launch.sh'; path.write_text('\n'.join(lines)+'\n'); path.chmod(0o700)

def launch(backend, argv, preview=False):
    cfg=settings(); args,overrides=resolve_command(argv)
    source=cfg['source']; path=executable(args[0]) if source=='host' else None
    app=desktop_identity(args[0],path)
    target=simple_exec_target(path) if path else None
    bundle,auto_bundle=selected_bundle(cfg,path,target)
    require(cfg['cow']=='0' or bundle is not None,'copy-on-write requires an individual application bundle')
    v2=cfg['session_v2']=='1'
    require(v2 or (cfg['cow']=='0' and cfg['guest_uid']=='0' and cfg['xdg_portals']=='0'),'COW, non-root and XDG backend require guest session v2')
    if cfg['cow']=='1': require('\\' not in str(bundle), 'unsupported overlay mount delimiter')
    stable,_=identity(path,args[0],source,cfg['image'])
    display=cfg['display']=='1' or (cfg['display']=='auto' and bool(os.environ.get('WAYLAND_DISPLAY')))
    gpu=962 if cfg['gpu']=='auto' and any(Path('/dev/dri').glob('renderD*')) else (0 if cfg['gpu']=='auto' else int(cfg['gpu']))
    xwayland=display and cfg['xwayland']!='0'
    opengl=cfg['opengl']
    if opengl=='auto': opengl='zink' if gpu and display and not xwayland else 'off'
    require(opengl!='zink' or (gpu and display),'Zink requires GPU acceleration and a graphical session')
    require(display or cfg['microphone']!='1','microphone currently requires Wayland VSOCK')
    runtime=runtime_path(cfg) if not preview else cfg['runtime'] or '(patched krun)'
    if preview:
        policy=Policy(app,path or args[0],stable,'',True)
        for k in ('network','microphone','audio','persist','notifications','open_uri'):
            policy.allow(k,cfg[k],k)
        print(json.dumps({'application':app,'executable':str(path or args[0]),'source':source,
            'image':cfg['image'],'runtime':runtime,'display':display,'gpu_flags':gpu,
            'opengl':opengl,'xwayland':xwayland,'cpu':cfg['cpu'],'ram_mib':cfg['ram'],
            'permissions':policy.decisions,'cwd_policy':cfg['cwd'],'files_policy':cfg['files'],
            'loader':cfg['loader'],'file_portal':cfg['file_portal'],'bundle':str(bundle) if bundle else None,'auto_bundle':auto_bundle,'guest_uid':int(cfg['guest_uid']),'session_v2':v2,'xdg_portals':cfg['xdg_portals']=='1','storage':'guest tmpfs copy-on-write' if cfg['cow']=='1' else 'read-only live mounts','note':'No execution, staging, permission lookup or prompts in app-plan.'},indent=2)); return 0
    require(os.getuid()!=0,'run Veykern as a normal user, not root')
    image=image_id(cfg['image'])
    with tempfile.TemporaryDirectory(prefix='launch-',dir=private_dir(home()/'.veykern-stage')) as directory:
        root=Path(directory); env=guest_environment(cfg,overrides)
        if source=='host':
            tree=Tree(root,cfg['loader'],path,bundle)
            package=tree.package(path) if cfg['package_assets']=='1' and not bundle else None
            if bundle: tree.portable_bundle()
            tree.scan(path); tree.scan(target)
            # Keep original symlink name available for applications using argv[0].
            require(not tree.unresolved,'unresolved host ELF dependencies: '+', '.join(sorted(tree.unresolved)))
            command,extra=tree.command(target); env.update(extra)
            if cfg['appimage_extract']=='1': env['APPIMAGE_EXTRACT_AND_RUN']='1'
            fingerprint=tree.fingerprint()
            app_mounts=tree.mounts()
            print(f'veykern: {len(app_mounts)//2} read-only application mounts; no payload copied'+(f' from {package}' if package else ''),file=sys.stderr)
        else:
            command=[args[0]]; fingerprint=image; app_mounts=[]; bundle=None
        # A normal application is a workload identity, not an individual window.
        # Generic interpreters, scripts, and guest-image commands instead bind
        # remembered grants to the exact invocation, to avoid granting every script.
        generic=re.fullmatch(r'(?:ba|da|z|fi|k)?sh|python[0-9.]*|node(?:js)?|perl|ruby|lua[0-9.]*|java|wine(?:64)?|env|busybox',Path(args[0]).name)
        script=False
        if path:
            with path.open('rb') as stream: script=stream.read(2)==b'#!'
        invocation=args if source=='guest' or generic or script else []
        fingerprint=hashlib.sha256(json.dumps([fingerprint,image,invocation,env,cfg['loader'],cfg['bundle']],sort_keys=True).encode()).hexdigest()
        policy=Policy(app,path or args[0],stable,fingerprint)
        if auto_bundle:
            require(policy.allow('bundle:'+str(bundle),'ask','Read-only application directory '+str(bundle)), 'automatic bundle access denied; set VEYKERN_AUTO_BUNDLE=0 to use individual files')
        options=[backend,'run','--name',(re.sub(r'[^a-z0-9]+','-',Path(args[0]).name.lower()).strip('-')[:28].strip('-') or 'app')+'-'+stable[:12],
                 '--image',image,'--runtime',runtime,'--ephemeral','--process-name',re.sub(r'[^A-Za-z0-9_.-]','_',Path(args[0]).name)[:12] or 'app']
        options+=app_mounts
        # Don't allow a workload to change its own authorization via a guest env value.
        if display: options+=['--display','wayland-vsock']
        portal=display and cfg['file_portal']!='0' and any(cfg[k]!='0' for k in ('files','notifications','open_uri'))
        if portal: options+=['--file-portal']
        if policy.allow('network',cfg['network'],'Network access (internet and reachable local network)'): options+=['--network']
        if display and policy.allow('audio',cfg['audio'],'Host audio playback'): options+=['--audio']
        lazy_mic=v2 and display and cfg['microphone']!='0'
        if lazy_mic or (not v2 and display and policy.allow('microphone',cfg['microphone'],'Default host microphone, for the entire VM session')): options+=['--microphone']
        if policy.allow('persist',cfg['persist'],'Private persistent application data'): options+=['--persist']
        if gpu: options+=['--gpu-flags',str(gpu)]
        if xwayland: options+=['--xwayland']
        if opengl=='zink' and display: options+=['--opengl']
        for k,flag in [('cpu','--cpus'),('ram','--ram-mib')]:
            if cfg[k]!='auto': options += [flag,cfg[k]]
        # Explicit cwd share only. No implicit whole-home mount.
        cwd=None; host_cwd=None; cwd_mode=cfg['cwd']
        if bundle and cwd_mode!='0':
            # Preserve game-relative asset access; never auto-export the bundle writable.
            cwd=tree.guest(Path.cwd().resolve() if Path.cwd().resolve().is_relative_to(bundle) else target.parent)
        if cwd_mode!='0' and cwd is None and Path.cwd().resolve()!=home():
            try: candidate=eligible_file(Path.cwd())
            except LaunchError: candidate=None
            if candidate:
                mode='ask' if cwd_mode=='ask' else '1'
                rw=cwd_mode=='rw'
                if policy.allow('cwd:'+str(candidate)+('!rw' if rw else '!ro'),mode,
                                ('Read/write' if rw else 'Read-only')+' working directory '+str(candidate)):
                    host_cwd=candidate; cwd='/mnt/veykern-cwd'
                    options += ['--mount-rw' if rw else '--mount-ro',f'{candidate}:{cwd}']
        mapped=[]; exports={}
        for arg in args[1:]:
            candidate=Path(arg)
            if not arg or arg.startswith('-'):
                mapped.append(arg); continue
            try: exists=candidate.exists()
            except OSError: exists=False
            if not exists: mapped.append(arg); continue
            if not (candidate.is_absolute() or '/' in arg or candidate.is_file() or candidate.is_dir()): mapped.append(arg); continue
            if bundle and candidate.resolve().is_relative_to(bundle):
                mapped.append(tree.guest(candidate.resolve())); continue
            selected=eligible_file(candidate)
            if host_cwd and selected.is_relative_to(host_cwd):
                rel=selected.relative_to(host_cwd)
                mapped.append(cwd if not rel.parts else cwd+'/'+str(rel)); continue
            if selected not in exports:
                require(policy.allow('file:'+str(selected),'1' if cfg['files']=='1' else cfg['files'], 'Read-only file or directory '+str(selected)), f'host file access denied: {selected}')
                dest=f'/mnt/veykern-file-{len(exports)}/{selected.name}'; exports[selected]=dest
                options+=['--mount-ro',f'{selected}:{dest}']
            mapped.append(exports[selected])
        create_guest_wrapper(root,command,env,cwd,gpu,opengl)
        session=['/usr/local/bin/veykern-session', '1' if display else '0', cfg['guest_uid'],
                 '1' if portal and cfg['xdg_portals']=='1' else '0',
                 tree.guest(bundle) if bundle and cfg['cow']=='1' else '-', cfg['cow_mib'],
                 CONTROL+'/launch.sh']
        if not v2: session=['/bin/sh',CONTROL+'/launch.sh']
        options+=['--mount-ro',f'{root}:{CONTROL}','--',*session,*mapped]
        # Host-only metadata, never passed through the OCI --env list.
        extra={}
        if lazy_mic:
            extra['VEYKERN_HOST_MIC_GATE']=json.dumps({'app':app,'path':str(path or args[0]),'stable':stable,
                'fingerprint':fingerprint,'mode':cfg['microphone']})
        if portal:
            extra['VEYKERN_HOST_PORTAL_POLICY']=json.dumps({k:cfg[k] for k in ('files','notifications','open_uri')})
        return supervise(options,extra)

def supervise(argv,extra=None):
    import time
    # For native graphical launches, ask the Rust owner of the actual CID file
    # to stop its own VM before killing the process group. This allows its RAII
    # cleanup to run, including pending permission dialogs and private sockets.
    graphical='--display' in argv and argv[argv.index('--display')+1]=='wayland-vsock'
    with tempfile.TemporaryDirectory(prefix='cancel-',dir=private_dir(home()/'.veykern-stage')) as directory:
        marker=Path(directory)/'signal'
        env={**host_env(),**(extra or {})}
        if graphical: env['VEYKERN_HOST_STOP_FILE']=str(marker)
        child=subprocess.Popen(argv,env=env,start_new_session=True)
        previous={}; cancelled=None
        def relay(signum,frame):
            nonlocal cancelled
            if graphical and cancelled is None:
                cancelled=time.monotonic()
                try:
                    marker.write_text(str(signum))
                    return
                except OSError: pass
            try: os.killpg(child.pid,signum)
            except ProcessLookupError: pass
        for sig in (signal.SIGINT,signal.SIGTERM,signal.SIGHUP): previous[sig]=signal.signal(sig,relay)
        try:
            while True:
                try: status=child.wait(timeout=0.25); break
                except subprocess.TimeoutExpired:
                    if cancelled is not None and time.monotonic()-cancelled>15:
                        # Startup or stop stalled; the exact child group is the fallback.
                        try: os.killpg(child.pid,signal.SIGTERM)
                        except ProcessLookupError: pass
                        try: status=child.wait(timeout=3); break
                        except subprocess.TimeoutExpired:
                            try: os.killpg(child.pid,signal.SIGKILL)
                            except ProcessLookupError: pass
                            status=child.wait(); break
            return status if status>=0 else 128-status
        finally:
            for sig,handler in previous.items(): signal.signal(sig,handler)


def mic_gate():
    """Run only on the host. A guest stream is never authorization by itself."""
    global MIC_GATE_ACTIVE
    MIC_GATE_ACTIVE=True
    def stop(signum,frame): raise SystemExit(128+signum)
    signal.signal(signal.SIGTERM,stop); signal.signal(signal.SIGINT,stop)
    data=json.loads(os.environ['VEYKERN_HOST_MIC_GATE'])
    require(data['mode'] in ('1','ask'),'invalid microphone gate policy')
    require(re.fullmatch(r'[0-9a-f]{64}',data['stable']) and re.fullmatch(r'[0-9a-f]{64}',data['fingerprint']), 'invalid microphone gate identity')
    policy=Policy(data['app'],data['path'],data['stable'],data['fingerprint'])
    if not policy.allow('microphone',data['mode'],'Default host microphone (current recording)'):
        return 77
    # A user may have stopped capture while the permission dialog was visible.
    if gate_disconnected(): return 77
    recorder=tool('pw-cat'); require(recorder,'pw-cat not installed')
    os.execve(recorder,[recorder,'--record','--raw','--rate=48000','--channels=1','--format=s16','--latency=30ms','-'],host_env())


def desktop_arg(value):
    require(not any(ord(c)<32 for c in value), 'invalid desktop argument')
    # Desktop Entry quoting, not shell quoting; double percent escapes field codes.
    value=value.replace('%','%%')
    value=''.join('\\'+c if c in '\\"`$' else c for c in value)
    return '"'+value.replace('\\','\\\\')+'"'

def desktop_install(backend, args):
    require(len(args)==1,'use veykern desktop-install PROGRAM')
    path=executable(args[0]); app=desktop_identity(args[0],path)
    stable,_=identity(path,args[0],'host','')
    root=Path(os.environ.get('XDG_DATA_HOME',home()/'.local/share'))/'applications'
    root.mkdir(parents=True,exist_ok=True)
    name=re.sub(r'[^A-Za-z0-9_.-]','_',app['app_id'])[:80] or 'app'
    target=root/f'veykern-{name}-{stable[:8]}.desktop'
    fields={'Type':'Application','Name':clean_text(app['name'])+' (Veykern)',
            'Exec':' '.join(desktop_arg(v) for v in (backend,'--',str(path))),
            'Icon':clean_text(app['icon']),'Terminal':'false','Categories':'Utility;'}
    # Never overwrite an existing desktop entry or execute its Exec metadata.
    with target.open('x') as out:
        out.write('[Desktop Entry]\n'+'\n'.join(k+'='+v for k,v in fields.items())+'\n')
    print(target); return 0

def main(argv):
    require(len(argv)>=2,'usage: native launcher BACKEND [app|app-plan|permissions] ...')
    backend,*args=argv
    if args[0]=='desktop-install': return desktop_install(backend,args[1:])
    if args[0]=='permissions':
        if args[1:]==['list']: print(json.dumps(permissions_transaction(),indent=2)); return 0
        if len(args)==3 and args[1]=='reset':
            require(re.fullmatch(r'[0-9a-f]{64}',args[2]),'expected application identity from permissions list')
            permissions_transaction(lambda data:data.pop(args[2],None)); return 0
        raise LaunchError('use veykern permissions list or veykern permissions reset ID')
    preview=args[0]=='app-plan'
    if args[0] in ('app','app-plan'): args=args[1:]
    if args and args[0]=='--': args=args[1:]
    return launch(backend,args,preview)

if __name__=='__main__':
    try: sys.exit(mic_gate() if sys.argv[1:]==['--internal-mic-gate'] else main(sys.argv[1:]))
    except (LaunchError,OSError,ValueError,subprocess.SubprocessError,KeyError,EOFError) as error:
        print(f'veykern: {error}',file=sys.stderr); sys.exit(2)
