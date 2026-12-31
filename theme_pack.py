"""Data-only theme archives. No extraction, XML runtime or external image codecs."""
from dataclasses import dataclass
import io
import json
import re
import stat
import zipfile

import sdk

SLOTS=('title','controls','timeline','playlist','panel','subtitles','popup')
PRESETS={
    'cinema':(6,6,20,195,350,1,24),
    'reading':(8,8,18,245,380,5,20),
    'studio':(4,4,30,170,336,1,16),
}
HEADER=b'P6\n320 180\n255\n'
LIMITS={'theme.json':2048,'previous.svg':2048,'next.svg':2048,
        'preview.ppm':len(HEADER)+320*180*3,'LICENSE.txt':8192}
MAX_BYTES=sum(LIMITS.values())+4096
SVG='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48">'
POLYGON=re.compile(r'<polygon points="([0-9, ]{11,300})"/>')

def icon_points(raw):
    text=raw.decode('ascii')
    if not text.startswith(SVG) or not text.endswith('</svg>'):
        raise ValueError('图标必须使用 48 × 48 画布')
    body=text[len(SVG):-6].strip()
    polygons=[]
    while body:
        match=POLYGON.match(body)
        if not match or len(polygons)>=8:
            raise ValueError('仅允许 polygon 图标')
        points=match[1].split()
        if not 3<=len(points)<=32 or not all(re.fullmatch(r'\d{1,2},\d{1,2}',p) for p in points):
            raise ValueError('无效的矢量图标坐标')
        coords=[tuple(map(int,p.split(','))) for p in points]
        if max(max(p) for p in coords)>48:
            raise ValueError('图标坐标超限')
        if not sum(x*v-y*u for (x,y),(u,v) in zip(coords,coords[1:]+coords[:1])):
            raise ValueError('图标面积为零')
        polygons.append(coords)
        body=body[match.end():].strip()
    if not polygons: raise ValueError('缺少图标')
    return polygons

def default_icon(layout,forward):
    shapes={
        'cinema':[[(7,7),(32,24),(7,41)],[(34,7),(39,7),(39,41),(34,41)]],
        'reading':[[(10,8),(17,8),(33,24),(17,40),(10,40),(26,24)]],
        'studio':[[(5,10),(22,24),(5,38)],[(23,10),(40,24),(23,38)]],
    }
    parts=[SVG]
    for shape in shapes[layout]:
        points=' '.join(f'{x if forward else 48-x},{y}' for x,y in shape)
        parts.append(f'<polygon points="{points}"/>')
    return (''.join(parts)+'</svg>').encode()

def preview(data):
    # A schematic preview never embeds video frames, subtitles or local paths.
    bg,panel,fg,accent=[bytes.fromhex(c[1:]) for c in data['colors']]
    pixels=bytearray(bg*(320*180))
    def rect(x,y,w,h,color):
        for row in range(y,y+h):
            offset=(320*row+x)*3
            pixels[offset:offset+3*w]=color*w
    rect(0,0,320,20,panel)
    rect(10,8,50,4,fg)
    rect(273,8,34,4,accent)
    layout=data['layout']
    if layout=='reading':
        rect(0,21,76,122,panel)
        for y in range(32,126,14): rect(10,y,49,3,accent if y==46 else fg)
    center=198 if layout=='reading' else 160
    for i in range(-14,15): rect(center-9,77+i,2*(15-abs(i)),1,accent)
    rect(center-39,115,78,3,fg)
    rect(center-25,123,50,3,fg)
    rect(0,136,320,3,panel)
    rect(0,136,132,3,accent)
    if layout=='studio': rect(16,141,222,2,accent)
    inset=44 if layout=='cinema' else 0
    rect(inset,146,320-inset*2,30,panel)
    for x in (100,128,156,184,212): rect(x,157,8,8,accent if x==156 else fg)
    return HEADER+pixels

def unique(items):
    result=dict(items)
    if len(result)!=len(items): raise ValueError('重复主题字段')
    return result

@dataclass
class Theme:
    data: dict
    slots: dict
    icons: tuple
    image: bytes
    license: str

    def files(self):
        manifest=dict(self.data,slots=self.slots)
        return {'theme.json':json.dumps(manifest,sort_keys=True).encode(),
                'previous.svg':self.icons[0],'next.svg':self.icons[1],
                'preview.ppm':self.image,'LICENSE.txt':self.license.encode()}

    def encode(self):
        files=self.files()
        validate(files)
        buffer=io.BytesIO()
        with zipfile.ZipFile(buffer,'w') as archive:
            for name,raw in files.items():
                archive.writestr(zipfile.ZipInfo(name),raw)
        return buffer.getvalue()

def create(data,license_text):
    data={'layout':'cinema',**sdk.validate_theme(data)}
    layout=data['layout']
    return Theme(data,dict(zip(SLOTS,PRESETS[layout])),
                 tuple(default_icon(layout,d) for d in (False,True)),preview(data),license_text)

def validate(files):
    if set(files)!=set(LIMITS) or any(len(v)>LIMITS[k] for k,v in files.items()):
        raise ValueError('主题包内容或大小不合法')
    data=json.loads(files['theme.json'].decode('utf8'),object_pairs_hook=unique)
    if not isinstance(data,dict) or 'layout' not in data: raise ValueError('缺少布局')
    slots=data.pop('slots',None)
    sdk.validate_theme(data)
    if not isinstance(slots,dict) or set(slots)!=set(SLOTS): raise ValueError('槽位不完整')
    for index,key in enumerate(SLOTS):
        value=slots[key]
        if type(value)!=int or value not in {preset[index] for preset in PRESETS.values()}:
            raise ValueError('槽位值超出预设范围')
    icons=(files['previous.svg'],files['next.svg'])
    for raw in icons: icon_points(raw)
    image=files['preview.ppm']
    if len(image)!=LIMITS['preview.ppm'] or not image.startswith(HEADER):
        raise ValueError('预览图格式错误')
    notice=files['LICENSE.txt'].decode('utf8')
    if not notice.strip() or any(not c.isprintable() and c not in '\r\n\t' for c in notice):
        raise ValueError('缺少有效的许可证')
    return Theme(data,slots,icons,image,notice)

def load(path):
    if path.suffix.lower()!='.cytheme':
        data=sdk.theme_data(path)
        return Theme(data,{},(),b'','')
    with path.open('rb') as stream:
        raw=stream.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES: raise ValueError('主题包过大')
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            entries=archive.infolist()
            if len(entries)!=len(LIMITS) or archive.comment: raise ValueError('主题包结构错误')
            files={}
            for item in entries:
                key=item.orig_filename
                if (key not in LIMITS or key in files or item.flag_bits & 1 or item.extra
                        or item.comment or stat.S_ISLNK(item.external_attr>>16)
                        or item.compress_type!=zipfile.ZIP_STORED
                        or item.compress_size!=item.file_size or item.file_size>LIMITS[key]):
                    raise ValueError('主题包条目不合法')
                files[key]=archive.read(item)
        return validate(files)
    except (zipfile.BadZipFile,RuntimeError,NotImplementedError,RecursionError) as exc:
        raise ValueError('无法读取主题包') from exc
