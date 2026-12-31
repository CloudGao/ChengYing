"""Bounded file read-ahead for local PyAV sources on slow disks."""
from collections import deque
from threading import Condition,Thread
from pathlib import Path
import os

class ReadAhead:
    def __init__(self,path,limit=16*1024*1024,block=1024*1024):
        if block<1 or limit<block: raise ValueError('invalid buffer')
        self.name=str(path)
        self.size=Path(path).stat().st_size
        self.limit=limit
        self.block=block
        self.pos=0
        self.head=0
        self.queue=deque()
        self.changed=Condition()
        self.closed=False
        self.error=None
        self.t=Thread(target=self.fill,daemon=True)
        self.t.start()
    def fill(self):
        try:
            with open(self.name,'rb') as f:
                while True:
                    with self.changed:
                        self.changed.wait_for(lambda:self.closed or (self.head<self.size and self.head-self.pos+self.block<=self.limit))
                        if self.closed: return
                        offset=self.head
                    f.seek(offset)
                    data=f.read(self.block)
                    with self.changed:
                        if offset!=self.head: continue
                        if not data: raise OSError('source changed')
                        self.queue.append(memoryview(data))
                        self.head+=len(data)
                        self.changed.notify_all()
        except OSError as e:
            with self.changed:
                self.error=e
                self.changed.notify_all()
    def seekable(self): return True
    def readable(self): return True
    def writable(self): return False
    def tell(self): return self.pos
    def seek(self,offset,whence=os.SEEK_SET):
        with self.changed:
            if whence==os.SEEK_END: offset+=self.size
            elif whence==os.SEEK_CUR: offset+=self.pos
            elif whence!=os.SEEK_SET: raise ValueError(whence)
            if offset<0: raise ValueError(offset)
            if offset!=self.pos:
                self.queue.clear()
                self.pos=self.head=offset
                self.changed.notify_all()
            return self.pos
    def read(self,n=-1):
        if n<0: n=self.size-self.pos
        result=bytearray()
        with self.changed:
            while n>0 and self.pos<self.size:
                self.changed.wait_for(lambda:self.closed or self.queue or self.error)
                if self.error: raise self.error
                if self.closed: break
                chunk=self.queue.popleft()
                part=chunk[:n]
                result.extend(part)
                self.pos+=len(part)
                n-=len(part)
                if len(part)<len(chunk): self.queue.appendleft(chunk[len(part):])
                self.changed.notify_all()
        return bytes(result)
    def close(self):
        with self.changed:
            self.closed=True
            self.queue.clear()
            self.changed.notify_all()
        self.t.join(timeout=1)
    def __enter__(self): return self
    def __exit__(self,*args): self.close()
