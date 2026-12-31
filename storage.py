"""Private-by-default identifiers for per-media settings and explicit subtitle saves."""
import hashlib,json,sqlite3,time
from pathlib import Path

def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()

def fingerprint(path):
    p=Path(path).resolve()
    st=p.stat()
    return digest([str(p),st.st_size,st.st_mtime_ns])

class Store:
    def __init__(self,path):
        self.memory={}
        path=Path(path)
        path.parent.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(path)
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS profiles(k TEXT PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS captions(k TEXT PRIMARY KEY, payload TEXT NOT NULL, modified INTEGER);
            CREATE TABLE IF NOT EXISTS translations(k TEXT PRIMARY KEY, value TEXT NOT NULL, modified INTEGER);
            CREATE TABLE IF NOT EXISTS history(k TEXT PRIMARY KEY, position REAL NOT NULL, modified INTEGER);
            CREATE INDEX IF NOT EXISTS translation_age ON translations(modified);
            CREATE TABLE IF NOT EXISTS cache_policy(
                id INTEGER PRIMARY KEY CHECK(id=1), days INTEGER, quota INTEGER, used INTEGER);
            INSERT OR IGNORE INTO cache_policy
                SELECT 1,90,67108864,coalesce(sum(length(cast(value as blob))),0) FROM translations;
            CREATE TRIGGER IF NOT EXISTS cache_add AFTER INSERT ON translations BEGIN
                UPDATE cache_policy SET used=used+length(cast(new.value as blob));
            END;
            CREATE TRIGGER IF NOT EXISTS cache_update AFTER UPDATE OF value ON translations BEGIN
                UPDATE cache_policy SET used=used+length(cast(new.value as blob))-length(cast(old.value as blob));
            END;
            CREATE TRIGGER IF NOT EXISTS cache_remove AFTER DELETE ON translations BEGIN
                UPDATE cache_policy SET used=used-length(cast(old.value as blob));
            END;
            PRAGMA user_version=3;
        ''')
        with self.db:
            self.prune()
    def policy(self):
        return self.db.execute('select days,quota,used from cache_policy where id=1').fetchone()
    def configure(self,days,quota):
        if type(days)!=int or type(quota)!=int or not 1<=days<=3650 or not 1<=quota<=4096*1024**2:
            raise ValueError('无效的缓存期限或容量')
        with self.db:
            self.db.execute('update cache_policy set days=?,quota=?',(days,quota))
            self.prune()
    def prune(self):
        now=int(time.time())
        days,quota,_=self.policy()
        self.db.execute('delete from captions where modified<=?',(now-90*86400,))
        self.db.execute('delete from translations where modified<=?',(now-days*86400,))
        # Walk the age index only as far as necessary, including same-second ties.
        excess=self.policy()[2]-quota
        while excess>0:
            rows=self.db.execute('''select rowid,length(cast(value as blob))
                from translations order by modified,rowid limit 512''').fetchall()
            if not rows:
                self.db.execute('update cache_policy set used=0')
                break
            for count,(_,size) in enumerate(rows,1):
                excess-=size
                if excess<=0: break
            self.db.execute('''delete from translations where rowid in (
                select rowid from translations order by modified,rowid limit ?)''',
                (count,))
    def usage(self):
        with self.db:
            self.prune()
            return {name:self.db.execute(f'select count(*) from {name}').fetchone()[0]
                    for name in ('history','profiles','translations','captions')}
    def clear_category(self,name):
        if name not in ('history','profiles','translations','captions'):
            raise ValueError('未知数据类别')
        if name=='translations': self.memory.clear()
        with self.db:
            self.db.execute(f'delete from {name}')
    def progress(self,key):
        row=self.db.execute('select position from history where k=?',(key,)).fetchone()
        return row[0] if row else 0
    def save_progress(self,key,position):
        with self.db:
            if position>0:
                self.db.execute('insert or replace into history values(?,?,?)',(key,position,int(time.time())))
            else:
                self.db.execute('delete from history where k=?',(key,))
    def recall(self,key,persist=False):
        if not persist: return self.memory.get(key)
        row=self.db.execute('select value from translations where k=? and modified>?-86400*(select days from cache_policy)',(key,int(time.time()))).fetchone()
        return row[0] if row else None
    def remember(self,key,value,persist=False):
        if not persist:
            if len(self.memory)>=10000: self.memory.pop(next(iter(self.memory)))
            self.memory[key]=value
            return
        with self.db:
            if len(value.encode('utf-8'))>self.policy()[1]: return
            self.db.execute('delete from translations where k=?',(key,))
            self.db.execute('insert into translations values(?,?,?)',(key,value,int(time.time())))
            _,quota,used=self.policy()
            if used>quota:
                self.prune()
    def profile_keys(self,path):
        return [fingerprint(path),digest(str(Path(path).resolve().parent)),'global']
    def set_profile(self,path,scope,settings):
        key=self.profile_keys(path)[scope]
        with self.db:
            self.db.execute('insert or replace into profiles values (?,?)',(key,json.dumps(settings)))
    def get_profile(self,path):
        settings={}
        for key in reversed(self.profile_keys(path)):
            row=self.db.execute('select payload from profiles where k=?',(key,)).fetchone()
            if row: settings.update(json.loads(row[0]))
        return settings
    def save(self,path,track,cues,translations,locked=()):
        key=digest([fingerprint(path),track])
        content=json.dumps(dict(rows=[[c.start,c.end,c.text] for c in cues],translations=translations,locked=sorted(locked)),ensure_ascii=False)
        with self.db:
            self.db.execute('insert or replace into captions values(?,?,?)',(key,content,int(time.time())))
    def load(self,path,track,with_locks=False):
        row=self.db.execute('select payload from captions where k=? and modified>?',(digest([fingerprint(path),track]),int(time.time())-90*86400)).fetchone()
        if not row: return ([],{},set()) if with_locks else ([],{})
        data=json.loads(row[0])
        result=data['rows'],{int(k):v for k,v in data['translations'].items()}
        return (*result,set(data.get('locked',[])) & result[1].keys()) if with_locks else result
    def clear_translations(self):
        self.memory.clear()
        with self.db:
            self.db.execute('delete from translations')
        self.db.execute('vacuum')
    def clear(self):
        self.memory.clear()
        with self.db:
            self.db.execute('delete from translations')
            self.db.execute('delete from captions')
            self.db.execute('delete from profiles')
        self.db.execute('vacuum')
    def close(self):
        self.db.close()

class TranslationPlan:
    """Immutable cue snapshot with per-job keys. All DB access stays on the UI thread."""
    def __init__(self,store,media,track,cues,locked,source,target,backend,glossary,persist=False):
        self.store=store
        self.persist=persist
        self.keys={}
        self.pending=[]
        self.hits={}
        scope=digest(['cue-v3',fingerprint(media) if media else '',track,source,target,backend,glossary])
        context=[]
        for i,c in enumerate(cues):
            text=c.plaintext
            if i not in locked and text.strip():
                key=digest([scope,i,c.start,c.end,text,getattr(c,'name',''),context])
                self.keys[i]=key
                cached=store.recall(key,persist)
                if cached is None: self.pending.append((i,text))
                else: self.hits[i]=cached
            context=(context+[text])[-2:]
    def record(self,i,text):
        if i in self.keys:
            self.store.remember(self.keys[i],text,self.persist)
