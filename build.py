"""Prepare an isolated official SDK and export only the requested APKs."""
import json, os, re, shutil, subprocess as sp, sys
from pathlib import Path as P

ROOT = P(__file__).resolve().parent
packages = json.loads((ROOT/'packages.json').read_text())
sdk = P('sdk').resolve()
apk = sdk/'staging_dir/host/bin/apk'

def run(*args, **kw):
    sp.run(args, check=True, cwd=sdk, **kw)

def recipe(name, version, digest):
    path = packages[name][1]
    folder = sdk/'feeds'/('' if path.startswith('base_root/') else 'packages')/path
    file = folder/'Makefile'
    text = file.read_text()
    fields = dict(PKG_VERSION=version.replace('p','_p'), PKG_RELEASE='1', PKG_HASH=digest)
    if name=='smartmontools':
        fields['PKG_SOURCE_URL'] = 'https://github.com/smartmontools/smartmontools/releases/download/RELEASE_'+version.replace('.','_')+'/ @SF/smartmontools'
    if name == 'openssh':
        fields['PKG_REALVERSION'] = version
        if version == '10.7p2':
            fields['PKG_BUILD_DIR'] = '$(BUILD_DIR)/$(if $(BUILD_VARIANT),$(PKG_NAME)-$(BUILD_VARIANT)/)openssh-10.7p1'
    for key, value in fields.items():
        text, n = re.subn('^'+key+r':=.*$', key+':='+value, text, flags=re.M)
        assert n == 1, key
    extra = {'mtr':'TARGET_CPPFLAGS += -D_XOPEN_SOURCE_EXTENDED=1',
             'vnstat2':'CONFIGURE_VARS += ac_cv_have_decl_gdImageStringFT=no',
             'tcpdump':'CONFIGURE_VARS += ac_cv_func_pcap_set_parser_debug=no ac_lbl_cv_pcap_debug_defined=no ac_lbl_cv_yydebug_defined=no ac_cv_func_pcap_set_optimizer_debug=no'}
    if name == 'tcpdump':
        for patch in ('001-remove_pcap_debug.patch','100-tcpdump_mini.patch'):
            (folder/'patches'/patch).unlink(missing_ok=True)
    if name in extra:
        text = text.replace('include $(INCLUDE_DIR)/package.mk','include $(INCLUDE_DIR)/package.mk\n'+extra[name])
    file.write_text(text)

def external_recipe(name, pkg, source, changed):
    dest = sdk/'package'/pkg
    shutil.copytree(source,dest,ignore=shutil.ignore_patterns('.git','.github'),dirs_exist_ok=True)
    recipe = dest/'Makefile'
    text = recipe.read_text()
    version = re.search(r'^PKG_VERSION:=(\S+)',text,re.M)[1]
    revision = int(re.search(r'^PKG_RELEASE:=(\d+)',text,re.M)[1])
    if name=='maofan' and version=='1.3.6':
        revision = max(4,revision)
    for old in P('previous').glob(f'{pkg}-{version}-r*.apk'):
        revision = max(revision,int(old.stem.rsplit('-r',1)[1])+int(changed))
    text = re.sub(r'^PKG_RELEASE:=\d+$',f'PKG_RELEASE:={revision}',text,flags=re.M)
    if pkg=='maofan-data' and '+ucode-mod-socket' not in text:
        text = text.replace('DEPENDS:=+ucode ','DEPENDS:=+ucode +ucode-mod-socket ')
    recipe.write_text(text)

def prepare(names, plan):
    targets = []
    config = ['CONFIG_ALL=n','CONFIG_ALL_KMODS=n','CONFIG_ALL_NONSHARED=n','CONFIG_AUTOREMOVE=n','CONFIG_LUCI_LANG_zh_Hans=y']
    for name in names:
        _, path, outputs, ver, sha = packages[name]
        if path:
            recipe(name, *plan.get(name,[ver,sha]))
            targets.append(name)
        else:
            for pkg in outputs.split():
                if pkg.startswith('luci-i18n-'):
                    continue
                src = P('luci-theme-maofan/packages')/pkg if name=='maofan' else P('pushbot' if name=='pushbot' else pkg)
                prev = P('previous')/(name+'.json')
                changed = prev.exists() and json.loads(prev.read_text())!=plan.get(name)
                external_recipe(name,pkg,src,changed)
        config.extend('CONFIG_PACKAGE_'+p+'=m' for p in outputs.split())
    if any(not packages[n][1] for n in names):
        targets += ['luci-base','curl','jq','coreutils','iputils-arping','wget-ssl','flock','ucode-mod-math','ucode-mod-socket','jsonfilter']
    run('./scripts/feeds','install',*targets)
    (sdk/'.config').write_text('\n'.join(config)+'\n')
    run('make','defconfig')

def build(name):
    _, path, outputs, *_ = packages[name]
    targets = [name] if path else [p for p in outputs.split() if not p.startswith('luci-i18n-')]
    for t in targets:
        run('make','-j'+os.getenv('JOBS','3'),f'package/{t}/compile','V=s')
    out = P('out')/name
    out.mkdir(parents=True,exist_ok=True)
    for p in outputs.split():
        actual = {'libcurl':'libcurl4'}.get(p,p)
        files = list((sdk/'bin/packages').glob(f'x86_64/*/{actual}-[0-9]*.apk'))
        assert len(files)==1, (p,files)
        version = files[0].stem[len(actual)+1:]
        assert re.fullmatch(r'\d[\w.]*-r\d+',version),version
        for old in P('previous').glob(actual+'-[0-9]*.apk'):
            before = old.stem[len(actual)+1:]
            assert sp.check_output([apk,'version','-t',version,before],text=True).strip()!='<',(actual,before,version)
        shutil.copy(files[0],out)
        print(files[0].name,flush=True)

if __name__=='__main__':
    names = sys.argv[2:]
    if sys.argv[1]=='prepare':
        prepare(names,json.loads(P('plan.json').read_text()) if P('plan.json').exists() else {})
    else:
        for name in names:
            build(name)
