import re
import hashlib
from pathlib import Path

CATEGORIES=('电影','剧集','动漫','纪录片','综艺','课程','私人视频','待整理')
FOLDERS={
    '电影':'电影 movies movie films 电影库',
    '剧集':'剧集 电视剧 美剧 韩剧 日剧 国产剧 台剧 港剧 tv tvshows shows series',
    '动漫':'动漫 番剧 动画 动漫番剧 anime animation',
    '纪录片':'纪录片 纪实 documentaries documentary',
    '综艺':'综艺 variety',
    '课程':'课程 教程 网课 courses tutorials',
    '私人视频':'私人视频 家庭录像 家庭视频 相册 手机录像 dcim homevideos personal',
}
TYPES={s:k for k,v in FOLDERS.items() for s in v.split()}
def folder_type(name):
    return TYPES.get(re.sub(r'[\s_-]+','',name.casefold()))

NUM=r'[零〇一二两三四五六七八九十百\d]+'
def number(s):
    if s.isdecimal():
        return int(s)
    val=digit=0
    for ch in s:
        if ch in '百十':
            val+=(digit or 1)*(100 if ch=='百' else 10)
            digit=0
        else:
            digit=digit*10+'零一二三四五六七八九'.index(ch.replace('两','二').replace('〇','零'))
    return val+digit

SEASON=re.compile(rf'(?i)^(?:season[ ._-]*|s|第)({NUM})季?$')
EPISODE=re.compile(rf'(?i)(?:s(\d{{1,3}})[ ._-]*e(?:p)?[ ._-]*(\d{{1,4}})|(?:第({NUM})季[ ._-]*)?第({NUM})[集话話期课]|(?<![a-z])ep?[ ._-]*(\d{{1,4}})(?!\d)|(?<!\d)(\d{{1,2}})x(\d{{1,3}})(?!\d))')
SERIAL={'剧集','动漫','纪录片','综艺','课程'}

def classify(root,rel,override=None,source=None):
    path=Path(rel)
    name=path.stem
    dirs=[Path(root).name,*path.parts[:-1]]
    hint=override or source or next((folder_type(d) for d in reversed(dirs) if folder_type(d)),None)
    match=EPISODE.search(name)
    season=episode=None
    prefix=''
    parts=dirs.copy()
    if parts and (m:=SEASON.fullmatch(parts[-1])):
        season=number(m[1])
        parts.pop()
    if match:
        a,b,c,d,e,f,g=match.groups()
        season=number(a or c or f or str(season if season is not None else 1))
        episode=number(b or d or e or g)
        prefix=name[:match.start()].strip(' .-_[]【】')
    elif season is not None or hint in SERIAL:
        m=re.match(r'^(.*?)(?:^|[ ._\[\-])(\d{1,3})(?:\]|$|[ ._-])',name)
        if m and int(m[2]) not in (480,720):
            episode=int(m[2])
            prefix=m[1].strip(' .-_[]')
            if season is None:
                season=1
    if hint=='电影' and not override and not source and match:
        hint=None
    kind=hint or ('剧集' if episode is not None else None)
    if not kind:
        if re.match(r'(?i)^(?:VID|IMG|PXL|MVIMG|DJI|MVI|GX|GOPR)[-_]?\d{4,}',name):
            kind='私人视频'
        elif re.search(r'[ (（.\[]((?:19|20)\d\d)[)）\] ]',name):
            kind='电影'
        else:
            kind='待整理'
    result=dict(kind=kind,series='',group='',season=None,episode=None)
    if kind in SERIAL and episode is not None:
        folder=parts[-1] if parts and not folder_type(parts[-1]) else ''
        series=prefix or folder
        if series:
            clean=re.sub(r'[ ._]+',' ',series).strip()
            key=repr((root,parts[:-1],kind,clean.casefold()))
            result.update(series=clean,group=hashlib.sha256(key.encode()).hexdigest(),season=season,episode=episode)
    return result


def group_shows(items):
    groups={}
    result=[]
    for f in items:
        if not f['group']:
            result.append(f)
            continue
        groups.setdefault(f['group'],[]).append(f)
    for episodes in groups.values():
        episodes.sort(key=lambda f:(f['season'],f['episode'],f['title']))
        rep=episodes[0].copy()
        rep.update(title=rep['series'],episodes=episodes,added=max(x['added'] for x in episodes),
                   seasons=len({x['season'] for x in episodes}),seconds=sum(x['seconds'] for x in episodes))
        result.append(rep)
    return result
