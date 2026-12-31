"""Bounded local translation search and occlusion-aware inverse sampling."""
from collections import Counter
import cv2
import numpy as np
import torch as T
import torch.nn.functional as F


def candidates(a,b):
    # Check textured, changed blocks in both directions. A single accidental
    # patch correspondence cannot authorize moving an entire region.
    h,w=a.shape
    changed=cv2.absdiff(a,b)
    ys,xs=np.where(cv2.boxFilter(changed,-1,(13,13))[8:h-8:12,8:w-8:12]>9)
    votes=Counter()
    proven=[]
    for i in np.linspace(0,len(xs)-1,min(len(xs),96),dtype=int):
        x,y=2+12*xs[i],2+12*ys[i]
        block=a[y:y+13,x:x+13]
        # Skip redundant full searches only if a verified displacement
        # already explains this block, including its non-flat texture.
        if cv2.meanStdDev(block)[1][0,0]<5: continue
        if any(0<=x+dx<=w-13 and 0<=y+dy<=h-13 and
               cv2.norm(block,b[y+dy:y+dy+13,x+dx:x+dx+13],cv2.NORM_L1)<169*4
               for dx,dy in proven):
            continue
        def search(image,patch,x,y):
            l,t=max(0,x-72),max(0,y-72)
            window=image[t:y+85,l:x+85]
            _,score,_,(u,v)=cv2.minMaxLoc(cv2.matchTemplate(window,patch,cv2.TM_CCOEFF_NORMED))
            return score,l+u,t+v
        s,u,v=search(b,block,x,y)
        if s<.79 or abs(u-x)+abs(v-y)<2: continue
        r,p,q=search(a,b[v:v+13,u:u+13],u,v)
        if r>=.79 and abs(p-x)+abs(q-y)<=1:
            delta=(u-x,v-y)
            votes[delta]+=1
            if votes[delta]==2 and len(proven)<6: proven.append(delta)
    return [delta for delta,n in votes.most_common(6) if n>=2]


def shift(image,x,y):
    return cv2.warpAffine(image,np.float32([[1,0,x],[0,1,y]]),image.shape[::-1],
                          flags=cv2.INTER_NEAREST,borderValue=0)


class Alignment:
    def __init__(self,a,b):
        self.height,self.width=a.shape[-2:]
        self.factor=max(1,(max(self.height,self.width)+479)//480)
        frames=T.cat((a,b),0)
        if self.factor>1: frames=F.avg_pool2d(frames,self.factor)
        first,last=frames[:,0].mul(255).round().clamp(0,255).byte().cpu().numpy()
        h,w=first.shape
        self.layers=[]
        self.hold=False
        if min(h,w)<32: return
        stationary=cv2.absdiff(first,last).astype(np.float32)
        self.left=np.zeros_like(first)
        self.right=np.zeros_like(first)
        # A broad brightness jump or a localized overlay appearing over
        # unchanged pixels has no intermediate motion to reconstruct.
        delta=last.astype(np.float32)-first
        if max((delta>18).mean(),(delta< -18).mean())>.9:
            self.hold=True
            return
        for dx,dy in candidates(first,last):
            error=cv2.absdiff(first,shift(last,-dx,-dy)).astype(np.float32)
            valid=shift(np.ones_like(first),-dx,-dy)
            # Favor matches that improve on no motion. Keep the true
            # matching pixels near boundaries without moving the background.
            reliable=(error<=10)&(error+2<stationary)&(valid!=0)
            support=cv2.boxFilter(reliable.astype(np.float32),-1,(7,7))
            mask=((support>.52)|((support>.18)&reliable)).astype(np.uint8)
            mask=cv2.morphologyEx(mask,cv2.MORPH_CLOSE,np.ones((3,3),np.uint8))
            mask*=valid
            if mask.sum()<96: continue
            self.layers.append((dx,dy,mask,support))
            self.left|=mask
            self.right|=shift(mask,dx,dy)
        if self.layers:
            self.static=stationary<3
        else:
            changed=stationary>32
            self.hold=bool(changed.any() and (stationary<3).mean()>.92)

    def warp(self,left,right,u):
        # Resolve competing motion hypotheses at target time. Holes behind a
        # moving foreground use the endpoint in which the background is visible.
        h,w=self.left.shape
        best=np.zeros((h,w),np.float32)
        vector=np.zeros((h,w,2),np.float32)
        for dx,dy,mask,support in self.layers:
            quality=shift(mask*(support+.1),u*dx,u*dy)
            take=quality>best
            vector[take]=(dx,dy)
            best[take]=quality[take]
        owner=np.zeros((h,w),np.float32)
        holes=best==0
        owner[holes&(self.left>self.right)]=1
        owner[holes&(self.right>self.left)]=-1
        owner[holes&self.static]=-1
        data=np.dstack((vector,owner))
        flow=T.from_numpy(data).to(device=left.device).permute(2,0,1)[None]
        height,width=self.height,self.width
        if self.factor>1:
            flow=F.interpolate(flow,size=(height,width),mode='nearest')
        yy,xx=T.meshgrid(T.arange(height,device=left.device),T.arange(width,device=left.device),indexing='ij')
        dx,dy,owner=flow[0]
        def sample(image,t):
            px=(xx+.5-t*dx*self.factor)*(2/width)-1
            py=(yy+.5-t*dy*self.factor)*(2/height)-1
            return F.grid_sample(image,T.stack((px,py),-1)[None],padding_mode='border',align_corners=False)
        a,b=sample(left,u),sample(right,u-1)
        return T.where(owner>0,b,a),T.where(owner<0,a,b)
