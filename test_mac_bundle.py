"""Cross-platform checks only. Native acceptance must run the mounted DMG."""
import ctypes.util
from pathlib import Path
import plistlib
import sys
import types

import pytest

import assets
import mac_bundle as bundle
import mac_entry
import mac_wheels


def metadata():
    result=dict(bundle.PLIST,CFBundleIdentifier=bundle.IDENTIFIER,
                CFBundleExecutable='ChengYing',CFBundlePackageType='APPL')
    return plistlib.loads(plistlib.dumps(result))


def test_metadata_roundtrip():
    data=metadata()
    bundle.check_plist(data)
    assert data['LSMinimumSystemVersion']=='14.4'
    assert 'mkv' in data['CFBundleDocumentTypes'][0]['CFBundleTypeExtensions']


@pytest.mark.parametrize('key,value',[('CFBundleExecutable','other'),('LSBackgroundOnly',True),
                                      ('CFBundleIdentifier','foreign'),('NSHighResolutionCapable',False),
                                      ('CFBundleDocumentTypes',[])])
def test_bad_plist(key,value):
    data=metadata()
    data[key]=value
    with pytest.raises(ValueError): bundle.check_plist(data)


def test_build_inputs(tmp_path):
    root=Path(__file__).resolve().parent
    data={Path(src).relative_to(root).as_posix():dst for src,dst in bundle.resources(root)}
    assert data['manual_models.txt']==data['asr.lock.json']=='.'
    assert not any(name.startswith('models/') for name in data)
    assert data['themes/夜航示例.cytheme']=='themes'
    assert data['plugins/p7.json']=='plugins'
    assert data['sdk-examples/typography.cyp']=='sdk-examples'
    assert not any('test.ini' in src or '.part' in src for src in data)
    with pytest.raises(ValueError): list(bundle.resources(tmp_path))


@pytest.mark.parametrize('bad',['/opt/homebrew/lib/libmpv.2.dylib','/usr/local/lib/X','/Users/builder/tmp.dylib'])
def test_nonportable_dependency(bad):
    output='app:\n\t@rpath/libmpv.2.dylib (compatibility version 2.0.0, current version 2.1.0)\n'
    assert list(bundle.dependencies(output))==['@rpath/libmpv.2.dylib']
    with pytest.raises(ValueError): list(bundle.dependencies(output+'\t'+bad))


def test_missing_library_never_falls_back(tmp_path):
    with pytest.raises(RuntimeError): mac_entry.load_mpv(tmp_path)


def test_scoped_lookup(tmp_path,monkeypatch):
    import builtins
    real_import=builtins.__import__
    real_lookup=ctypes.util.find_library
    library=tmp_path/'libmpv.2.dylib'
    library.touch()
    def probe(name,*args,**kwargs):
        if name=='mpv':
            assert ctypes.util.find_library('mpv')==str(library)
            assert ctypes.util.find_library('c')==real_lookup('c')
            raise ImportError('test loader failure')
        return real_import(name,*args,**kwargs)
    monkeypatch.setattr(builtins,'__import__',probe)
    with pytest.raises(ImportError): mac_entry.load_mpv(tmp_path)
    assert ctypes.util.find_library is real_lookup


@pytest.mark.parametrize('mode',['worker','speech'])
def test_frozen_child_before_gui(monkeypatch,mode):
    calls=[]
    child=types.ModuleType(mode)
    child.main=lambda:calls.append(mode)
    monkeypatch.setitem(sys.modules,mode,child)
    monkeypatch.setattr(sys,'argv',['ChengYing','--'+mode])
    monkeypatch.setattr(sys,'frozen',True,raising=False)
    monkeypatch.setattr(mac_entry,'load_mpv',lambda *_:pytest.fail('GUI initialized in worker'))
    assert mac_entry.run()==0 and calls==[mode]


def test_wheel_floor_and_digest():
    def wheel(target):
        return dict(filename=f'example-1-cp311-cp311-macosx_{target}_0_arm64.whl',
                    digests={'sha256':'ok'},yanked=False)
    assert mac_wheels.matching('example',{'ok'},[wheel(15),wheel(14)])==wheel(14)['filename']
    for entries in ([wheel(15)],[dict(wheel(14),yanked=True)],[dict(wheel(14),digests={'sha256':'other'})]):
        with pytest.raises(ValueError): mac_wheels.matching('example',{'ok'},entries)


@pytest.mark.parametrize('supported,force_cpu,fail,expected',[
    (True,False,False,[-1]),(True,True,False,[0]),
    (False,False,False,[0]),(True,False,True,[-1,0])])
@pytest.mark.parametrize('platform',['darwin','win32','linux'])
def test_translation_offload(monkeypatch,supported,force_cpu,fail,expected,platform):
    from captions import local_translator
    calls=[]
    def create(**options):
        layers=options['n_gpu_layers']
        calls.append(layers)
        if fail and layers: raise RuntimeError('Metal unavailable')
        return options
    backend=types.SimpleNamespace(Llama=create,llama_supports_gpu_offload=lambda:supported)
    monkeypatch.setitem(sys.modules,'llama_cpp',backend)
    monkeypatch.setattr(sys,'platform',platform)
    monkeypatch.setenv('CHENGYING_TRANSLATION_GPU','0' if platform=='darwin' else '1')
    monkeypatch.setenv('CHENGYING_TRANSLATION_CPU','1' if force_cpu else '0')
    model=local_translator('fixture.gguf')
    assert calls==expected and model['model_path']=='fixture.gguf'


def test_p2_cuda_install(tmp_path,monkeypatch):
    import hashlib,zipfile,install_p2_cuda as installer
    path=tmp_path/'fixture.whl'
    with zipfile.ZipFile(path,'w') as archive:
        archive.writestr('llama_cpp/__init__.py','')
        archive.writestr('bin/ignored.dll','unused')
        archive.writestr('test.dist-info/LICENSE','fixture')
    with pytest.raises(ValueError): installer.install(path,tmp_path)
    root=tmp_path/'p2-cuda'
    assert not root.exists()
    monkeypatch.setattr(installer,'DIGEST',hashlib.sha256(path.read_bytes()).hexdigest())
    installer.install(path,tmp_path)
    assert (root/'llama_cpp/__init__.py').is_file()
    assert (root/'test.dist-info/LICENSE').is_file()
    assert not (root/'bin').exists()
    with pytest.raises(FileExistsError): installer.install(path,tmp_path)
