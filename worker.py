from process_launch import playback_scheduling
import sys,json,os,time
from read_ahead import ReadAhead
from policy import preserve_source,output_size,region_data,frame_data,preview_only,generate_identity
from contextlib import ExitStack
from concurrent.futures import Future, ThreadPoolExecutor
from fractions import Fraction
import av,numpy as np


class Encoder:
    """Keep FFmpeg access ordered, with at most three frames in flight."""
    def __init__(self,dst,timings,parallel,trace_video=None):
        self.trace_video=trace_video
        self.completed=[]
        from collections import deque
        self.dst=dst
        self.timings=timings
        self.pending=deque()
        self.pool=None
        if parallel:
            self.pool=ThreadPoolExecutor(max_workers=1)

    def write(self,stream,frame,submitted):
        start=time.perf_counter_ns()
        if isinstance(frame,Future): frame=frame.result()
        packets=stream.encode(frame)
        tracing=self.trace_video is not None and stream is self.trace_video
        if tracing:
            stamps=[round(p.pts*p.time_base*1000000) for p in packets]
        self.dst.mux(packets)
        if tracing:
            now=time.monotonic_ns()
            self.completed.extend((now,pts) for pts in stamps)
            if len(self.completed)>=48 or frame is None:
                print('MUXED '+json.dumps(self.completed),file=sys.stderr,flush=True)
                self.completed.clear()
        if self.timings and isinstance(frame,av.VideoFrame):
            end=time.monotonic()
            return [(end,'queue',(start-submitted)/1e6),
                    (end,'encode_mux',(time.perf_counter_ns()-start)/1e6)]

    def collect(self,sample):
        if sample: self.timings.samples.extend(sample)

    def submit(self,stream,frame):
        submitted=time.perf_counter_ns()
        if not self.pool:
            self.collect(self.write(stream,frame,submitted))
            return
        if len(self.pending)>=3:
            self.collect(self.pending.popleft().result())
        self.pending.append(self.pool.submit(self.write,stream,frame,submitted))

    def close(self):
        if self.pool:
            self.pool.shutdown(wait=True)
            while self.pending:
                self.collect(self.pending.popleft().result())

def target_time(t,tick,rate):
    # A millisecond container may store 1/12 s as 83 ms. Only snap if the
    # target tick could have rounded to this timestamp. Preserve other VFR PTS.
    if rate and rate>2 and tick*rate<1:
        target=Fraction(round(t*rate),rate)
        if abs(target-t)<=tick/2: return target
    return t


def audio_position(part,stream,origin,previous_end):
    """Resolve rounded packet timestamps on the decoded audio sample clock."""
    rate=part.sample_rate
    stamp=part.pts*part.time_base*rate
    tick=stream.time_base*rate
    relative=round(stamp-origin*rate)
    if previous_end is not None and abs(relative-previous_end)<=tick:
        return previous_end
    # A seek can start with a fractional-ms packet just before the cut.
    # Recover its block boundary only within the timestamp quantization error.
    if stream.start_time is not None and tick>1 and part.samples>tick:
        base=stream.start_time*tick
        boundary=base+round((stamp-base)/part.samples)*part.samples
        if abs(boundary-stamp)<=tick/2:
            return round(boundary-origin*rate)
    return relative


class PreviewGraph:
    """Face-only streams bypass the general Torch graph."""
    general=False
    device='cpu'
    mask_pixels=extensions=tracker=timings=None

    def __init__(self,options):
        self.o=options.copy()
        self.count={}

    @staticmethod
    def audio(pcm,channels,rate):
        return pcm


def pipeline(path,out,o,start=0,track=0,span=None,warm=False,weights=None,cancelled=None,preview=None):
    with ExitStack() as cleanup, ReadAhead(path) as buf, av.open(buf) as src:
        v=src.streams.video[0]
        if preserve_source(v.codec_context.format,v.codec_context.color_trc):
            raise ValueError('HDR / high depth')
        lightweight=preview_only(o)
        if lightweight:
            g=PreviewGraph(o)
            v.thread_type='AUTO'
            v.thread_count=4
        else:
            from graph import Graph
            g=Graph(o.copy(),weights=weights)
        if g.extensions: cleanup.callback(g.extensions.close)
        if preview is not None:
            preview.reset()
        elif o.get('face_preview'):
            from face_preview import FacePreview
            preview = FacePreview(o['face_preview'],o.get('_face_anchor'),generate=generate_identity(o))
        def pixels_for(frame):
            pixels = frame.to_ndarray(format='rgb24')
            return preview.apply(pixels) if preview else pixels
        print(g.device,file=sys.stderr,flush=True)
        if warm:
            # Keep the original playing until weights are on the selected device.
            print('READY',file=sys.stderr,flush=True)
            start=float(sys.stdin.buffer.readline())
        g.o['_start']=start
        performance=o.get('_telemetry',False)
        if performance:
            from policy import StageTimings
            g.timings=StageTimings(g.device)
            report_at=time.monotonic()+1
        a=src.streams.audio[track] if src.streams.audio else None
        origin=Fraction((src.start_time or 0)+round(start*1e6),1000000)
        if start: src.seek(round(origin*1e6))
        with av.open(out,'w',format='matroska',options={'cluster_time_limit':'150','live':'1'}) as dst, ExitStack() as encoding:
            fps=v.average_rate or Fraction(24)
            rate=o.get('motion') or fps
            encoder='libx264' if 'libx264' in av.codecs_available else 'ffv1'
            width,height=v.codec_context.width,v.codec_context.height
            ow,oh=output_size(width,height,o)
            if (lightweight or g.device=='cuda') and ow%2==0 and oh%2==0 and o.get('nvenc',True):
                try:
                    probe=av.CodecContext.create('h264_nvenc','w')
                    probe.width,probe.height=ow,oh
                    probe.pix_fmt='yuv420p'
                    probe.open()
                    del probe
                    encoder='h264_nvenc'
                except (ValueError,av.FFmpegError):
                    pass
            print(encoder,file=sys.stderr,flush=True)
            video=dst.add_stream(encoder,rate=fps*2 if rate==2 else rate)
            video.codec_context.width,video.codec_context.height=ow,oh
            par=v.sample_aspect_ratio or Fraction(1)
            video.codec_context.sample_aspect_ratio=(par*Fraction(width*oh,height*ow)).limit_denominator(65535)
            video.codec_context.pix_fmt='yuv444p' if video.codec_context.width%2 or video.codec_context.height%2 else 'yuv420p'
            g.o['_yuv']=video.codec_context.pix_fmt=='yuv420p' and video.codec_context.width%2==0 and video.codec_context.height%2==0
            video.time_base=video.codec_context.time_base=Fraction(1,90000)
            # mpv needs completed keyframe intervals for retained packet seeks.
            if o.get('_seek_cache'):
                video.codec_context.gop_size=max(1,round((fps*2 if rate==2 else rate)/2))
            if encoder=='h264_nvenc':
                video.codec_context.options={'preset':'p1','tune':'ull','rc':'constqp','qp':'16','bf':'0','zerolatency':'1'}
            elif encoder=='libx264':
                video.codec_context.options={'preset':'ultrafast','tune':'zerolatency','crf':'15'}
            if a:
                audio=dst.add_stream('pcm_s16le',rate=a.codec_context.rate)
                audio.codec_context.layout=a.codec_context.layout.name
                rs=av.AudioResampler(format='fltp',layout=a.codec_context.layout,rate=a.codec_context.rate)
            # With no other picture effects, retain native YUV outside the face.
            direct=preview is not None and not any(o.get(k) for k in (
                'sr','repair','clean','motion','extensions','plugins','_live_flow'))
            if direct:
                from face_preview import composite_frame
            prev=None
            last=None
            boundary=None
            audio_end=None
            batch=[]
            def flush_audio():
                if not batch: return
                start_sample=batch[0][0]
                samples=np.concatenate([x for _,x in batch],axis=1)
                batch.clear()
                pcm=g.audio(samples,channels,a.codec_context.rate)
                af=av.AudioFrame.from_ndarray(np.ascontiguousarray(pcm),format='fltp',layout=a.codec_context.layout.name)
                af.sample_rate=a.codec_context.rate
                af.pts=start_sample
                af.time_base=Fraction(1,a.codec_context.rate)
                mux.submit(audio,af)
            done=set()
            mux=Encoder(dst,g.timings,encoder=='h264_nvenc' and
                        (direct or video.codec_context.width>=3000) and o.get('_parallel',True),
                        video if o.get('_trace_mux') else None)
            blender=None
            if direct and mux.pool:
                blender=encoding.enter_context(ThreadPoolExecutor(max_workers=1))
                decoder=encoding.enter_context(ThreadPoolExecutor(max_workers=1))
            encoding.callback(mux.close)
            def emit(y,t,tail=False):
                for pts,rgb in g.pair(prev,y,last,t,tail):
                    if g.o['_yuv'] and rgb.flags.c_contiguous and rgb.shape[1]%32==0:
                        vf=av.VideoFrame.from_numpy_buffer(rgb,format='yuv420p')
                    else:
                        vf=av.VideoFrame.from_ndarray(rgb,format='yuv420p' if g.o['_yuv'] else 'rgb24')
                    vf.time_base=Fraction(1,90000)
                    vf.pts=round(pts*90000)
                    mux.submit(video,vf)
            frames=iter(src.decode(*([v,a] if a else [v])))
            pending=decoder.submit(next,frames,None) if blender else None
            while True:
                if cancelled and cancelled(): return
                if pending:
                    f=g.timings.wall('decode',pending.result) if performance else pending.result()
                    if f is not None: pending=decoder.submit(next,frames,None)
                else:
                    f=g.timings.wall('decode',next,frames,None) if performance else next(frames,None)
                if f is None: break
                if performance and time.monotonic()>=report_at:
                    now=time.monotonic()
                    report_at=now+1
                    print('FRAMES '+json.dumps(frame_data(g.count)),file=sys.stderr,flush=True)
                    if direct:
                        print('FACE '+str(g.count.get('face_applied',0))+' '+str(g.count.get('original',0)),file=sys.stderr,flush=True)
                    if g.tracker is not None: print('REGIONS '+json.dumps(region_data(g.count)),file=sys.stderr,flush=True)
                    print('PERF '+json.dumps(g.timings.snapshot(now)),file=sys.stderr,flush=True)
                    if g.device=='cuda' and o.get('_monitor_memory'):
                        import torch
                        try: free,total=torch.cuda.mem_get_info()
                        except RuntimeError: pass
                        else: print('VRAM',free,total,file=sys.stderr,flush=True)
                if f.pts is None: continue
                t=f.pts*f.time_base-origin
                if isinstance(f,av.VideoFrame):
                    t=target_time(t,f.time_base,o.get('motion'))
                if span and t>=span:
                    # The first frame beyond the cut closes the last interpolation
                    # interval. It belongs to the next part and is never emitted here.
                    if isinstance(f,av.VideoFrame) and boundary is None and prev is not None:
                        if preserve_source(f.format,getattr(f,'color_trc',None)) or f.rotation:
                            raise ValueError('unsupported boundary frame')
                        if not direct: boundary=(g.tensor(pixels_for(f)),t)
                    done.add(type(f))
                    if len(done)==(2 if a else 1): break
                    continue
                if isinstance(f,av.VideoFrame):
                    if t<0 or (prev is not None and t<=last): continue
                    if preserve_source(f.format,getattr(f,'color_trc',None)):
                        raise ValueError('HDR / high depth')
                    if f.rotation: raise ValueError('rotated source')
                    if direct:
                        f.time_base=Fraction(1,90000)
                        f.pts=round(t*90000)
                        vf=g.timings.wall('face',composite_frame,preview,f,blender) if performance else composite_frame(preview,f,blender)
                        if vf is not f and not isinstance(vf,Future):
                            vf.time_base=f.time_base
                            vf.pts=f.pts
                        mux.submit(video,vf)
                        g.count['original']=g.count.get('original',0)+1
                        if preview.expression.overlay is not None:
                            g.count['face_applied']=g.count.get('face_applied',0)+1
                        prev,last=True,t
                        continue
                    pixels=pixels_for(f)
                    rgb=g.timings.call('upload',g.tensor,pixels) if performance else g.tensor(pixels)
                    if prev is not None: emit(rgb,t)
                    prev,last=rgb,t
                    duration=f.duration*f.time_base if f.duration else 1/fps
                else:
                    for part in rs.resample(f):
                        pos=audio_position(part,a,origin,audio_end)
                        audio_end=pos+part.samples
                        data=part.to_ndarray()[:,max(0,-pos):]
                        if span: data=data[:,:max(0,round(span*a.codec_context.rate)-max(0,pos))]
                        if not data.size: continue
                        channels=tuple(c.name for c in part.layout.channels)
                        pos=max(0,pos)
                        if batch and batch[-1][0]+batch[-1][1].shape[1]!=pos:
                            flush_audio()
                        batch.append((pos,data))
                        if not (g.general and o.get('voice')) or pos+data.shape[1]-batch[0][0]>=a.codec_context.rate//4:
                            flush_audio()
            flush_audio()
            if prev is None: raise ValueError('no frames')
            if boundary is not None:
                emit(*boundary)
            elif not direct:
                emit(prev,min(last+duration,span) if span else last+duration,True)
            mux.submit(video,None)
            if a: mux.submit(audio,None)
    if performance:
        print('FRAMES '+json.dumps(frame_data(g.count)),file=sys.stderr,flush=True)
        if g.tracker is not None: print('REGIONS '+json.dumps(region_data(g.count)),file=sys.stderr,flush=True)
        print('PERF '+json.dumps(g.timings.snapshot(time.monotonic())),file=sys.stderr,flush=True)
    if g.mask_pixels is not None:
        g.count['mask_pixels']=int(g.mask_pixels.item())
    print(json.dumps(g.count),file=sys.stderr,flush=True)
    return g.count

class PacketOutput:
    def __init__(self,epoch,cancelled):
        self.epoch=epoch
        self.cancelled=cancelled

    def write(self,data):
        from process_launch import HEADER
        for i in range(0,len(data),65536):
            if self.cancelled(): break
            part=data[i:i+65536]
            sys.stdout.buffer.write(HEADER.pack(self.epoch,len(part)))
            sys.stdout.buffer.write(part)
        return len(data)

    def finish(self):
        from process_launch import HEADER
        sys.stdout.buffer.write(HEADER.pack(self.epoch,0))
        sys.stdout.buffer.flush()


def session(args,warm,control):
    import threading
    options=args['o']
    weights=None
    if preview_only(options):
        playback_scheduling()
        import cv2
        cv2.setNumThreads(3)
    else:
        from graph import Graph
        weights=Graph(options.copy()).nets
    if options.get('face_preview'):
        from face_preview import FacePreview
        args['preview']=FacePreview(options['face_preview'],options.get('_face_anchor'),
                                    generate=generate_identity(options))
    if warm:
        print('READY',file=sys.stderr,flush=True)
        args['start']=float(control.readline())
    requested=(options['_epoch'],args['start'])
    changed=threading.Condition()

    def commands():
        nonlocal requested
        try:
            for line in control:
                epoch,start=json.loads(line)
                with changed:
                    requested=(epoch,start)
                    changed.notify()
        finally:
            with changed:
                requested=None
                changed.notify()

    threading.Thread(target=commands,daemon=True).start()
    while True:
        with changed:
            if requested is None: return
            current=requested
        options['_epoch'],args['start']=current
        print('EPOCH',current[0],file=sys.stderr,flush=True)
        out=PacketOutput(current[0],lambda:requested!=current)
        pipeline(out=out,weights=weights,cancelled=out.cancelled,**args)
        out.finish()
        with changed:
            changed.wait_for(lambda:requested!=current)


def main():
    # Keep a waiting seek reader off the interpreter-owned stdin lock when
    # an encoder failure causes interpreter shutdown.
    control=os.fdopen(os.dup(sys.stdin.fileno()),'rb')
    args=json.loads(control.readline())
    warm=args.pop('warm',False)
    if args.pop('session',False):
        session(args,warm,control)
        return
    control.close()
    if 'export' in args:
        import errno
        from segments import export,ExportBusy
        try:
            export(pipeline,**args)
        except ExportBusy:
            raise SystemExit(21)
        except FileExistsError:
            raise SystemExit(22)
        except OSError as exc:
            if exc.errno==errno.ENOSPC or getattr(exc,'winerror',None)==112:
                raise SystemExit(23)
            raise
    else:
        pipeline(out=sys.stdout.buffer,warm=warm,**args)
        # Deliver EOF as soon as the muxer drains, before CUDA/Python teardown.
        fd=sys.stdout.fileno()
        sys.stdout.flush()
        sys.stdout.close()
        try: os.close(fd)
        except OSError: pass

if __name__=='__main__': main()
