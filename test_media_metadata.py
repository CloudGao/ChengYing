import json
from pathlib import Path
import pytest
import media_metadata as mm
from media_library import Library

def fixture(tmp_path,names):
    root=tmp_path/'Movies'
    root.mkdir()
    lib=Library(tmp_path)
    source=lib.add(root)
    with lib.connect() as db:
        for i,name in enumerate(names):
            db.execute('INSERT INTO films(id,root,rel,info,cover) VALUES(?,?,?,?,?)',
                (str(i)*64,source,name,json.dumps(dict(seconds=72,codec='h264',height=720,width=1280,audio=[])),b'video'))
    return lib,root


def local_and_collections(tmp_path):
    from PySide6.QtGui import QImage
    lib,root=fixture(tmp_path,['Moon 1.mp4','Moon 2.mp4'])
    image=QImage(120,180,QImage.Format_RGB32)
    image.fill(0xff228866)
    for n in (1,2):
        (root/f'Moon {n}.nfo').write_text(f'<movie><title>月球 {n}</title><plot>旅行</plot><year>2025</year><genre>冒险</genre><director>张三</director><actor><name>李四</name><role>主角</role></actor><set><name>月球系列</name></set><ratings><rating><value>8.2</value></rating></ratings></movie>',encoding='utf8')
        assert image.save(str(root/f'Moon {n}-poster.jpg'))
    mm.Metadata(lib).sync()
    assert lib.items(True)==[]
    assert lib.get('0'*64,True) is None
    lib.share(str(root),True)
    films=lib.items(True)
    assert len(films)==2
    for f in films:
        assert f['meta']['rating']==8.2 and f['meta']['collection']=='月球系列'
        assert '李四' in mm.searchable(f) and '张三' in mm.searchable(f)
        assert f['poster'] and lib.get(f['id'],True).startswith(b'\xff\xd8')
        assert str(root) not in str(f)
    return lib


def test_local_and_collections(tmp_path):
    local_and_collections(tmp_path)

def test_matching_and_lock(tmp_path,monkeypatch):
    lib,root=fixture(tmp_path,['Moon.2020.1080p.mkv','Moon.2021.2160p.mp4','secret.mp4'])
    lib.categorize('2'*64,'私人视频')
    queries=[]
    def mock(url,token='',image=False):
        queries.append(url)
        if '/search/' in url:
            return dict(results=[dict(id=i,title='Moon',release_date=f'{i}-01-01') for i in [2020,2021]])
        if '/movie/' in url:
            return dict(credits=dict(cast=[dict(id=123,name='Alice',character='Captain')],crew=[]),
                        vote_average=8.12,vote_count=99,genres=[dict(name='科幻')],belongs_to_collection=dict(name='星际系列'),overview='简介')
        if '/person/' in url:
            return dict(birthday='1992',biography='演员',place_of_birth='北京')
        raise AssertionError(url)
    monkeypatch.setattr(mm,'fetch',mock)
    cache=mm.Metadata(lib)
    cache.sync('TMDB','abc')
    assert len(queries)==4 and 'secret' not in str(queries)
    f=lib.items()[0]
    assert f['meta']['year']=='2020' and f['meta']['collection']=='星际系列'
    assert mm.biography(f['meta']['cast'][0],'abc')['text']=='演员'
    rows=mm.search('Moon',False,'TMDB','abc')
    assert mm.match(rows,'Moon','') is None
    cache.assign(f['id'],rows[1],'abc')
    cache.sync('TMDB','abc')
    assert lib.items()[0]['meta']['year']=='2021'
    assert 'abc' not in str(lib.items())


def test_collection_and_details_ui(tmp_path):
    from media_ui import MediaDialog,QApplication,QWidget,Qt
    from media_details import Detail
    lib=local_and_collections(tmp_path)
    app=QApplication.instance() or QApplication([])
    parent=QWidget()
    parent.storage=tmp_path/'plugins'
    dlg=MediaDialog(parent)
    dlg.setAttribute(Qt.WA_DontShowOnScreen)
    dlg.show()
    dlg.nav[14].click()
    assert dlg.grid.count()==1
    dlg.start.click()
    assert dlg.grid.count()==2
    f=dlg.grid.currentItem().data(Qt.UserRole)
    detail=Detail(dlg,f)
    assert detail.plot.toPlainText()=='旅行' and '李四' in detail.actor.currentText()
    detail.works()
    assert dlg.grid.count()==2 and dlg.search.text()=='李四'
    dlg.genre.setCurrentText('冒险')
    assert dlg.grid.count()==2
    assert dlg.close()
    dlg.shutdown()


def test_malformed_nfo_offline(tmp_path,monkeypatch):
    lib,root=fixture(tmp_path,['local.mp4'])
    (root/'local.nfo').write_text('<!DOCTYPE movie><movie/>')
    monkeypatch.setattr(mm,'fetch',lambda *a:pytest.fail('network disabled'))
    assert '失败 1' in mm.Metadata(lib).sync()
    assert lib.get('0'*64,True,False)==b'video'
    with pytest.raises(ValueError):
        mm.tmdb('/movie/1','')

def test_sequels_and_manual_override(tmp_path):
    lib,root=fixture(tmp_path,['Voyage.mp4','Voyage II.mp4','Single.mp4'])
    works=lib.items()
    assert {f['meta'].get('collection') for f in works if f['title'].startswith('Voyage')}=={'Voyage 系列'}
    with lib.connect() as db:
        db.execute('INSERT INTO custom_sets VALUES(?,?)',('1'*64,'精选'))
    assert next(f for f in lib.items() if f['id']=='1'*64)['meta']['collection']=='精选'


def test_tv_cache_and_exclusion(tmp_path,monkeypatch):
    lib,root=fixture(tmp_path,['Ocean.S01E01.mp4','Ocean.S02E02.mp4','Personal.mp4','Course.mp4'])
    lib.categorize('2'*64,'私人视频')
    lib.categorize('3'*64,'课程')
    calls=[]
    def mock(url,*args,**kwargs):
        calls.append(url)
        if '/catalog/series/' in url:
            return dict(metas=[dict(id='tt1234567',name='Ocean',releaseInfo='2005')])
        if '/meta/series/' in url:
            return dict(meta=dict(description='Waves',genres=['Drama']))
        raise AssertionError(url)
    monkeypatch.setattr(mm,'fetch',mock)
    cache=mm.Metadata(lib)
    cache.sync('Cinemeta')
    cache.sync('Cinemeta')
    assert len(calls)==2
    assert len([f for f in lib.items() if f['meta'].get('plot')=='Waves'])==2
