"""High quality inference, with immutable sessions cached for a playback job."""
import sys
import numpy as np
import torch as t
import torch.nn.functional as F
from general_models import ROOT,VIDEO,checked

def session(node,device):
    if device=='cuda' and (ROOT/'ort').is_dir() and 'onnxruntime' not in sys.modules:
        sys.path.insert(0,str(ROOT/'ort'))
    import onnxruntime as rt
    options=rt.SessionOptions()
    options.intra_op_num_threads=1 if node=='voice' else 4
    options.log_severity_level=3
    providers=['CPUExecutionProvider']
    if device=='cuda' and node=='motion' and 'CUDAExecutionProvider' in rt.get_available_providers():
        providers.insert(0,('CUDAExecutionProvider',{'arena_extend_strategy':'kSameAsRequested','cudnn_conv_algo_search':'HEURISTIC'}))
    return rt.InferenceSession(str(checked(VIDEO[node])),options,providers=providers)

def restore_weights(node,device):
    data=t.load(checked(VIDEO[node]),map_location='cpu',weights_only=True)
    weights={}
    for k,v in data.get('params_ema',data.get('params')).items():
        if device=='cuda' and v.ndim==4: v=v.contiguous(memory_format=t.channels_last)
        weights[k]=v.to(device=device,dtype=t.float16 if device=='cuda' else t.float32)
    return weights

def enhance(x,w,scale):
    def conv(z,k):
        return F.conv2d(z,w[k+'.weight'],w[k+'.bias'],padding=1)
    def act(z): return F.leaky_relu(z,.2)
    if scale==4:
        z=x
        for i in range(0,66,2):
            z=F.prelu(conv(z,'body.'+str(i)),w[f'body.{i+1}.weight'])
        return F.pixel_shuffle(conv(z,'body.66'),4)+F.interpolate(x,scale_factor=4,mode='nearest')
    z=base=conv(F.pixel_unshuffle(x,2),'conv_first')
    for block in range(23):
        initial=z
        for d in range(1,4):
            layers=[z]
            for i in range(1,6):
                a=conv(t.cat(layers,1),f'body.{block}.rdb{d}.conv{i}')
                if i<5: layers.append(act(a))
            z=z+.2*a
        z=initial+.2*z
    z=base+conv(z,'conv_body')
    for i in (1,2):
        z=act(conv(F.interpolate(z,scale_factor=2,mode='nearest'),f'conv_up{i}'))
    return conv(act(conv(z,'conv_hr')),'conv_last')

def restore(rgb,weights,scale,tile=640):
    # Tile the full-colour network. Discard halo and never break pixel-unshuffle parity.
    h,w=rgb.shape[-2:]
    x=F.pad(rgb,(0,w%2,0,h%2),mode='replicate').to(weights[next(iter(weights))].dtype)
    factor=2 if scale==2 else 1
    out=rgb.new_empty((1,3,h*factor,w*factor))
    if rgb.is_cuda: x=x.contiguous(memory_format=t.channels_last)
    else: tile=min(tile,256)
    for i in range(0,h,tile):
        for j in range(0,w,tile):
            top,left=max(0,i-32),max(0,j-32)
            a=enhance(x[...,top:i+tile+32,left:j+tile+32],weights,scale)
            if scale==4: a=F.avg_pool2d(a,4)
            dest=out[...,i*factor:(i+tile)*factor,j*factor:(j+tile)*factor]
            y,x0=(i-top)*factor,(j-left)*factor
            dest.copy_(a[...,y:y+dest.shape[-2],x0:x0+dest.shape[-1]])
    return out.clamp_(0,1)

def rife(model,a,b,u):
    h,w=a.shape[-2:]
    pad=(0,-w%64,0,-h%64)
    def inp(x): return F.pad(x,pad,mode='replicate').float().contiguous()
    a,b=inp(a),inp(b)
    ts=a.new_full((1,1,1,1),u)
    if a.is_cuda and 'CUDAExecutionProvider' in model.get_providers():
        io=model.io_binding()
        result=t.empty_like(a)
        for key,z in [('img0',a),('img1',b),('timestep',ts)]:
            io.bind_input(key,'cuda',z.get_device(),np.float32,tuple(z.shape),z.data_ptr())
        io.bind_output('frame','cuda',a.get_device(),np.float32,tuple(a.shape),result.data_ptr())
        t.cuda.current_stream().synchronize()
        model.run_with_iobinding(io)
        io.synchronize_outputs()
    else:
        result=t.from_numpy(model.run(None,dict(img0=a.cpu().numpy(),img1=b.cpu().numpy(),
                            timestep=ts.cpu().numpy()))[0]).to(a.device)
    return result[...,:h,:w].clamp(0,1)

def inpaint(model,rgb,mask):
    if not mask.any(): return rgb
    size=rgb.shape[-2:]
    image=F.interpolate(rgb,(512,512),mode='bilinear',align_corners=False)
    m=F.adaptive_max_pool2d(mask.float(),(512,512))
    pred=model.run(None,dict(image=image.cpu().numpy(),mask=m.cpu().numpy()))[0]
    fixed=F.interpolate(t.from_numpy(pred).to(rgb.device)/255,size,mode='bilinear',align_corners=False)
    return t.where(mask,fixed.clamp(0,1),rgb)

class SpeechFilter:
    def __init__(self,model):
        self.model=model
        self.win=np.sqrt(np.hanning(513)[:-1]).astype('f')
        self.specs=model.get_inputs()[1:]

    def process(self,samples,rate=16000):
        # Centre the STFT, overlap-add, then trim to the exact input length.
        n=len(samples)
        size=max(1,round(n*16000/rate))
        def resize(x,k):
            return F.interpolate(t.from_numpy(x)[None,None],size=k,mode='linear',align_corners=False)[0,0].numpy()
        x=resize(samples,size) if rate!=16000 else samples
        buf=np.pad(x,(256,256+(-size)%256))
        out=np.zeros_like(buf)
        states=[np.zeros(v.shape,'f') for v in self.specs]
        for j in range(0,len(buf)-511,256):
            spec=np.fft.rfft(buf[j:j+512]*self.win).astype('complex64')
            args={s.name:v for s,v in zip(self.specs,states)}
            args['mix']=spec.view('f').reshape(1,257,1,2)
            y,*states=self.model.run(None,args)
            out[j:j+512]+=np.fft.irfft(y.reshape(-1).view('complex64'))*self.win
        out=out[256:256+size]
        return resize(out,n) if rate!=16000 else out

class LiveFlow:
    """Infer low-resolution bidirectional pixel offsets, sample the original RGB frames."""
    def __init__(self):
        import hashlib
        data=(ROOT/'rife_flow.onnx').read_bytes()
        if hashlib.sha256(data).hexdigest()!='c8bfdca57fa3c540fa6f1031659518915ac47247127d5bdc076815cbedaba448':
            raise ValueError('实时光流模型校验失败')
        if (ROOT/'ort').is_dir() and 'onnxruntime' not in sys.modules:
            sys.path.insert(0,str(ROOT/'ort'))
        import onnxruntime as rt
        opt=rt.SessionOptions()
        opt.log_severity_level=3
        opt.intra_op_num_threads=1
        self.model=rt.InferenceSession(data,opt,providers=[('CUDAExecutionProvider',dict(
            cudnn_conv_algo_search='HEURISTIC',arena_extend_strategy='kSameAsRequested'))])
        if 'CUDAExecutionProvider' not in self.model.get_providers():
            raise RuntimeError('实时 RIFE 需要 CUDA')
        self.size=None

    def begin(self,a,b,width=512):
        h,w=a.shape[-2:]
        ratio=min(1.,width/max(h,w))
        H,W=[max(64,round(k*ratio/64)*64) for k in (h,w)]
        self.first,self.last=a,b
        if self.size!=(h,w,H,W):
            self.size=(h,w,H,W)
            self.scale=a.new_tensor([2/W,2/H,2/W,2/H])[None,:,None,None]
            self.grid=F.affine_grid(t.eye(2,3,device=a.device)[None],a.shape,align_corners=False)
        self.inputs=[F.interpolate(z,(H,W),mode='bilinear',align_corners=False).contiguous() for z in (a,b)]
        self.io=self.model.io_binding()
        for key,z in zip(('img0','img1'),self.inputs):
            self.io.bind_input(key,'cuda',z.get_device(),np.float32,tuple(z.shape),z.data_ptr())
        self.flow=a.new_empty((1,4,H,W))
        self.mix=a.new_empty((1,1,H,W))
        for key,z in zip(self.model.get_outputs(),(self.flow,self.mix)):
            self.io.bind_output(key.name,'cuda',z.get_device(),np.float32,tuple(z.shape),z.data_ptr())

    def render(self,u):
        h,w,H,W=self.size
        ts=self.flow.new_full((1,1,1,1),u)
        self.io.bind_input('timestep','cuda',ts.get_device(),np.float32,tuple(ts.shape),ts.data_ptr())
        # I/O binding passes raw pointers. ORT cannot infer dependencies on
        # the PyTorch stream that produced both resized frames and the time.
        t.cuda.current_stream().synchronize()
        self.io.synchronize_inputs()
        self.model.run_with_iobinding(self.io)
        self.io.synchronize_outputs()
        flow=F.interpolate(self.flow*self.scale,(h,w),mode='bilinear',align_corners=False)
        mix=F.interpolate(self.mix,(h,w),mode='bilinear',align_corners=False)
        def warp(z,d):
            return F.grid_sample(z,self.grid+d.permute(0,2,3,1),mode='bilinear',padding_mode='border',align_corners=False)
        return t.lerp(warp(self.last,flow[:,2:]),warp(self.first,flow[:,:2]),mix)
