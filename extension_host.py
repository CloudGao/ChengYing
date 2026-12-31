"""Execution adapters. A broken extension bypasses only its own stage."""
from contextlib import ExitStack
import json
import sys
import time

from extension import order
from plugin_ipc import Client

class VideoExtensions:
    def __init__(self,descriptors,device,epoch=1):
        self.items=[]
        self.device=device
        self.epoch=epoch
        self.pending=order(descriptors)
        self.stack=ExitStack()
        self.status={}

    def report(self,identifier,status):
        self.status[identifier]=status
        print('EXT '+json.dumps({'id':identifier,'status':status}),file=sys.stderr,flush=True)

    def start(self):
        for d in self.pending:
            key=d['manifest']['id']
            device=d.get('device','preferred')
            if device=='preferred':
                device=self.device if self.device in d['manifest']['devices'] else 'cpu'
            try:
                if device not in (self.device,'cpu'): raise ValueError('device not present')
                client=self.stack.enter_context(Client(d,device,self.epoch))
                self.items.append((key,client))
                self.report(key,'ready '+device)
            except Exception as e:
                self.report(key,'bypassed '+type(e).__name__)
        self.pending=[]

    def frame(self,rgb,pts,duration):
        if self.pending: self.start()
        for key,client in self.items[:]:
            try:
                rgb=client.frame(rgb,pts,duration)
            except Exception as e:
                self.items.remove((key,client))
                client.abort()
                self.report(key,'bypassed '+type(e).__name__)
        return rgb

    def close(self):
        self.stack.close()
        self.items.clear()

def layout(descriptors,cues,active):
    """Apply text-only callbacks to a detached copy; never accept timecodes."""
    with ExitStack() as stack:
        clients=[stack.enter_context(Client(d,'cpu')) for d in order(descriptors)]
        for i,event in enumerate(cues):
            for client in clients:
                if not active(): raise InterruptedError()
                value=client.cue(i,event.plaintext)
                if any(c in value for c in ('{','}','\\','<','>','\x00')):
                    raise ValueError('subtitle markup not allowed')
                event.plaintext=value
    return cues
