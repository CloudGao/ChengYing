"""Model delivery tests use only synthetic payloads and a loopback HTTP server."""
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import threading
import pytest
import assets

PAYLOAD=bytes(range(256))*8193


def pin(data):
    return dict(bytes=len(data),sha256=hashlib.sha256(data).hexdigest())


@contextmanager
def serve(mode):
    seen=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def do_GET(self):
            value=self.headers.get('Range')
            seen.append(value)
            start=int(value[6:-1]) if value else 0
            if value and mode=='reject':
                self.send_error(416)
                return
            if mode=='ignore': start=0
            self.send_response(206 if start else 200)
            if start:
                first=start+1 if mode=='wrong' else start
                self.send_header('Content-Range',f'bytes {first}-{len(PAYLOAD)-1}/{len(PAYLOAD)}')
            self.send_header('Content-Length',str(len(PAYLOAD)-start))
            self.end_headers()
            try:
                self.wfile.write(PAYLOAD[start:45678 if mode=='break' and not start else None])
            except OSError:
                pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    try: yield f'http://127.0.0.1:{server.server_port}/model',seen
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@pytest.mark.parametrize('mode',['resume','ignore','reject','break'])
def test_resumable_download(tmp_path,mode,monkeypatch):
    monkeypatch.setattr(assets,"MANUAL",False)
    target=tmp_path/'model.bin'
    row=pin(PAYLOAD)
    cancel=threading.Event()
    def pause(name,n,size):
        if n>=1024**2: cancel.set()
    with serve(mode) as (url,seen):
        entries=[(Path('model.bin'),row,url)]
        with pytest.raises(ConnectionError if mode=='break' else assets.TransferPaused):
            assets.install_group(tmp_path,entries,download=True,progress=pause,cancel=cancel)
        assert not target.exists()
        part=assets.partial(target,row)
        length=part.stat().st_size
        assert length==(45678 if mode=='break' else 1024**2)
        assets.install_group(tmp_path,entries,download=True)
        assert seen[:2]==[None,f'bytes={length}-']
        if mode=='reject': assert seen[-1] is None
        assert target.read_bytes()==PAYLOAD and not part.exists()


def test_bad_range_and_hash(tmp_path):
    target=tmp_path/'model.bin'
    row=pin(PAYLOAD)
    partial=assets.partial(target,row)
    partial.write_bytes(PAYLOAD[:10])
    with serve('wrong') as (url,_):
        with pytest.raises(ValueError): assets.fetch(target,row,url)
        assert partial.read_bytes()==PAYLOAD[:10]
        partial.write_bytes(b'X'*len(PAYLOAD))
        with pytest.raises(ValueError): assets.fetch(target,row,url)
        assert not partial.exists()


@pytest.mark.parametrize('fault',['corrupt','publish'])
def test_import_rollback(tmp_path,monkeypatch,fault):
    source=tmp_path/'offline'
    source.mkdir()
    entries=[]
    for name in ('one','two'):
        (source/name).write_bytes(b'new')
        (tmp_path/name).write_bytes(b'old')
        entries.append((Path(name),pin(b'new'),None))
    if fault=='publish':
        orig=Path.replace
        def replace(path,dest):
            if path.name=='incoming' and dest.name=='two': raise PermissionError()
            return orig(path,dest)
        monkeypatch.setattr(Path,'replace',replace)
    else:
        (source/'two').write_bytes(b'bad')
    with pytest.raises((ValueError,PermissionError)):
        assets.install_group(tmp_path,entries,source=source)
    assert [(tmp_path/p).read_bytes() for p in ('one','two')]==[b'old',b'old']


def test_optional_retirement(tmp_path,monkeypatch):
    name=assets.QUALITY
    monkeypatch.setattr(assets,'OPTIONAL',{name:(3,pin(b'new')['sha256'])})
    path=tmp_path/name
    path.write_bytes(b'new')
    assets.check_optional(tmp_path,name)
    assets.retire(tmp_path,name)
    assert not path.exists()
    assets.retire(tmp_path,name,restore=True)
    assert path.read_bytes()==b'new'
    path.write_bytes(b'bad')
    with pytest.raises(ValueError): assets.check_optional(tmp_path,name)
    assets.retire(tmp_path,name)
    with pytest.raises(ValueError): assets.retire(tmp_path,name,restore=True)
    assets.retire(tmp_path,name,remove=True)
    assert not (tmp_path/'.chengying-retired'/name).exists()


def test_failed_recovery_keeps_backup(tmp_path,monkeypatch):
    source=tmp_path/'offline'
    source.mkdir()
    entries=[]
    for name in ('one','two'):
        (source/name).write_bytes(b'new')
        (tmp_path/name).write_bytes(b'old')
        entries.append((Path(name),pin(b'new'),None))
    orig=Path.replace
    def fail(path,dest):
        if path.name=='previous' or (path.name=='incoming' and dest.name=='two'):
            raise PermissionError()
        return orig(path,dest)
    monkeypatch.setattr(Path,'replace',fail)
    with pytest.raises(OSError,match='回滚未完成'):
        assets.install_group(tmp_path,entries,source=source)
    copies=list(tmp_path.glob('.chengying-rollback-*/previous'))
    assert len(copies)==1 and copies[0].read_bytes()==b'old'
    assert (tmp_path/'two').read_bytes()==b'old'


def test_partial_isolation(tmp_path):
    target=tmp_path/'weights'
    old=assets.partial(target,pin(b'previous version'))
    old.write_bytes(b'prev')
    with serve('resume') as (url,seen):
        assets.fetch(target,pin(PAYLOAD),url)
        assert seen==[None]
    assert old.read_bytes()==b'prev'


def test_manual_download_entries():
    rows=list(assets.base_entries())
    assert len(rows)==5
    assert {rel.parts[0] for rel,_,_ in rows}=={'tiny','qwen.gguf'}
    for rel,row,url in rows+assets.optional_entries():
        assert url.startswith('https://huggingface.co/')
        assert row['bytes']>0 and len(bytes.fromhex(row['sha256']))==32
