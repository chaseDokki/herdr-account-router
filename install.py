#!/usr/bin/env python3
"""Install a Herdr mod and a separate layout. Never edit the original layout."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

MOD = 'account-router'
FILES = ('main.js','logic.js','mod.json','monitor.py','router.py')
SOURCE = Path(__file__).resolve().parent / MOD


def walk(obj):
    yield obj
    for child in obj.get('children', []):
        yield from walk(child)


def layout_copy(data):
    layout = json.loads(data)
    if any(n.get('id')==MOD for n in walk(layout)):
        raise ValueError('Already contains the Router. Pass --base with the original layout.')
    sidebar = next((n for n in walk(layout) if n.get('id')=='sidebar' and n.get('type')=='column'),None)
    if not sidebar:
        raise ValueError('No sidebar column in this layout. Choose a different --base or use --mod-only.')
    children = sidebar.setdefault('children',[])
    pos = next((i for i,v in enumerate(children) if v.get('id')=='sidebar-footer'),len(children))
    children.insert(pos,dict(id=MOD,type='block',content=dict(mod=MOD,props={'dock':True}),size=dict(px=44)))
    return json.dumps(layout,ensure_ascii=False,indent=2)+'\n'


def install(home, base, mod_only=False):
    layouts = home/'layouts'
    mods = home/'mods'
    target = mods/MOD
    if not mods.is_dir():
        raise ValueError('Open Herdr Desktop once to create its mods directory.')
    dest = None
    if not mod_only:
        if not base:
            base = json.loads((home/'shared.json').read_text()).get('layout') or 'main'
        if not re.fullmatch(r'[a-zA-Z0-9_-]+',base):
            raise ValueError('Invalid layout name.')
        copy = layout_copy((layouts/(base+'.json')).read_text())
        dest = layouts/(base+'-router.json')
        if dest.is_symlink() or (dest.exists() and dest.read_text()!=copy):
            raise ValueError('Layout already exists and differs. Keeping it unchanged.')
    if target.is_symlink() or (target.exists() and not all(
            (target/name).is_file() and not (target/name).is_symlink() and
            (target/name).read_bytes().rstrip(b'\n')==(SOURCE/name).read_bytes().rstrip(b'\n') for name in FILES)):
        raise ValueError('Mod already exists and differs. Back up your copy before updating.')
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=mods,prefix='.router-') as temp:
            staged = Path(temp)/MOD
            staged.mkdir()
            for name in FILES:
                shutil.copyfile(SOURCE/name,staged/name)
            if target.exists() or target.is_symlink():
                raise ValueError('A mod appeared during install. Keeping it unchanged.')
            staged.rename(target)
    if dest and not dest.exists():
        with dest.open('x') as f:
            f.write(copy)
    return dest.stem if dest else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base',help='layout to copy (default: current)')
    parser.add_argument('--mod-only',action='store_true',help='install the palette command without a new layout')
    args = parser.parse_args()
    os.umask(0o077)
    home = Path(os.environ.get('HERDR_APP_HOME') or Path.home()/'.config/herdr-app').expanduser()
    subprocess.run(['herdr-app','check',str(SOURCE)],check=True)
    name = install(home,args.base,args.mod_only)
    print('Installed. Open Account Router from the command palette.')
    if name:
        print('To use the sidebar: herdr-app do layout.switch --name '+name)


if __name__=='__main__':
    try:
        main()
    except (ValueError,OSError,subprocess.CalledProcessError) as err:
        raise SystemExit(str(err))
