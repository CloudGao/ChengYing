"""Read-only local and mounted media sources, indexed independently of playback history."""
import hashlib
import json
import mimetypes
import os
import re
import secrets
import socket
import sqlite3
import threading
import time
from contextlib import contextmanager, closing
from fractions import Fraction
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address, ip_network
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

import av
from media_web import PAGE
import media_metadata as mm
from media_catalog import CATEGORIES,classify

EXT = set('.mp4 .mov .mkv .webm .avi .m4v .ts .m2ts .mpg .mpeg .wmv .flv'.split())
NETWORKS = tuple(map(ip_network, ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','127.0.0.0/8')))


def local(ip):
    return any(ip_address(ip) in net for net in NETWORKS)


def addresses():
    try:
        hosts = socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        hosts = []
    return sorted({ip for ip in hosts if local(ip)} | {'127.0.0.1'})


def open_video(path, **kwargs):
    # A renamed playlist must never cause secondary file or network reads.
    options = dict(protocol_whitelist='file',
                   format_whitelist='mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,mpeg,mpegts,avi,asf,flv')
    return av.open(str(path), options=options, **kwargs)


def inspect_video(path):
    from PySide6.QtGui import QImage
    from PySide6.QtCore import QBuffer, QIODevice
    with open_video(path) as c:
        v = next(s for s in c.streams.video if s.width and s.height)
        duration = (c.duration or 0)/1e6
        info = dict(seconds=duration, width=v.width, height=v.height, codec=v.name,
                    audio=[s.name for s in c.streams.audio])
        try:
            if duration > 5:
                c.seek(int(min(60,duration*.15)*1e6))
            frame = next(c.decode(v)).reformat(width=640,height=max(2,min(800,round(640*v.height/v.width))),format='rgb24')
            plane = frame.planes[0]
            img = QImage(bytes(plane),frame.width,frame.height,plane.line_size,QImage.Format_RGB888).copy()
            buf = QBuffer()
            buf.open(QIODevice.WriteOnly)
            img.save(buf,'JPG',80)
            return info, bytes(buf.data())
        except (StopIteration, av.FFmpegError, ValueError):
            return info, b''


class Library:
    def __init__(self, base):
        base = Path(base)
        base.mkdir(parents=True,exist_ok=True)
        self.db = base/'media.sqlite'
        self.lock = threading.Lock()
        self.closed = threading.Event()
        with self.connect() as db:
            db.executescript(mm.SCHEMA)
            db.executescript("""
            CREATE TABLE IF NOT EXISTS sources(root TEXT PRIMARY KEY,shared INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS films(id TEXT PRIMARY KEY,root TEXT,rel TEXT,stamp TEXT,
              info TEXT,cover BLOB,fav INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS categories(target TEXT PRIMARY KEY, category TEXT NOT NULL);
            CREATE TRIGGER IF NOT EXISTS clear_category AFTER DELETE ON films BEGIN
              DELETE FROM categories WHERE target=OLD.id;
            END;
            CREATE INDEX IF NOT EXISTS film_root ON films(root);
            """)

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.db,timeout=10)) as db, db:
            yield db

    def sources(self):
        with self.connect() as db:
            return db.execute('SELECT root,shared FROM sources ORDER BY root').fetchall()

    def add(self, root):
        root = str(Path(root).resolve(strict=True))
        if not Path(root).is_dir():
            raise ValueError('请选择目录')
        with self.connect() as db:
            db.execute('INSERT OR IGNORE INTO sources(root) VALUES(?)',(root,))
        return root

    def share(self,root,on):
        with self.connect() as db:
            db.execute('UPDATE sources SET shared=? WHERE root=?',(int(on),root))

    def categorize(self,target,kind):
        with self.connect() as db:
            if kind is None:
                db.execute('DELETE FROM categories WHERE target=?',(target,))
            elif kind in CATEGORIES:
                db.execute('INSERT OR REPLACE INTO categories VALUES(?,?)',(target,kind))
            else:
                raise ValueError(kind)

    def category(self,target):
        with self.connect() as db:
            row=db.execute('SELECT category FROM categories WHERE target=?',(target,)).fetchone()
            return row[0] if row else None

    def remove(self,root):
        with self.connect() as db:
            db.execute('DELETE FROM categories WHERE target=?',(root,))
            db.execute('DELETE FROM sources WHERE root=?',(root,))
            db.execute('DELETE FROM films WHERE root=?',(root,))

    def scan(self, notify=lambda:None):
        with self.lock:
            errors = []
            for root,_ in self.sources():
                with self.connect() as db:
                    old = dict(db.execute('SELECT id,stamp FROM films WHERE root=?',(root,)))
                walk_errors = []
                failed = []
                count = 0
                for folder,dirs,files in os.walk(root,onerror=walk_errors.append):
                    if self.closed.is_set():
                        return errors
                    dirs[:] = [d for d in dirs if not getattr(os.path,'isjunction',lambda _:False)(os.path.join(folder,d))]
                    for name in files:
                        if self.closed.is_set():
                            return errors
                        p = Path(folder)/name
                        if p.suffix.lower() not in EXT or p.is_symlink():
                            continue
                        key = hashlib.sha256(os.fsencode(str(p))).hexdigest()
                        previous = old.pop(key,None)
                        try:
                            if not p.resolve(strict=True).is_relative_to(root):
                                continue
                            stat = p.stat()
                            stamp = f'v2-{stat.st_size}-{stat.st_mtime_ns}'
                            if previous == stamp:
                                continue
                            info,cover = inspect_video(p)
                            with self.connect() as db:
                                db.execute("""INSERT INTO films(id,root,rel,stamp,info,cover)
                                SELECT ?,?,?,?,?,? WHERE EXISTS(SELECT 1 FROM sources WHERE root=?)
                                ON CONFLICT(id) DO UPDATE SET stamp=excluded.stamp,info=excluded.info,cover=excluded.cover""",
                                (key,root,str(p.relative_to(root)),stamp,json.dumps(info),cover,root))
                            count += 1
                            if count%20 == 0:
                                notify()
                        except (OSError,ValueError,StopIteration,IndexError):
                            failed.append(p)
                if walk_errors or not Path(root).is_dir():
                    errors.append(f'{root}（离线或有文件读取失败，保留索引）')
                else:
                    # Existing files were removed from old before probing them.
                    if failed:
                        errors.append(f'{root}（{len(failed)} 个文件读取失败，保留其原有索引）')
                    with self.connect() as db:
                        db.executemany('DELETE FROM films WHERE id=?',[(k,) for k in old])
            return errors

    def items(self,lan=False):
        with self.connect() as db:
            records={k:(json.loads(m),poster) for k,m,poster in db.execute('SELECT target,payload,poster IS NOT NULL FROM metadata')}
            custom=dict(db.execute('SELECT target,name FROM custom_sets'))
            categories=dict(db.execute("SELECT target,category FROM categories"))
            rows = db.execute("""SELECT id,root,rel,info,fav,films.rowid FROM films JOIN sources USING(root)
                WHERE shared OR ? ORDER BY rel COLLATE NOCASE""",(not lan,)).fetchall()
        result = []
        for key,root,rel,info,fav,added in rows:
            name = Path(rel).stem
            item = dict(json.loads(info),id=key,title=name,**classify(root,rel,categories.get(key),categories.get(root)))
            if not lan:
                item.update(added=added,root=root,path=str(Path(root)/rel),fav=bool(fav))
            result.append(item)
        return mm.enrich(result,records,custom)

    def get(self,key,cover=False,lan=True):
        with self.connect() as db:
            row = db.execute('SELECT '+('cover,root,rel' if cover else 'root,rel')+
                ' FROM films JOIN sources USING(root) WHERE id=? AND (shared OR ?)',(key,not lan)).fetchone()
        if not row:
            return None
        if cover:
            _,root,rel=row
            group=classify(root,rel,self.category(key),self.category(root))['group']
            with self.connect() as db:
                poster=db.execute('SELECT poster FROM metadata WHERE target=?',(group or key,)).fetchone()
            return poster[0] if poster and poster[0] else row[0]
        p = (Path(row[0])/row[1]).resolve(strict=True)
        return p if p.is_relative_to(row[0]) and p.suffix.lower() in EXT and p.is_file() else None


class Sink:
    def __init__(self,write):
        self.send = write

    def write(self,data):
        self.send(data)
        return len(data)


def ai_modes():
    import general_models as gm
    return [k for k in ('sr','motion') if gm.installed([gm.VIDEO[k]])]


class Enhancement:
    def __init__(self,mode):
        import general_inference as gi
        import torch
        self.gi=gi
        self.torch=torch
        self.device='cuda' if torch.cuda.is_available() else 'cpu'
        self.sr=gi.restore_weights('sr',self.device) if 'sr' in mode else None
        self.motion=gi.session('motion',self.device) if 'motion' in mode else None
        self.previous=None

    def frames(self,frame,pts,previous_pts,w,h):
        with self.torch.inference_mode():
            image=frame.to_ndarray(format='rgb24')
            x=self.torch.from_numpy(image).to(self.device).permute(2,0,1).unsqueeze(0).float()/255
            def output(z):
                if self.sr is not None:
                    z=self.gi.restore(z,self.sr,2)
                rgb=z[0].permute(1,2,0).mul(255).round().byte().cpu().numpy()
                return av.VideoFrame.from_ndarray(rgb,format='rgb24').reformat(width=w,height=h,format='yuv420p')
            if self.motion is not None and self.previous is not None and pts-previous_pts>=2:
                yield (pts+previous_pts)//2,output(self.gi.rife(self.motion,self.previous,x,.5))
            self.previous=x
            yield pts,output(x)


def transcode(path,write,start=0,height=1080,track=0,encoder='libx264',mode='',cancel=None):
    from av.codec.hwaccel import HWAccel
    device = {'h264_nvenc':'cuda','h264_qsv':'qsv','h264_videotoolbox':'videotoolbox'}.get(encoder)
    hw = HWAccel(device,allow_software_fallback=True) if device else None
    with open_video(path,hwaccel=hw) as src:
        v = src.streams.video[0]
        ai = Enhancement(mode) if mode else None
        a = src.streams.audio[track] if src.streams.audio else None
        origin = Fraction(src.start_time or 0,1000000)+Fraction(start)
        if start:
            src.seek(int(origin*1000000))
        with av.open(Sink(write),'w',format='mp4',options={'movflags':'empty_moov+default_base_moof+frag_keyframe','frag_duration':'1000000'}) as out:
            rate = v.average_rate or Fraction(25)
            if not 1 <= rate <= 120:
                rate = Fraction(25)
            if 'motion' in mode:
                rate *= 2
            video = out.add_stream(encoder,rate=rate)
            scale = min(2 if 'sr' in mode else 1,height/v.height,height*16/9/v.width)
            video.width,video.height = [max(2,int(x*scale)//2*2) for x in (v.width,v.height)]
            video.pix_fmt = 'yuv420p'
            video.gop_size = round(rate*2)
            video.codec_context.max_b_frames = 0
            video.bit_rate = 5000000 if height>=1080 else 2500000
            if encoder=='libx264':
                video.options = {'preset':'veryfast','tune':'zerolatency'}
            if a is not None:
                audio = out.add_stream('aac',rate=48000)
                audio.layout = 'stereo'
                resample = av.AudioResampler(format='fltp',layout='stereo',rate=48000)
            last = -1
            for frame in src.decode(*([v,a] if a is not None else [v])):
                if cancel and cancel.is_set():
                    raise ConnectionAbortedError
                if frame.pts is None:
                    continue
                t = frame.pts*frame.time_base-origin
                if t < 0:
                    continue
                if isinstance(frame,av.VideoFrame):
                    pts = round(t*rate)
                    if pts<=last:
                        continue
                    if ai:
                        div=2 if 'sr' in mode else 1
                        small=frame.reformat(width=video.width//div,height=video.height//div,format='rgb24')
                        frames=ai.frames(small,pts,last,video.width,video.height)
                    else:
                        frames=[(pts,frame.reformat(width=video.width,height=video.height,format='yuv420p'))]
                    for point,f in frames:
                        f.pts,f.time_base = point,1/rate
                        f.pict_type = 0
                        out.mux(video.encode(f))
                    last = pts
                else:
                    frame.pts = round(t/frame.time_base)
                    for f in resample.resample(frame):
                        out.mux(audio.encode(f))
            out.mux(video.encode(None))
            if a is not None:
                for f in resample.resample(None):
                    out.mux(audio.encode(f))
                out.mux(audio.encode(None))


def choose_encoder():
    for name in ('h264_nvenc','h264_qsv','h264_amf','h264_videotoolbox'):
        try:
            c = av.CodecContext.create(name,'w')
            c.width,c.height,c.pix_fmt,c.time_base = 1280,720,'yuv420p',Fraction(1,30)
            c.open()
            return name
        except (ValueError,OSError,av.FFmpegError):
            pass
    return 'libx264'

class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self,lib,host,port,hardware=True,ai=False):
        if not local(host):
            raise ValueError('请选择局域网地址')
        self.lib = lib
        self.token = secrets.token_urlsafe(24)
        self.stop_event = threading.Event()
        self.slots = threading.BoundedSemaphore(2)
        self.ai = ai_modes() if ai else []
        self.ai_slot = threading.Lock()
        self.encoder = choose_encoder() if hardware else 'libx264'
        self.active = {}
        self.guard = threading.Lock()
        super().__init__((host,port),Handler)
        self.url = 'http://%s:%d'%self.server_address
        threading.Thread(target=self.serve_forever,args=(.1,),daemon=True).start()

    def verify_request(self,request,address):
        request.settimeout(15)
        return local(address[0])

    def stop(self):
        self.stop_event.set()
        self.shutdown()
        self.server_close()


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def headers_for(self,status,mime,size=None,extra=()):
        self.started = True
        self.send_response(status)
        self.send_header('Content-Type',mime)
        self.send_header('Cache-Control','private, no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
        if size is not None:
            self.send_header('Content-Length',str(size))
        for k,v in extra:
            self.send_header(k,v)
        self.end_headers()

    def reply(self,status,data=b'',mime='text/plain',extra=()):
        self.headers_for(status,mime,len(data),extra)
        if self.command!='HEAD':
            self.wfile.write(data)

    def do_GET(self):
        self.started = False
        try:
            self.route()
        except Exception:
            if not self.started:
                self.reply(503)

    do_HEAD = do_GET

    def route(self):
        s = self.server
        u = urlsplit(self.path)
        if s.stop_event.is_set():
            return self.reply(503)
        if self.headers.get('Host')!=s.url[7:] or self.headers.get('Sec-Fetch-Site')=='cross-site':
            return self.reply(403)
        if u.path=='/':
            return self.reply(200,PAGE.encode(),'text/html; charset=utf-8')
        if u.path=='/login':
            if not secrets.compare_digest(self.headers.get('X-Key','').encode(),s.token.encode()):
                return self.reply(403)
            return self.reply(204,extra=[('Set-Cookie','cy='+s.token+'; HttpOnly; SameSite=Strict; Path=/')])
        if 'cy='+s.token not in self.headers.get('Cookie','').split('; '):
            return self.reply(401)
        if u.path=='/modes':
            return self.reply(200,json.dumps(s.ai).encode(),'application/json')
        actor=re.fullmatch('/actor/([0-9a-f]{64})/([0-9]{1,2})',u.path)
        if actor:
            film=next((x for x in s.lib.items(True) if x['id']==actor[1]),None)
            cast=film['meta'].get('cast',[]) if film else []
            if int(actor[2])>=len(cast):
                return self.reply(404)
            person=cast[int(actor[2])]
            with s.lib.connect() as db:
                row=db.execute('SELECT bio FROM performer WHERE key=?',(person.get('id') or person['name'],)).fetchone()
            return self.reply(200,(row[0] if row else '{}').encode(),'application/json')
        if u.path=='/films':
            return self.reply(200,json.dumps(s.lib.items(True)).encode(),'application/json')
        match = re.fullmatch('/(cover|raw|stream)/([a-f0-9]{64})',u.path)
        if not match:
            return self.reply(404)
        kind,key = match.groups()
        data = s.lib.get(key,kind=='cover')
        if not data:
            return self.reply(404)
        if kind=='cover':
            return self.reply(200,data,'image/jpeg')
        with s.guard:
            s.active[id(self)] = self.client_address[0]+' · '+('原画' if kind=='raw' else '转码')+' · '+data.name
        try:
            if kind=='raw':
                return self.raw(data)
            if self.command=='HEAD':
                return self.headers_for(200,'video/mp4')
            q = parse_qs(u.query)
            mode = q.get('ai',[''])[0]
            if mode and (mode not in ('sr','motion','sr+motion') or not set(mode.split('+')).issubset(s.ai)):
                return self.reply(403)
            if not s.slots.acquire(False):
                return self.reply(429)
            if mode and not s.ai_slot.acquire(False):
                s.slots.release()
                return self.reply(429)
            try:
                start = max(0,min(604800,int(q.get('t',['0'])[0])))
                height = 720 if q.get('h')==['720'] else 1080
                track = max(0,int(q.get('a',['0'])[0]))
                check = 0
                def write(buf):
                    nonlocal check
                    if s.stop_event.is_set():
                        raise ConnectionAbortedError
                    if time.monotonic()>check:
                        if not s.lib.get(key):
                            raise ConnectionAbortedError
                        check = time.monotonic()+2
                    if not self.started:
                        self.headers_for(200,'video/mp4')
                    self.wfile.write(buf)
                try:
                    transcode(data,write,start,height,track,s.encoder,mode,s.stop_event)
                except (ValueError,av.FFmpegError):
                    if self.started or s.encoder=='libx264':
                        raise
                    transcode(data,write,start,height,track,mode=mode,cancel=s.stop_event)
            finally:
                if mode:
                    s.ai_slot.release()
                s.slots.release()
        finally:
            with s.guard:
                s.active.pop(id(self),None)

    def raw(self,path):
        with path.open('rb') as f:
            size = os.fstat(f.fileno()).st_size
            lo,hi = 0,size-1
            r = self.headers.get('Range')
            extra = [('Accept-Ranges','bytes')]
            if r:
                m = re.fullmatch(r'bytes=([0-9]{0,20})-([0-9]{0,20})',r)
                if m and m[1]:
                    lo = int(m[1])
                    if m[2]:
                        hi = min(hi,int(m[2]))
                elif m and m[2]:
                    lo = max(0,size-int(m[2]))
                else:
                    lo = size
                if lo>hi:
                    return self.reply(416,extra=[('Content-Range',f'bytes */{size}')])
                extra.append(('Content-Range',f'bytes {lo}-{hi}/{size}'))
            left = hi-lo+1
            mime = mimetypes.guess_type(str(path))[0] or 'application/octet-stream'
            self.headers_for(206 if r else 200,mime,left,extra)
            if self.command=='HEAD':
                return
            f.seek(lo)
            while left and not self.server.stop_event.is_set():
                buf = f.read(min(left,262144))
                if not buf:
                    break
                self.wfile.write(buf)
                left -= len(buf)
