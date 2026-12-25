"""Register Studio camera controls from the installed shader sources."""
from pathlib import Path
import argparse
import json
import os
import re
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from Agent.look import studio


def programs(scene):
    tokens = [s.split() for s in (scene/'main.scene').read_text(encoding='utf-8-sig').splitlines()
              if s.split()[:1] == ['program']]
    entries = {}
    for row in tokens:
        if (len(row) != 4 or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', row[2])
                or row[2] in entries or row[3] != 'GPU/'+row[2]+'.cso'):
            raise ValueError("Expected unique local GPU program declarations.")
        entries[row[2]] = studio.digest(scene/row[3])
    if not entries:
        raise ValueError("No shader programs found.")
    return entries


def build(check=False):
    index = HERE/"index.json"
    saved = json.loads(index.read_text(encoding="utf8")) if index.is_file() else {}
    new = {'studio':studio.registration()}
    if 'pelagic' in saved:
        # Preserve the existing profile. Never enroll shaders from scene folders.
        new['pelagic'] = saved['pelagic']
    if check:
        # A user's compiler can differ from the one used on the release machine.
        if saved.get('studio',{}).get('sources') != new['studio']['sources']:
            raise ValueError("Studio inputs changed. Register the current trusted build first.")
        registered = saved['studio'].get('original',{})
        if (registered.keys()!=studio.STAGES.keys()
                or any(not re.fullmatch('[0-9a-f]{64}', key) for key in registered.values())
                or saved['studio'].get('track') != 'camera'
                or saved['studio'].get('adjusted') != {}
                or saved['studio'].get('native_controls') is not True):
            raise ValueError("The installed Studio profile is incomplete.")
        for scene in (ROOT/'Scenes').glob('*/main.scene'):
            entries = programs(scene.parent)
            if entries.keys()==studio.STAGES.keys() and entries not in (registered,new['studio']['original']):
                raise ValueError(f"Rebuild the Studio scene in {scene.parent.name}.")
    elif new != saved:
        with tempfile.NamedTemporaryFile('w', dir=HERE, delete=False, encoding='utf8', newline='\n') as handle:
            tmp = Path(handle.name)
            json.dump(new,handle,sort_keys=True,indent=2)
            handle.write('\n')
        try:
            os.replace(tmp,index)
        finally:
            tmp.unlink(missing_ok=True)
    print("Verified" if check else "Registered",len(new['studio']['original']),"Studio shaders.")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--check', action='store_true', help='Check the registered inputs and supplied scenes without changing them.')
    build(cli.parse_args().check)


if __name__ == '__main__':
    main()
