"""Train two native 2x residual filters on generated luma patches only."""
import torch as T
import torch.nn.functional as F
from pathlib import Path
from net import network


def patches(style,device,n=16,size=64):
    rand=lambda *s:T.rand(*s,device=device)
    def field(side):
        return F.interpolate(rand(n,1,side,side),size=size,mode='bicubic',align_corners=False)
    base=.65*field(4)+.35*field(10)
    if style=='line':
        # Quantized fills, curved outlines and oblique strokes.
        level=base*4
        image=(level.floor()+.5)/4
        width=.025+.11*rand(n,1,1,1)
        edges=(1-(level-level.round()).abs()/width).clamp(0,1)
        axis=T.linspace(-1,1,size,device=device)
        distance=(axis*rand(n,1,1,1)+axis[:,None]*(rand(n,1,1,1)*2-1)+rand(n,1,1,1)-.5).abs()
        strokes=(1-distance/(.02+.06*rand(n,1,1,1))).clamp(0,1)
        image=T.lerp(image,.12*rand(n,1,1,1),T.maximum(edges,strokes))
    else:
        # Gradients, multiscale texture, depth edges and dim scenes.
        mask=T.sigmoid((field(5)-.5)*(12+120*rand(n,1,1,1)))
        image=T.lerp(base,field(6),mask)+.13*(field(22)-.5)+.04*(field(38)-.5)
        image=image*(.24+.92*rand(n,1,1,1))
    image=image.clamp(0,1)
    source=F.avg_pool2d(image,2)
    return source,image


def train(style,temporal=False):
    T.manual_seed(42671)
    device='cuda' if T.cuda.is_available() else 'cpu'
    model=network('sr').to(device)
    optimizer=T.optim.Adam(model.parameters(),lr=.002)
    schedule=T.optim.lr_scheduler.CosineAnnealingLR(optimizer,2400,eta_min=.00012)
    for step in range(2400):
        domain='scene' if temporal and step%5==0 else style
        source,target=patches(domain,device)
        if temporal:
            shift=1 if step%2==0 else 2
            moved=target.roll(1,dims=-shift)
            target=T.cat([target,moved])
            source=F.avg_pool2d(target,2)
        source=(source+T.randn_like(source)*T.rand(1,device=device)*.005).clamp(0,1)
        base=F.interpolate(source,scale_factor=2,mode='bilinear')
        difference=base+model(source)-target
        loss=difference.square().mean()+.04*difference.abs().mean()
        if temporal:
            first,second=difference.chunk(2)
            drift=(first-second.roll(-1,dims=-shift))[...,6:-6,6:-6]
            loss=loss+1.25*drift.square().mean()
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        optimizer.step()
        schedule.step()
        if step%600==599: print(style,step+1,loss.item(),flush=True)
    T.save(model.cpu().state_dict(),Path('models')/f'sr_{style}.pt')


if __name__=='__main__':
    for style in ('line','scene'): train(style,temporal=style=='line')
