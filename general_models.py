"""Pinned local general-purpose weights, shared by source and Windows portable."""
import hashlib
import json
from pathlib import Path
from functools import lru_cache

BASE=Path(__file__).resolve().parent
from assets import MANUAL,USER_MODELS
ROOT=(USER_MODELS if MANUAL else (BASE.parent if BASE.name=='ChengYing' else BASE/'dist')/'Models')/'general'
LOCK=json.loads((BASE/'general.lock.json').read_text())
ASR=('config.json','model.bin','preprocessor_config.json','tokenizer.json','vocabulary.json')
LLM='Qwen2.5-7B-Instruct-Q4_K_M.gguf'
VIDEO={'sr':'RealESRGAN_x2plus.pth','motion':'rife_v425lite.onnx','clean':'realesr-general-x4v3.pth',
       'repair':'lama_fp32.onnx','voice':'gtcrn_simple.onnx'}

def installed(names):
    try:
        return all((ROOT/n).stat().st_size==LOCK[n][0] for n in names)
    except OSError:
        return False

@lru_cache(maxsize=32)
def _check(name,size,stamp):
    with (ROOT/name).open('rb') as f:
        if size!=LOCK[name][0] or hashlib.file_digest(f,'sha256').hexdigest()!=LOCK[name][1]:
            raise ValueError('模型校验失败 '+name)
    return ROOT/name

def checked(name):
    st=(ROOT/name).stat()
    return _check(name,st.st_size,st.st_mtime_ns)

if __name__=='__main__':
    import sys,urllib.request,shutil
    if MANUAL and '--download' in sys.argv: raise SystemExit('请通过模型管理查看下载链接')
    ROOT.mkdir(parents=True,exist_ok=True)
    for name,(size,digest,url) in LOCK.items():
        path=ROOT/name
        if '--download' in sys.argv and not path.exists():
            tmp=path.with_suffix(path.suffix+'.partial')
            with urllib.request.urlopen(url,timeout=120) as src,tmp.open('wb') as out:
                shutil.copyfileobj(src,out,1024**2)
            with tmp.open('rb') as f:
                if hashlib.file_digest(f,'sha256').hexdigest()!=digest: raise ValueError(name)
            tmp.replace(path)
        print(checked(name).name,'OK',flush=True)
