"""Keep the process owning redirected pipes identical to the managed worker."""
import os
from pathlib import Path
import subprocess
import sys
import queue
import struct
import threading


HEADER=struct.Struct('!QI')


class EpochPipe:
    """One reader drains cancelled muxes even if mpv stopped consuming them."""
    def __init__(self,process,epoch):
        self.process=process
        self.reset(epoch)
        threading.Thread(target=self.pump,daemon=True).start()

    def reset(self,epoch):
        self.current=(epoch,queue.Queue(maxsize=8))

    def pump(self):
        stream=self.process.stdout
        try:
            while True:
                header=stream.read(HEADER.size)
                if len(header)!=HEADER.size: break
                epoch,size=HEADER.unpack(header)
                if size>65536: break
                data=stream.read(size)
                if len(data)!=size: break
                active,q=self.current
                while epoch==active and self.current[1] is q:
                    try:
                        q.put(data,timeout=.05)
                        break
                    except queue.Full:
                        if self.process.poll() is not None: return
        finally:
            if self.process.poll() is None:
                self.process.kill()

    def frames(self,epoch):
        active,q=self.current
        while epoch==active and self.current[1] is q:
            try: data=q.get(timeout=.05)
            except queue.Empty:
                if self.process.poll() is not None: break
                continue
            if not data or self.current[1] is not q: break
            yield data


def launch(command, **kwargs):
    # The Windows CPython venv redirector waits on the real interpreter while
    # retaining inherited handles. Bypass that extra process, preserving the
    # venv identity CPython normally receives from the redirector.
    if (os.name == 'nt' and not getattr(sys, 'frozen', False)
            and sys.prefix != sys.base_prefix and command[0] == sys.executable
            and Path(sys.prefix, 'pyvenv.cfg').is_file()
            and Path(sys.executable).parent.name.lower() == 'scripts'
            and getattr(sys, '_base_executable', None)):
        env = kwargs.get('env')
        kwargs['env'] = dict(os.environ if env is None else env,
                             __PYVENV_LAUNCHER__=sys.executable)
        command = [sys._base_executable, *command[1:]]
    return subprocess.Popen(command, **kwargs)
