import av,numpy as np,cv2
from fractions import Fraction

def sample(path='测试.mkv',n=240,dialogue=None,scale=1):
    rng=np.random.default_rng(42)
    texture=np.random.default_rng(907).uniform(10,245,(16,16,3)).astype(np.uint8)
    with av.open(str(path),'w') as dst:
        v=dst.add_stream('libx264',rate=24)
        v.codec_context.width,v.codec_context.height=320*scale,180*scale
        a=dst.add_stream('pcm_s16le',rate=48000)
        a.codec_context.layout='stereo'
        for i in range(n):
            x=np.full((180,320,3),45 if i<n//2 else 175,np.uint8)
            cv2.circle(x,(30+i%250,80),26,(200,140,80),-1)
            cv2.putText(x,str(i),(100,150),0,1,(255,255,255),2)
            x=x.astype(float)+rng.normal(0,8,x.shape)
            x[:64,192:256]=cv2.resize(cv2.resize(x[:64,192:256],(8,8)),(64,64),interpolation=0)
            if scale>1:
                x=cv2.resize(x,(v.codec_context.width,v.codec_context.height),interpolation=cv2.INTER_LINEAR)
                x+=rng.normal(0,2,x.shape)
                left=200+i
                roi=x[340:468,left:left+128]
                # Visible moving 8px blocks, including when the background is flat.
                roi[:]=cv2.resize(texture,(128,128),interpolation=cv2.INTER_NEAREST)
            pcm=rng.normal(0,.01,(2,2000)).astype('float32')
            if dialogue is not None:
                part=dialogue[:,i*2000:(i+1)*2000]
                pcm[:,:part.shape[1]]+=part
            if i%24==0:
                x[:20,:20]=255
                pcm[:,:100]=.8
            f=av.VideoFrame.from_ndarray(x.clip(0,255).astype('uint8'),format='rgb24')
            f.pts=i
            f.time_base=Fraction(1,24)
            dst.mux(v.encode(f))
            af=av.AudioFrame.from_ndarray(pcm,format='fltp',layout='stereo')
            af.pts=i*2000
            af.sample_rate=48000
            dst.mux(a.encode(af))
        dst.mux(v.encode(None))
        dst.mux(a.encode(None))

if __name__=='__main__': sample()
