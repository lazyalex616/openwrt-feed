"""Smoke test in a fresh official x86/64 guest. No persistent guest state."""
import contextlib, functools, http.server, os, re, shlex, socket, subprocess as sp, sys, tempfile, threading
from pathlib import Path as P
import pexpect
from build import packages, apk, ROOT

commands = {
    'curl': 'curl -V && curl -fsS https://downloads.openwrt.org/ -o /dev/null',
    'openssh': 'ssh -V && sshd -V && ssh-keygen -A && sshd -t',
    'fping': 'fping -v', 'iperf3': 'iperf3 -v', 'mtr': 'mtr --version',
    'tcpdump': 'tcpdump --version', 'vnstat2': 'vnstat --version && vnstati --version',
    'jq': 'jq --version', 'btop': 'btop --version', 'smartmontools': 'smartctl -V',
    'maofan': '/usr/libexec/maofan-stun -V',
}
pages = {'maofan':('dashboard','maofan/overview'), 'pushbot':('services/pushbot','pushbot'),
         'argon':('system/argon-config','argon-config')}
optional = {'openssh-server-pam','openssh-sftp-avahi-service','openssh-sk-helper','mtr-json','jq-full'}

def port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0))
        return s.getsockname()[1]

@contextlib.contextmanager
def boot():
    sshport = port()
    args = ['qemu-system-x86_64','-accel','kvm','-cpu','host','-m','512','-smp','2','-nographic','-no-reboot',
            '-drive','file=base.img,format=raw,if=virtio,snapshot=on','-nic','user,model=virtio-net-pci',
            '-nic',f'user,model=virtio-net-pci,net=10.0.3.0/24,hostfwd=tcp:127.0.0.1:{sshport}-:2222']
    if not os.access('/dev/kvm',os.W_OK):
        args = ['sudo','-n','setpriv','--reuid',str(os.getuid()),'--regid','kvm','--init-groups',*args]
    vm = pexpect.spawn(args[0],args[1:],encoding='utf-8',codec_errors='replace',timeout=160,echo=False)
    vm.delaybeforesend = 0.03
    try:
        vm.expect('Please press Enter')
        vm.sendline('')
        vm.expect(r'root@[^:]+:')
        vm.sendline('stty -echo; export PS1=""; echo READY$((20+7))')
        vm.expect('READY27')
        def shell(cmd,show=True):
            vm.sendline(f"( {cmd} ); echo __exit$?__")
            vm.expect(r'__exit(\d+)__')
            result = vm.before.replace('\r','').strip()
            if show:
                for line in result.splitlines():
                    if 'ERROR:' in line or 'WARNING:' in line or 'Upgrading ' in line:
                        print(line[-240:],flush=True)
                print(result[-1400:],flush=True)
            if vm.match.group(1)!='0': raise RuntimeError(cmd if show else 'guest command failed')
            return result
        shell('until ip route | grep -q default; do sleep 1; done; cat /etc/openwrt_release; apk --version; ip route')
        yield shell,sshport
    finally:
        vm.send('\x01x')
        vm.close(force=True)

@contextlib.contextmanager
def staging(tmp,group):
    root = tmp/'web'
    keys = tmp/'keys'
    root.mkdir(); keys.mkdir()
    key = tmp/'test.pem'
    sp.run(['openssl','genrsa','-out',key,'2048'],check=True)
    sp.run(['openssl','rsa','-in',key,'-pubout','-out',root/'test.pem'],check=True)
    import shutil
    for f in (P('out')/group).glob('*.apk'): shutil.copy(f,root)
    files = list(root.glob('*.apk'))
    assert files
    shutil.copy(root/'test.pem',keys)
    for file in files:
        sp.run([apk,'adbsign','--allow-untrusted','--reset-signatures','--sign-key',key,file],check=True)
        sp.run([apk,'verify','--keys-dir',keys,file],check=True)
    sp.run([apk,'mkndx','--keys-dir',keys,'--sign-key',key,'-o',root/'packages.adb',*files],check=True)
    with http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(http.server.SimpleHTTPRequestHandler,directory=root)) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try: yield 'http://10.0.3.2:'+str(server.server_port),'test.pem'
        finally: server.shutdown()

def login(shell,sshport,tmp):
    key = tmp/'id'
    sp.run(['ssh-keygen','-q','-t','ed25519','-N','','-f',key],check=True)
    pub = shlex.quote(key.with_suffix('.pub').read_text().strip())
    shell(f'mkdir -p /root/.ssh; chmod 700 /root/.ssh; echo {pub} > /root/.ssh/authorized_keys; chmod 600 /root/.ssh/authorized_keys')
    shell("uci set firewall.test=rule; uci set firewall.test.src=wan; uci set firewall.test.proto=tcp; uci set firewall.test.dest_port=2222; uci set firewall.test.target=ACCEPT; /etc/init.d/firewall reload")
    shell("echo 'Port 2222' >> /etc/ssh/sshd_config; /etc/init.d/sshd restart; sleep 3; netstat -lnt | grep ':2222 '")
    host = shell('cut -d " " -f1-2 /etc/ssh/ssh_host_ed25519_key.pub',False).splitlines()[-1]
    known = tmp/'known'
    known.write_text(f'[127.0.0.1]:{sshport} {host}\n')
    sp.run(['ssh','-F','/dev/null','-o','StrictHostKeyChecking=yes','-o',f'UserKnownHostsFile={known}',
            '-o','HostKeyAlgorithms=ssh-ed25519','-o','BatchMode=yes','-o','ConnectTimeout=10','-i',key,
            '-p',str(sshport),'root@127.0.0.1','id -u | grep -x 0 && ssh -V'],check=True)

def test(groups,remote=None):
    with tempfile.TemporaryDirectory() as d, contextlib.ExitStack() as stack:
        tmp = P(d)
        url,key = (remote,'openwrt-feed.pem') if remote else stack.enter_context(staging(tmp,groups[0]))
        shell,sshport = stack.enter_context(boot())
        shell('apk update')
        def names(group):
            return ['libcurl4' if p=='libcurl' else p for p in packages[group][2].split() if p not in optional]
        base = [p for g in groups if g not in pages for p in names(g)]
        baseline = [p for p in base if p!='smartmontools']
        for offset in range(0,len(baseline),6):
            shell('apk add '+' '.join(baseline[offset:offset+6]))
        if set(groups)&pages.keys(): shell('apk add luci curl')
        shell(f'wget -qO /etc/apk/keys/{key} {url}/{key}')
        if remote:
            import hashlib
            digest = hashlib.sha256((ROOT/key).read_bytes()).hexdigest()
            shell(f'echo "{digest}  /etc/apk/keys/{key}" | sha256sum -c -')
        shell(f'echo {url}/packages.adb > /etc/apk/repositories.d/personal.list; apk update')
        if baseline: shell('apk upgrade '+' '.join(baseline))
        def files(g,p):
            directory = P('previous') if remote else P('out')/g
            matched = list(directory.glob(p+'-[0-9]*.apk'))
            assert len(matched)==1, (g,p,matched)
            return matched[0]
        if 'smartmontools' in groups:
            # The SDK version currently ties the official version. Install the exact signed candidate.
            file = files('smartmontools','smartmontools').name
            shell(f'wget -qO /tmp/{file} {url}/{file} && apk add /tmp/{file}')
        for g in groups:
            if g in pages: shell('apk add '+' '.join(names(g)))
            for p in names(g):
                installed = shell('apk list --installed '+p)
                assert files(g,p).stem in installed,installed
            if g in commands:
                result = shell(commands[g])
                if g not in pages:
                    version = files(g,names(g)[0]).name[len(names(g)[0])+1:].rsplit('-r',1)[0]
                    assert version.replace('_p','p') in re.sub(r'\x1b\[[0-9;]*m','',result),result
            if g=='openssh': login(shell,sshport,tmp)
            if g=='maofan': assert files(g,'maofan-stun').name.split('-')[2] in result,result
        if set(groups)&pages.keys():
            shell('rm -f /tmp/luci-indexcache*; /etc/init.d/rpcd restart; /etc/init.d/uhttpd restart; sleep 3')
            shell("curl -fsS -c /tmp/jar -d 'luci_username=root&luci_password=' http://127.0.0.1/cgi-bin/luci/ -o /dev/null",False)
            for g in groups:
                if g not in pages: continue
                path,marker = pages[g]
                shell(f"curl -fsS -b /tmp/jar http://127.0.0.1/cgi-bin/luci/admin/{path} -o /tmp/view && grep -qi '{marker}' /tmp/view && ! grep -q 'luci_password' /tmp/view")
                print('LuCI OK',path)
        # Mutually exclusive package variants run after their standard counterparts.
        for group,standard,variant,command in [
            ('mtr','mtr-nojson','mtr-json','mtr --version'),
            ('jq','jq','jq-full',"jq -ne '\"test\"|test(\"^t\")' && jq --version"),
            ('openssh','openssh-server','openssh-server-pam','sshd -t && sshd -V')]:
            if group not in groups: continue
            if group=='openssh':
                shell('apk add openssh-sk-helper openssh-sftp-avahi-service')
                for pkg in ('openssh-sk-helper','openssh-sftp-avahi-service'):
                    assert files(group,pkg).stem in shell('apk list --installed '+pkg)
            shell(f'apk del {standard} && apk add {variant}')
            assert files(group,variant).stem in shell('apk list --installed '+variant)
            shell(command)

if __name__=='__main__': test(sys.argv[1:],os.getenv('FEED_URL'))
