import io
import json
from http.client import HTTPConnection
import av
from sample import sample
from media_library import Library, Server,local


def test_readonly_and_streams(tmp_path):
    root=tmp_path/'nas'
    root.mkdir()
    movie=root/'sample.S02E03.mkv'
    sample(movie,48)
    lib=Library(tmp_path)
    source=lib.add(root)
    assert not lib.scan()
    assert not lib.items(True)
    key=lib.items()[0]['id']
    server=Server(lib,'127.0.0.1',0,False)
    def get(path,**headers):
        conn=HTTPConnection(*server.server_address,timeout=10)
        conn.request('GET',path,headers=headers)
        r=conn.getresponse()
        return r.status,r.read(),r.headers
    try:
        assert get('/films')[0]==401
        assert get('/login',**{'X-Key':'wrong'})[0]==403
        cookie=get('/login',**{'X-Key':server.token})[2]['Set-Cookie'].split(';')[0]
        def auth(path,**kwargs):
            return get(path,Cookie=cookie,**kwargs)
        raw='/raw/'+key
        assert auth(raw)[0]==404
        lib.share(source,True)
        films=json.loads(auth('/films')[1])
        assert films[0]['kind']=='剧集' and 'root' not in films[0]
        assert auth('/cover/'+key)[1].startswith(b'\xff\xd8')
        data=movie.read_bytes()
        assert auth(raw,Range='bytes=1-7')[:2]==(206,data[1:8])
        assert auth(raw,Range='bytes=-10')[1]==data[-10:]
        assert auth(raw,Range='bytes=9-3')[0]==416
        assert auth('/raw/../secret')[0]==404
        assert auth('/modes')[1]==b'[]'
        assert auth('/stream/'+key+'?ai=sr')[0]==403
        assert auth('/stream/'+key+'?ai=unknown')[0]==403
        assert server.slots.acquire(False) and server.slots.acquire(False)
        try:
            assert auth('/stream/'+key)[0]==429
            assert auth(raw,Range='bytes=0-4')[1]==data[:5]
        finally:
            server.slots.release()
            server.slots.release()
        status,buf,_=auth('/stream/'+key+'?t=1')
        assert status==200
        with av.open(io.BytesIO(buf)) as video:
            assert video.streams.audio[0].name=='aac'
            assert 22<=len(list(video.decode(video=0)))<=25
        root.rename(tmp_path/'offline')
        assert lib.scan() and lib.items()
        lib.remove(source)
        assert not lib.items() and (tmp_path/'offline'/movie.name).exists()
    finally:
        server.stop()


def test_scan_removes_deleted_film_despite_bad_video(tmp_path):
    root = tmp_path/'movies'
    root.mkdir()
    movie = root/'movie.mkv'
    sample(movie, 12)
    lib = Library(tmp_path)
    lib.add(root)
    assert not lib.scan() and len(lib.items()) == 1
    movie.unlink()
    (root/'broken.mp4').write_bytes(b'incomplete')
    assert lib.scan()
    assert not lib.items()


def test_local():
    assert local('192.168.10.1') and not local('8.8.8.8')


def test_window(tmp_path):
    from PySide6.QtWidgets import QApplication,QWidget
    from PySide6.QtCore import Qt
    from media_ui import MediaDialog
    app=QApplication.instance() or QApplication([])
    parent=QWidget()
    parent.storage=tmp_path/'plugins'
    dlg=MediaDialog(parent)
    dlg.lib.add(tmp_path)
    dlg.reload()
    dlg.roots.item(0).setCheckState(Qt.Checked)
    assert dlg.lib.sources()[0][1]
    dlg.shutdown()
    dlg.close()

def test_disguised_playlist(tmp_path):
    root=tmp_path/'films'
    root.mkdir()
    sample(tmp_path/'private.mkv',4)
    (root/'playlist.mkv').write_text("ffconcat version 1.0\nfile '../private.mkv'\n")
    lib=Library(tmp_path)
    lib.share(lib.add(root),True)
    assert lib.scan() and not lib.items(True)


def test_two_streams(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    movie=tmp_path/'movie.mkv'
    sample(movie,48)
    lib=Library(tmp_path/'db')
    lib.share(lib.add(tmp_path),True)
    assert not lib.scan()
    server=Server(lib,'127.0.0.1',0,False)
    def play(offset):
        conn=HTTPConnection(*server.server_address,timeout=20)
        url='/stream/'+lib.items(True)[0]['id']+'?t='+str(offset)
        conn.request('GET',url,headers={'Cookie':'cy='+server.token})
        reply=conn.getresponse()
        assert reply.status==200
        with av.open(io.BytesIO(reply.read())) as video:
            return len(list(video.decode(video=0)))
    try:
        with ThreadPoolExecutor(2) as pool:
            assert list(pool.map(play,[0,1]))==[48,24]
    finally:
        server.stop()

def test_library_interactions(tmp_path):
    from PySide6.QtWidgets import QApplication,QWidget
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from media_ui import MediaDialog
    from types import SimpleNamespace
    import hashlib
    app=QApplication.instance() or QApplication([])
    parent=QWidget()
    parent.storage=tmp_path/'plugins'
    dlg=MediaDialog(parent)
    dlg.setAttribute(Qt.WA_DontShowOnScreen)
    dlg.show()
    app.processEvents()
    assert dlg.close() and not dlg.isVisible()
    dlg.show()
    QTest.keyClick(dlg,Qt.Key_Escape)
    assert not dlg.isVisible()
    dlg.show()
    def click(btn):
        QTest.mouseClick(btn,Qt.LeftButton)
        app.processEvents()
    click(dlg.nav[4])
    assert dlg.tabs.currentIndex()==1
    dlg.scan_finished('扫描完成')
    assert dlg.tabs.currentIndex()==1
    assert dlg.close()
    dlg.show()
    click(dlg.nav[0])
    root=dlg.lib.add(tmp_path)
    info=json.dumps(dict(seconds=60,height=720,width=1280,codec='h264',audio=[]))
    with dlg.lib.connect() as db:
        db.executemany('insert into films(id,root,rel,info) values(?,?,?,?)',
            [(str(i),root,f'video {i:03}.mp4',info) for i in range(65)])
    dlg.reload()
    app.processEvents()
    assert dlg.grid.count()==60
    assert dlg.grid.visualItemRect(dlg.grid.item(0)).height()>150
    click(dlg.next)
    dlg.grid.setCurrentRow(3)
    click(dlg.star)
    assert dlg.page==1 and dlg.grid.currentRow()==3
    click(dlg.nav[3])
    assert dlg.grid.count()==1
    click(dlg.star)
    assert not dlg.grid.count()
    click(dlg.nav[0])
    dlg.search.setText('video 002')
    assert dlg.grid.count()==1
    click(dlg.start)
    assert dlg.isVisible() and '离线' in dlg.note.text()
    dlg.search.clear()
    dlg.sort.setCurrentIndex(1)
    assert dlg.grid.currentItem().data(Qt.UserRole)['id']=='64'
    parent.path=''
    parent.private=SimpleNamespace(isChecked=lambda:False)
    k=hashlib.sha256(str(tmp_path/'video 002.mp4').encode()).hexdigest()
    parent.store=SimpleNamespace(db=SimpleNamespace(execute=lambda sql:[(k,14,1000)]))
    dlg.read_progress()
    click(dlg.group.button(6))
    assert dlg.grid.count()==1 and '0:14' in dlg.start.text()
    if dlg.group.button(5):
        click(dlg.group.button(5))
        dlg.select_types({'.mkv','.mp4'})
        assert {k for k,v in dlg.types.items() if v.isChecked()}=={'.mkv','.mp4'}
    assert dlg.close()
    dlg.shutdown()


def test_windows_registration(tmp_path):
    from contextlib import nullcontext
    import media_associations as ma
    class Registry:
        REG_SZ,REG_NONE,KEY_SET_VALUE,HKEY_CURRENT_USER=1,0,2,3
        def __init__(self):
            self.keys={}
        def CreateKey(self,h,k):
            assert h==3
            return nullcontext(self.keys.setdefault(k,{}))
        def OpenKey(self,h,k,*args):
            if k not in self.keys:
                raise FileNotFoundError
            return self.CreateKey(h,k)
        def SetValueEx(self,k,n,z,t,v):
            k[n]=v
        def DeleteValue(self,k,n):
            if n not in k:
                raise FileNotFoundError
            del k[n]
    reg=Registry()
    base=tmp_path/'含 空格'
    base.mkdir()
    exe=base/'澄映.exe'
    exe.touch()
    allowed={'.mkv','.mp4'}
    ma.register(base,allowed,allowed,reg)
    assert reg.keys[ma.CLASSES+'\\'+ma.PROG+r'\shell\open\command']['']==f'"{exe}" "%1"'
    ma.register(base,{'.mp4'},allowed,reg)
    assert reg.keys[ma.CAP+r'\FileAssociations']=={'.mp4':ma.PROG}
    ma.register(base,set(),allowed,reg)
    assert not reg.keys[ma.REGISTERED] and not any('UserChoice' in k for k in reg.keys)

def test_native_close_while_scanning(tmp_path,monkeypatch):
    import sys,threading,time
    from PySide6.QtWidgets import QApplication,QWidget
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from media_ui import MediaDialog
    app=QApplication.instance() or QApplication([])
    parent=QWidget()
    parent.storage=tmp_path/'plugins'
    dlg=MediaDialog(parent)
    dlg.setAttribute(Qt.WA_DontShowOnScreen)
    pending=threading.Event()
    entered=threading.Event()
    def scan(notify):
        entered.set()
        pending.wait(4)
        return []
    monkeypatch.setattr(dlg.lib,'scan',scan)
    dlg.show()
    app.processEvents()
    dlg.scan()
    assert entered.wait(1)
    def close_window():
        if sys.platform=='win32' and app.platformName()=='windows':
            import ctypes
            ctypes.windll.user32.SendMessageW(ctypes.c_void_p(int(dlg.winId())),0x112,0xF060,0)
        else:
            dlg.close()
        app.processEvents()
        assert not dlg.isVisible()
    try:
        close_window()
        assert not dlg.scanButton.isEnabled()
    finally:
        pending.set()
    deadline=time.monotonic()+3
    while not dlg.scanButton.isEnabled() and time.monotonic()<deadline:
        QTest.qWait(20)
    assert dlg.scanButton.isEnabled() and not dlg.isVisible()
    for i in [0,1,2,3,4,6,0]:
        dlg.show()
        QTest.mouseClick(dlg.nav[i],Qt.LeftButton)
        close_window()
    dlg.shutdown()

def test_catalog_categories_and_seasons(tmp_path):
    from media_catalog import classify,group_shows
    assert classify('Movies','title.mkv')['kind']=='电影'
    assert classify('mixed','VID_20240105.mp4')['kind']=='私人视频'
    assert classify('mixed','unknown.mp4')['kind']=='待整理'
    assert classify('mixed','旅行/第十二集.mkv')['episode']==12
    assert classify('动漫','海岸/第二季/03.mp4')['season']==2
    assert classify('纪录片','深海.S01E02.mkv')['kind']=='纪录片'
    assert classify('mixed','综艺/周日 第三期.mp4')['kind']=='综艺'
    root=tmp_path/'动漫'
    root.mkdir()
    lib=Library(tmp_path)
    source=lib.add(root)
    lib.share(source,True)
    with lib.connect() as db:
        for i,rel in enumerate(['晨光/Season 1/E10.mkv','晨光/Season 1/E02.mkv','晨光/Season 2/01.mkv','星河/Season 1/01.mkv']):
            db.execute('INSERT INTO films(id,root,rel,info) VALUES(?,?,?,?)',(str(i),source,rel,'{"seconds":50}'))
    shows=group_shows(lib.items())
    assert len(shows)==2
    series=next(f for f in shows if f['title']=='晨光')
    assert [(x['season'],x['episode']) for x in series['episodes']]==[(1,2),(1,10),(2,1)]
    lib.categorize(source,'课程')
    lib.categorize('2','电影')
    items=Library(tmp_path).items(True)
    assert all(f['kind']==('电影' if f['id']=='2' else '课程') for f in items)
    assert all('root' not in f and 'path' not in f for f in items)
    lib.categorize('2',None)
    assert len(group_shows(lib.items()))==2


def test_desktop_show_navigation(tmp_path):
    from media_ui import MediaDialog,QApplication,QWidget,Qt
    app=QApplication.instance() or QApplication([])
    parent=QWidget()
    parent.storage=tmp_path/'plugins'
    dlg=MediaDialog(parent)
    dlg.setAttribute(Qt.WA_DontShowOnScreen)
    source=dlg.lib.add(tmp_path)
    info=json.dumps(dict(seconds=60,height=720,width=1280,codec='h264',audio=[]))
    with dlg.lib.connect() as db:
        for i,name in enumerate(['晨光.S01E10.mkv','晨光.S01E02.mkv','晨光.S02E01.mkv']):
            db.execute('insert into films(id,root,rel,info) values(?,?,?,?)',(str(i),source,name,info))
    dlg.reload()
    dlg.show()
    dlg.nav[2].click()
    assert dlg.grid.count()==1
    dlg.start.click()
    assert dlg.grid.count()==2 and dlg.grid.currentItem().data(Qt.UserRole)['episode']==2
    dlg.season.setCurrentIndex(1)
    assert dlg.grid.count()==1 and dlg.grid.currentItem().data(Qt.UserRole)['season']==2
    dlg.back_to_list()
    assert dlg.grid.count()==1 and not dlg.open_group
    assert dlg.close()
    dlg.shutdown()
