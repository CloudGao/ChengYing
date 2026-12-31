from pathlib import Path
import urllib.request,hashlib,time,sys,json,subprocess,concurrent.futures as cf
root=Path(__file__).resolve().parent
from assets import MANUAL,USER_MODELS
models=(USER_MODELS if MANUAL else (root.parent if root.name=='ChengYing' else root/'dist')/'Models')/'asr'
lock=json.loads((root/'asr.lock.json').read_text())
def valid(p,size,digest):
 if not p.is_file() or p.stat().st_size!=size:return False
 h=hashlib.sha256() if len(digest)==64 else hashlib.sha1(f'blob {size}\0'.encode())
 with p.open('rb') as f:
  for b in iter(lambda:f.read(2**20),b''):h.update(b)
 return h.hexdigest()==digest
def fetch(key):
 if MANUAL: raise ValueError('请通过模型管理查看下载链接')
 repo,rev,files=lock[key]
 for name,(size,digest) in sorted(files.items(),key=lambda x:x[1][0]):
  p=models/key/name
  p.parent.mkdir(parents=True,exist_ok=True)
  if valid(p,size,digest):continue
  part=p.with_suffix(p.suffix+'.part')
  for i in range(5):
   try:
    pos=part.stat().st_size if part.exists() else 0
    url=f'https://huggingface.co/{repo}/resolve/{rev}/{name}'
    req=urllib.request.Request(url,headers={'Range':f'bytes={pos}-'} if pos else {})
    with urllib.request.urlopen(req,timeout=60) as res,part.open('ab' if res.status==206 else 'wb') as f:
     while chunk:=res.read(2**20):f.write(chunk)
    if not valid(part,size,digest):
     if part.stat().st_size>=size:part.unlink()
     raise ValueError('incomplete or corrupt')
    part.replace(p)
    print(key,name,size,flush=True)
    break
   except Exception as e:
    print(key,name,e,flush=True)
    if i==4:raise
    time.sleep(2**i)
def runtime():
 for folder,requirements in [
  ('runtime','sherpa-onnx==2.0.4 sherpa-onnx-core==2.0.4 crispasr==0.8.61 qwen-asr==0.0.6 sentencepiece==0.2.3'),
  ('qwenlib','transformers==4.57.6 tokenizers==0.22.2 huggingface-hub==0.36.2 requests==2.34.2 urllib3==2.8.1 idna==3.18 certifi==2026.11.20 charset-normalizer==3.5.3 regex==2026.12.25 safetensors==0.8.0')]:
  subprocess.run([sys.executable,'-m','pip','install','--only-binary=:all:','--no-deps','--target',str(models/folder),*requirements.split()],check=True)

if __name__=='__main__':
 args=sys.argv[1:]
 if '--runtime' in args:
  args.remove('--runtime')
  runtime()
 with cf.ThreadPoolExecutor(5) as pool:list(pool.map(fetch,args))
