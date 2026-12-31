"""Protocol tests. No requests to a third party."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import threading
import urllib.error

import pytest
import pysubs2
from captions import render
from translation_service import translate_online,Usage,BudgetExceeded,endpoint

@contextmanager
def local_service(respond):
    calls=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def do_POST(self):
            data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            calls.append(data)
            code,content=respond(data,len(calls))
            self.send_response(code)
            self.send_header('Retry-After','0')
            self.end_headers()
            if isinstance(content,str):
                content=dict(choices=[dict(message=dict(content=content))],usage={'total_tokens':17})
            self.wfile.write(json.dumps(content).encode())
    with ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
        t=threading.Thread(target=server.serve_forever,args=(.01,),daemon=True)
        t.start()
        try:
            yield 'http://127.0.0.1:'+str(server.server_port),calls
        finally:
            server.shutdown()
            t.join()

def run(url,entries,**kwargs):
    return dict(translate_online(entries,'中文',url,'test-model','session-secret',**kwargs))

def test_200_reverse_and_sparse_ids():
    cues=pysubs2.SSAFile()
    for i in range(200):
        cues.append(pysubs2.SSAEvent(start=i*1000,end=i*1000+975,text=f'Line {i}'))
    def answer(payload,n):
        rows=json.loads(payload['messages'][1]['content'])
        return 200,json.dumps([dict(id=x['id'],text='字幕'+str(x['id'])) for x in reversed(rows)])
    usage=Usage()
    with local_service(answer) as (url,calls):
        entries=[(i,c.plaintext) for i,c in enumerate(cues)]
        values=run(url,entries,usage=usage,glossary={'Line':'字幕'})
        result=render(cues,values,1)
        assert usage.valid==200 and usage.requests==25 and usage.tokens==425
        for i,event in enumerate(result):
            assert (event.start,event.end,event.plaintext)==(i*1000,i*1000+975,'字幕'+str(i))
        assert not any(token in str(calls) for token in ['session-secret','start_us','end_us','audio','video','file://'])
        assert all(set(body)=={'messages','model','max_tokens'} for body in calls)

def test_duplicate_omitted_malformed_and_only_retry_failed():
    def answer(payload,n):
        if n==1:
            return 200,json.dumps([{'id':7,'text':'七'},{'id':8,'text':'八'},
                                   {'id':8,'text':'另一个'},{'id':9,'text':'<b>bad</b>'},
                                   {'id':10,'text':' '},{'id':12,'text':'十二','time':7},
                                   {'id':13,'text':'超'*501},{'id':8888,'text':'越界'}])
        return 200,json.dumps([{'id':8,'text':'八'},{'id':9,'text':'九'}])
    usage=Usage()
    with local_service(answer) as (url,calls):
        results=run(url,list(enumerate('abcdefg',7)),usage=usage)
        assert results=={7:'七',8:'八',9:'九'}
        assert usage.failed==4
        assert [x['id'] for x in json.loads(calls[1]['messages'][1]['content'])]==[8,9,10,11,12,13]

def test_budget_rate_and_cancellation():
    with local_service(lambda d,n:(429,'') if n==1 else (200,'你好')) as (url,calls):
        assert run(url,[(8,'Hello')],budget=2)=={8:'你好'}
        assert len(calls)==2
    with local_service(lambda d,n:(429,'')) as (url,calls):
        with pytest.raises(BudgetExceeded): run(url,[(8,'Hello')],budget=1)
        assert len(calls)==1
    with local_service(lambda d,n:(200,'好')) as (url,calls):
        with pytest.raises(InterruptedError): run(url,[(8,'Hello')],active=lambda:False)
        assert calls==[]

def test_key_errors_and_untrusted_tools():
    with local_service(lambda d,n:(401,'')) as (url,calls):
        with pytest.raises(urllib.error.HTTPError): run(url,[(0,'Line')])
        assert len(calls)==1
    with local_service(lambda d,n:(200,{'choices':[{'message':{'content':'bad','tool_calls':[{}]}}]})) as (url,calls):
        assert run(url,[(0,'Line')])=={}
        assert len(calls)==2

@pytest.mark.parametrize('address',['http://user@localhost','https://@x','https://x:70000','https://x:0','https://x\ny','https://example.com?token=hidden'])
def test_endpoints(address):
    with pytest.raises(ValueError): endpoint(address)

def test_local_echo_retry_and_fallback(monkeypatch):
    import sys
    from types import SimpleNamespace
    from captions import translate
    replies=iter(['Hello','你好','English','Still English','再见'])
    class Fake:
        def create_chat_completion(self,**kwargs):
            return {'choices':[{'message':{'content':next(replies)}}]}
    monkeypatch.setitem(sys.modules,'llama_cpp',SimpleNamespace(Llama=lambda **kwargs:Fake()))
    assert list(translate(['Hello','Missing','Goodbye'],'简体中文'))==[(0,'你好'),(2,'再见')]

def test_term_boundaries_conflicts_and_retry():
    from translation_service import parse_glossary,terms_in
    terms=parse_glossary('New York=纽约；York=约克; Ben=本;北京=Beijing')
    assert terms_in('Benny takes New York to 北京',terms)=={'New York':'纽约','北京':'Beijing'}
    for invalid in ['a=b;a=c','a=','a={evil}','a=b;c']:
        with pytest.raises(ValueError): parse_glossary(invalid)
    def reply(data,n):
        if n==1: return 200,json.dumps([dict(id=12,text='有人来了'),dict(id=20,text='纽约')])
        assert data['messages'][1]['content']=='Ben arrived'
        return 200,'本来了'
    with local_service(reply) as (url,calls):
        assert run(url,[(12,'Ben arrived'),(20,'New York')],glossary=terms)=={12:'本来了',20:'纽约'}
        assert len(calls)==2

def test_constraints():
    from captions import numeric_choices,numbers_match
    assert numeric_choices('Seven or thirty-two?')=='7 or 32?'
    assert numeric_choices('one step at a time')=='one step at a time'
    assert numbers_match('At 7:45, 50 or 15?', '７：４５，是15还是50？')
    assert not numbers_match('at 7:45','7:45，6:45')
    assert not numbers_match('15 or 50?','15。')

def test_translation_cache_scope(tmp_path):
    from storage import Store,TranslationPlan
    db=tmp_path/'cache.db'
    media=tmp_path/'sample.mkv'
    media.write_bytes(b'x')
    store=Store(db)
    cues=pysubs2.SSAFile()
    cues.append(pysubs2.SSAEvent(start=0,end=1000,text='Earlier'))
    cues.append(pysubs2.SSAEvent(start=1000,end=2000,text='Now'))
    def plan(**opts):
        config=dict(media=media,track=[1,0],cues=cues,locked={0},source='en',target='zh',
                    backend=['local','v1'],glossary={'A':'甲'})
        config.update(opts)
        return TranslationPlan(store,**config)
    p=plan()
    assert p.pending==[(1,'Now')]
    p.record(1,'仅内存')
    assert plan().hits=={1:'仅内存'}
    assert not plan(persist=True).hits and store.db.execute('select count(*) from translations').fetchone()==(0,)
    plan(persist=True).record(1,'可保存')
    assert plan().hits=={1:'仅内存'}
    for change in (dict(target='ko'),dict(source='fr'),dict(track=[1,1]),dict(glossary={}),dict(backend=['online','v1'])):
        assert not plan(**change).hits
    cues[0].text='Different'
    assert not plan().hits
    cues[0].text='Earlier'
    store.save(media,1,cues,{0:'手动'},{0})
    store.close()
    store=Store(db)
    assert not plan().hits and plan(persist=True).hits=={1:'可保存'}
    assert store.load(media,1,with_locks=True)[2]=={0}
    store.clear_translations()
    assert not plan(persist=True).hits and store.load(media,1)[1]=={0:'手动'}
    store.close()

def test_protected_glossary():
    from translation_service import protect_terms,restore_terms
    source,mapping=protect_terms('Sky and Sky went to New York',{'Sky':'天空','New York':'纽约'})
    assert source=='ZXAQ and ZXBQ went to ZXCQ'
    assert restore_terms('ZXAQ和ZXBQ去了ZXCQ',mapping)=='天空和天空去了纽约'
    assert not restore_terms('ZXAQ去了ZXCQ',mapping)
    assert not restore_terms('ZXAQ和ZXBQ去了ZXCQ和ZXCQ',mapping)
    assert protect_terms('ZXAQ and Sky',{'Sky':'天空'})==(None,{})

def test_chinese_numerals():
    from captions import numbers_match
    assert numbers_match('15 or 50','十五还是五十？')
    assert numbers_match('12 or 32','12 或三十二')
    assert not numbers_match('15 or 50','十五还是四十？')
    assert not numbers_match('5','五千元')



def test_cache_migration_quota_and_expiry(tmp_path,monkeypatch):
    import sqlite3,storage
    path=tmp_path/'old.db'
    now=1800000000
    monkeypatch.setattr(storage.time,'time',lambda:now)
    db=sqlite3.connect(path)
    db.executescript('''create table translations(k text primary key,value text not null,modified integer);
                        pragma user_version=2;''')
    db.execute('insert into translations values(?,?,?)',('old','你好',now))
    db.commit()
    db.close()
    store=storage.Store(path)
    assert store.policy()==(90,64*1024**2,6)
    store.configure(2,9)
    store.remember('second','二',True)
    assert store.policy()[2]==9
    store.remember('third','三',True)
    assert store.recall('old',True) is None and store.policy()[2]==6
    store.remember('second','更新',True)
    assert store.policy()[2]==9
    store.remember('third','X'*10,True)
    assert store.recall('third',True)=='三'
    store.configure(1,6)
    assert store.recall('second',True)=='更新' and store.recall('third',True) is None
    store.close()
    store=storage.Store(path)
    assert store.policy()==(1,6,6)
    now+=86400
    assert store.recall('second',True) is None
    assert store.usage()['translations']==0 and store.policy()[2]==0
    store.close()


def test_independent_cache_cleanup(tmp_path):
    from storage import Store
    store=Store(tmp_path/'cache.db')
    media=tmp_path/'a.mkv'
    media.write_bytes(b'a')
    store.save_progress('a',12.25)
    store.set_profile(media,0,dict(sr=2))
    store.save(media,1,[pysubs2.SSAEvent(start=0,end=1000,text='x')],{0:'译文'},{0})
    store.remember('id','disk',True)
    store.remember('id','ram')
    assert set(store.usage().values())=={1}
    store.clear_category('translations')
    assert store.policy()[2]==0 and not store.memory
    assert store.load(media,1,True)[2]=={0}
    assert store.progress('a')==12.25 and store.get_profile(media)==dict(sr=2)
    for category in ('history','profiles','captions'):
        store.clear_category(category)
        assert not store.usage()[category]
    with pytest.raises(ValueError): store.clear_category('unknown')
    with pytest.raises(ValueError): store.configure(0,1024)
    assert store.db.execute('pragma integrity_check').fetchone()==('ok',)
    store.close()


def test_usage_partial_price():
    usage=Usage(requests=4)
    for row in [dict(total_tokens=30,prompt_tokens=20,completion_tokens=10),
                dict(total_tokens=33,prompt_tokens=10,completion_tokens=20),
                dict(total_tokens=5),dict(total_tokens=True)]:
        usage.record(row)
    assert (usage.tokens,usage.reported,usage.detailed)==(68,3,1)
    assert '部分估算 ¥0.000400' in usage.summary((10,20))
    assert '估算' not in usage.summary()
    assert '估算' not in Usage(requests=1).summary((1,1))


def test_vault_scope_and_failure(monkeypatch):
    import vault
    url='https://example.invalid/a'
    assert len({vault.target(url,'a'),vault.target(url,'b'),vault.target(url+'/b','a')})==3
    for bad in ('', 'bad\r\n', 'x'*2049):
        with pytest.raises(ValueError): vault.access('save',url,'test',bad)
    def denied(*args): raise OSError('fictional-test-token')
    for backend in ('_windows','_linux','_mac'): monkeypatch.setattr(vault,backend,denied)
    with pytest.raises(vault.VaultError) as err: vault.access('save',url,'test','fictional-test-token')
    assert 'fictional-test-token' not in str(err.value)


def test_linux_secret_tool_passes_value_via_stdin(monkeypatch):
    from unittest.mock import Mock
    import vault
    run=Mock()
    monkeypatch.setattr(vault.subprocess,'run',run)
    vault._linux('save','test-profile','test-key')
    assert 'test-key' not in str(run.call_args.args)
    assert run.call_args.kwargs['input']==b'test-key'
    run.return_value.stdout=b'test-key\n'
    assert vault._linux('get','test-profile','')=='test-key'


def test_windows_vault_synthetic_roundtrip():
    import sys,secrets,vault
    if sys.platform!='win32': pytest.skip('requires Windows Credential Manager')
    url='https://'+secrets.token_hex(16)+'.invalid/chat'
    first,second=secrets.token_hex(16),secrets.token_hex(16)
    vault.access('save',url,'test',first)
    try:
        assert vault.access('get',url,'test')==first
        with pytest.raises(vault.VaultError): vault.access('get',url,'other')
        vault.access('save',url,'test',second)
        assert vault.access('get',url,'test')==second
    finally:
        vault.access('delete',url,'test')
    with pytest.raises(vault.VaultError): vault.access('get',url,'test')
