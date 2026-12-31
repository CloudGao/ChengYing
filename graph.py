from pathlib import Path
from fractions import Fraction
import numpy as np
import torch as T
import torch.nn.functional as F
from net import network
from policy import SR_MODELS,output_size

def estimate_pan(a,b):
    """Confirm a coherent camera translation before overriding a scene cut."""
    import cv2
    h,w=a.shape[-2:]
    if min(h,w)<32: return None
    factor=max(1,(max(w,h)+511)//512)
    small=T.cat((a,b),0)
    if factor>1: small=F.avg_pool2d(small,factor)
    first,second=small[:,0].float().cpu().numpy()
    (x,y),confidence=cv2.phaseCorrelate(first,second)
    if not np.isfinite([x,y,confidence]).all() or confidence<.45: return None
    dx,dy=round(x*factor),round(y*factor)
    if abs(dx)>w//4 or abs(dy)>h//4 or abs(dx)+abs(dy)<2: return None
    aa=a[...,max(0,-dy):h-max(0,dy),max(0,-dx):w-max(0,dx)]
    bb=b[...,max(0,dy):h-max(0,-dy),max(0,dx):w-max(0,-dx)]
    if (aa-bb).abs().mean().item()>.055: return None
    return dy,dx

def translated_pair(left,right,pan,u):
    """Warp both frames to an intermediate position. Never wrap exposed edges."""
    dy,dx=pan
    h,w=left.shape[-2:]
    def warp(frame,k):
        ty,tx=k*dy,k*dx
        if ty==round(ty) and tx==round(tx):
            rows=(T.arange(h,device=frame.device)-int(ty)).clamp(0,h-1)
            cols=(T.arange(w,device=frame.device)-int(tx)).clamp(0,w-1)
            return frame.index_select(-2,rows).index_select(-1,cols)
        matrix=frame.new_tensor([[[1,0,-2*tx/w],[0,1,-2*ty/h]]])
        grid=F.affine_grid(matrix,frame.shape,align_corners=False)
        return F.grid_sample(frame,grid,padding_mode='border',align_corners=False)
    a,b=warp(left,u),warp(right,u-1)
    # Pixels visible in just one frame must come exclusively from that side.
    for axis,delta in ((-2,dy),(-1,dx)):
        if not delta: continue
        for dst,src,offset in ((a,b,u*delta),(b,a,(u-1)*delta)):
            count=int(np.ceil(abs(offset)))
            if count:
                pos=0 if offset>0 else dst.shape[axis]-count
                dst.narrow(axis,pos,count).copy_(src.narrow(axis,pos,count))
    return a,b

def schedule(start,end,rate):
    if not rate or end-start>Fraction(1,5):
        yield start
    elif rate==2:
        yield start
        yield (start+end)/2
    else:
        n=-(-start*rate//1)
        while Fraction(n,rate)<end:
            yield Fraction(n,rate)
            n+=1

class Graph:
    def __init__(self,options,*,device=None,weights=None):
        self.o=options
        if options.get('sr') and options.get('_sr_model','general') not in SR_MODELS:
            raise ValueError('未知超分模型')
        self.device=device or ('cuda' if T.cuda.is_available() else 'mps' if T.backends.mps.is_available() else 'cpu')
        # A playback session only shares immutable inference networks. Motion
        # history, masks, counters and timings belong to one stream.
        self.nets={} if weights is None else weights
        self.general=bool(options.get('_general'))
        self.live_flow=bool(options.get('_live_flow') and options.get('motion'))
        if self.live_flow and 'motion' not in self.nets:
            from general_inference import LiveFlow
            self.nets['motion']=LiveFlow()
        if self.general:
            import general_inference as gi
            for key in ('sr','clean','motion','repair','voice'):
                if options.get(key) and key not in self.nets:
                    self.nets[key]=(gi.restore_weights(key,self.device) if key in ('sr','clean')
                                    else gi.session(key,self.device))
            if options.get('voice'):
                self.filter=gi.SpeechFilter(self.nets['voice'])
                self.history_audio=np.empty(0,np.float32)
        self.kernels={}
        for op in options.get('plugins',[]):
            if op['op']=='conv':
                self.kernels[op['id']]=[T.tensor(w,dtype=T.float32,device=self.device) for w in op['value']]
        self.timings=None
        self.fused=(self.device=='cuda' and T.version.cuda is not None and
                    not options.get('plugins') and not options.get('extensions') and
                    options.get('_fused',True))
        self.fast_conv=(self.device=='cuda' and T.version.cuda is not None and
                        T.backends.cudnn.is_available() and options.get('_fast_conv',True))
        self.history=None
        self.mask=None
        self.tracker=None
        if options.get('_track') and options.get('repair'):
            from region_track import Tracker
            self.tracker=Tracker()
        self.count={}
        self.mask_pixels=None
        self.extensions=None
        if options.get('extensions'):
            from extension_host import VideoExtensions
            self.extensions=VideoExtensions(options['extensions'],self.device,options.get('_epoch',1))
        for name in ['clean','voice','repair','detect','sr','motion']:
            if name not in self.nets and options.get('repair' if name=='detect' else name):
                net=network(name)
                file=SR_MODELS[options.get('_sr_model','general')] if name=='sr' else name
                from assets import BASIC
                net.load_state_dict(T.load(BASIC/(file+'.pt'),weights_only=True,map_location='cpu'))
                if self.device=='cuda' and name!='voice':
                    net=net.half().to(memory_format=T.channels_last)
                self.nets[name]=net.eval().to(self.device)

    def apply(self,name,x):
        if self.timings is None: return self._apply(name,x)
        return self.timings.call(name,self._apply,name,x)

    def _apply(self,name,x):
        self.count[name]=self.count.get(name,0)+1
        if name!='voice':
            h,w=x.shape[-2:]
            tile=self.o.get('_tile',1024 if h*w>2560*1080 else 0)
            if tile and max(h,w)>tile:
                # The five 3x3 layers use dilations 1,2,3,1,1. Discard
                # the overlapping eight-pixel halo after each forward pass.
                factor=2 if name=='sr' else 1
                result=x.new_empty((x.shape[0],1,h*factor,w*factor))
                for y in range(0,h,tile):
                    for left in range(0,w,tile):
                        top=max(0,y-8)
                        start=max(0,left-8)
                        bottom=min(y+tile,h)
                        right=min(left+tile,w)
                        block=self._infer(name,x[...,top:bottom+8,start:right+8])
                        result[...,y*factor:bottom*factor,left*factor:right*factor]=block[
                            ...,(y-top)*factor:(bottom-top)*factor,
                            (left-start)*factor:(right-start)*factor]
                        self.count['tiles']=self.count.get('tiles',0)+1
                return result
        return self._infer(name,x)

    def _infer(self,name,x):
        if self.device=='cuda' and name!='voice':
            net=self.nets[name]
            src=x.half().contiguous(memory_format=T.channels_last)
            # Keep detection thresholds on the reference path. A last-bit
            # half-precision difference can change membership in the mask.
            if self.fast_conv and name!='detect' and x.shape[-2]*x.shape[-1]>=1_000_000:
                try:
                    z=src
                    for i in range(0,8,2):
                        op=net[i]
                        z=T.ops.aten.cudnn_convolution_relu(z,op.weight,op.bias,
                            op.stride,op.padding,op.dilation,op.groups)
                    z=net[8](z)
                    if name=='sr': z=net[9](z)
                    self.count['fused_conv']=self.count.get('fused_conv',0)+1
                    return z.float()
                except T.cuda.OutOfMemoryError:
                    raise
                except (AttributeError,RuntimeError,TypeError):
                    self.fast_conv=False
                    self.count['conv_fallback']=1
            return net(src).float()
        return self.nets[name](x)

    @T.inference_mode()
    def audio(self,pcm,channels=None,rate=16000):
        if not self.o.get('voice') or pcm.shape[1]<4: return pcm
        if channels is None or all(c=='NONE' for c in channels):
            channels={1:('FC',),2:('FL','FR')}.get(len(pcm),())
        if len(channels)!=len(pcm): return pcm
        if 'FC' in channels: targets=[channels.index('FC')]
        elif 'FL' in channels and 'FR' in channels:
            targets=[channels.index('FL'),channels.index('FR')]
        else: return pcm
        if self.general:
            mid=pcm[targets].mean(0)
            samples=np.concatenate([self.history_audio,mid])
            self.history_audio=samples[-rate//5:].copy()
            clean=self.run_general('voice',self.filter.process,samples,rate)[-len(mid):]
            result=pcm.copy()
            result[targets]=np.clip(result[targets]+(clean-mid)*self.o['voice'],-1,1)
            return result
        x=T.tensor(pcm,device=self.device)
        mid=x[targets[0]] if len(targets)==1 else (x[targets[0]]+x[targets[1]])*.5
        win=T.hann_window(512,device=self.device)
        spec=T.stft(mid,512,128,window=win,return_complex=True,pad_mode='constant')
        mag=spec.abs().T
        noise=mag.median(1,keepdim=True).values.clamp_min(.001)
        gate=self.apply('voice',(mag/noise).unsqueeze(1)).squeeze(1).T
        out=T.istft(spec*gate,512,128,window=win,length=len(mid))
        delta=(out-mid)*self.o['voice']
        for i in targets: x[i]=(x[i]+delta).clamp(-1,1)
        return x.cpu().numpy()

    def tensor(self,rgb):
        return T.as_tensor(rgb,device=self.device).permute(2,0,1).unsqueeze(1).float()/255

    def prepare(self,x,future):
        if 'repair' in self.nets:
            score=self.apply('detect',x.mean(0,keepdim=True))
            prev=self.history
            if prev is None or (prev-x).abs().mean()>.2:
                prev=x
                self.mask=None
            threshold=self.o.get('_threshold',.83)
            mask=score>threshold
            history=self.mask
            if self.tracker is not None:
                if history is None: self.tracker.clear()
                def plane(t):
                    return t[0,0].mul(255).round().clamp(0,255).byte().cpu().numpy()
                current=plane(x)
                propagated=self.tracker.predict(current)
                history=T.from_numpy(propagated).to(x.device)[None,None]
            if history is not None:
                mask|=(score>.55)&(F.max_pool2d(history.float(),5,1,2)>0)
            # Reject isolated detections and flat backgrounds without block edges.
            luma=x.mean(0,keepdim=True)
            dx=(luma-luma.roll(1,3)).abs()
            dy=(luma-luma.roll(1,2)).abs()
            avg=lambda z:F.avg_pool2d(z.float(),13,1,6)
            support=(avg((dx<.008)&(dy<.008))>.37)&(avg(dx>.035)>.035)&(avg(dy>.035)>.035)
            # A two-colour lattice also has flat cells and sharp borders. Look
            # for corners with three different tones in a local neighbourhood.
            corners=(dx>.025)&(dy>.025)&((dx-dy).abs()>.02)
            tiles=F.max_pool2d(corners.float(),8,8,ceil_mode=True)
            varied=F.max_pool2d(tiles,5,1,2)
            support &= F.interpolate(varied,scale_factor=8,mode='nearest')[...,:luma.shape[-2],:luma.shape[-1]]>0
            mask=mask & (avg(mask&support)>.42)
            if self.o.get('exclude'):
                left,top,right,bottom=self.o['exclude']
                h,w=mask.shape[-2:]
                mask[:,:,int(top*h):int(bottom*h),int(left*w):int(right*w)]=False
            if self.tracker is not None:
                selected=self.tracker.update(current,plane(future) if future is not x else None,
                    mask[0,0].byte().cpu().numpy(),score[0,0].cpu().numpy(),threshold)
                mask=T.from_numpy(selected).to(x.device).bool()[None,None]
                tracks=self.tracker.regions
                self.count['regions']=len(tracks)
                self.count['longest_track']=max([self.count.get('longest_track',0)]+[r.age for r in tracks])
                self.count['matched_regions']=self.count.get('matched_regions',0)+sum(r.age>1 for r in tracks)
                self.count['skipped_regions']=self.count.get('skipped_regions',0)+self.tracker.skipped
            self.mask=mask
            if self.o.get('_measure'):
                # Keep the reduction on the device until the stream drains.
                pixels=mask.sum()
                self.mask_pixels=pixels if self.mask_pixels is None else self.mask_pixels+pixels
            self.history=x
            if self.o.get('mask'): return mask.float().expand_as(x)
            if self.general:
                return x
            if self.tracker is not None:
                from region_track import reconstruct
                fixed=reconstruct(self,prev,x,future,self.tracker.regions)
            else:
                fixed=x+self.apply('repair',T.cat([prev,x,future],1))
            x=T.where(mask,fixed,x)
        if 'clean' in self.nets and not self.general:
            x=x+self.o['clean']*self.apply('clean',x)
        return x

    def finish(self,x,color=None,pts=0,duration=0):
        preview=self.o.get('mask') and self.o.get('repair')
        if preview and 'sr' in self.nets:
            x=F.interpolate(x,size=output_size(x.shape[-1],x.shape[-2],self.o)[::-1],mode='nearest')
        elif 'sr' in self.nets and self.general:
            from general_inference import restore
            target=output_size(x.shape[-1],x.shape[-2],self.o)[::-1]
            rgb=(x+color).transpose(0,1).clamp(0,1)
            x=self.run_general('sr',restore,rgb,self.nets['sr'],2,self.o.get('_tile',640)).transpose(0,1)
            if x.shape[-2:]!=target:
                x=F.interpolate(x,size=target,mode='bicubic',align_corners=False)
            color=None
        elif 'sr' in self.nets:
            target=output_size(x.shape[-1],x.shape[-2],self.o)[::-1]
            detail=self.apply('sr',x)
            if self.o.get('_detail',1)!=1: detail=detail*self.o['_detail']
            if (self.fused and target==detail.shape[-2:] and self.o.get('_yuv') and color is not None and
                    x.numel()>=self.o.get('_fusion_min',1_000_000)):
                try:
                    from cuda_output import pack
                    packed=pack(x,color,detail)
                except T.cuda.OutOfMemoryError:
                    raise
                except (ImportError,OSError,AttributeError,RuntimeError,ValueError,TypeError):
                    self.fused=False
                    self.count['pack_fallback']=1
                else:
                    self.count['pack420']=self.count.get('pack420',0)+1
                    return self.download(packed)
            x=F.interpolate(x,scale_factor=2,mode='bilinear')+detail
            if target!=x.shape[-2:]:
                x=F.interpolate(x,size=target,mode='bicubic',align_corners=False)
                self.count['sr_resize']=self.count.get('sr_resize',0)+1
        if color is not None:
            if x.shape!=color.shape:
                color=F.interpolate(color,size=x.shape[-2:],mode='bilinear')
            x=color+x
        for op in (() if preview else self.o.get('plugins',[])):
            if op['op']=='conv':
                x=x.expand(3,-1,-1,-1).transpose(0,1)
                for i,w in enumerate(self.kernels[op['id']]):
                    if i: x=F.relu(x)
                    x=F.conv2d(F.pad(x,(1,1,1,1),'replicate'),w[:81].view(3,3,3,3),w[81:])
                x=x.transpose(0,1)
            if op['op']=='gamma': x=x.clamp(0,1)**op['value']
            if op['op']=='saturation': x=T.lerp(x.mean(0,keepdim=True),x,op['value'])
        if not preview and self.extensions and (self.extensions.pending or self.extensions.items):
            rgb=(x.expand(3,-1,-1,-1)[:,0].permute(1,2,0)*255).round().clamp(0,255).byte().contiguous().cpu().numpy()
            result=self.extensions.frame(rgb,pts+self.o.get('_start',0),duration)
            if result is not rgb: x=self.tensor(result)
        if self.o.get('_yuv'):
            rgb=x.expand(3,-1,-1,-1)[:,0].clamp(0,1)
            r,g,b=rgb
            luma=(.299*r+.587*g+.114*b)
            chroma=F.avg_pool2d(T.stack([(b-luma)*126.41,(r-luma)*159.77]),2)
            h,w=r.shape
            packed=T.cat([16+219*luma,128+chroma.reshape(h//2,w)])
            return self.download(packed.round().byte())
        return self.download((x.expand(3,-1,-1,-1)[:,0].permute(1,2,0)*255).round().clamp(0,255).byte().contiguous())

    def download(self,tensor):
        if self.timings is None: return tensor.cpu().numpy()
        return self.timings.call('download',tensor.cpu).numpy()

    def run_general(self,name,fn,*args):
        self.count[name]=self.count.get(name,0)+1
        if self.timings: return self.timings.call(name,fn,*args)
        return fn(*args)

    def general_pair(self,a,b,t0,t1,tail):
        import general_inference as gi
        def luma(rgb):
            return rgb[:1]*.299+rgb[1:2]*.587+rgb[2:]*.114
        def prepare(rgb,future):
            if 'repair' in self.nets:
                self.prepare(luma(rgb),luma(future))
                if self.o.get('mask'): return self.mask.float().expand_as(rgb)
                rgb=self.run_general('repair',gi.inpaint,self.nets['repair'],rgb.transpose(0,1),self.mask).transpose(0,1)
            if 'clean' in self.nets:
                den=self.run_general('clean',gi.restore,rgb.transpose(0,1),self.nets['clean'],4,self.o.get('_tile',640))
                rgb=T.lerp(rgb,den.transpose(0,1),self.o['clean'])
            return rgb
        diff=(a-b).abs().mean().item()
        cut=tail or t1-t0>Fraction(1,5) or diff>self.o.get('_cut',.22)
        if getattr(self,'next_time',None)==t0:
            first=self.next_rgb
        else:
            first=prepare(a,b)
        if cut and self.tracker is not None: self.tracker.clear()
        last=first if tail else prepare(b,b)
        self.next_time,self.next_rgb=t1,last
        rate=self.o.get('motion',0)
        targets=list(schedule(t0,t1,rate))
        for i,t in enumerate(targets):
            rgb=first
            kind='original' if t==t0 else 'held'
            if t!=t0 and not cut and not self.o.get('mask') and diff>1e-5:
                u=float((t-t0)/(t1-t0))
                rgb=self.run_general('motion',gi.rife,self.nets['motion'],first.transpose(0,1),
                                     last.transpose(0,1),u).transpose(0,1)
                kind='synthesized'
            self.count[kind]=self.count.get(kind,0)+1
            end=targets[i+1] if i+1<len(targets) else t1
            x=luma(rgb)
            yield t,self.finish(x,rgb-x,t,Fraction(1,rate) if rate>2 else end-t)

    @T.inference_mode()
    def pair(self,a,b,t0,t1,tail=False):
        if self.general:
            yield from self.general_pair(a,b,t0,t1,tail)
            return
        difference=(a-b).abs().mean().item()
        gap=t1-t0>Fraction(1,5)
        cut=difference>self.o.get('_cut',.22) or gap
        # Process luminance at full resolution and preserve source chroma.
        def split(rgb):
            luma=rgb[0:1]*.299+rgb[1:2]*.587+rgb[2:3]*.114
            return luma,rgb-luma
        a,ca=split(a)
        b,cb=split(b)
        x=self.prepare(a,a if cut else b)
        pan=None
        if self.o.get('motion') and not gap and not tail and difference>.16:
            pan=estimate_pan(a,b)
            if pan:
                cut=False
                self.count['pan']=self.count.get('pan',0)+1
        if cut and self.tracker is not None:
            self.tracker.clear()
            self.history=None
        targets=list(schedule(t0,t1,self.o.get('motion')))
        align=None
        live=self.live_flow and not self.o.get('mask') and not cut and not tail
        if live and difference>0 and any(t!=t0 for t in targets):
            self.nets['motion'].begin((x+ca).transpose(0,1),(b+cb).transpose(0,1))
        if (self.o.get('_flow') and self.o.get('motion') and not pan and not cut and not tail
                and difference>.001 and any(t!=t0 for t in targets)):
            from motion_align import Alignment
            candidate=Alignment(a,b)
            if candidate.layers: align=candidate
            elif candidate.hold: cut=True
        for index,t in enumerate(targets):
            y=x
            color=None if self.o.get('mask') else ca
            interpolate=color is not None and not cut and not tail and difference>0 and t!=t0
            kind='original' if t==t0 else 'synthesized' if interpolate else 'held'
            self.count[kind]=self.count.get(kind,0)+1
            if interpolate and live:
                u=float((t-t0)/(t1-t0))
                rgb=self.run_general('motion',self.nets['motion'].render,u).transpose(0,1)
                y=rgb[:1]*.299+rgb[1:2]*.587+rgb[2:]*.114
                color=rgb-y
                self.count['aligned']=self.count.get('aligned',0)+1
            elif interpolate:
                u=float((t-t0)/(t1-t0))
                left,right=x,b
                if pan or align:
                    first=T.cat([x,ca],0).transpose(0,1)
                    last=T.cat([b,cb],0).transpose(0,1)
                    if align:
                        aligned=align.warp(first,last,u)
                        self.count['aligned']=self.count.get('aligned',0)+1
                    else: aligned=translated_pair(first,last,pan,u)
                    left,right=(v[:,:1] for v in aligned)
                    if color is not None: color=T.lerp(aligned[0][:,1:],aligned[1][:,1:],u).transpose(0,1)
                elif color is not None: color=T.lerp(ca,cb,u)
                residual=self.apply('motion',T.cat([left,right,T.full_like(left,u)],1))
                # The network can sharpen even identical line art differently
                # for each time phase. Keep static pixels fixed and taper at endpoints.
                limit=(left-right).abs()*(0.5*min(u,1-u))
                residual=residual.clamp(-limit,limit)
                y=T.lerp(left,right,u)+residual
            end=targets[index+1] if index+1<len(targets) else t1
            if self.o.get('motion',0)>2: end=t+Fraction(1,self.o['motion'])
            yield t,self.finish(y,color,t,end-t)
