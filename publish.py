"""Import tested families and commit a single consistent signed index."""
import json, os, re, shutil, subprocess as sp, tempfile
from pathlib import Path as P
from build import apk, packages

feed = P('previous')
groups = P('incoming')
secret = os.environ.pop('APK_SIGNING_KEY')
with tempfile.TemporaryDirectory(dir='/dev/shm') as d:
    key = P(d)/'key'
    key.write_text(secret.strip()+'\n')
    key.chmod(0o600)
    keys = P(d)/'public'
    keys.mkdir()
    pub = P('openwrt-feed.pem')
    assert sp.check_output(['openssl','pkey','-in',key,'-pubout'])==pub.read_bytes()
    shutil.copy(pub,keys)
    shutil.copy(pub,feed)
    def sign(*args): sp.run([apk,*args,'--sign-key',key],check=True)
    def verify(*files): sp.run([apk,'verify','--keys-dir',keys,*files],check=True)
    if (feed/'packages.adb').exists(): verify(feed/'packages.adb',*feed.glob('*.apk'))
    for group in groups.glob('tested-*'):
        name = group.name[7:]
        expected = {'libcurl4' if p=='libcurl' else p for p in packages[name][2].split()}
        files = list(group.glob('*.apk'))
        assert len(files)==len(expected)
        current = []
        for file in files:
            pkg,ver = re.fullmatch(r'([a-z0-9+-]+?)-(\d[\w.]*-r\d+)\.apk',file.name).groups()
            expected.remove(pkg)
            for old in feed.glob(pkg+'-[0-9]*.apk'):
                oldver = old.name[len(pkg)+1:-4]
                cmp = sp.check_output([apk,'version','-t',ver,oldver],text=True).strip()
                if cmp=='<': raise ValueError(f'{pkg}: downgrade {oldver} to {ver}')
                if cmp=='=': current.append(file.name)
        for file in files:
            if file.name in current: continue
            sign('adbsign','--allow-untrusted','--reset-signatures',file)
            verify(file)
            pkg = re.split(r'-\d',file.name,maxsplit=1)[0]
            for old in feed.glob(pkg+'-[0-9]*.apk'): old.unlink()
            shutil.copy(file,feed)
        plan = json.loads((group/'plan.json').read_text())[name]
        (feed/(name+'.json')).write_text(json.dumps(plan)+'\n')
        if (group/'source.tar.gz').exists():
            shutil.copy(group/'source.tar.gz',feed/(name+'.tar.gz'))
    files = list(feed.glob('*.apk'))
    assert files
    sign('mkndx','--keys-dir',keys,'-o',feed/'packages.adb',*files)
    verify(feed/'packages.adb',*files)
