"""Package only reviewed files. Default to the source archive. Never upload or sign here."""
from pathlib import Path,PurePosixPath
import argparse,hashlib,json,os,re,subprocess,sys,tempfile,zipfile
from verify import verify

ROOT=Path(__file__).resolve().parents[1]
BASE='Soma-3.0.0-beta.1'
NATIVE=['Native/Soma.exe','Native/SomaAgent.exe']

def check_signed(thumbprint):
    if not re.fullmatch('[a-fA-F0-9]{40}',thumbprint):
        raise ValueError('Supply the SHA-1 thumbprint of the publisher certificate.')
    # The thumbprint selects the certificate. The executable signature uses SHA-256.
    ps=r"""
    $ErrorActionPreference='Stop'
    Import-Module "$PSHOME\Modules\Microsoft.PowerShell.Security\Microsoft.PowerShell.Security.psd1"
    foreach($binary in 'Native\Soma.exe','Native\SomaAgent.exe'){
      $s=Get-AuthenticodeSignature -LiteralPath $binary
      if($s.Status -ne 'Valid' -or $s.SignerCertificate.Thumbprint -ne $env:SOMA_PUBLISHER -or -not $s.TimeStamperCertificate){
        throw "Missing, invalid or unexpected publisher signature or timestamp on $binary"
      }
    }"""
    shell=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    result=subprocess.run([shell,'-NoProfile','-NonInteractive','-Command',ps],cwd=ROOT,
                          env=dict(os.environ,SOMA_PUBLISHER=thumbprint))
    if result.returncode:raise SystemExit('Windows signature verification failed. No signed archive was built.')

def read_file(name):
    relative=PurePosixPath(name)
    file=ROOT/relative
    if (relative.as_posix()!=name or '\\' in name or ':' in name or relative.is_absolute()
        or '..' in relative.parts or file.resolve(strict=True)!=file or not file.is_file()):
        raise ValueError('Unexpected release path: '+name)
    data=file.read_bytes()
    if name=='Agent/look/index.json':
        data=(json.dumps({'studio':json.loads(data)['studio']},sort_keys=True,indent=2)+'\n').encode()
    if name.endswith('.cmd'):
        data=data.replace(b'\r\n',b'\n').replace(b'\n',b'\r\n')
    if any(t in data.lower() for t in [b':\\users\\',b':/'+b'users/',b'/users/'+os.environ.get('USERNAME',' ').lower().encode()+b'/',
                                          b'-----begin '+b'private key-----']):
        raise ValueError('Remove local paths or private data from '+name)
    return data

def bundle(output,kind,thumbprint):
    source=(ROOT/'Setup/files.txt').read_text().splitlines()
    if not all(key in source for key in ('LICENSE','Notices/README.md','Native/entry.cpp','Setup/files.txt')):
        raise ValueError('Incomplete source manifest')
    if any(key.endswith(('.exe','.dll','.cso','.pdb')) for key in source):
        raise ValueError('Compiled components in source manifest')
    if kind!='source':
        source+=NATIVE+(ROOT/'Setup/scene.txt').read_text().splitlines()
    if len({key.casefold() for key in source})!=len(source):raise ValueError('Duplicate file')
    data={k:read_file(k) for k in sorted(source)}
    if kind=='windows-x64':
        check_signed(thumbprint)
        if not all(data[key]==read_file(key) for key in NATIVE):
            raise ValueError('Files changed during verification')
    entries={k:hashlib.sha256(b).hexdigest() for k,b in data.items()}
    data['SHA256.json']=(json.dumps(entries,indent=2,sort_keys=True)+'\n').encode()
    name=BASE+'-'+kind+'.zip'
    with tempfile.TemporaryDirectory(dir=output) as temp:
        archive=Path(temp)/name
        with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as z:
            for key,raw in sorted(data.items()):
                h=zipfile.ZipInfo(BASE+'/'+key,(2026,1,1,0,0,0))
                h.create_system=0
                h.external_attr=0x20
                z.writestr(h,raw,compress_type=zipfile.ZIP_DEFLATED,compresslevel=9)
        with zipfile.ZipFile(archive) as z:
            if z.testzip() is not None:raise RuntimeError('Archive checksum error')
            z.extractall(temp)
        verify(Path(temp)/BASE,strict=True)
        final=output/name
        if final.exists() and final.read_bytes()!=archive.read_bytes():
            raise FileExistsError('Use a new --out directory to keep the previous build.')
        if not final.exists():archive.replace(final)
    print('Verified',len(entries),'files in',name)
    return hashlib.sha256(final.read_bytes()).hexdigest()+'  '+name

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--windows-unsigned',action='store_true',help='Add an explicitly unsigned test archive.')
    mode.add_argument('--windows-signed',metavar='THUMBPRINT',help='Require a valid timestamp and this publisher on both native files.')
    parser.add_argument('--out',type=Path,default=ROOT/'Release')
    args=parser.parse_args()
    output=args.out.resolve()
    output.mkdir(parents=True,exist_ok=True)
    kinds=['source']
    if args.windows_unsigned or args.windows_signed:
        subprocess.run([sys.executable,'-B',ROOT/'Tests/register.py','--check'],cwd=ROOT,check=True)
        for name in NATIVE:
            cap=json.loads(subprocess.check_output([ROOT/name,'--capabilities']))
            if cap.get('renderer')!='Soma' or cap['version']!=BASE.split('-',1)[1] or cap['publisher']!='Neuronn':raise RuntimeError('Wrong executable version')
        kinds.append('windows-x64-unsigned' if args.windows_unsigned else 'windows-x64')
    checks=[bundle(output,kind,args.windows_signed) for kind in kinds]
    (output/'SHA256SUMS.txt').write_text('\n'.join(checks)+'\n',encoding='ascii',newline='\n')
    print('\n'.join(checks))

if __name__=='__main__':main()
