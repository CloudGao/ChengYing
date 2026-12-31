"""Private line-oriented local speech and GGUF worker. Never accepts credentials."""
import json,os,sys,importlib.util
from pathlib import Path

def main():
    job=json.loads(sys.stdin.buffer.readline())
    device=job.get('device','cpu')
    preference=job.get('translation_device','auto')
    if preference=='cpu': os.environ['CHENGYING_TRANSLATION_CPU']='1'
    elif preference=='gpu': os.environ['CHENGYING_TRANSLATION_GPU']='1'
    if (device=='cuda' or preference=='gpu') and sys.platform=='win32':
        spec=importlib.util.find_spec('torch')
        lib=Path(spec.origin).parent/'lib'
        dlls=os.add_dll_directory(str(lib))
        os.environ['PATH']=str(lib)+os.pathsep+os.environ.get('PATH','')
    import captions as cc
    def emit(kind,data):
        print(json.dumps([kind,data]),flush=True)
    session={'general':job.get('general',False)}
    if job.get('asr_model'):
        import asr_engines
        asr_engines.verify(job['asr_model'])
        session['asr_model']=job['asr_model']
    if job.get('timings'):
        session['timing']=lambda name,ms:emit('timing',[name,ms])
    if job.get('report'):
        session['report']=lambda pid,device:emit('backend',[pid,device])
    if job['task']=='translate':
        ids=job.get('ids',range(len(job['lines'])))
        count=0
        for i,text in cc.translate(job['lines'],job['lang'],gguf=job['gguf'],glossary=job.get('glossary'),tokens=job.get('tokens',128),session=session):
            emit('translation',[ids[i],text])
            count+=1
        emit('usage',f'本地返回 {count}/{len(ids)} · 原文回退 {len(ids)-count}')
        return
    class Reposition(Exception): pass
    def wait_window(end):
        emit('window',end)
        reply=sys.stdin.buffer.readline()
        if reply==b'continue\n': return
        if not reply: raise SystemExit(0)
        job['args'][2]=float(json.loads(reply)['seek'])
        raise Reposition
    samples=0
    session['dialogue']=bool(job.get('lang'))
    def filtered(backend,count):
        nonlocal samples
        samples+=count
        emit('filtered',[backend,samples])
    def utterances():
        gate=wait_window if job.get('paced') else None
        for e in cc.transcribe(*job['args'],device=device,before_window=gate,
                               denoise=job.get('denoise',0),filtered=filtered,session=session,beam=job.get('beam',3)):
            if job.get('resident'): wait_window(None)
            emit('cue',[e.start,e.end,e.text])
            yield e.plaintext
    while True:
        try:
            if job.get('lang'):
                if job.get('progress') and 'translator' not in session:
                    emit('subtitleStage',2)
                for item in cc.translate(utterances(),job['lang'],gguf=job['gguf'],glossary=job.get('glossary'),session=session,tokens=job.get('tokens',128)):
                    emit('translation',item)
            else:
                for _ in utterances(): pass
            if not job.get('resident'): return
            emit('finished',None)
            wait_window('end')
            return
        except Reposition:
            samples=0
if __name__=='__main__': main()
