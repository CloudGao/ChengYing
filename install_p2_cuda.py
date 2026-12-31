"""Install the optional, pinned Windows CUDA translation runtime offline."""
import hashlib
from pathlib import Path
import sys
import tempfile
import zipfile

WHEEL='llama_cpp_python-0.3.4-cp311-cp311-win_amd64.whl'
URL='https://github.com/abetlen/llama-cpp-python/releases/download/v0.3.4-cu124/'+WHEEL
DIGEST='b12e3eb60d40aec3b178d8c7d4b3568294ad4e6d55c19ed0608b778e947a2a3b'


def install(wheel,root):
    destination=root/'p2-cuda'
    if destination.exists():
        raise FileExistsError(destination)
    with wheel.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=DIGEST:
            raise ValueError('Translation wheel checksum mismatch')
        with zipfile.ZipFile(f) as archive, tempfile.TemporaryDirectory(dir=root) as tmp:
            stage=Path(tmp)/'runtime'
            # The wheel also contains a second copy of the development DLLs.
            members=[name for name in archive.namelist()
                     if name.startswith('llama_cpp/') or '.dist-info/' in name]
            archive.extractall(stage,members=members)
            if not (stage/'llama_cpp'/'__init__.py').is_file():
                raise ValueError('Missing Python bindings')
            (stage/'wheel.sha256').write_text(DIGEST+'  '+WHEEL+'\n',encoding='ascii')
            stage.rename(destination)


if __name__=='__main__':
    if len(sys.argv)!=2:
        raise SystemExit('Pass the downloaded wheel as the only argument.\n'+URL)
    if sys.platform!='win32' or sys.maxsize<2**32:
        raise SystemExit('Windows x64 required')
    install(Path(sys.argv[1]),Path(__file__).resolve().parent)
