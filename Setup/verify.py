"""Check packaged file contents against the local manifest using only Python."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath

ROOT=Path(__file__).resolve().parents[1]

def verify(root,strict=False):
    root=root.resolve(strict=True)
    manifest=json.loads((root/'SHA256.json').read_text(encoding='utf8'))
    if not manifest:raise ValueError('The package manifest is empty.')
    for key,digest in manifest.items():
        file=root/PurePosixPath(key)
        if not file.resolve(strict=True).is_relative_to(root) or file.relative_to(root).as_posix()!=key:
            raise ValueError('Invalid file path in manifest')
        with file.open('rb') as stream:actual=hashlib.file_digest(stream,'sha256').hexdigest()
        if actual!=digest:raise ValueError('Modified file '+key)
    if strict:
        extra={p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()}-set(manifest)-{'SHA256.json'}
        if extra:raise ValueError('Extra files present: '+str(sorted(extra)[:5]))
    return len(manifest)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--strict',action='store_true',help='Reject extra files. Use immediately after extraction.')
    print('Verified',verify(ROOT,parser.parse_args().strict),'files.')
