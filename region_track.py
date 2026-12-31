"""Short-lived region tracks for the optional local repair path.

All state is scoped to one decoder generation. No images are written to disk.
"""
from dataclasses import dataclass
import cv2 as cv
import numpy as np


@dataclass
class Region:
    box: tuple
    pixels: np.ndarray
    tone: np.ndarray
    confidence: float
    identity: int = 0
    age: int = 1
    backward: tuple | None = None
    forward: tuple | None = None
    propagated: bool = False

    def area(self):
        return self.box[2]*self.box[3]


def overlap(a,b):
    x,y,w,h=a
    u,v,d,e=b
    common=max(0,min(x+w,u+d)-max(x,u))*max(0,min(y+h,v+e)-max(y,v))
    return common/(w*h+d*e-common)


def displacement(first,second,regions):
    """Sparse bidirectional pyramidal flow. Reject weak and inconsistent tracks."""
    if not regions: return []
    points=[]
    for region in regions:
        x,y,w,h=region.box
        corners=cv.goodFeaturesToTrack(first[y:y+h,x:x+w],32,.015,3,mask=region.pixels)
        if corners is None:
            points.append(np.empty((0,1,2),np.float32))
        else:
            points.append(corners+np.float32([x,y]))
    p=np.concatenate(points)
    if not len(p): return [None]*len(points)
    options=dict(winSize=(15,15),maxLevel=3,
                 criteria=(cv.TERM_CRITERIA_EPS|cv.TERM_CRITERIA_COUNT,20,.02))
    q,found,err=cv.calcOpticalFlowPyrLK(first,second,p,None,**options)
    back,valid,_=cv.calcOpticalFlowPyrLK(second,first,q,None,**options)
    accepted=(found[:,0]>0)&(valid[:,0]>0)&(err[:,0]<24)
    accepted&=np.linalg.norm(back[:,0]-p[:,0],axis=1)<1.2
    delta=q[:,0]-p[:,0]
    shifts=[]
    start=0
    for part in points:
        chunk=slice(start,start+len(part))
        start+=len(part)
        group=delta[chunk][accepted[chunk]]
        required=max(3,len(part)//3)
        if len(group)>=required:
            center=np.median(group,axis=0)
            reliable=group[np.linalg.norm(group-center,axis=1)<1.75]
            if len(reliable)>=required:
                shifts.append(tuple(map(int,np.rint(np.median(reliable,axis=0)))))
                continue
        shifts.append(None)
    return shifts


class Tracker:
    def __init__(self,max_regions=16,max_pixels=1048576):
        self.max_regions=max_regions
        self.max_pixels=max_pixels
        self.serial=0
        self.clear()

    def clear(self):
        self.previous=None
        self.regions=[]
        self.predicted=[]
        self.skipped=0

    def predict(self,current):
        self.predicted=[]
        h,w=current.shape
        mask=np.zeros_like(current)
        if self.previous is None or self.previous.shape!=current.shape:
            self.clear()
            return mask
        shifts=displacement(self.previous,current,self.regions)
        for old,move in zip(self.regions,shifts):
            if move is None: continue
            dx,dy=move
            left,top,bw,bh=old.box
            x,y=left+dx,top+dy
            l,r=max(0,x),min(w,x+bw)
            t,b=max(0,y),min(h,y+bh)
            if r<=l or b<=t: continue
            patch=old.pixels[t-y:b-y,l-x:r-x]
            # Do not let a few surviving corners seed a stale mask.
            diff=cv.absdiff(current[t:b,l:r],self.previous[t-dy:b-dy,l-dx:r-dx])
            if not patch.any() or cv.mean(diff,mask=patch)[0]>28: continue
            mask[t:b,l:r]|=patch
            self.predicted.append((old,(x,y,bw,bh),move))
        return mask

    def update(self,current,future,mask,scores,threshold):
        count,labels,stats,_=cv.connectedComponentsWithStats(mask,connectivity=8)
        candidates=[]
        self.skipped=0
        # Bound temporary crops too, even on densely fragmented masks.
        valid=np.flatnonzero((stats[:,4]>=32)&(stats[:,2]>=5)&(stats[:,3]>=5))
        valid=valid[valid!=0]
        order=valid[np.argsort(-stats[valid,4],kind='stable')]
        limit=4*self.max_regions
        self.skipped=max(0,len(order)-limit)
        scratch=4*self.max_pixels
        for label in order[:limit]:
            x,y,bw,bh,size=map(int,stats[label])
            if bw*bh>min(scratch,self.max_pixels):
                self.skipped+=1
                continue
            scratch-=bw*bh
            patch=np.s_[y:y+bh,x:x+bw]
            pixels=(labels[patch]==label).astype(np.uint8)
            score=scores[patch][pixels>0]
            confidence=float(score.mean())
            tone=cv.resize(current[patch],(8,8),interpolation=cv.INTER_AREA)
            region=Region((x,y,bw,bh),pixels,tone,confidence)
            region.propagated=np.count_nonzero(score>threshold)<max(12,size//10)
            candidates.append(region)
        # One-to-one matching of projected boxes and coarse luma appearance.
        links=[]
        for i,region in enumerate(candidates):
            for j,(old,prediction,move) in enumerate(self.predicted):
                iou=overlap(region.box,prediction)
                if iou<.28: continue
                delta=float(cv.absdiff(region.tone,old.tone).mean())
                if delta<=42: links.append((iou-delta/255,i,j))
        used=set()
        for _,i,j in sorted(links,reverse=True):
            obj=candidates[i]
            if obj.identity or j in used: continue
            old,_,(dx,dy)=self.predicted[j]
            if obj.propagated and old.propagated: continue
            obj.identity=old.identity
            obj.age=old.age+1
            obj.backward=(-dx,-dy)
            used.add(j)
        self.regions=[]
        budget=self.max_pixels
        result=np.zeros_like(mask)
        for obj in sorted(candidates,key=lambda r:(bool(r.identity),r.confidence),reverse=True):
            if not obj.identity and obj.propagated: continue
            if len(self.regions)>=self.max_regions or obj.area()>budget:
                self.skipped+=1
                continue
            if not obj.identity:
                self.serial+=1
                obj.identity=self.serial
            x,y,w,h=obj.box
            result[y:y+h,x:x+w]|=obj.pixels
            budget-=obj.area()
            self.regions.append(obj)
        if future is not None:
            for region,move in zip(self.regions,displacement(current,future,self.regions)):
                if move is not None: region.forward=move
        self.previous=current
        self.predicted=[]
        return result


def patch(image,reference,left,top,width,height,displacement):
    """Use the current frame at unobserved edges, never wrap a neighbour."""
    dx,dy=displacement
    h,w=image.shape[-2:]
    x,y=left+dx,top+dy
    l,r=max(0,x),min(w,x+width)
    t,b=max(0,y),min(h,y+height)
    if r<=l or b<=t: return reference
    if l==x and t==y and r==x+width and b==y+height:
        return image[...,t:b,l:r]
    result=reference.clone()
    result[...,t-y:b-y,l-x:r-x]=image[...,t:b,l:r]
    return result


def reconstruct(graph,previous,current,future,regions):
    """Batch similar crops with context; feather only inside accepted masks."""
    from collections import defaultdict
    import torch as T
    import torch.nn.functional as F
    if not regions: return current
    height,width=current.shape[-2:]
    output=current.clone()
    batches=defaultdict(list)
    for region in regions:
        x,y,w,h=region.box
        # The repair net has an 8-pixel receptive radius. A 16-pixel bucket
        # keeps padded batches small and aligns equal shapes.
        tw,th=(w+31)//16*16,(h+31)//16*16
        batches[th,tw].append(region)
    for (th,tw),group in batches.items():
        samples=[]
        for region in group:
            x,y,w,h=region.box
            l,t=x-8,y-8
            crop=current[...,max(0,t):min(height,t+th),max(0,l):min(width,l+tw)]
            center=F.pad(crop,(max(0,-l),max(0,l+tw-width),max(0,-t),max(0,t+th-height)),mode='replicate')
            before=patch(previous,center,l,t,tw,th,region.backward) if region.backward is not None else center
            after=patch(future,center,l,t,tw,th,region.forward) if region.forward is not None else center
            samples.append(T.cat([before,center,after],1))
        residual=graph.apply('repair',T.cat(samples,0))
        for i,region in enumerate(group):
            x,y,w,h=region.box
            distance=cv.distanceTransform(np.pad(region.pixels,1),cv.DIST_L2,3)[1:-1,1:-1]
            strength=T.as_tensor(np.minimum(distance/3,1),device=current.device)
            output[...,y:y+h,x:x+w]+=residual[i:i+1,:,8:8+h,8:8+w]*strength
    return output
