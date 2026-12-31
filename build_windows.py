"""Build a local Windows portable tree and store-only ZIP64."""
from pathlib import Path
import shutil,sys,zipfile,hashlib
root=Path('dist/LAN/ChengYing' if '--lan' in sys.argv else 'dist/ChengYing')
def excluded(p):
    return p.suffix.lower() in {'.pt','.pth','.onnx','.bin','.gguf','.safetensors','.ckpt','.tflite','.pb','.ort','.npz','.npy','.weights','.glsl'} and p.name!='distutils-precedence.pth'
if root.exists() and any(p.is_file() and (excluded(p) or 'models' in p.relative_to(root).parts) for p in root.rglob('*')):
    raise SystemExit('Windows output contains old weights. Use an empty staging directory.')
root.mkdir(parents=True,exist_ok=True)
assert hashlib.sha256(Path('embed.zip').read_bytes()).hexdigest()=='009d6bf7e3b2ddca3d784fa09f90fe54336d5b60f0e0f305c37f400bf83cfd3b'
with zipfile.ZipFile('embed.zip') as archive:
    archive.extractall(root)
(root/'python311._pth').write_text('python311.zip\n.\nLib/site-packages\nimport site\n')
def update(src,dst):
    if not dst.exists() or src.stat().st_mtime>dst.stat().st_mtime:
        dst.parent.mkdir(exist_ok=True,parents=True)
        shutil.copy2(src,dst)
for base,dest in [(Path(sys.prefix)/'Lib/site-packages',root/'Lib/site-packages')]:
    for p in base.rglob('*'):
        if p.is_file() and not excluded(p) and '__pycache__' not in p.parts:
            update(p,dest/p.relative_to(base))
if '--p2-cuda' in sys.argv:
    from install_p2_cuda import WHEEL,install
    install(Path('build/llama-gpu-wheel')/WHEEL,root)
for path in Path('sdk-examples').rglob('*'):
    if path.is_file() and path.suffix in ('.json','.py','.cyp','.hpp','.cpp','.txt','.md') and '__pycache__' not in path.parts:
        update(path,root/path)
for folder in ('themes','plugins'):
    for path in Path(folder).glob('*.json'): update(path,root/path)
for path in Path('themes').glob('*.cytheme'): update(path,root/path)

for name in 'docs/SDK.md docs/THEMES.md docs/MACOS.md docs/sdk-signatures.txt models.lock.json process_launch.py assets.py storage.py surface.py extension.py extension_host.py plugin_ipc.py speech.py read_ahead.py segments.py policy.py install_p2_cuda.py player.py player_widgets.py settings_dialogs.py model_center.py face_preview.py face_expression.py face_parts.py face_generator.py face_lock.py docs/FACE.md compare.py graph.py general_models.py general_inference.py general.lock.json motion_align.py region_track.py cuda_output.py worker.py translation_service.py vault.py services_ui.py captions.py sdk.py theme_pack.py net.py libmpv-2.dll cinema.json detail.json Install.ps1 manual_models.txt README.md LICENSE THIRD_PARTY.md'.split():
    update(Path(name),root/name)
from windows_app import build
for name in ('media_ui.py','media_art.py','media_catalog.py','media_metadata.py','media_details.py','media_associations.py','media_library.py','media_web.py','docs/LAN_MEDIA.md'):
    update(Path(name),root/name)
for name in ('asr.lock.json','install_asr.py','asr_engines.py','docs/ASR.md'):
    update(Path(name),root/name)
build(root)
if any(excluded(p) for p in root.rglob('*') if p.is_file()):
    raise SystemExit('Unexpected model in Windows package')
(root/'Start.cmd').unlink(missing_ok=True)
if '--zip' in sys.argv:
    with zipfile.ZipFile(root.with_suffix('.zip'),'w',allowZip64=True) as z:
        for p in root.rglob('*'):
            if p.is_file() and not excluded(p) and '__pycache__' not in p.parts:
                z.write(p,p.relative_to(root.parent))
