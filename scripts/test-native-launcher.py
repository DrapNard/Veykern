#!/usr/bin/env python3
"""Native frontend tests: no KVM, Podman, or desktop server required."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('native_launcher',ROOT/'src/native_launcher.py')
n=importlib.util.module_from_spec(spec); spec.loader.exec_module(n)

class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.home=Path(self.temp.name)
        self.env=patch.dict(os.environ,{'HOME':str(self.home),'PATH':'/usr/bin:/bin',
            'XDG_CONFIG_HOME':str(self.home/'.config'),'XDG_DATA_HOME':str(self.home/'.local/share')},clear=True)
        self.env.start(); self.addCleanup(self.env.stop)

    def test_profile_precedence_and_no_loader_env(self):
        p=n.private_dir(self.home/'.config/veykern')
        (p/'config.toml').write_text('[launch]\nnetwork=true\nram=4096\n')
        (p/'profiles').mkdir(); (p/'profiles/work.toml').write_text('[launch]\nnetwork=false\n')
        os.environ.update(VEYKERN_PROFILE='work',VEYKERN_NETWORK='1',LD_PRELOAD='bad',LANG='C')
        cfg=n.settings(); self.assertEqual(cfg['network'],'1'); self.assertEqual(cfg['ram'],'4096')
        self.assertNotIn('LD_PRELOAD',n.guest_environment(cfg,{})); self.assertNotIn('LD_PRELOAD',n.host_env())
        os.environ['VEYKERN_FORWARD_ENV']='LD_PRELOAD'
        with self.assertRaises(n.LaunchError): n.guest_environment(n.settings(),{})

    def test_permission_lifecycle(self):
        app={'name':'Test'}; key='a'*64
        with patch.object(n,'prompt_permission',return_value=(True,True)) as ask:
            self.assertTrue(n.Policy(app,'/app',key,'one').allow('network','ask','network'))
            self.assertTrue(n.Policy(app,'/app',key,'one').allow('network','ask','network'))
            self.assertFalse(n.Policy(app,'/app',key,'one').allow('network','0','network'))
            self.assertEqual(ask.call_count,1)
        with patch.object(n,'prompt_permission',return_value=(False,True)) as ask:
            self.assertFalse(n.Policy(app,'/app',key,'two').allow('network','ask','network'))
            self.assertEqual(ask.call_count,1)
        self.assertEqual(n.permission_path().stat().st_mode&0o777,0o600)
        self.assertFalse(n.permissions_transaction()[key]['permissions']['network'])
        with patch.object(n,'prompt_permission',side_effect=AssertionError('unexpected prompt')):
            p=n.Policy(app,'/app',key,'three',True)
            self.assertFalse(p.allow('network','ask','network')); self.assertEqual(p.decisions['network'],'ask')

    def test_literal_env_and_argv(self):
        args,env=n.resolve_command(['env','LANG=C','FOO=a; $(id)','/usr/bin/printf','%s',''])
        self.assertEqual(args[-1],''); self.assertEqual(env['FOO'],'a; $(id)')
        with self.assertRaises(n.LaunchError): n.resolve_command(['env','LD_PRELOAD=/host/lib','app'])
        with self.assertRaises(n.LaunchError): n.resolve_command(['env','-i','app'])

    def test_desktop_metadata_and_shortcut(self):
        p=self.home/'.local/share/applications'; p.mkdir(parents=True)
        (p/'org.example.Test.desktop').write_text('[Desktop Entry]\nType=Application\nName=Example\nExec=/usr/bin/printf %U\nIcon=example-icon\n')
        app=n.desktop_identity('printf',Path('/usr/bin/printf').resolve())
        self.assertEqual(app['app_id'],'org.example.Test'); self.assertEqual(app['icon'],'example-icon')
        with contextlib.redirect_stdout(io.StringIO()): n.desktop_install('/usr/bin/veykern',['printf'])
        target=next(p.glob('veykern-*.desktop')); content=target.read_text()
        self.assertIn('Icon=example-icon',content); self.assertIn('"/usr/bin/veykern" "--"',content)
        with self.assertRaises(FileExistsError): n.desktop_install('/usr/bin/veykern',['printf'])

    def test_export_policy(self):
        data=self.home/'documents'; data.mkdir(); f=data/'file'; f.write_text('data')
        self.assertEqual(n.eligible_file(f),f)
        hidden=self.home/'.ssh'; hidden.mkdir(); (hidden/'key').write_text('private')
        (data/'link').symlink_to(hidden/'key')
        for path in (self.home,hidden/'key',data/'link',Path('/etc/passwd')):
            with self.assertRaises(n.LaunchError): n.eligible_file(path)

    @unittest.skipUnless(shutil.which('cc') and shutil.which('readelf'),'compiler/binutils required')
    def test_real_recursive_elf_closure(self):
        app=self.home/'program'; app.mkdir(); stage=self.home/'stage'; stage.mkdir()
        (app/'inner.c').write_text('int inner(void) { return 42; }')
        (app/'outer.c').write_text('int inner(void); int outer(void) { return inner(); }')
        (app/'main.c').write_text('int outer(void); int main(void) { return outer(); }')
        subprocess.run(['cc','-shared','-fPIC','-o',str(app/'libinner.so'),str(app/'inner.c')],check=True)
        subprocess.run(['cc','-shared','-fPIC','-o',str(app/'libouter.so'),str(app/'outer.c'),'-L'+str(app),'-linner','-Wl,-rpath,$ORIGIN'],check=True)
        exe=app/'tool'
        subprocess.run(['cc','-o',str(exe),str(app/'main.c'),'-L'+str(app),'-louter','-Wl,-rpath,$ORIGIN'],check=True)
        t=n.Tree(stage,application=exe); t.scan(exe)
        self.assertFalse(t.unresolved); self.assertIn(app/'libinner.so',t.files); self.assertIn(app/'libouter.so',t.files)
        self.assertNotIn('libc.so.6',[p.name for p in t.files])
        cmd,env=t.command(exe)
        # Execute a synthetic test binary only (never an arbitrary user workload).
        # Substitute the local stage path for the future guest mount point.
        cmd=[arg.replace(n.GUEST,str(stage)) for arg in cmd]
        env={k:v.replace(n.GUEST,str(stage)) for k,v in env.items()}
        # Simulate the guest mount layout with symlinks only in the test.
        # Production uses read-only OCI bind mounts, never these symlinks.
        self.assertFalse(list(stage.iterdir()))
        for original,source in t.files.items():
            dst=stage/'root'/str(original).lstrip('/')
            dst.parent.mkdir(parents=True,exist_ok=True)
            dst.symlink_to(source)
        self.assertEqual(subprocess.run(cmd,env={**n.host_env(),**env}).returncode,42)

    @unittest.skipUnless(shutil.which('cc') and shutil.which('readelf'),'compiler/binutils required')
    def test_private_package_libraries_and_exec_wrapper(self):
        app=self.home/'program'; app.mkdir(); stage=self.home/'stage'; stage.mkdir()
        (app/'private.c').write_text('int private_value(void) { return 42; }')
        (app/'main.c').write_text('int private_value(void); int main(void) { return private_value(); }')
        library=app/'libveykern_private_test.so'
        exe=app/'real-program'
        subprocess.run(['cc','-shared','-fPIC','-o',str(library),str(app/'private.c')],check=True)
        subprocess.run(['cc','-o',str(exe),str(app/'main.c'),'-L'+str(app),'-lveykern_private_test'],check=True)
        wrapper=app/'wrapper'; wrapper.write_text(f'#!/bin/sh\nexec {exe} "$@"\n'); wrapper.chmod(0o700)
        self.assertEqual(n.simple_exec_target(wrapper),exe)
        complex_wrapper=app/'complex'; complex_wrapper.write_text(f'#!/bin/sh\necho before\nexec {exe} "$@"\n'); complex_wrapper.chmod(0o700)
        self.assertEqual(n.simple_exec_target(complex_wrapper),complex_wrapper)
        # Package index is populated before scanning any ELF; no RUNPATH here.
        t=n.Tree(stage,application=wrapper); t.package_libs={library.name:[library]}
        t.scan(wrapper); t.scan(exe)
        self.assertFalse(t.unresolved); self.assertIn(library,t.files)
        cmd,env=t.command(exe)
        cmd=[arg.replace(n.GUEST,str(stage)) for arg in cmd]
        env={k:v.replace(n.GUEST,str(stage)) for k,v in env.items()}
        # Simulate the guest mount layout with symlinks only in the test.
        # Production uses read-only OCI bind mounts, never these symlinks.
        self.assertFalse(list(stage.iterdir()))
        for original,source in t.files.items():
            dst=stage/'root'/str(original).lstrip('/')
            dst.parent.mkdir(parents=True,exist_ok=True)
            dst.symlink_to(source)
        self.assertEqual(subprocess.run(cmd,env={**n.host_env(),**env}).returncode,42)

    def test_script_and_appimage(self):
        app=self.home/'program'; app.mkdir(); stage=self.home/'stage'; stage.mkdir()
        exe=app/'script'; exe.write_text('#!/bin/sh\nexit 42\n'); exe.chmod(0o700)
        t=n.Tree(stage,application=exe); t.scan(exe)
        self.assertEqual(t.command(exe)[0][0],'/bin/sh')
        # AppImage classification: mock ELF metadata, no runtime invoked on host.
        fake=app/'test.AppImage'; fake.write_bytes(b'\x7fELF'+b'\x00'*4+b'AI\x02')
        with patch.object(t,'info',return_value=('ELF64','x86',None,[],[])):
            self.assertNotIn('APPIMAGE_EXTRACT_AND_RUN',t.command(fake)[1])

    def test_large_bundle_uses_one_mount_without_copy(self):
        app=self.home/'game'; app.mkdir(); stage=self.home/'stage'; stage.mkdir()
        exe=app/'play'; exe.write_text('#!/bin/sh\nexit 0\n'); exe.chmod(0o700)
        asset=app/'assets.pak'
        with asset.open('wb') as f: f.truncate(16*1024**3)
        t=n.Tree(stage,application=exe,bundle=n.bundle_path(app))
        original_open=Path.open
        def no_asset_reads(path,*args,**kwargs):
            if path==asset: raise AssertionError('large asset was read')
            return original_open(path,*args,**kwargs)
        with patch.object(Path,'open',no_asset_reads):
            t.portable_bundle(); t.scan(exe)
            before=t.fingerprint()
            self.assertEqual(t.mounts(),['--mount-bundle-ro',str(app)])
        self.assertFalse(list(stage.iterdir()))
        self.assertEqual(asset.stat().st_size,16*1024**3)
        with asset.open('r+b') as f: f.write(b'updated')
        t2=n.Tree(stage,application=exe,bundle=app); t2.portable_bundle(); t2.scan(exe)
        self.assertNotEqual(before,t2.fingerprint())

    def test_bundle_rejects_external_symlink_and_private_root(self):
        app=self.home/'game'; app.mkdir(); stage=self.home/'stage'; stage.mkdir()
        hidden=self.home/'.ssh'; hidden.mkdir(); (hidden/'key').write_text('private')
        for path in (self.home,hidden,Path('/usr')):
            with self.assertRaises(n.LaunchError): n.bundle_path(path)
        (app/'link').symlink_to(hidden/'key')
        with self.assertRaises(n.LaunchError): n.Tree(stage,application=app/'play',bundle=app).portable_bundle()

    @unittest.skipIf(os.getuid()==0,'normal-user frontend test')
    def test_frontend_delegates_to_existing_backend(self):
        os.environ.update(VEYKERN_DISPLAY='0',VEYKERN_NETWORK='0',VEYKERN_PERSIST='0',VEYKERN_PACKAGE_ASSETS='0',VEYKERN_CWD='0')
        def execute(argv,extra):
            self.assertEqual(extra,{})
            self.assertIn("/usr/local/bin/veykern-session",argv)
            self.assertEqual(argv[1],'run'); self.assertIn('--ephemeral',argv); self.assertNotIn('--network',argv)
            self.assertNotIn('--ram-mib',argv); self.assertNotIn('--cpus',argv)
            self.assertEqual(argv[-3:],['%s','a; $(id)',''])
            mount=argv[argv.index('--mount-ro')+1]; root=Path(mount.split(':',1)[0])
            self.assertEqual(mount.split(':',1)[1],n.CONTROL)
            self.assertIn('--mount-app-ro',argv)
            self.assertEqual(argv[argv.index('--mount-app-ro')+1],str(Path('/usr/bin/printf').resolve()))
            self.assertEqual([p.name for p in root.iterdir()],['launch.sh'])
            wrapper=(root/'launch.sh').read_text(); self.assertIn('exec ',wrapper)
            self.assertIn('"$@"',wrapper); self.assertNotIn('a; $(id)',wrapper)
            return 42
        with patch.object(n,'runtime_path',return_value='/usr/bin/false'),patch.object(n,'image_id',return_value='a'*64),patch.object(n,'supervise',side_effect=execute):
            self.assertEqual(n.launch('/usr/bin/veykern',['printf','%s','a; $(id)','']),42)
        self.assertFalse(list((self.home/'.veykern-stage').glob('launch-*')))

    def test_auto_bundle_detection_and_explicit_override(self):
        game=self.home/'Games'/'Title'; game.mkdir(parents=True)
        exe=game/'play'; exe.write_text('#!/bin/sh\nexit 0\n'); exe.chmod(0o700)
        self.assertEqual(n.detect_bundle(exe),game)
        cfg=n.settings(); self.assertEqual(n.selected_bundle(cfg,exe,exe),(game,True))
        cfg['auto_bundle']='0'; self.assertEqual(n.selected_bundle(cfg,exe,exe),(None,False))
        cfg['bundle']=str(game); self.assertEqual(n.selected_bundle(cfg,exe,exe),(game,False))
        unrelated=self.home/'documents'; unrelated.mkdir(); other=unrelated/'play'; other.write_text('x')
        self.assertIsNone(n.detect_bundle(other))
        steam=self.home/'.local/share/Steam/steamapps/common/OtherGame'; steam.mkdir(parents=True)
        app=steam/'game'; app.touch()
        self.assertEqual(n.detect_bundle(app),steam)

    def test_session_options_validation(self):
        for name,value in [('VEYKERN_GUEST_UID','1'),('VEYKERN_COW_MIB','15'),('VEYKERN_XDG_PORTALS','yes')]:
            with patch.dict(os.environ,{name:value}):
                with self.assertRaises(n.LaunchError): n.settings()
        with patch.dict(os.environ,{'VEYKERN_COW':'1','VEYKERN_AUTO_BUNDLE':'0'}):
            with self.assertRaises(n.LaunchError): n.launch('/usr/bin/veykern',['printf'],True)
        with patch.dict(os.environ,{'VEYKERN_SESSION_V2':'0','VEYKERN_GUEST_UID':'1000'}):
            with self.assertRaises(n.LaunchError): n.launch('/usr/bin/veykern',['printf'],True)

    @unittest.skipIf(os.getuid()==0,'normal-user frontend test')
    def test_microphone_gate_deferred_and_host_only(self):
        os.environ.update(VEYKERN_DISPLAY='1',VEYKERN_NETWORK='0',VEYKERN_AUDIO='0',VEYKERN_GPU='0',VEYKERN_CWD='0',VEYKERN_PERSIST='0',VEYKERN_PACKAGE_ASSETS='0',WAYLAND_DISPLAY='mock')
        def execute(argv,extra):
            self.assertIn('--microphone',argv)
            self.assertIn('--file-portal',argv)
            self.assertEqual(json.loads(extra['VEYKERN_HOST_MIC_GATE'])['mode'],'ask')
            self.assertNotIn('VEYKERN_HOST_MIC_GATE',' '.join(argv))
            self.assertNotIn('VEYKERN_HOST_PORTAL_POLICY',' '.join(argv))
            return 42
        with patch.object(n,'runtime_path',return_value='/usr/bin/false'),patch.object(n,'image_id',return_value='a'*64),patch.object(n,'supervise',side_effect=execute),patch.object(n,'prompt_permission',side_effect=AssertionError('premature permission prompt')):
            self.assertEqual(n.launch('/usr/bin/veykern',['printf','hello']),42)

    def test_mic_gate_denial_does_not_launch_recorder(self):
        data={'app':{'name':'Test'},'path':'/app','stable':'a'*64,'fingerprint':'b'*64,'mode':'ask'}
        with patch.dict(os.environ,{'VEYKERN_HOST_MIC_GATE':json.dumps(data)}),patch.object(n.Policy,'allow',return_value=False),patch.object(n.os,'execve',side_effect=AssertionError('recorded before permission')),patch.object(n.signal,'signal'),patch.object(n,'MIC_GATE_ACTIVE',False):
            self.assertEqual(n.mic_gate(),77)

    def test_graphical_cancel_requests_owned_backend_cleanup(self):
        import signal,sys,threading
        code="import os,pathlib,time; p=pathlib.Path(os.environ['VEYKERN_HOST_STOP_FILE']); end=time.monotonic()+5\nwhile not p.exists() and time.monotonic()<end: time.sleep(.025)\nraise SystemExit(128+int(p.read_text()) if p.exists() else 9)"
        timer=threading.Timer(.5,lambda:os.kill(os.getpid(),signal.SIGINT)); timer.start()
        try:
            self.assertEqual(n.supervise([sys.executable,'-c',code,'--display','wayland-vsock']),130)
        finally:
            timer.cancel(); timer.join()
        self.assertFalse(list((self.home/'.veykern-stage').glob('cancel-*')))

    def test_plan_no_side_effects(self):
        with contextlib.redirect_stdout(io.StringIO()) as out,patch.object(n,'prompt_permission',side_effect=AssertionError('unexpected prompt')):
            self.assertEqual(n.launch('/usr/bin/veykern',['printf','%s'],True),0)
        self.assertEqual(json.loads(out.getvalue())['permissions']['network'],'ask')
        self.assertFalse((self.home/'.config/veykern').exists())
        self.assertFalse((self.home/'.veykern-stage').exists())

if __name__=='__main__': unittest.main(verbosity=2)
