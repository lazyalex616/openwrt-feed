"""Resolve stable releases or exact Git commits. Run independently per family."""
import hashlib, json, os, re, subprocess as sp, sys, tarfile, tempfile
from pathlib import Path as P
from build import packages

def output(*cmd):
    return sp.check_output(cmd,text=True).strip()

def api(path):
    return json.loads(output('gh','api','repos/'+path))

def latest(name):
    repo,path,_,old,sha = packages[name]
    if not path:
        rev = api(repo+'/commits/HEAD')['sha']
        other = api('jerrykuku/luci-app-argon-config/commits/HEAD')['sha'] if name=='argon' else ''
        return [rev,other]
    if name in ('curl','iperf3','fping','vnstat2','jq'):
        release = api(repo+'/releases/latest')
        ver = re.sub(r'^(curl-|jq-|v)','',release['tag_name']).replace('_','.')
        assert re.fullmatch(r'\d+(?:\.\d+)+',ver), ver
        file = filename(name,ver)
        asset = next(a for a in release['assets'] if a['name']==file)
        digest = asset['digest'].removeprefix('sha256:')
        assert re.fullmatch('[0-9a-f]{64}',digest)
        return [ver,digest]
    pattern = {'openssh':r'V_(\d+)_(\d+)_P(\d+)', 'smartmontools':r'RELEASE_(\d+)_(\d+)',
               'tcpdump':r'tcpdump-(\d+)\.(\d+)\.(\d+)'}.get(name,r'v(\d+)\.(\d+)(?:\.(\d+))?')
    tags = output('git','ls-remote','--tags','--refs',f'https://github.com/{repo}.git')
    nums,tag = max((tuple(int(x) for x in m.groups() if x),m[0]) for t in tags.splitlines()
                   if (m:=re.fullmatch(pattern,t.split('/')[-1])))
    ver = '.'.join(map(str,nums)) if name!='openssh' else '%s.%sp%s'%nums
    if ver==old: return [ver,sha]
    if name=='smartmontools':
        release = api(repo+'/releases/tags/'+tag)
        asset = next(a for a in release['assets'] if a['name']==filename(name,ver))
        if asset.get('digest'):
            digest = asset['digest'].removeprefix('sha256:')
            assert re.fullmatch('[0-9a-f]{64}',digest)
            return [ver,digest]
    url = f'https://codeload.github.com/{repo}/tar.gz/{tag}'
    with tempfile.TemporaryDirectory() as tmp:
        src = P(tmp)/'src'
        download(url,src)
        if name in ('openssh','tcpdump','smartmontools'):
            base = {'openssh':'https://cdn.openbsd.org/pub/OpenBSD/OpenSSH/portable/',
                    'tcpdump':'https://www.tcpdump.org/release/',
                    'smartmontools':'https://downloads.sourceforge.net/project/smartmontools/smartmontools/'+ver+'/'}[name]
            dist = P(tmp)/'dist'
            download(base+filename(name,ver),dist)
            def sources(f):
                with tarfile.open(f) as tar:
                    return {m.name.split('/',1)[1]:hashlib.sha256(tar.extractfile(m).read()).digest()
                            for m in tar if m.isfile() and m.name.endswith(('.c','.cpp','.h','.cc','.sh','.ac','.am','.in'))}
            a,b = sources(src),sources(dist)
            if name=='tcpdump':
                # Upstream omits these CI helpers and generates the autoconf template.
                for f in ('build_common.sh','update-test.sh','build_matrix.sh','build.sh','.ci-coverity-scan-build.sh'):
                    if f not in b: a.pop(f,None)
                if 'config.h.in' not in a: b.pop('config.h.in',None)
            assert len(a)>20 and a==b, 'Review release/tag differences before pinning the archive'
            src = dist
        return [ver,hashlib.sha256(src.read_bytes()).hexdigest()]

def filename(name,ver):
    return {'iperf3':'iperf','vnstat2':'vnstat'}.get(name,name)+'-'+ver+('.tar.xz' if name=='curl' else '.tar.gz')

def download(url,dest):
    sp.run(['curl','-fsSL','--retry','4',url,'-o',dest],check=True)

def checkout(repo,rev,folder):
    assert re.fullmatch('[0-9a-f]{40}',rev)
    sp.run(['git','init','-q',folder],check=True)
    def git(*args): return output('git','-C',folder,*args)
    git('fetch','--depth=1',f'https://github.com/{repo}.git',rev)
    git('checkout','--detach',rev)
    assert git('rev-parse','HEAD')==rev
    return git

def external(name,rev,other):
    repo = packages[name][0]
    if name=='maofan':
        folder = 'luci-theme-maofan'
        git = checkout(repo,rev,folder)
        base = packages[name][3]
        fork = 'https://github.com/lazyalex616/luci-theme-maofan.git'
        heads = (P(__file__).parent/'maofan.txt').read_text().split()
        git('fetch',fork,base,*heads)
        git('checkout','--detach',base)
        git('-c','user.name=Builder','-c','user.email=build@example.org','merge','--no-commit',*heads)
        assert git('write-tree')=='7cf3a8c430de844257141b161df72373406a9ba5'
        if base!=rev:
            git('-c','user.name=Builder','-c','user.email=build@example.org','commit','-m','Integration')
            git('fetch','--unshallow',f'https://github.com/{repo}.git',rev)
            git('-c','user.name=Builder','-c','user.email=build@example.org','merge','--no-commit',rev)
    elif name=='argon':
        checkout(repo,rev,'luci-theme-argon')
        checkout('jerrykuku/luci-app-argon-config',other,'luci-app-argon-config')
    else: checkout(repo,rev,'pushbot')

if __name__=='__main__':
    name = sys.argv[1]
    value = latest(name)
    print(name,value)
    if packages[name][1]:
        assert value[0]!=packages[name][3] or value[1]==packages[name][4], 'Pinned source changed'
    previous = P('previous')/(name+'.json')
    changed = not previous.exists() or json.loads(previous.read_text())!=value or os.getenv('FORCE')==name
    with open(os.environ['GITHUB_OUTPUT'],'a') as f: print('changed='+str(changed).lower(),file=f)
    P('plan.json').write_text(json.dumps({name:value}))
    if changed and not packages[name][1]: external(name,*value)
