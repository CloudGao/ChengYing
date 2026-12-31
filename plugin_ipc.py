"""Private v1 control channel and host-owned input/output frame pair.

The child is explicitly trusted, not sandboxed. No Python objects are unpickled
from the extension. A timed-out process is terminated before its pool is freed.
"""
from __future__ import annotations

import json
import multiprocessing as mp
from multiprocessing.shared_memory import SharedMemory
import os
import secrets
import sys
import threading
import time

import numpy as np

from extension import verified

LIMIT=64*1024
MAX_BYTES=128*1024*1024

def _send(channel,packet):
    data=json.dumps(packet,allow_nan=False,separators=(',',':')).encode()
    if len(data)>LIMIT: raise ValueError('oversized SDK control message')
    channel.send_bytes(data)

def _receive(channel):
    obj=json.loads(channel.recv_bytes(LIMIT))
    if not isinstance(obj,dict): raise ValueError('invalid SDK control message')
    return obj

def _watch_parent():
    parent=mp.parent_process()
    if parent is not None:
        parent.join()
        os._exit(1)

def _invoke(namespace,method,*args):
    fn=namespace.get(method)
    if fn is not None: return fn(*args)

def _run(child,descriptor):
    threading.Thread(target=_watch_parent,daemon=True).start()
    # Do not let ordinary plugin diagnostics enter the parent's media stream.
    sys.stdout=sys.stderr
    for name in list(os.environ):
        if name.upper() not in {'PATH','HOME','TEMP','TMP','TMPDIR','USERPROFILE','WINDIR','SYSTEMROOT',
                                'APPDATA','LOCALAPPDATA','LANG','LD_LIBRARY_PATH','DYLD_LIBRARY_PATH',
                                'CUDA_VISIBLE_DEVICES','OMP_NUM_THREADS','NUMBER_OF_PROCESSORS','PROCESSOR_ARCHITECTURE','PROCESSOR_ARCHITEW6432','PROGRAMFILES','PROGRAMDATA'}:
            del os.environ[name]
    session=None
    pool=None
    namespace={'__name__':'chengying_extension'}
    manifest=descriptor['manifest']
    seq=0
    generation=0
    try:
        while True:
            req=_receive(child)
            if req['version']!=1 or req['request_id']!=seq+1: raise ValueError('sequence mismatch')
            if session is None:
                if req['method']!='hello': raise ValueError('missing hello')
                session=(req['session'],req['epoch'])
            if session!=(req['session'],req['epoch']): raise ValueError('expired session')
            seq+=1
            method=req['method']
            data=req['payload']
            response={}
            try:
                if time.monotonic_ns()>req['deadline']: raise TimeoutError()
                if method=='hello':
                    code=verified(descriptor)
                    exec(compile(code,'<signed extension>','exec'),namespace)
                    device=data['device']
                    if device not in manifest['devices']: raise ValueError('device not declared')
                    video=manifest['type']=='video.transform'
                    if not callable(namespace.get('frame' if video else 'cue')): raise ValueError('missing callback')
                    _invoke(namespace,'open_session',device)
                    response={'device':device,'shared_memory':True,'api':1}
                elif method=='configure' and video:
                    if pool is not None: pool.close()
                    shape=(data['height'],data['width'],3)
                    size=shape[0]*shape[1]*3
                    if size!=data['bytes'] or size>MAX_BYTES or size<=0: raise ValueError('dimensions')
                    pool=SharedMemory(name=data['pool'])
                    if pool.size<2*size: raise ValueError('short pool')
                    _invoke(namespace,'configure',dict(data))
                elif method in ('process','warmup') and video:
                    if pool is None or data['pool']!=pool.name or data['generation']<=generation:
                        raise ValueError('expired frame')
                    generation=data['generation']
                    source=np.ndarray(shape,np.uint8,buffer=pool.buf)
                    source.setflags(write=False)
                    result=namespace['frame'](source,dict(data,deadline=req['deadline']))
                    if not isinstance(result,np.ndarray) or result.shape!=shape or result.dtype!=np.uint8:
                        raise ValueError('expected RGB8 with same shape')
                    np.ndarray(shape,np.uint8,buffer=pool.buf,offset=size)[:]=result
                    del result,source
                    response={'generation':generation,'bytes':size,'fence':seq}
                elif method=='cue' and not video:
                    value=namespace['cue'](data['text'],data['id'])
                    if not isinstance(value,str) or not value.strip() or len(value)>4096:
                        raise ValueError('invalid subtitle output')
                    response={'id':data['id'],'text':value}
                elif method in ('drain','reset','close','ping'):
                    _invoke(namespace,method)
                else: raise ValueError('unsupported request')
                reply=dict(req,payload=response,error=None)
            except Exception as exc:
                reply=dict(req,payload={},error=type(exc).__name__)
            _send(child,reply)
            if method=='close' or reply['error']: break
    except (OSError,ValueError,EOFError,KeyError):
        pass
    finally:
        if pool is not None: pool.close()
        child.close()

class Client:
    def __init__(self,descriptor,device,epoch=1,startup_ms=None):
        self.manifest=descriptor['manifest']
        if startup_ms is None:
            # CUDA loads large DLLs in each fresh Windows spawn. Only the
            # initial negotiation gets this allowance, never a frame.
            startup_ms=120000 if sys.platform=='win32' and device=='cuda' else 30000
        if device not in self.manifest['devices']: raise ValueError('requested device unavailable')
        verified(descriptor)
        self.session=secrets.token_hex(16)
        self.epoch=epoch
        self.seq=0
        self.generation=0
        self.shape=None
        self.pool=None
        self.closed=False
        ctx=mp.get_context('spawn')
        self.channel,child=ctx.Pipe()
        self.process=ctx.Process(target=_run,args=(child,descriptor),daemon=True)
        self.process.start()
        child.close()
        try:
            hello=self.call('hello',{'device':device},startup_ms)
            if hello!={'device':device,'shared_memory':True,'api':1}: raise ValueError('negotiation failed')
        except BaseException:
            self.abort()
            raise

    def call(self,method,payload=None,timeout_ms=None):
        if self.closed: raise RuntimeError('closed session')
        self.seq+=1
        limit=self.manifest['timeout_ms'] if timeout_ms is None else timeout_ms
        deadline=time.monotonic_ns()+limit*1000000
        head=dict(version=1,request_id=self.seq,session=self.session,epoch=self.epoch,
                  deadline=deadline,method=method)
        try:
            _send(self.channel,dict(head,payload=payload or {}))
            if not self.channel.poll(max(0,(deadline-time.monotonic_ns())/1e9)):
                raise TimeoutError(method)
            reply=_receive(self.channel)
            if time.monotonic_ns()>deadline: raise TimeoutError(method)
            if any(reply.get(k)!=v for k,v in head.items()): raise ValueError('stale plugin result')
            if reply['error']: raise RuntimeError('plugin',method,reply['error'])
            return reply['payload']
        except BaseException:
            self.abort()
            raise

    def _release(self):
        if self.pool is not None:
            self.pool.close()
            self.pool.unlink()
            self.pool=None

    def configure(self,shape):
        h,w,c=shape
        if c!=3 or not 1<=h*w*3<=MAX_BYTES: raise ValueError('unsupported frame size')
        if self.pool:
            self.call('drain')
            self._release()
        self.shape=shape
        self.size=h*w*3
        self.pool=SharedMemory(create=True,size=2*self.size)
        self.call('configure',dict(height=h,width=w,stride=w*3,format='rgb-u8',bytes=self.size,
                                   pool=self.pool.name,input_offset=0,output_offset=self.size),5000)
        self._submit(np.zeros(shape,dtype=np.uint8),0,1,'warmup')
        self.call('reset',timeout_ms=5000)

    def _submit(self,rgb,pts,duration,method):
        self.generation+=1
        np.ndarray(rgb.shape,np.uint8,buffer=self.pool.buf)[:]=rgb
        data=dict(generation=self.generation,pool=self.pool.name,slot=0,pts_us=round(pts*1000000),
                  duration_us=round(duration*1000000),stride=rgb.shape[1]*3,bytes=self.size,
                  input_offset=0,output_offset=self.size,format='rgb-u8')
        ack=self.call(method,data,30000 if method=='warmup' else None)
        if ack!={'generation':self.generation,'bytes':self.size,'fence':self.seq}:
            self.abort()
            raise ValueError('unmatched frame fence')
        return np.ndarray(rgb.shape,np.uint8,buffer=self.pool.buf,offset=self.size).copy()

    def frame(self,rgb,pts,duration):
        if rgb.dtype!=np.uint8: raise ValueError('RGB8 only')
        if self.shape!=rgb.shape: self.configure(rgb.shape)
        return self._submit(rgb,pts,duration,'process')

    def cue(self,index,text):
        result=self.call('cue',dict(id=index,text=text))
        if result.get('id')!=index: raise ValueError('cue ID changed')
        return result['text']

    def abort(self):
        if self.closed: return
        self.closed=True
        self.channel.close()
        if self.process.is_alive(): self.process.kill()
        self.process.join(3)
        if not self.process.is_alive():
            self._release()
            self.process.close()

    def close(self):
        if self.closed: return
        try:
            self.call('drain',timeout_ms=1000)
            self.call('close',timeout_ms=1000)
            self.process.join(1)
        except Exception:
            pass
        finally:
            self.abort()

    def __enter__(self): return self
    def __exit__(self,*args): self.close()
