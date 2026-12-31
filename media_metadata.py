"""Local sidecars and optional metadata providers. No media uploads."""
import json,re,os,unicodedata,time
from pathlib import Path
from urllib.parse import quote,urlsplit,urlencode
from urllib.request import build_opener,Request,HTTPRedirectHandler
from urllib.error import HTTPError
from xml.etree import ElementTree as ET

TM='https://api.themoviedb.org/3'
CINE='https://v3-cinemeta.strem.io'
HOSTS={'api.themoviedb.org','v3-cinemeta.strem.io','images.metahub.space','image.tmdb.org','en.wikipedia.org'}
SCHEMA="""
CREATE TABLE IF NOT EXISTS metadata (target TEXT PRIMARY KEY, payload TEXT, poster BLOB, locked INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS library_options (name TEXT PRIMARY KEY,value TEXT);
CREATE TABLE IF NOT EXISTS performer (key TEXT PRIMARY KEY, bio TEXT,photo BLOB);
CREATE TABLE IF NOT EXISTS custom_sets (target TEXT PRIMARY KEY,name TEXT);
"""
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None


def fetch(url,token='',image=False):
    parsed=urlsplit(url)
    if parsed.scheme!='https' or parsed.netloc not in HOSTS or (token and parsed.netloc!='api.themoviedb.org'):
        raise ValueError('不支持的资料地址')
    headers={'User-Agent':'ChengYing/1.0 local media library'}
    if token:
        headers['Authorization']='Bearer '+token
    limit=8*1024*1024
    for attempt in range(2):
        try:
            with build_opener(NoRedirect).open(Request(url,headers=headers),timeout=8) as response:
                raw=response.read(limit+1)
            break
        except HTTPError as err:
            if attempt or err.code not in (429,502,503,504):
                raise
            time.sleep(2)
    if len(raw)>limit:
        raise ValueError('资料超过大小限制')
    return jpeg(raw) if image else json.loads(raw)


def jpeg(raw):
    from PySide6.QtGui import QImage
    from PySide6.QtCore import QBuffer,QIODevice,Qt
    img=QImage.fromData(raw)
    if img.isNull():
        raise ValueError('图片解码失败')
    if img.width()>700 or img.height()>1050:
        img=img.scaled(700,1050,Qt.KeepAspectRatio,Qt.SmoothTransformation)
    buf=QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf,'JPEG',86)
    return bytes(buf.data())


def identity(f):
    return f.get('group') or f['id']


def title_year(f):
    title=f.get('raw_series') or f.get('series') or f.get('original') or f['title']
    title=re.sub(r'(?i)\b(?:2160p|1080[pi]|720p|4k|bluray|web[- .]?dl|x26[45]|hevc|hdr10)\b.*','',title)
    year=re.search(r'(?<!\d)(?:19|20)\d\d(?!\d)',title)
    if year and year.start()>0:
        return re.sub(r'[._]+',' ',title[:year.start()]).strip(' -([（【'),year[0]
    return re.sub(r'[._]+',' ',title).strip(' -'),''


def norm(name):
    return re.sub(r'[\W_]+','',unicodedata.normalize('NFKC',name).casefold())


def credential():
    if os.getenv('TMDB_READ_TOKEN'):
        return os.environ['TMDB_READ_TOKEN']
    import vault
    try:
        return vault.access('get',TM,'metadata')
    except vault.VaultError:
        return ''


def tmdb(path,token,**params):
    if not token:
        raise ValueError('请先保存 TMDB 读取令牌')
    return fetch(TM+path+'?'+urlencode(dict(language='zh-CN',**params)),token)


def search(name,tv,provider,token=''):
    if not name.strip():
        return []
    if provider=='TMDB':
        typ='tv' if tv else 'movie'
        data=tmdb('/search/'+typ,token,query=name,include_adult='false')['results']
        return [dict(id=str(x['id']),type=typ,name=x.get('title') or x.get('name',''),
                     original=x.get('original_title') or x.get('original_name',''),
                     year=(x.get('release_date') or x.get('first_air_date') or '')[:4],source='TMDB')
                for x in data[:16] if not x.get('adult')]
    typ='series' if tv else 'movie'
    rows=fetch(f'{CINE}/catalog/{typ}/top/search={quote(name,safe="")}.json')['metas']
    return [dict(id=x['id'],name=x['name'],type=typ,year=str(x.get('releaseInfo',''))[:4],source='Cinemeta')
            for x in rows[:16] if re.fullmatch(r'tt\d+',x['id'])]


def match(rows,title,year):
    same=[r for r in rows if norm(title) in (norm(r['name']),norm(r.get('original','')))
          and (not year or r['year']==year)]
    return same[0] if len(same)==1 else None


def tm_image(path):
    return 'https://image.tmdb.org/t/p/w500'+path if path else ''


def details(row,token=''):
    kind=row['type']
    if row['source']=='TMDB':
        x=tmdb('/'+kind+'/'+row['id'],token,append_to_response='credits')
        cast=[dict(name=a['name'],role=a.get('character',''),id=str(a['id']),photo=tm_image(a.get('profile_path')))
              for a in x['credits']['cast'][:20]]
        directors=[a['name'] for a in x['credits']['crew'] if a['job']=='Director']
        data=dict(plot=x.get('overview',''),rating=x.get('vote_average') if x.get('vote_count') else None,
                  genres=[g['name'] for g in x['genres']],cast=cast,directors=directors,
                  collection=(x.get('belongs_to_collection') or {}).get('name',''),image=tm_image(x.get('poster_path')))
    else:
        x=fetch(f"{CINE}/meta/{kind}/{row['id']}.json")['meta']
        data=dict(plot=x.get('description',''),rating=x.get('imdbRating'),genres=x.get('genres') or x.get('genre') or [],
                  cast=[dict(name=n,role='') for n in (x.get('cast') or [])[:20]],directors=x.get('director') or [],
                  collection='',image=x.get('poster') or '')
    data.update(row)
    data['rating']=rating(data['rating'])
    data['plot']=(data.get('plot') or '')[:6000]
    return data


def rating(val):
    try:
        n=float(val)
        return round(n,1) if 0<n<=10 else None
    except (ValueError,TypeError):
        return None


def biography(actor,token):
    if actor.get('id'):
        x=tmdb('/person/'+actor['id'],token)
        return dict(text=(x.get('biography') or '')[:5000],born=x.get('birthday') or '',place=x.get('place_of_birth') or '',
                    source='TMDB',url='https://www.themoviedb.org/person/'+actor['id'])
    slug=quote(actor['name'].replace(' ','_'),safe='')
    x=fetch('https://en.wikipedia.org/api/rest_v1/page/summary/'+slug)
    if x.get('type')=='disambiguation' or not re.search('actor|actress|performer|comedian|singer|director',x.get('description') or '',re.I):
        raise ValueError('未能确认同名演员')
    return dict(text=x['extract'][:2500],born='',place='',source='Wikipedia · CC BY-SA',url='https://en.wikipedia.org/wiki/'+slug)


def safe_file(path,root,limit):
    if not path.is_relative_to(root) or not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root):
        return None
    with path.open('rb') as stream:
        raw=stream.read(limit+1)
    return raw if len(raw)<=limit else None


def sidecar(f):
    p=Path(f['path'])
    folders=[p.parent]
    if f.get('group') and p.parent!=Path(f['root']):
        folders.append(p.parent.parent)
    candidates=([d/'tvshow.nfo' for d in folders] if f.get('group') else [p.with_suffix('.nfo'),p.parent/'movie.nfo'])
    data=None
    for nfo in candidates:
        raw=safe_file(nfo,f['root'],1024*1024)
        if not raw:
            continue
        if re.search(br'<!\s*(DOCTYPE|ENTITY)',raw.replace(b'\x00',b''),re.I):
            raise ValueError('不支持外部实体')
        doc=ET.fromstring(raw)
        def one(key):
            return (doc.findtext(key) or '').strip()
        data=dict(name=one('title') or title_year(f)[0],year=(one('year') or one('premiered'))[:4],
                  plot=(one('plot') or one('outline'))[:6000],rating=rating(one('rating') or one('ratings/rating/value')),
                  genres=[g.text.strip() for g in doc.findall('genre') if g.text],
                  directors=[g.text.strip() for g in doc.findall('director') if g.text],
                  cast=[dict(name=a.findtext('name'),role=a.findtext('role') or '') for a in doc.findall('actor') if a.findtext('name')][:30],
                  collection=one('set/name') or one('set'),source='NFO')
        break
    poster=None
    for image in [p.with_name(p.stem+'-poster.jpg'),p.with_suffix('.jpg')]+[d/('poster.'+ext) for d in folders for ext in ('jpg','png','webp')]:
        raw=safe_file(image,f['root'],8388608)
        if raw:
            poster=jpeg(raw)
            break
    return data,poster


def searchable(f):
    m=f.get('meta',{})
    return ' '.join([f['title'],f['series'],f.get('original',''),m.get('name',''),m.get('year',''),m.get('collection',''),
                     *m.get('genres',[]),*m.get('directors',[]),*(x['name'] for x in m.get('cast',[]))]).casefold()


class Metadata:
    def __init__(self,lib):
        self.lib=lib

    def option(self,name,value=None):
        with self.lib.connect() as db:
            if value is not None:
                db.execute('INSERT OR REPLACE INTO library_options VALUES(?,?)',(name,value))
            row=db.execute('SELECT value FROM library_options WHERE name=?',(name,)).fetchone()
        return row[0] if row else ''

    def save(self,key,data,poster,locked=False):
        with self.lib.connect() as db:
            db.execute("""INSERT INTO metadata VALUES(?,?,?,?) ON CONFLICT(target) DO UPDATE SET
                payload=excluded.payload,poster=excluded.poster,locked=excluded.locked
                WHERE metadata.locked=0 OR excluded.locked=1""",(key,json.dumps(data),poster,int(locked)))

    def assign(self,key,row,token):
        data=details(row,token)
        try:
            poster=fetch(data['image'],image=True) if data.get('image') else None
        except (OSError,ValueError):
            poster=None
        self.save(key,data,poster,True)

    def sync(self,provider='',token='',notify=None,cancel=None):
        seen=set()
        found=failed=unmatched=0
        reason=''
        with self.lib.connect() as db:
            cached={k:(json.loads(m),locked,has_image) for k,m,locked,has_image in db.execute('SELECT target,payload,locked,poster IS NOT NULL FROM metadata')}
        for f in self.lib.items():
            if self.lib.closed.is_set() or (cancel and cancel.is_set()):
                return f'已停止刮削 · 已更新 {found} 项'
            key=identity(f)
            if key in seen:
                continue
            seen.add(key)
            prev,locked,has_image=cached.get(key,({},0,False))
            if locked:
                continue
            try:
                data,poster=sidecar(f)
                if not data and provider and f['kind'] not in ('私人视频','课程','待整理'):
                    if prev.get('source')==provider and (has_image or not prev.get('image')):
                        if poster:
                            self.save(key,prev,poster)
                        continue
                    title,year=title_year(f)
                    if title:
                        row=match(search(title,bool(f['group']) or f['kind']=='剧集',provider,token),title,year)
                        if row:
                            data=details(row,token)
                        else:
                            unmatched+=1
                if data and not poster and data.get('image'):
                    try:
                        poster=fetch(data['image'],image=True)
                    except Exception:
                        failed+=1
                if data or poster:
                    self.save(key,data or prev or dict(source='本地海报'),poster)
                    found+=1
            except Exception as error:
                failed+=1
                reason=' · '+('HTTP '+str(error.code) if isinstance(error,HTTPError) else type(error).__name__)
                if isinstance(error,HTTPError) and error.code in (401,403,429):
                    return '已暂停联网刮削，请检查令牌、权限或请求频率'+reason
            if notify and len(seen)%10==0:
                notify()
        return f'资料更新 {found} 项 · 待匹配 {unmatched} 项 · 失败 {failed} 项'+reason

def enrich(items,records,custom):
    for f in items:
        key=identity(f)
        f['original']=f['title']
        f['raw_series']=f['series']
        m,poster=records.get(key,({},False))
        m=m.copy()
        if key in custom:
            m['collection']=custom[key]
        f.update(meta=m,poster=bool(poster))
        if m.get('name'):
            if f['group']:
                f['series']=m['name']
            else:
                f['title']=m['name']
    # Only infer numbered sequels when the base title also exists locally.
    bases={norm(f['title']):f for f in items if f['kind']=='电影' and not f['group']}
    for f in bases.values():
        m=re.fullmatch(r'(.+?)(?:\s+|(?<=[\u4e00-\u9fff]))(?:[2-9]|1\d|II|III|IV|V|VI|VII|VIII|IX|X)(?:\s*[:：].*)?',f['title'])
        base=bases.get(norm(m[1])) if m else None
        if base:
            label=base['meta'].get('collection') or f['meta'].get('collection') or base['title']+' 系列'
            for item in (base,f):
                if identity(item) not in custom and not item['meta'].get('collection'):
                    item['meta']['collection']=label
    return items
