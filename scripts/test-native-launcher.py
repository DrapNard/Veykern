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
        shutil.rmtree(app)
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
        shutil.rmtree(app)
        self.assertEqual(subprocess.run(cmd,env={**n.host_env(),**env}).returncode,42)

    def test_script_and_appimage(self):
        app=self.home/'program'; app.mkdir(); stage=self.home/'stage'; stage.mkdir()
        exe=app/'script'; exe.write_text('#!/bin/sh\nexit 42\n'); exe.chmod(0o700)
        t=n.Tree(stage,application=exe); t.scan(exe)
        self.assertEqual(t.command(exe)[0][0],'/bin/sh')
        # AppImage classification: mock ELF metadata, no runtime invoked on host.
        fake=app/'test.AppImage'; fake.write_bytes(b'\x7fELF'+b'\x00'*4+b'AI\x02')
        with patch.object(t,'info',return_value=('ELF64','x86',None,[],[])):
            self.assertEqual(t.command(fake)[1]['APPIMAGE_EXTRACT_AND_RUN'],'1')

    @unittest.skipIf(os.getuid()==0,'normal-user frontend test')
    def test_frontend_delegates_to_existing_backend(self):
        os.environ.update(VEYKERN_DISPLAY='0',VEYKERN_NETWORK='0',VEYKERN_PERSIST='0',VEYKERN_PACKAGE_ASSETS='0',VEYKERN_CWD='0')
        def execute(argv):
            self.assertEqual(argv[1],'run'); self.assertIn('--ephemeral',argv); self.assertNotIn('--network',argv)
            self.assertNotIn('--ram-mib',argv); self.assertNotIn('--cpus',argv)
            self.assertEqual(argv[-3:],['%s','a; $(id)',''])
            mount=argv[argv.index('--mount-ro')+1]; root=Path(mount.split(':',1)[0])
            wrapper=(root/'launch.sh').read_text(); self.assertIn('exec ',wrapper)
            self.assertIn('"$@"',wrapper); self.assertNotIn('a; $(id)',wrapper)
            return 42
        with patch.object(n,'runtime_path',return_value='/usr/bin/false'),patch.object(n,'image_id',return_value='a'*64),patch.object(n,'supervise',side_effect=execute):
            self.assertEqual(n.launch('/usr/bin/veykern',['printf','%s','a; $(id)','']),42)
        self.assertFalse(list((self.home/'.veykern-stage').glob('launch-*')))

    def test_plan_no_side_effects(self):
        with contextlib.redirect_stdout(io.StringIO()) as out,patch.object(n,'prompt_permission',side_effect=AssertionError('unexpected prompt')):
            self.assertEqual(n.launch('/usr/bin/veykern',['printf','%s'],True),0)
        self.assertEqual(json.loads(out.getvalue())['permissions']['network'],'ask')
        self.assertFalse((self.home/'.config/veykern').exists())
        self.assertFalse((self.home/'.veykern-stage').exists())

if __name__=='__main__': unittest.main(verbosity=2)
