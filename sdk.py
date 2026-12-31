"""v1 declarative GPU operators. No executable files are accepted."""
import json,re
from pathlib import Path
from math import isfinite

def validate(data):
    if not isinstance(data,dict) or set(data)!={'api','id','version','op','value'} or data['api']!=1: raise ValueError('协议版本或权限错误')
    if not re.fullmatch('[a-z][a-z0-9_]{1,39}',data['id']): raise ValueError('插件 ID 无效')
    if type(data['version'])!=int or data['version']<1: raise ValueError('版本无效')
    if data['op']=='conv':
        layers=data['value']
        if not isinstance(layers,list) or not 1<=len(layers)<=4: raise ValueError('层数无效')
        for weights in layers:
            if not isinstance(weights,list) or len(weights)!=84 or not all(type(v) in (float,int) and -8<=v<=8 for v in weights):
                raise ValueError('要求 3×3 RGB 卷积核和偏置')
        return data
    if data['op'] not in ['gamma','saturation']: raise ValueError('未知算子')
    if type(data['value']) not in [int,float] or not .1<=data['value']<=3: raise ValueError('参数超出范围')
    return data

def install(file,folder):
    p=Path(file)
    if p.stat().st_size>8192: raise ValueError('插件过大')
    d=validate(json.loads(p.read_bytes()))
    folder.mkdir(parents=True,exist_ok=True)
    target=folder/(d['id']+'.json')
    if target.exists():
        if validate(json.loads(target.read_bytes()))['version']>=d['version']: raise ValueError('版本未提升')
        target.with_suffix('.bak').write_bytes(target.read_bytes())
    tmp=target.with_suffix('.tmp')
    tmp.write_text(json.dumps(d))
    tmp.replace(target)
    return target
def contrast(a,b):
    def luminance(color):
        rgb=[int(color[i:i+2],16)/255 for i in (1,3,5)]
        return sum(weight*(v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4)
                   for weight,v in zip((.2126,.7152,.0722),rgb))
    lo,hi=sorted((luminance(a),luminance(b)))
    return (hi+.05)/(lo+.05)

def theme_data(path):
    if path.stat().st_size>2048: raise ValueError('主题文件过大')
    return validate_theme(json.loads(path.read_bytes()))

def validate_theme(d):
    if not isinstance(d,dict) or not {'colors','radius','padding'}<=set(d) or set(d)-{'colors','radius','padding','layout'}:
        raise ValueError('主题字段错误')
    if d.get('layout','cinema') not in ('cinema','reading','studio'):
        raise ValueError('未知布局')
    colors=d['colors']
    if not isinstance(colors,list) or len(colors)!=4 or not all(isinstance(c,str) and re.fullmatch('#[0-9A-Fa-f]{6}',c) for c in colors):
        raise ValueError('非法主题')
    if min(contrast(a,b) for a in colors[:2] for b in colors[2:])<4.5:
        raise ValueError('文字对比度不足')
    for k in ('radius','padding'):
        if type(d[k])!=int or not 0<=d[k]<=16: raise ValueError('尺寸错误')
    return d

def palette(path):
    d=theme_data(path)
    return (*d['colors'],d['radius'],d['padding'])

OFFICIAL_KEY='725610e5e0f2600c83d7ee7dada6148ccd95948365be4dddf6701f5bd2374513'
CATALOG={
    'p1':('离线听写',['asr'],'beam',1,5),
    'p2':('翻译',['translation'],'tokens',64,256),
    'p3':('双语字幕',['subtitle'],'outline',1,4),
    'p4':('降噪',['clean','voice'],'strength',.5,1),
    'p5':('局部修复',['repair'],'threshold',.6,.95),
    'p6':('超分',['sr'],'detail',.5,1.5),
    'p7':('补帧',['motion'],'cut',.16,.35),
}

def official_bytes(data):
    return json.dumps(data,sort_keys=True,separators=(',',':'),allow_nan=False).encode()

def verify_official(data,pid):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    if pid not in CATALOG or not isinstance(data,dict):
        raise ValueError('未知官方包')
    name,nodes,param,low,high=CATALOG[pid]
    fields={'api','id','name','nodes','version','settings','signature'}
    if (set(data)!=fields or data['id']!=pid or data['api']!=1 or
        data['name']!=name or data['nodes']!=nodes or type(data['version'])!=int or
        data['version']<1 or not isinstance(data['settings'],dict) or
        set(data['settings'])!={param}):
        raise ValueError('官方包协议、版本或节点不匹配')
    value=data['settings'][param]
    if (type(value) not in (int,float) or not low<=value<=high or
        (param in ('beam','tokens','outline') and type(value)!=int)):
        raise ValueError('官方包参数无效')
    body=data.copy()
    signature=body.pop('signature')
    try:
        key=Ed25519PublicKey.from_public_bytes(bytes.fromhex(OFFICIAL_KEY))
        key.verify(bytes.fromhex(signature),official_bytes(body))
    except (InvalidSignature,TypeError,ValueError) as exc:
        raise ValueError('官方包签名无效') from exc
    return data

def read_official(path):
    with path.open('rb') as f: raw=f.read(8193)
    if len(raw)>8192: raise ValueError('官方包过大')
    try: return json.loads(raw)
    except (ValueError,RecursionError) as exc: raise ValueError('官方包格式无效') from exc

def official(folder):
    for pid in CATALOG:
        try: yield verify_official(read_official(folder/(pid+'.json')),pid)
        except (ValueError,OSError): continue

class OfficialRegistry:
    """Signed node registrations. Missing override uses the shipped package."""
    def __init__(self,bundled,root):
        self.bundled,self.root=Path(bundled),Path(root)

    def state(self,pid):
        if pid not in CATALOG: raise ValueError('未知官方包')
        try: state=read_official(self.root/(pid+'.json'))
        except FileNotFoundError:
            try: package=read_official(self.bundled/(pid+'.json'))
            except FileNotFoundError: return None,None
            return verify_official(package,pid),None
        if not isinstance(state,list) or len(state)!=2:
            raise ValueError('安装记录损坏')
        return tuple(verify_official(d,pid) if d is not None else None for d in state)

    def change(self,pid,action,source=None):
        import os,tempfile
        if pid not in CATALOG: raise ValueError('未知官方包')
        if action=='remove':
            active,previous=None,None
        elif action=='restore':
            active=verify_official(read_official(self.bundled/(pid+'.json')),pid)
            previous=None
        else:
            current,backup=self.state(pid)
            if action=='rollback':
                if not backup: raise ValueError('没有可回退的版本')
                active,previous=backup,None
            elif action=='install':
                active=verify_official(read_official(Path(source)),pid)
                if current and current['version']>=active['version']: raise ValueError('版本未提升')
                previous=current
            else: raise ValueError('未知操作')
        self.root.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.root,delete=False) as f:
            temp=Path(f.name)
        try:
            with temp.open('wb') as f:
                f.write(official_bytes([active,previous]))
                f.flush()
                os.fsync(f.fileno())
            temp.replace(self.root/(pid+'.json'))
        finally:
            temp.unlink(missing_ok=True)
        return active
def rollback(target):
    backup=target.with_suffix('.bak')
    previous=validate(json.loads(backup.read_bytes()))
    if previous['id']!=target.stem: raise ValueError('备份 ID 不符')
    backup.replace(target)

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description='Validate or install an RGB plugin')
    parser.add_argument('file',type=Path)
    parser.add_argument('--install',type=Path)
    args=parser.parse_args()
    data=validate(json.loads(args.file.read_bytes()))
    if args.install: install(args.file,args.install)
    print(data['id'],data['version'],data['op'])
