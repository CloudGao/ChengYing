"""Playback decisions and telemetry validation without a GUI dependency."""
import os


def preview_only(options):
    return bool(options.get('face_preview')) and not any(options.get(k) for k in (
        'sr', 'motion', 'clean', 'repair', 'plugins', 'extensions', 'voice', '_live_flow'))


def generate_identity(options):
    return preview_only(options) and os.environ.get('CHENGYING_GENERATE') == '1'


STAGES={'face':'人物锁定与合成','decode':'解码取帧','upload':'上传转换','voice':'人声降噪','detect':'区域检测',
        'repair':'局部修复','clean':'画面降噪','motion':'补帧','sr':'超分',
        'download':'下载画面','encode_mux':'编码封装','queue':'编码排队'}


def region_data(raw):
    keys=('regions','longest_track','matched_regions','skipped_regions')
    if not isinstance(raw,dict): return {}
    values={k:raw.get(k,0) for k in keys}
    if not all(type(v)==int and 0<=v<=2**53 for v in values.values()): return {}
    return values


def frame_data(raw):
    keys=('original','synthesized','held','aligned')
    if not isinstance(raw,dict): return {}
    values={k:raw.get(k,0) for k in keys}
    if not all(type(v)==int and 0<=v<=2**53 for v in values.values()): return {}
    if values['aligned']>values['synthesized']: return {}
    return values


def stage_data(raw):
    import math
    if not isinstance(raw,dict): return {}
    return {k:v for k,v in raw.items() if k in STAGES and type(v)==list and len(v)==3
            and type(v[0])==int and 0<v[0]<=65536
            and all(type(x) in (float,int) and 0<=x<1e9 and math.isfinite(x) for x in v[1:])
            and v[1]<=v[2]}


def buffer_ready(mp,expected,seconds,drained,*,pending=False,warming=False):
    if pending or warming or mp.path!=expected or mp.paused_for_cache: return False
    return ((mp.demuxer_cache_duration or 0)>=seconds or
            (drained is not None and mp.time_pos is not None))


def memory_pressure(free,total):
    """Driver-reported free bytes already account for the desktop and other apps."""
    if not (type(free)==type(total)==int and 0<=free<=total and total>0):
        return False
    return free<min(total//2,max(2*1024**3,total//5))

SR_MODELS={'general':'sr','scene':'sr_scene','line':'sr_line'}
SR_SCALES=(2,2,2,1.5,3,4)


def output_size(width,height,options):
    if not options.get('sr'): return width,height
    scale=options.get('_sr_scale',2)
    if scale not in SR_SCALES: raise ValueError('不支持的超分倍率')
    # Round half pixels up. Preserve exact DAR in the stream sample aspect ratio.
    return int(width*scale+.5),int(height*scale+.5)


def display_scale(width,height,par,view_width,view_height,dpr):
    return min(view_width/(width*par),view_height/height)*dpr


def preserve_source(pixel_format, transfer):
    """The enhancement path currently produces only eight-bit SDR."""
    if transfer in (16,18,'pq','hlg','st2084','smpte2084','arib-std-b67'):
        return True
    if isinstance(pixel_format,str):
        import av
        try:
            pixel_format=av.VideoFormat(pixel_format)
        except ValueError:
            # mpv hardware surface names may be unknown to FFmpeg.
            return False
    return bool(pixel_format and any(c.bits>8 for c in pixel_format.components))


class AutoDisplay:
    def __init__(self):
        self.reset()
    def reset(self):
        self.sr=False
        self.motion=False
        self.pending=None
        self.since=0
    def configure(self,sr,motion):
        self.reset()
        self.sr=sr
        self.motion=motion
    def next(self,now,ratio,rate,previous):
        sr=previous.get('sr',False)
        fps=previous.get('motion',0)
        if self.sr:
            if ratio>1.25: sr=True
            elif ratio<1.10: sr=False
        if self.motion: fps=rate
        if (sr,fps)==(previous.get('sr',False),previous.get('motion',0)):
            self.pending=None
            return
        if self.pending!=(sr,fps):
            self.pending=(sr,fps)
            self.since=now
        elif now-self.since>=(.5 if sr else 1):
            self.pending=None
            return {**previous,'sr':sr,'motion':fps}


class AdaptiveQuality:
    """Make decisions from observations of one uninterrupted playback span."""
    ORDER=('sr','motion','repair','clean')

    def __init__(self):
        self.configure({})

    def configure(self,requested,mode='strict',locked=None,*,manual=()):
        self.requested=dict(requested)
        self.mode=mode
        self.locked=locked
        self.manual=frozenset(manual)
        self.suspended=[]
        self.last_change={}
        self.oom_retried=False
        self.small_tiles=False
        self.advice=False
        self.reset_samples()

    def reset_samples(self):
        self.first=None
        self.stable=None
        self.ratio=None
        self.low_since=None

    def options(self):
        result=dict(self.requested)
        for node in self.suspended:
            result[node]=0
        if not result.get('repair'): result.pop('_track',None)
        if not result.get('motion'): result.pop('_flow',None)
        if not result.get('sr'):
            result.pop('_sr_model',None)
            result.pop('_sr_scale',None)
        if not result.get('repair'):
            result.pop('exclude',None)
            result.pop('mask',None)
        for key in ('_detail','_cut','_threshold'):
            result.pop(key,None)
        if not any(result.get(key) for key in (*self.ORDER,'voice')):
            result.pop('_general',None)
        if not any(result.values()): return {}
        if self.oom_retried or self.small_tiles: result['_tile']=512
        return result

    def reduce(self,now):
        self.stable=None
        self.advice=True
        if self.mode!='auto': return
        for node in self.ORDER:
            if not self.requested.get(node) or node in self.suspended or self.locked==node or node in self.manual:
                continue
            if now-self.last_change.get(node,-100)<10: continue
            self.suspended.append(node)
            self.last_change[node]=now
            self.advice=False
            return self.options()

    def memory_retry(self,now):
        if self.mode!='auto' or self.oom_retried: return
        self.oom_retried=True
        lower=self.reduce(now)
        if lower is None and any(self.requested.get(k) for k in self.ORDER):
            return self.options()
        return lower

    def sample(self,now,position,ahead,rate,drops,blocked,low_memory=False):
        if self.mode=='strict' or not self.requested or rate<=0: return
        if not low_memory: self.low_since=None
        elif self.low_since is None: self.low_since=now
        point=(now,position,ahead,rate,drops)
        if self.first is None:
            self.first=point
            return
        start,media,buffer,speed,previous=self.first
        dt=now-start
        if dt>3 or media>position or rate!=speed or drops<previous or position-media>dt*rate+.5:
            self.reset_samples()
            self.first=point
            return
        if dt<2: return
        self.first=point
        # A full cache throttles the producer. Near 1x there is no evidence
        # of overload until playback also loses buffer, stalls or drops frames.
        self.ratio=max(0,(position-media+ahead-buffer)/(dt*rate))
        if self.low_since is not None and now-self.low_since>=2:
            self.stable=None
            if self.mode=='auto' and not self.small_tiles and any(self.requested.get(k) for k in self.ORDER):
                self.small_tiles=True
                return self.options()
            return self.reduce(now)
        if blocked or drops-previous>=3 or (self.ratio<1.05 and
                (ahead<.3 and position-media<.96*dt*rate or ahead<buffer-.2)):
            return self.reduce(now)
        self.advice=False
        if low_memory or drops!=previous or self.ratio<.98 or (self.ratio<1.1 and ahead<.7):
            self.stable=None
            return
        if self.stable is None: self.stable=start
        if self.suspended and now-self.stable>=15:
            node=self.suspended.pop()
            self.last_change[node]=now
            self.stable=None
            return self.options()
        if self.small_tiles and not self.oom_retried and now-self.stable>=15:
            self.small_tiles=False
            self.stable=None
            return self.options()


class StageTimings:
    """Bounded ten-second window. CUDA events are read after downstream work."""
    def __init__(self,device):
        from collections import deque
        self.device=device
        self.samples=deque(maxlen=65536)
        self.pending=deque(maxlen=4096)

    def call(self,name,fn,*args):
        import time
        if self.device=='cuda':
            import torch
            first=torch.cuda.Event(enable_timing=True)
            last=torch.cuda.Event(enable_timing=True)
            first.record()
            value=fn(*args)
            last.record()
            self.pending.append((time.monotonic(),name,first,last))
            return value
        return self.wall(name,fn,*args)

    def wall(self,name,fn,*args):
        import time
        start=time.perf_counter_ns()
        value=fn(*args)
        end=time.perf_counter_ns()
        self.samples.append((time.monotonic(),name,(end-start)/1e6))
        return value

    def snapshot(self,now):
        from collections import defaultdict
        import numpy as np
        while self.pending and self.pending[0][-1].query():
            stamp,name,first,last=self.pending.popleft()
            if stamp>=now-10:
                self.samples.append((stamp,name,first.elapsed_time(last)))
        while self.samples and self.samples[0][0]<now-10:
            self.samples.popleft()
        grouped=defaultdict(list)
        for stamp,name,duration in self.samples:
            if now-10<=stamp<=now:
                grouped[name].append(duration)
        return {name:[len(values),*np.percentile(values,[50,95]).round(3).tolist()]
                for name,values in grouped.items()}
