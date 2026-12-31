"""Run from a clean source checkout on Windows x64."""
from pathlib import Path
import os, subprocess, zipfile
import windows_app

out = Path('dist')
out.mkdir(exist_ok=True)
windows_app.build(out)
with zipfile.ZipFile(out/'payload.zip','w',zipfile.ZIP_DEFLATED) as z:
    z.write(out/'澄映.exe','澄映.exe')
    for mask in ['*.py','*.json','*.txt','LICENSE','THIRD_PARTY.md','README.md','themes/*.json','themes/*.cytheme','plugins/*.json','docs/*.md','face_assets/*.txt']:
        for p in sorted(Path('.').glob(mask)):
            if not p.name.startswith('test_'):
                z.write(p)
compiler=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
subprocess.run([compiler,'/nologo','/platform:x64','/optimize+','/target:exe',
    '/r:System.IO.Compression.dll','/r:System.IO.Compression.FileSystem.dll',
    '/resource:dist/payload.zip,payload','/win32icon:dist/ChengYing.ico',
    '/out:dist/ChengYing-Windows-x64-Setup.exe','Setup.cs'],check=True)
