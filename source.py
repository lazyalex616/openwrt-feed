"""Ship corresponding sources, recipe and notices next to the binaries."""
import json, sys, tarfile
from pathlib import Path as P
from build import packages, sdk, ROOT
from discover import filename

name = sys.argv[1]
repo,path,outputs,*_ = packages[name]
ver = json.loads(P('plan.json').read_text())[name][0]
with tarfile.open(P('out')/name/'source.tar.gz','w:gz') as tar:
    tar.add('plan.json')
    for f in ('build.py','packages.json','sdk.sh','discover.py','maofan.txt'):
        tar.add(ROOT/f,arcname=f)
    if path:
        tar.add(sdk/'dl'/filename(name,ver),arcname=filename(name,ver))
        tar.add(sdk/'feeds'/('' if path.startswith('base_root/') else 'packages')/path,arcname='recipe')
        tar.add(sdk/'COPYING',arcname='COPYING.OpenWrt')
    else:
        for pkg in outputs.split():
            if not pkg.startswith('luci-i18n-'):
                tar.add(sdk/'package'/pkg/'Makefile',arcname='recipes/'+pkg+'/Makefile')
        for tree in {'maofan':['luci-theme-maofan'],'pushbot':['pushbot'],'argon':['luci-theme-argon','luci-app-argon-config']}[name]:
            tar.add(P(tree).resolve(),arcname=tree,filter=lambda f: None if '.git' in P(f.name).parts else f)
