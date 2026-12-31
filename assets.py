from pathlib import Path
import hashlib,json,os,shutil,tempfile,urllib.request
BASE=Path(__file__).resolve().parent
MANUAL=(BASE/'manual_models.txt').is_file() and not (BASE/'package.py').is_file()
USER_MODELS=Path.home()/'.chengying'/'Models'
BASIC=USER_MODELS/'base' if MANUAL else BASE/'models'
TINY_REV='d90ca5fe260221311c53c58e660288d3deb8d356'
TINY_OLD_REV='c9223c2b2e52ca78e2d41e57ff1a8308d8fc9bb6'
TINY_OLD='tiny-'+TINY_OLD_REV[:8]
QWEN_OLD='qwen2-0_5b-instruct-q4_k_m.gguf'
QWEN_OLD_REV='198f08841147e5196a6a69bd0053690fb1fd3857'
SOURCES={
    'tiny':'https://huggingface.co/Systran/faster-whisper-tiny/resolve/'+TINY_REV+'/',
    'qwen.gguf':'https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/9217f5db79a29953eb74d5343926648285ec7e67/qwen2.5-0.5b-instruct-q4_k_m.gguf'
}
def inventory():
    rows=json.loads((BASE/'models.lock.json').read_text('utf8'))
    for row in rows:
        rel=Path(row['file'].replace('\\','/'))
        if rel.is_absolute() or '..' in rel.parts or rel.parts[0]!='models': raise ValueError('非法路径')
        yield rel,row

class TransferPaused(Exception):
    pass


def checkpoint(cancel):
    if cancel is not None and cancel.is_set():
        raise TransferPaused()


def verify(path,row,cancel=None):
    if path.stat().st_size!=row['bytes']: raise ValueError('文件大小不符')
    h=hashlib.sha256()
    with path.open('rb') as f:
        while True:
            checkpoint(cancel)
            block=f.read(1024*1024)
            if not block: break
            h.update(block)
    if h.hexdigest().lower()!=row['sha256'].lower(): raise ValueError('模型校验失败')


def partial(target,row):
    return target.with_name('.'+target.name+'.'+row['sha256'].lower()[:16]+'.part')


def fetch(target,row,url,progress=None,cancel=None):
    """Resume only a matching byte range. Never append a full response."""
    import re
    from urllib.error import HTTPError
    temp=partial(target,row)
    size=row['bytes']
    if temp.is_symlink() or (temp.exists() and temp.stat().st_nlink!=1):
        raise ValueError('下载暂存文件异常')
    def checked():
        try:
            verify(temp,row,cancel)
        except ValueError:
            temp.unlink(missing_ok=True)
            raise
        return temp
    if temp.exists():
        if temp.stat().st_size==size: return checked()
        if temp.stat().st_size>size: temp.unlink()
    offset=temp.stat().st_size if temp.exists() else 0
    checkpoint(cancel)
    if shutil.disk_usage(target.parent).free<size-offset:
        raise OSError('模型目录空间不足')
    headers={'Accept-Encoding':'identity'}
    if offset: headers['Range']=f'bytes={offset}-'
    try:
        stream=urllib.request.urlopen(urllib.request.Request(url,headers=headers),timeout=30)
    except HTTPError as exc:
        if exc.code!=416 or not offset: raise
        exc.close()
        checkpoint(cancel)
        stream=urllib.request.urlopen(urllib.request.Request(url,headers={'Accept-Encoding':'identity'}),timeout=30)
    with stream:
        if stream.status==206:
            match=re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)',stream.headers.get('Content-Range',''))
            if not match or tuple(map(int,match.groups()))!=(offset,size-1,size):
                raise ValueError('服务器返回了不匹配的分段')
        elif stream.status==200:
            offset=0
        else:
            raise ValueError('模型下载响应异常')
        length=stream.headers.get('Content-Length')
        if length is not None and int(length)!=size-offset:
            raise ValueError('服务器返回的模型大小不符')
        if stream.headers.get('Content-Encoding','identity')!='identity':
            raise ValueError('不支持压缩的分段响应')
        checkpoint(cancel)
        with temp.open('ab' if offset else 'wb') as out:
            if progress: progress(target.name,offset,size)
            while offset<size:
                checkpoint(cancel)
                block=stream.read(min(1024*1024,size-offset))
                if not block: raise ConnectionError('下载中断，可继续下载')
                out.write(block)
                offset+=len(block)
                if progress: progress(target.name,offset,size)
            if stream.read(1): raise ValueError('模型数据超过预期大小')
    return checked()


def install_group(root,entries,source=None,download=False,progress=None,cancel=None):
    """Stage an entire pinned set before publishing any file."""
    if MANUAL and download: raise ValueError('请通过模型管理查看下载链接')
    from contextlib import ExitStack
    from segments import exclusive
    root=Path(root).resolve()
    if download or source: root.mkdir(parents=True,exist_ok=True)
    with ExitStack() as stack:
        if download or source: stack.enter_context(exclusive(root))
        staged=[]
        for rel,row,url in entries:
            checkpoint(cancel)
            target=root/rel
            if target.resolve()!=target or not target.is_relative_to(root) or '..' in target.parts:
                raise ValueError('模型路径异常')
            if target.is_file():
                if progress: progress(target.name,0,0)
                try:
                    verify(target,row,cancel)
                    continue
                except ValueError:
                    if not source and not download: raise
            if source:
                target.parent.mkdir(exist_ok=True,parents=True)
                scratch=Path(stack.enter_context(tempfile.TemporaryDirectory(dir=target.parent)))
                temp=scratch/'incoming'
                copied=0
                with (Path(source)/rel).open('rb') as src,temp.open('xb') as out:
                    while True:
                        checkpoint(cancel)
                        chunk=src.read(1024*1024)
                        if not chunk: break
                        copied+=len(chunk)
                        if copied>row['bytes']: raise ValueError('文件大小不符')
                        out.write(chunk)
                        if progress: progress(target.name,copied,row['bytes'])
                verify(temp,row,cancel)
            elif download and url:
                target.parent.mkdir(exist_ok=True,parents=True)
                temp=fetch(target,row,url,progress,cancel)
            else:
                raise FileNotFoundError(rel.name)
            staged.append((temp,target))
        checkpoint(cancel)
        backups=[]
        published=[]
        try:
            for temp,target in staged:
                previous=None
                if target.exists():
                    scratch=Path(tempfile.mkdtemp(prefix='.chengying-rollback-',dir=target.parent))
                    previous=scratch/'previous'
                    try:
                        os.link(target,previous)
                    except OSError:
                        try:
                            shutil.copyfile(target,previous)
                        except Exception:
                            previous.unlink(missing_ok=True)
                            scratch.rmdir()
                            raise
                backups.append((target,previous))
                temp.replace(target)
                published.append((target,previous))
        except Exception:
            failed=[]
            for target,previous in reversed(published):
                try:
                    if previous is not None: previous.replace(target)
                    else: target.unlink(missing_ok=True)
                except OSError:
                    failed.append(target)
            if failed:
                # A recovery copy must survive even if filesystem permissions
                # change during publication.
                raise OSError('回滚未完成，旧文件保留在 .chengying-rollback- 目录')
            raise
        finally:
            for target,previous in backups:
                if previous is not None and (target,previous) not in published:
                    previous.unlink(missing_ok=True)
                    previous.parent.rmdir()
                elif previous is not None and not previous.exists():
                    previous.parent.rmdir()
        for target,previous in published:
            if previous is not None:
                previous.unlink()
                previous.parent.rmdir()


def base_entries():
    for rel,row in inventory():
        url=SOURCES.get(rel.parts[1])
        if url: yield rel.relative_to('models'),row,url+rel.name if rel.parts[1]=='tiny' else url

def prepare(source=None,download=False,progress=None,cancel=None):
    entries=[]
    for rel,row in inventory():
        url=SOURCES.get(rel.parts[1])
        if url and rel.parts[1]=='tiny': url+=rel.name
        entries.append((rel.relative_to('models'),row,url))
    install_group(BASIC,entries,source,download,progress,cancel)

QUALITY='Qwen2.5-1.5B-Instruct-Q4_K_M.gguf'
TURBO_URL='https://huggingface.co/mobiuslabsgmbh/faster-whisper-large-v3-turbo/resolve/0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf/'
OPTIONAL={
    QUALITY:(1117320736,'6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e'),
    'turbo/model.bin':(1617884929,'e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da'),
    'turbo/config.json':(2263,'b0253ea6c0d3bea6b1e19e91a02acfd3b53f4467362efcb5a3e6b16c9b3a9b7e'),
    'turbo/preprocessor_config.json':(340,'7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711'),
    'turbo/tokenizer.json':(2710337,'297b13372ac43916285644fb9687add3cc62ee2a1adb60da3dc25cc94c1871fd'),
    'turbo/vocabulary.json':(1068114,'c69260f2ab26d659b7c398f9a2b2b48ed0df16c3b47d7326782fd9cba71690c1')
}

def revision_entries(name):
    if name==TINY_OLD:
        base=SOURCES['tiny'].replace(TINY_REV,TINY_OLD_REV)
        entries=[]
        for rel,row in inventory():
            if rel.parent.name!='tiny': continue
            if rel.name=='config.json':
                row=dict(bytes=2227,sha256='EFC3B9DD1A06F3DCA672276D1B4D0581A92EE64F5CE1565BBF4824BBE47588DD')
            entries.append((Path(name)/rel.name,row,base+rel.name))
        if len(entries)!=4: raise ValueError('Tiny 清单不完整')
        return entries
    if name==QWEN_OLD:
        row=dict(bytes=397805248,sha256='F0A42BB979CA62B5E61F3BF924AB4B6A40AA091825EE7DCB4039949980AB81A8')
        url='https://huggingface.co/Qwen/Qwen2-0.5B-Instruct-GGUF/resolve/'+QWEN_OLD_REV+'/'+name
        return [(Path(name),row,url)]
    raise ValueError('未知历史版本')


def extra_path(name,preferred=None):
    locations=[BASE/'dist'/'Models',BASE.parent/'Models',BASE/'models',Path.home()/'.chengying'/'Models']
    if MANUAL: locations=[USER_MODELS]
    if preferred: locations=[Path(preferred)]
    if name in (TINY_OLD,QWEN_OLD):
        required=[(rel,row['bytes']) for rel,row,_ in revision_entries(name)]
    else:
        required=[(Path(k),size) for k,(size,_) in OPTIONAL.items() if k.split('/')[0]==name]
    for folder in locations:
        files=[(folder/k,size) for k,size in required]
        if files and all(p.is_file() and p.stat().st_size==size for p,size in files):
            return folder/name


def optional_entries(name=None):
    if name in (TINY_OLD,QWEN_OLD): return revision_entries(name)
    entries=[]
    for rel,(size,checksum) in OPTIONAL.items():
        if name and rel.split('/')[0]!=name: continue
        url=('https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf'
             if rel==QUALITY else TURBO_URL+Path(rel).name)
        entries.append((Path(rel),dict(bytes=size,sha256=checksum.upper()),url))
    if not entries: raise ValueError('未知模型')
    return entries


def optional(folder,download=False,*,name=None,source=None,progress=None,cancel=None):
    install_group(folder,optional_entries(name),source,download,progress,cancel)


_validated={}


def check_optional(root,name):
    for rel,row,_ in optional_entries(name):
        path=Path(root)/rel
        st=path.stat()
        key=(st.st_size,st.st_mtime_ns,st.st_ctime_ns,st.st_ino,row['sha256'])
        if _validated.get(path)!=key:
            verify(path,row)
            _validated[path]=key


def retire(folder,name,restore=False,remove=False):
    """Uninstall to a recoverable location. Only handle known optional model files."""
    from segments import exclusive
    root=Path(folder).resolve()
    archive=root/'.chengying-retired'
    entries=optional_entries(name)
    if remove and restore: raise ValueError('操作冲突')
    with exclusive(root):
        src,dest=(archive,root) if restore or remove else (root,archive)
        files=[]
        for rel,row,_ in entries:
            a,b=src/rel,dest/rel
            if a.resolve()!=a or b.resolve()!=b: raise ValueError('模型路径异常')
            if not a.is_file(): raise FileNotFoundError(rel.name)
            if restore: verify(a,row)
            if not remove and b.exists(): raise FileExistsError(rel.name)
            files.append((a,b))
        if remove:
            for a,_ in files: a.unlink()
            return
        moved=[]
        try:
            for a,b in files:
                b.parent.mkdir(parents=True,exist_ok=True)
                a.rename(b)
                moved.append((a,b))
        except Exception:
            for a,b in reversed(moved): b.rename(a)
            raise

if __name__=='__main__':
    import sys
    if '--manifest-only' in sys.argv:
        for rel,row in inventory():
            if row['bytes']<=0 or len(bytes.fromhex(row['sha256']))!=32:
                raise ValueError('模型清单异常')
        if not list(base_entries()): raise ValueError('缺少模型清单')
    elif '--optional' in sys.argv:
        optional(sys.argv[sys.argv.index('--optional')+1],download='--download' in sys.argv)
    else:
        prepare(download='--download' in sys.argv)
    print('Manifest verified' if '--manifest-only' in sys.argv else 'Models verified')
