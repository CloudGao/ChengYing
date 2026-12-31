import threading,json
from PySide6.QtCore import Qt,Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QDialog,QLabel,QLineEdit,QComboBox,QVBoxLayout,QHBoxLayout,
    QPushButton,QListWidget,QTextBrowser,QInputDialog,QCheckBox,QMessageBox)
import media_metadata as mm


def button(layout,name,fn):
    b=QPushButton(name)
    b.setAutoDefault(False)
    b.clicked.connect(lambda:fn())
    layout.addWidget(b)
    return b


def text(box,value):
    t=QLabel(value)
    t.setTextFormat(Qt.PlainText)
    t.setWordWrap(True)
    box.addWidget(t)
    return t


def row(box):
    r=QHBoxLayout()
    box.addLayout(r)
    return r


def settings(owner):
    dlg=QDialog(owner)
    dlg.setWindowTitle('自动刮削与资料来源')
    dlg.resize(540,370)
    box=QVBoxLayout(dlg)
    text(box,'默认读取同目录的 NFO 和海报。启用联网后，刷新媒体库时会查询片名、年份并缓存资料。私人视频、课程、待整理不自动联网。')
    provider=QComboBox()
    provider.addItems(['仅本地','Cinemeta','TMDB'])
    provider.setCurrentText(owner.metadata.option('provider') or '仅本地')
    box.addWidget(provider)
    text(box,'Cinemeta 无需密钥，以英文为主。TMDB 优先查找简体中文，需 API Read Access Token。')
    token=QLineEdit()
    token.setEchoMode(QLineEdit.Password)
    token.setPlaceholderText('TMDB 读取令牌 · 留空沿用现有凭据')
    box.addWidget(token)
    text(box,'令牌保存在系统凭据库中。使用 TMDB 时请遵循其许可。This product uses the TMDB API but is not endorsed or certified by TMDB.')
    note=text(box,'')
    def save():
        value=provider.currentText() if provider.currentIndex() else ''
        if value=='TMDB':
            if token.text().strip():
                import vault
                try:
                    vault.access('save',mm.TM,'metadata',token.text().strip())
                except vault.VaultError as err:
                    note.setText(str(err))
                    return
            if not mm.credential():
                return note.setText('需要有效的 TMDB 读取令牌')
        owner.metadata.option('provider',value)
        dlg.accept()
        owner.scan()
    button(box,'保存并扫描',save).setObjectName('primary')
    dlg.exec()


class Detail(QDialog):
    ready=Signal(object,object)
    def __init__(self,owner,f):
        super().__init__(owner)
        self.owner=owner
        self.f=f
        self.key=mm.identity(f)
        self.lib=owner.lib
        self.setWindowTitle('影视详情')
        self.resize(880,640)
        box=QVBoxLayout(self)
        top=row(box)
        art=QLabel()
        pix=QPixmap()
        pix.loadFromData(self.lib.get(f['id'],True,False) or b'')
        art.setFixedSize(210,315)
        art.setAlignment(Qt.AlignCenter)
        if not pix.isNull():
            art.setPixmap(pix.scaled(210,315,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        top.addWidget(art)
        info=QVBoxLayout()
        top.addLayout(info,1)
        m=f.get('meta',{})
        text(info,m.get('name') or f['title']).setObjectName('heading')
        text(info,'   ·   '.join(filter(None,[m.get('year'),f['kind'],'★ '+str(m['rating']) if m.get('rating') else '暂无评分',m.get('source') or '未匹配'])))
        text(info,'  /  '.join(m.get('genres',[])) or '暂无类型标签')
        if m.get('directors'):
            text(info,'导演   '+'、'.join(m['directors']))
        self.plot=QTextBrowser()
        self.plot.setPlainText(m.get('plot') or '没有简介。可在下方输入片名搜索，或在媒体目录放置 NFO 后刷新。')
        info.addWidget(self.plot)
        self.cast=m.get('cast',[])
        actors=row(info)
        self.actor=QComboBox()
        self.actor.setMinimumWidth(140)
        for a in self.cast:
            self.actor.addItem(a['name']+('  饰  '+a['role'] if a.get('role') else ''))
        actors.addWidget(self.actor,1)
        button(actors,'演员资料',self.person).setEnabled(bool(self.cast))
        button(actors,'本库作品',self.works).setEnabled(bool(self.cast))
        sets=row(box)
        text(sets,'系列合集    '+(m.get('collection') or '未加入'))
        button(sets,'编辑合集',self.edit_set).setEnabled(not f['group'])
        button(sets,'恢复自动匹配',self.reset)
        search=row(box)
        self.provider=QComboBox()
        self.provider.addItems(['Cinemeta','TMDB'])
        self.provider.setCurrentText(owner.metadata.option('provider') or 'Cinemeta')
        search.addWidget(self.provider)
        self.tv=QCheckBox('剧集')
        self.tv.setChecked(bool(f['group']) or f['kind']=='剧集')
        search.addWidget(self.tv)
        self.query=QLineEdit(mm.title_year(f)[0])
        search.addWidget(self.query,1)
        self.query.returnPressed.connect(self.lookup)
        button(search,'联网搜索',self.lookup)
        self.rows=[]
        self.list=QListWidget()
        self.list.setMaximumHeight(108)
        box.addWidget(self.list)
        self.note=text(box,'手动匹配将锁定资料。剧集修改会应用到整部剧。')
        self.busy=False
        self.ready.connect(self.complete)
        btns=row(box)
        button(btns,'使用所选匹配',self.assign).setObjectName('primary')
        button(btns,'关闭',self.reject)

    def reject(self):
        if self.busy:
            self.note.setText('正在查询，结果会在后台完成')
        super().reject()

    def task(self,fn,callback):
        if self.busy:
            return
        self.busy=True
        self.note.setText('正在查询…')
        def run():
            try:
                result=fn()
            except Exception as e:
                result=e
            try:
                self.ready.emit(callback,result)
            except RuntimeError:
                pass
        threading.Thread(target=run,daemon=True).start()

    def complete(self,fn,result):
        self.busy=False
        if isinstance(result,Exception):
            self.note.setText('查询失败，请检查网络、令牌或资料来源。'+type(result).__name__)
        else:
            self.note.clear()
            fn(result)

    def lookup(self):
        name=self.query.text().strip()
        tv=self.tv.isChecked()
        source=self.provider.currentText()
        self.list.clear()
        self.rows=[]
        def show(rows):
            self.rows=rows
            self.list.addItems([x['name']+'    '+x['year']+'    '+x['source']+'  '+x['id'] for x in rows])
            if rows:
                self.list.setCurrentRow(0)
            else:
                self.note.setText('无匹配结果，可尝试原片名或更换来源')
        self.task(lambda:mm.search(name,tv,source,mm.credential() if source=='TMDB' else ''),show)

    def assign(self):
        if self.list.currentRow()<0:
            return self.note.setText('请先搜索并选择作品')
        choice=self.rows[self.list.currentRow()]
        def apply():
            self.owner.metadata.assign(self.key,choice,mm.credential() if choice['source']=='TMDB' else '')
            self.owner.refresh.emit()
        self.task(apply,self.changed)

    def changed(self,*args):
        self.owner.reload()
        self.accept()

    def edit_set(self):
        name,ok=QInputDialog.getText(self,'电影合集','输入相同名称即可归入同一合集，留空退出合集',text=self.f['meta'].get('collection',''))
        if ok:
            with self.lib.connect() as db:
                db.execute('INSERT OR REPLACE INTO custom_sets VALUES(?,?)',(self.key,name.strip()[:120]))
            self.changed()

    def reset(self):
        if self.busy or QMessageBox.question(self,'重新匹配','清除本作品的缓存资料和匹配锁，并重新扫描？')!=QMessageBox.Yes:
            return
        with self.lib.connect() as db:
            db.execute('DELETE FROM metadata WHERE target=?',(self.key,))
        self.changed()
        self.owner.scan()

    def works(self):
        self.owner.nav[0].click()
        self.owner.genre.setCurrentIndex(0)
        self.owner.search.setText(self.cast[self.actor.currentIndex()]['name'])
        self.accept()

    def person(self):
        actor=self.cast[self.actor.currentIndex()]
        key=actor.get('id') or actor['name']
        def get():
            with self.lib.connect() as db:
                cached=db.execute('SELECT bio,photo FROM performer WHERE key=?',(key,)).fetchone()
            if cached:
                return json.loads(cached[0]),cached[1]
            data=mm.biography(actor,mm.credential() if actor.get('id') else '')
            photo=None
            if actor.get('photo'):
                try:
                    photo=mm.fetch(actor['photo'],image=True)
                except Exception:
                    pass
            with self.lib.connect() as db:
                db.execute('INSERT OR REPLACE INTO performer VALUES(?,?,?)',(key,json.dumps(data),photo))
            return data,photo
        def show(result):
            data,photo=result
            dlg=QDialog(self)
            dlg.setWindowTitle(actor['name'])
            dlg.resize(540,470)
            layout=QVBoxLayout(dlg)
            if photo:
                pix=QPixmap()
                pix.loadFromData(photo)
                label=text(layout,'')
                label.setPixmap(pix.scaledToHeight(128,Qt.SmoothTransformation))
            text(layout,'  '.join([actor['name'],data['born'],data['place']]))
            desc=QTextBrowser()
            desc.setPlainText(data['text'] or '暂无人物简介')
            layout.addWidget(desc)
            source=text(layout,data['source']+'  '+data['url'])
            source.setTextInteractionFlags(Qt.TextSelectableByMouse)
            dlg.exec()
        self.task(get,show)
