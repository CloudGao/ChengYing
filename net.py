"""Compact convolutional filters trained entirely on procedural examples."""
import torch as T
from torch import nn
import torch.nn.functional as F

def network(name):
    if name == 'voice':
        return nn.Sequential(nn.Conv1d(1,16,7,padding=3),nn.ReLU(),
                             nn.Conv1d(16,16,5,padding=2),nn.ReLU(),
                             nn.Conv1d(16,1,3,padding=1),nn.Sigmoid())
    channels = dict(detect=1,repair=3,sr=1,clean=1,motion=3)
    layers=[]
    c=channels[name]
    for d in (1,2,3,1):
        layers.extend([nn.Conv2d(c,16,3,dilation=d,padding=d),nn.ReLU()])
        c=16
    layers.append(nn.Conv2d(c,4 if name=='sr' else 1,3,padding=1))
    if name=='sr':
        layers.append(nn.PixelShuffle(2))
    if name=='detect':
        layers.append(nn.Sigmoid())
    return nn.Sequential(*layers)

def train():
    T.manual_seed(725)
    dev='cuda' if T.cuda.is_available() else 'cpu'
    print(dev,flush=True)
    T.backends.cudnn.allow_tf32=True
    rand=lambda *s:T.rand(*s,device=dev)
    for name in ('detect','repair','clean','sr','motion','voice'):
        model=network(name).to(dev)
        opt=T.optim.Adam(model.parameters(),lr=.002)
        for i in range(1200):
            k=4+i%5
            size=8*k
            def resize(x,m='bilinear'):
                return F.interpolate(x,size=size,mode=m)
            x=(resize(rand(12,1,6,6))*.7+resize(rand(12,1,20,20))*.3)
            x=T.where(x>.58,x+.16,x)
            if name in ('detect','repair'):
                mask=resize((rand(12,1,2,2)>.5).float(),'nearest')
                block=lambda a:resize(F.avg_pool2d(a,k),'nearest')
                y=mask*block(x)+(1-mask)*x+T.randn_like(x)*.006
                if name=='detect':
                    loss=F.binary_cross_entropy(model(y),mask)
                else:
                    shifted=lambda d:T.roll(block(T.roll(x,d,3)),-d,3)
                    pred=y+model(T.cat([shifted(-2),y,shifted(2)],1))
                    loss=((pred-x).abs()*mask).mean()
            elif name=='sr':
                y=F.avg_pool2d(x,2)
                loss=(resize(y)+model(y)-x).abs().mean()
            elif name=='clean':
                y=x+T.randn_like(x)*(.01+.12*rand(12,1,1,1))
                loss=(y+model(y)-x).abs().mean()
            elif name=='motion':
                a,b=T.roll(x,-(i%4+1),3),T.roll(x,i%4+1,3)
                t=rand(12,1,1,1)
                mix=a*(1-t)+b*t
                target=T.cat([T.roll(z,round((2*f.item()-1)*(i%4+1)),3) for z,f in zip(x.split(1),t)])
                loss=(mix+model(T.cat([a,b,t.expand_as(x)],1))-target).abs().mean()
            else:
                signal=rand(32,1,256)**18*20
                noise=rand(32,1,256)*2
                mag=signal+noise
                loss=(model(mag)*mag-signal).abs().mean()
            opt.zero_grad()
            loss.backward()
            opt.step()
        print(name,loss.item(),flush=True)
        T.save(model.cpu().state_dict(),'models/'+name+'.pt')

if __name__=='__main__':
    train()
