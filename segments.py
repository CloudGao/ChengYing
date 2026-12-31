"""Resume user-requested offline exports from checked, finalized Matroska segments."""
import av,hashlib,math,os,tempfile,json,errno,re,shutil
from contextlib import contextmanager
from pathlib import Path
from storage import digest,fingerprint

def checksum(p):
    with open(p,'rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def mux(parts,out):
    with av.open(str(parts[0][1])) as template,av.open(out,'w',format='matroska') as dest:
        tracks=[dest.add_stream_from_template(t) for t in template.streams]
        for offset,file in parts:
            with av.open(str(file)) as src:
                for packet in src.demux():
                    if packet.pts is None: continue
                    delta=round(offset/packet.time_base)
                    packet.pts+=delta
                    if packet.dts is not None: packet.dts+=delta
                    packet.stream=tracks[packet.stream.index]
                    dest.mux(packet)

class ExportBusy(RuntimeError):
    pass


def regular(path):
    if path.is_symlink() or (hasattr(path,'is_junction') and path.is_junction()):
        raise ValueError('linked export cache entry')
    if path.exists() and not path.is_file():
        raise ValueError('unexpected cache entry')
    return path.exists()


@contextmanager
def exclusive(folder):
    # The OS releases the lock even if the worker is killed during encoding.
    key=digest(os.path.normcase(str(folder.resolve())))
    lock=Path(tempfile.gettempdir())/('chengying-export-'+key+'.lock')
    regular(lock)
    with lock.open('a+b') as handle:
        try:
            if os.name=='nt':
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:
            raise ExportBusy() from exc
        yield


def managed(folder):
    if not re.fullmatch(r'\.chengying-[a-f0-9]{24}',folder.name): return False
    if not folder.is_dir() or folder.is_symlink() or folder.resolve()!=folder.absolute(): return False
    marker=folder/'session.json'
    if not regular(marker) or marker.stat().st_size>512: return False
    try:
        info=json.loads(marker.read_bytes())
        return (isinstance(info,dict) and info.get('format')=='chengying-export-1'
                and isinstance(info.get('key'),str) and bool(re.fullmatch('[a-f0-9]{64}',info['key']))
                and info['key'][:24]==folder.name[11:])
    except (ValueError,UnicodeError):
        return False


def owned_files(folder):
    return [p for p in folder.iterdir()
            if re.fullmatch(r'(?:[0-9]+\.(?:mkv|sha256)|(?:segment|checksum|merge)\.partial)',p.name)
            and regular(p)]


def inventory(root):
    result=[]
    for folder in Path(root).resolve().glob('.chengying-*'):
        try:
            if not managed(folder): continue
            with exclusive(folder):
                if not managed(folder): continue
                files=owned_files(folder)
                result.append((folder,sum(p.stat().st_size for p in files),len(files)))
        except (OSError,ValueError,ExportBusy):
            continue
    return result


def discard(folder):
    with exclusive(folder):
        if not managed(folder): raise ValueError('unrecognized cache')
        for p in owned_files(folder): p.unlink()
        (folder/'session.json').unlink()
        try: folder.rmdir()
        except OSError: pass


def check_space(folder,need):
    if shutil.disk_usage(folder).free < need+16*1024**2:
        raise OSError(errno.ENOSPC,'insufficient export space')


def export(process,path,export,o,track=0,seconds=30):
    target=Path(export).absolute()
    if target.exists() or target.is_symlink(): raise FileExistsError(target)
    target=target.parent.resolve()/target.name
    if not seconds>0 or not math.isfinite(seconds): raise ValueError('invalid segment length')
    with av.open(path) as src:
        if not src.duration or src.duration<0: raise ValueError('unknown duration')
        length=src.duration/1e6
    version=checksum(Path(__file__).parent/'models.lock.json')
    if o.get('_general'):
        version+=checksum(Path(__file__).parent/'general.lock.json')
    source=fingerprint(path)
    key=digest([source,track,o,seconds,version,3 if o.get('motion',0)>2 else 2 if o.get('motion') else 1])
    folder=target.parent/('.chengying-'+key[:24])
    total=math.ceil(length/seconds)
    with exclusive(folder):
        if folder.is_symlink() or folder.resolve()!=folder:
            raise ValueError('invalid cache folder')
        folder.mkdir(exist_ok=True)
        marker=folder/'session.json'
        if not regular(marker):
            pending_marker=folder/'session.partial'
            if regular(pending_marker): pending_marker.unlink()
            # Previous versions wrote numbered parts and hashes without a marker.
            for old in folder.iterdir():
                if not re.fullmatch(r'[0-9]+\.(?:mkv|sha256)',old.name) or not regular(old):
                    raise ValueError('unexpected legacy cache contents')
            with pending_marker.open('x',encoding='utf-8') as f:
                json.dump(dict(format='chengying-export-1',key=key),f)
            pending_marker.replace(marker)
        if not managed(folder) or json.loads(marker.read_bytes())['key']!=key:
            raise ValueError('invalid export session')
        partial=folder/'segment.partial'
        pending=folder/'checksum.partial'
        merged=folder/'merge.partial'
        for tmp in (partial,pending,merged):
            if regular(tmp): tmp.unlink()
        parts=[]
        try:
            for i in range(total):
                start=i*seconds
                file=folder/f'{i}.mkv'
                record=file.with_suffix('.sha256')
                has_file=regular(file)
                has_record=regular(record)
                if not (has_file and has_record and record.stat().st_size==64
                        and checksum(file).encode()==record.read_bytes()):
                    check_space(folder,0)
                    process(path,str(partial),o,start=start,track=track,span=seconds)
                    if not regular(partial) or not partial.stat().st_size: raise ValueError('empty segment')
                    with pending.open('x',encoding='ascii') as f: f.write(checksum(partial))
                    partial.replace(file)
                    pending.replace(record)
                parts.append((start,file))
                print(json.dumps([i+1,total]),flush=True)
            check_space(folder,sum(p.stat().st_size for _,p in parts))
            if fingerprint(path)!=source: raise ValueError('input changed')
            mux(parts,str(merged))
            os.link(merged,target)
        finally:
            for tmp in (partial,pending,merged): tmp.unlink(missing_ok=True)
        for _,file in parts:
            file.unlink()
            file.with_suffix('.sha256').unlink()
        marker.unlink()
        try: folder.rmdir()
        except OSError: pass
