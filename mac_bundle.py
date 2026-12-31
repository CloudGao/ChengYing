"""Inputs and native checks for the Apple Silicon application."""
from pathlib import Path
import plistlib
import subprocess
import sys

IDENTIFIER='local.chengying.player'
MINIMUM='14.4'
EXECUTABLE='ChengYing'
DOCUMENTS=['mp4','m4v','mov','mkv','avi','webm','mp3','m4a','flac','wav','aiff']
PLIST={
    'CFBundleDisplayName':'澄映',
    'CFBundleShortVersionString':'0.1.0',
    'CFBundleVersion':'1',
    'LSMinimumSystemVersion':MINIMUM,
    'NSHighResolutionCapable':True,
    'CFBundleDocumentTypes':[dict(CFBundleTypeName='Media',CFBundleTypeRole='Viewer',
                                  LSHandlerRank='Alternate',CFBundleTypeExtensions=DOCUMENTS)]
}


def resources(root):
    names=['README.md','cinema.json','detail.json','models.lock.json','docs/SDK.md',
           'docs/THEMES.md','docs/sdk-signatures.txt','docs/MACOS.md']
    names.extend(f'plugins/p{i}.json' for i in range(1,8))
    names.extend(f'sdk-examples/official-v1/p{i}.json' for i in range(1,8))
    for title in ('夜航','月白','赤陶'):
        names.extend((f'themes/{title}.json',f'themes/{title}示例.cytheme'))
    names.extend('sdk-examples/'+name for name in ('chenying.hpp','negative.cpp','negative.json',
                                                   'cooltone.cyp','typography.cyp'))
    for example in ('cooltone','typography'):
        names.extend(f'sdk-examples/{example}/{part}' for part in ('manifest.json','plugin.py','LICENSE.txt'))
    names.extend(['manual_models.txt','asr.lock.json'])
    for name in names:
        path=root/name
        if not path.is_file() or path.resolve()!=path:
            raise ValueError(f'Invalid build input: {name}')
        yield str(path),str(Path(name).parent)


def check_plist(data):
    expected=dict(PLIST,CFBundleIdentifier=IDENTIFIER,CFBundleExecutable=EXECUTABLE,CFBundlePackageType='APPL')
    for key,value in expected.items():
        if data.get(key)!=value: raise ValueError('Invalid Info.plist: '+key)
    if data.get('LSBackgroundOnly'): raise ValueError('Background-only application')


def dependencies(output):
    for line in output.splitlines()[1:]:
        item=line.strip().split(' (compatibility version')[0]
        if not item: continue
        if not item.startswith(('/usr/lib/','/System/Library/','@rpath/','@loader_path/','@executable_path/')):
            raise ValueError('External library reference: '+item)
        yield item


def check_bundle(app):
    contents=app.resolve(strict=True)/'Contents'
    check_plist(plistlib.loads((contents/'Info.plist').read_bytes()))
    for item in contents.rglob('*'):
        if item.is_symlink() and not item.resolve(strict=True).is_relative_to(contents):
            raise ValueError('External symlink: '+str(item))
    main=contents/'MacOS'/EXECUTABLE
    lib=contents/'Frameworks/libmpv.2.dylib'
    for path in (main,lib):
        subprocess.run(['lipo',path,'-verify_arch','arm64'],check=True)
        list(dependencies(subprocess.check_output(['otool','-L',path],text=True)))
    subprocess.run(['codesign','--verify','--deep','--strict',app],check=True)
    subprocess.run([main,'--verify-bundle'],check=True,timeout=900)
    print('Verified bundle',app)


if __name__=='__main__':
    if sys.platform!='darwin': raise SystemExit('Requires macOS')
    check_bundle(Path(sys.argv[1]))
