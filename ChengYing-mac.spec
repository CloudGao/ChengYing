# PyInstaller spec, run only via package-mac.sh on Apple Silicon.
import os
from pathlib import Path
import sys
from PyInstaller.utils.hooks import collect_all
root=Path(SPECPATH).resolve()
sys.path.insert(0,str(root))
from mac_bundle import resources,IDENTIFIER,PLIST

data=list(resources(root))+[(str(root/'general.lock.json'),'.')]
binaries=[(os.environ['CHENGYING_LIBMPV'],'.')]
hidden=['worker','speech','extension_host','plugin_ipc','mac_smoke']
for package in ('faster_whisper','llama_cpp','ctranslate2'):
    files,libs,imports=collect_all(package,include_py_files=False)
    data.extend(files)
    binaries.extend(libs)
    hidden.extend(imports)

a=Analysis([str(root/'mac_entry.py')],pathex=[str(root)],binaries=binaries,
           datas=data,hiddenimports=hidden,excludes=['pytest','tkinter'])
a.datas=[entry for entry in a.datas if not entry[0].lower().endswith('.onnx')]
pyz=PYZ(a.pure)
exe=EXE(pyz,a.scripts,[],exclude_binaries=True,name='ChengYing',console=False,
        strip=False,upx=False,argv_emulation=False,target_arch='arm64',
        codesign_identity=os.environ.get('CHENGYING_SIGN_IDENTITY') or None)
coll=COLLECT(exe,a.binaries,a.datas,strip=False,upx=False,name='ChengYing')
app=BUNDLE(coll,name='ChengYing.app',bundle_identifier=IDENTIFIER,info_plist=PLIST)
