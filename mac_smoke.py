"""Offline release checks executed by the application, including frozen workers."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def require(ok, message):
    if not ok: raise RuntimeError(message)


def mac_voice(root):
    voice=root/'english.aiff'
    subprocess.run(['/usr/bin/say','-v','Samantha','-o',str(voice),
                    'Hello world. Thank you for watching this video.'],check=True,timeout=60)
    return str(voice)


def worker(command,payload):
    result=subprocess.run(command,input=json.dumps(payload).encode()+b'\n',
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=240)
    if result.returncode:
        raise RuntimeError(f'{command[-1]} returned {result.returncode}: '
                           +result.stderr[-1000:].decode(errors='replace'))
    return result


def verify(app,player,menus):
    from PySide6.QtCore import QSettings
    from PySide6.QtGui import QFileOpenEvent
    import av
    import assets
    from sample import sample
    from theme_pack import load
    if assets.MANUAL:
        require(bool(list(assets.base_entries())), 'Missing download manifest')
    else:
        assets.prepare()
    for name in ('夜航','月白','赤陶'):
        load(player.BASE/'themes'/(name+'示例.cytheme'))
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder)
        movie=root/'验证 24 fps.mkv'
        sample(movie,24)
        counts={}
        if not assets.MANUAL:
            options=dict(clean=.5,voice=.8,repair=True,motion=2,sr=True)
            result=worker(player.WORKER,dict(path=str(movie),o=options))
            counts=json.loads(result.stderr.splitlines()[-1])
            if sys.platform=='darwin':
                print('MPS selected by worker:',b'mps' in result.stderr.splitlines(),flush=True)
            require(all(counts.get(k) for k in (*options,'detect')), 'Missing enhancement stage')
            with av.open(io.BytesIO(result.stdout)) as source:
                frames=list(source.decode(video=0))
                require(len(frames)==48 and all((f.width,f.height)==(640,360) and
                        abs(f.time-i/48)<.001 for i,f in enumerate(frames)), 'Incorrect enhanced video')
            with av.open(io.BytesIO(result.stdout)) as source:
                require(sum(f.samples for f in source.decode(audio=0))==48000,'Incorrect audio length')
            speech=worker(player.SPEECH,dict(task='translate',lines=['Good morning.'],lang='Chinese',
                                            gguf=str(player.cc.ROOT/'qwen.gguf')))
            messages=[json.loads(line) for line in speech.stdout.splitlines()]
            if sys.platform=='darwin':
                print('Translation loaded with offload requested:',
                      b'loaded with GPU offload requested' in speech.stderr,flush=True)
            require(any(kind=='translation' and '早' in payload[1] for kind,payload in messages),
                    'Offline translation failed')
            if sys.platform=='darwin':
                # macOS system voice. No microphone, user content or network.
                asr=worker(player.SPEECH,dict(task='asr',args=[mac_voice(root),0,0,'en']))
                text=' '.join(value[2] for kind,value in map(json.loads,asr.stdout.splitlines()) if kind=='cue')
                require('hello' in text.lower(),'Offline recognition failed')
        app.sendEvent(app,QFileOpenEvent(str(movie)))
        require(app.pending and len(app.pending)==1 and Path(app.pending[0]).samefile(movie),
                'Startup file was not queued')
        w=app.window=player.Player(settings=QSettings(str(root/'settings.ini'),QSettings.IniFormat))
        try:
            w.private.setChecked(True)
            app.menu=menus(w)
            require(len(app.menu.actions())==3,'Missing application menus')
            w.show()
            w.mp.loop_file='inf'
            app.flush()
            deadline=time.monotonic()+40
            while w.pending or w.position<.1 or w.screen.rendered<3:
                app.processEvents()
                if time.monotonic()>deadline: raise TimeoutError('No rendered frames')
                time.sleep(.01)
            require(w.screen.backing.std()>5,'Blank player surface')
            for skin in (1,2,0):
                w.changeTheme(skin)
                app.processEvents()
                require(w.activeTheme==skin,'Theme switch failed')
            app.sendEvent(app,QFileOpenEvent(str(movie)))
            app.processEvents()
            require(w.queue.count()==2,'Running file-open event lost')
        finally:
            w.close()
        require(w.screen.ctx is None,'Render context still alive')
        print('ChengYing smoke passed',app.platformName(),counts,flush=True)
