import threading,sys,hashlib
from media_art import Banner,Wall,CSS,duration
from media_library import EXT
import media_metadata as mm
import media_details
from media_catalog import CATEGORIES,group_shows
from PySide6.QtWidgets import QScrollArea,QInputDialog
from PySide6.QtWidgets import QStackedWidget,QGridLayout,QButtonGroup,QSizePolicy

from pathlib import Path
from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QPushButton,
    QComboBox,QListWidget,QListWidgetItem,QFileDialog,QCheckBox,QSpinBox,QMessageBox,
    QApplication,QWidget)
from media_library import Library,Server,addresses


def action(row,name,fn):
    btn=QPushButton(name)
    btn.setAutoDefault(False)
    btn.setCursor(Qt.PointingHandCursor)
    btn.clicked.connect(lambda:fn())
    row.addWidget(btn)
    return btn


def line(layout):
    row=QHBoxLayout()
    layout.addLayout(row)
    return row


class MediaDialog(QDialog):
    finishedScan=Signal(str)
    refresh=Signal()

    def __init__(self,player):
        super().__init__(player)
        self.player=player
        self.lib=Library(player.storage.parent)
        self.metadata=mm.Metadata(self.lib)
        self.server=None
        self.cancel_metadata=threading.Event()
        self.scanning_folder=None
        self.setWindowTitle('澄映  /  影视库')
        self.setWindowFlags(Qt.Window|Qt.WindowMinMaxButtonsHint|Qt.WindowCloseButtonHint|Qt.WindowTitleHint|Qt.WindowSystemMenuHint)
        self.setStyleSheet(CSS)
        screen=player.screen() if callable(getattr(player,'screen',None)) else QApplication.primaryScreen()
        area=screen.availableGeometry()
        self.resize(min(1170,area.width()-32),min(760,area.height()-64))
        outer=QHBoxLayout(self)
        outer.setContentsMargins(0,0,0,0)
        outer.setSpacing(0)
        rail=QWidget()
        rail.setObjectName('rail')
        rail.setFixedWidth(174)
        scroll=QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFixedWidth(186)
        scroll.setWidget(rail)
        outer.addWidget(scroll)
        nav=QVBoxLayout(rail)
        nav.setContentsMargins(14,26,14,20)
        nav.setSpacing(2)
        def label(box,text,style='caption'):
            widget=QLabel(text)
            widget.setObjectName(style)
            widget.setTextFormat(Qt.PlainText)
            box.addWidget(widget)
            return widget
        label(nav,'  澄映','brand')
        label(nav,'    C I N E M A')
        nav.addSpacing(14)
        label(nav,'   我的媒体')
        self.group=QButtonGroup(self)
        self.last_filter=0
        self.nav={}
        def choice(name,i):
            btn=action(nav,name,lambda:self.navigate(i))
            btn.setObjectName('nav')
            btn.setCheckable(True)
            self.group.addButton(btn,i)
            self.nav[i]=btn
        self.categories={1:'电影',2:'剧集',**dict(enumerate(CATEGORIES[2:],7))}
        self.open_group=None
        choice('▦    全部视频',0)
        choice('▷    继续观看',6)
        choice('☆    我的收藏',3)
        choice('▥    电影合集',14)
        nav.addSpacing(8)
        label(nav,'   内容分类')
        for i,name in self.categories.items():
            choice('    '+name,i)
        nav.addStretch()
        label(nav,'   管理')
        action(nav,'    刮削设置',lambda:media_details.settings(self)).setObjectName('nav')
        choice('◫    媒体源与共享',4)
        if sys.platform=='win32':
            choice('↗    文件关联',5)
        nav.addSpacing(12)
        action(nav,'返回播放器',self.reject)
        self.nav[0].setChecked(True)
        layout=QVBoxLayout()
        outer.addLayout(layout,1)
        layout.setContentsMargins(24,18,24,12)
        self.tabs=QStackedWidget()
        layout.addWidget(self.tabs)
        page=QWidget()
        self.tabs.addWidget(page)
        films=QVBoxLayout(page)
        films.setContentsMargins(0,0,0,0)
        films.setSpacing(14)
        row=line(films)
        self.heading=label(row,'全部视频','heading')
        row.addStretch()
        self.search=QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText('片名、演员、导演、类型')
        self.search.setMinimumWidth(125)
        row.addWidget(self.search)
        self.sort=QComboBox()
        self.sort.addItems(['按片名','最近添加','时长优先','分辨率优先','评分优先'])
        row.addWidget(self.sort)
        self.scanButton=action(row,'刷新',self.scan)
        self.stopMeta=action(row,'停止刮削',self.cancel_metadata.set)
        self.stopMeta.hide()
        action(row,'＋ 添加目录',self.browse)
        filters=line(films)
        self.genre=QComboBox()
        self.genre.setMaximumWidth(185)
        self.genre.addItem('全部类型')
        filters.addWidget(self.genre)
        self.collection=QComboBox()
        self.collection.setMaximumWidth(310)
        self.collection.addItem('全部合集')
        filters.addWidget(self.collection)
        filters.addStretch()
        self.posters=QCheckBox('海报墙')
        self.posters.setChecked(self.metadata.option('wall')!='wide')
        filters.addWidget(self.posters)
        self.seasonBar=QWidget()
        seasonLine=QHBoxLayout(self.seasonBar)
        seasonLine.setContentsMargins(0,0,0,0)
        action(seasonLine,'‹ 返回列表',self.back_to_list)
        self.showTitle=label(seasonLine,'','heading')
        self.showTitle.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        seasonLine.setStretch(1,1)
        self.season=QComboBox()
        self.season.currentIndexChanged.connect(self.filter_items)
        seasonLine.addWidget(self.season)
        films.addWidget(self.seasonBar)
        self.banner=Banner()
        films.addWidget(self.banner)
        hero=QVBoxLayout(self.banner)
        hero.setContentsMargins(28,20,22,22)
        hero.addStretch()
        self.tag=label(hero,'')
        self.feature=label(hero,'','feature')
        self.feature.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.detail=label(hero,'')
        self.detail.setStyleSheet('color:#ccdae3')
        hero.addSpacing(9)
        row=line(hero)
        self.start=action(row,'▶  播放',self.primary)
        self.start.setObjectName('primary')
        self.star=action(row,'☆ 收藏',self.favorite)
        self.more=action(row,'详情与匹配',self.details)
        self.reclassify=action(row,'修改分类',self.edit_category)
        row.addStretch()
        hero.addStretch()
        self.grid=Wall()
        films.addWidget(self.grid,1)
        self.empty=label(films,'')
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
        row=line(films)
        self.total=label(row,'')
        row.addStretch()
        self.page=0
        self.prev=action(row,'上一页',lambda:self.turn(-1))
        self.pageLabel=label(row,'')
        self.next=action(row,'下一页',lambda:self.turn(1))
        page=QWidget()
        self.tabs.addWidget(page)
        settings=QVBoxLayout(page)
        settings.setSpacing(12)
        label(settings,'媒体源与局域网','heading')
        settings.addWidget(QLabel(r'添加本地目录、已挂载的 NAS 或 Windows 共享路径（如 \\NAS\Movies）。请先在系统中登录。'))
        row=line(settings)
        self.path=QLineEdit()
        row.addWidget(self.path)
        action(row,'添加并扫描',lambda:self.scan(self.path.text().strip()))
        action(row,'浏览',self.browse)
        settings.addWidget(QLabel('勾选允许局域网访问的目录（含子目录）。移除索引会保留原文件。'))
        self.roots=QListWidget()
        settings.addWidget(self.roots)
        sourceRow=line(settings)
        action(sourceRow,'设置目录分类',lambda:self.edit_category(True))
        action(sourceRow,'移除选中目录的索引',self.remove)
        self.sourceLabel=label(sourceRow,'')
        self.roots.currentItemChanged.connect(self.source_details)
        settings.addWidget(QLabel('仅在可信局域网开启。HTTP 未加密，持链接者可读取并保存已共享影片。关闭窗口后服务继续运行。'))
        row=line(settings)
        self.host=QComboBox()
        self.host.addItems(sorted(addresses(),key=lambda x:x.startswith('127.')))
        row.addWidget(self.host)
        self.port=QSpinBox()
        self.port.setRange(1024,65535)
        self.port.setValue(8096)
        row.addWidget(self.port)
        self.hw=QCheckBox('优先硬件编码')
        self.hw.setChecked(True)
        row.addWidget(self.hw)
        self.ai=QCheckBox('允许 AI 串流')
        row.addWidget(self.ai)
        self.toggle=action(row,'开启共享',self.switch)
        self.link=QLineEdit()
        self.link.setReadOnly(True)
        self.link.setPlaceholderText('开启后生成临时访问链接，重启服务后失效')
        row=line(settings)
        row.addWidget(self.link)
        action(row,'复制链接',lambda:QApplication.clipboard().setText(self.link.text()))
        self.sessions=QLabel()
        self.sessions.setTextFormat(Qt.PlainText)
        self.sessions.setWordWrap(True)
        self.sessions.setMaximumHeight(85)
        settings.addWidget(self.sessions)
        if sys.platform=='win32':
            from media_associations import selected_types
            page=QWidget()
            self.tabs.addWidget(page)
            box=QVBoxLayout(page)
            box.setSpacing(16)
            label(box,'文件关联','heading')
            label(box,'选择可用澄映打开的视频格式。保存后，在 Windows 默认应用中选择澄映。')
            self.types={}
            selected=set(selected_types(EXT))
            formats=QGridLayout()
            box.addLayout(formats)
            for i,ext in enumerate(sorted(EXT)):
                self.types[ext]=check=QCheckBox(ext)
                check.setChecked(ext in selected)
                formats.addWidget(check,i//4,i%4)
            row=line(box)
            action(row,'全选',lambda:self.select_types(EXT))
            action(row,'常用格式',lambda:self.select_types({'.mp4','.mkv','.avi','.mov','.webm','.m4v'}))
            action(row,'清空',lambda:self.select_types(set()))
            row.addStretch()
            action(row,'保存并设置默认应用',self.associate).setObjectName('primary')
            label(box,'仅对当前用户生效。取消勾选会移除澄映的候选注册，已有默认值请在系统设置中更改。')
            box.addStretch()
        for text in self.tabs.findChildren(QLabel):
            if text.parentWidget() not in (self.banner,self.tabs.widget(0)) and len(text.text())>25:
                text.setWordWrap(True)
        self.note=QLabel()
        self.note.setTextFormat(Qt.PlainText)
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.roots.itemChanged.connect(self.share)
        self.grid.itemActivated.connect(self.play)
        self.grid.currentItemChanged.connect(self.describe)
        self.search.textChanged.connect(self.filter_items)
        self.search.returnPressed.connect(self.play)
        self.path.returnPressed.connect(lambda:self.scan(self.path.text().strip()))
        self.sort.currentIndexChanged.connect(self.filter_items)
        self.genre.currentIndexChanged.connect(self.filter_items)
        self.collection.currentIndexChanged.connect(self.filter_items)
        self.posters.toggled.connect(self.wall_style)

        self.finishedScan.connect(self.scan_finished)
        self.refresh.connect(self.reload)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.stats)
        self.timer.start(1000)
        self.reload()


    def details(self):
        item=self.grid.currentItem()
        if item:
            dlg=media_details.Detail(self,item.data(Qt.UserRole))
            dlg.exec()
            dlg.deleteLater()

    def wall_style(self,checked):
        self.metadata.option('wall','portrait' if checked else 'wide')
        self.filter_items()

    def navigate(self,i):
        self.note.clear()
        self.tabs.setCurrentIndex({4:1,5:2}.get(i,0))
        if i not in (4,5):
            self.last_filter=i
            self.collection.setCurrentIndex(0)
            self.genre.setCurrentIndex(0)
            self.open_group=None
            self.heading.setText(self.categories.get(i,{0:'全部视频',3:'我的收藏',6:'继续观看',14:'电影合集'}.get(i,'')))
            self.filter_items()

    def source_details(self,*args):
        item=self.roots.currentItem()
        self.sourceLabel.setText((self.lib.category(item.text()) or '自动识别') if item else '')

    def edit_category(self,source=False):
        item=self.roots.currentItem() if source else self.grid.currentItem()
        if not item:
            return self.note.setText('请先选中目录或视频')
        target=item.text() if source else item.data(Qt.UserRole)['id']
        opts=['自动识别',*CATEGORIES]
        current=self.lib.category(target) or opts[0]
        kind,ok=QInputDialog.getItem(self,'设置分类','目录默认分类，单个视频的设置优先' if source else '仅修改此视频的分类',opts,opts.index(current),False)
        if ok:
            self.lib.categorize(target,None if kind==opts[0] else kind)
            self.open_group=None
            self.reload()
            self.note.setText('已设置为 '+kind)

    def back_to_list(self):
        self.open_group=None
        self.filter_items()

    def choose_show(self,f):
        self.open_group=f['group']
        self.showTitle.setText(f['title'])
        self.season.blockSignals(True)
        self.season.clear()
        for sn in sorted({x['season'] for x in f['episodes']}):
            self.season.addItem('特别篇' if sn==0 else f'第 {sn} 季',sn)
        self.season.blockSignals(False)
        self.filter_items()

    def select_types(self,types):
        for ext,check in self.types.items():
            check.setChecked(ext in types)

    def associate(self):
        from media_associations import apply_types
        try:
            selected={ext for ext,c in self.types.items() if c.isChecked()}
            apply_types(selected,EXT)
            self.note.setText('已注册，请在 Windows 中确认默认应用。' if selected else '已取消候选注册')
        except OSError as err:
            self.note.setText(str(err))

    def primary(self):
        if self.grid.currentItem():
            self.play()
        elif self.items:
            self.search.clear()
            self.nav[0].click()
        else:
            self.browse()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'grid'):
            self.describe(self.grid.currentItem(),None)


    def stats(self):
        if self.server:
            with self.server.guard:
                self.sessions.setText('编码器 '+self.server.encoder+(' · AI '+','.join(self.server.ai) if self.server.ai else ' · AI 未启用或缺少模型')+' · 最多两路转码\n'+'\n'.join(self.server.active.values()))

    def switch(self):
        if self.server:
            self.server.stop()
            self.server=None
        else:
            if not any(shared for _,shared in self.lib.sources()):
                return self.note.setText('请先勾选要共享的目录')
            try:
                self.server=Server(self.lib,self.host.currentText(),self.port.value(),self.hw.isChecked(),self.ai.isChecked())
            except (OSError,ValueError) as err:
                return self.note.setText(str(err))
        self.toggle.setText('停止共享' if self.server else '开启共享')
        self.link.setText(self.server.url+'/#'+self.server.token if self.server else '')
        self.sessions.clear()
        for w in (self.host,self.port,self.hw,self.ai):
            w.setEnabled(not self.server)
        self.stats()

    def shutdown(self):
        self.cancel_metadata.set()
        self.lib.closed.set()
        if self.server:
            self.switch()

    def share(self,item):
        if self.server:
            self.switch()
            self.note.setText('共享范围已更改，请重新开启服务并分发新链接')
        self.lib.share(item.text(),item.checkState()==Qt.Checked)

    def remove(self):
        item=self.roots.currentItem()
        if item and QMessageBox.question(self,'移除索引','移除此目录的索引及收藏？原文件将保留。')==QMessageBox.Yes:
            if self.server:
                self.switch()
            self.lib.remove(item.text())
            self.reload()

    def browse(self):
        folder=QFileDialog.getExistingDirectory(self,'选择影片目录')
        if folder:
            self.scan(folder)

    def scan(self,folder=None):
        if not self.scanButton.isEnabled() or folder=='':
            return self.note.setText('正在扫描或目录为空')
        self.scanning_folder=folder
        self.cancel_metadata.clear()
        self.stopMeta.show()
        self.scanButton.setEnabled(False)
        self.note.setText('正在后台扫描媒体源…')
        def run():
            try:
                if folder:
                    self.lib.add(folder)
                    self.refresh.emit()
                errors=self.lib.scan(self.refresh.emit)
                provider=self.metadata.option('provider')
                report=self.metadata.sync(provider,mm.credential() if provider=='TMDB' else '',self.refresh.emit,self.cancel_metadata)
                msg=('；'.join(errors) or '扫描完成')+' · '+report
            except Exception as e:
                msg=str(e)
            if not self.lib.closed.is_set():
                self.finishedScan.emit(msg)
        threading.Thread(target=run,daemon=True).start()

    def scan_finished(self,msg):
        self.stopMeta.hide()
        self.scanButton.setEnabled(True)
        self.reload()
        self.note.setText(f'{msg} · 共 {len(self.items)} 部')
        if msg.startswith('扫描完成') and self.path.text().strip()==self.scanning_folder:
            self.path.clear()

    def reload(self):
        selected=self.roots.currentRow()
        self.roots.blockSignals(True)
        self.roots.clear()
        for root,shared in self.lib.sources():
            item=QListWidgetItem(root,self.roots)
            item.setCheckState(Qt.Checked if shared else Qt.Unchecked)
        self.roots.setCurrentRow(max(0,min(selected,self.roots.count()-1)))
        self.roots.blockSignals(False)
        self.source_details()
        self.items=self.lib.items()
        for combo,values in ((self.genre,{g for f in self.items for g in f['meta'].get('genres',[])}),
                             (self.collection,{f['meta'].get('collection') for f in self.items})):
            current=combo.currentText()
            combo.blockSignals(True)
            first=combo.itemText(0)
            combo.clear()
            combo.addItems([first]+sorted(v for v in values if v))
            combo.setCurrentText(current)
            combo.blockSignals(False)
        self.read_progress()
        self.filter_items()

    def read_progress(self):
        history={}
        if hasattr(self.player,'store') and not self.player.private.isChecked():
            history={k:(pos,stamp) for k,pos,stamp in self.player.store.db.execute('SELECT * FROM history')}
            if self.player.path and self.player.position>0:
                history[self.player.key]=(self.player.position,2**40)
        for f in self.items:
            key=hashlib.sha256(f['path'].encode()).hexdigest()
            f['progress'],f['watched']=history.get(key,(0,0))

    def showEvent(self,event):
        super().showEvent(event)
        self.read_progress()
        self.turn(0)

    def filter_items(self):
        self.page=0
        self.turn(0)

    def turn(self,delta):
        self.page+=delta
        self.grid.clear()
        kind=self.categories.get(self.last_filter,{3:'收藏',6:'续播'}.get(self.last_filter,'全部'))
        query=self.search.text().strip().casefold()
        self.collection.setVisible(self.last_filter==14)
        matches=[f for f in self.items if query in mm.searchable(f)
                 and (not self.genre.currentIndex() or self.genre.currentText() in f['meta'].get('genres',[]))
                 and (self.last_filter!=14 or (f['meta'].get('collection') and (not self.collection.currentIndex() or f['meta']['collection']==self.collection.currentText())))
                 and (kind in ('全部',f['kind']) or (kind=='收藏' and f['fav']) or (kind=='续播' and f['progress']))]
        self.seasonBar.setVisible(bool(self.open_group))
        self.sort.setEnabled(kind!='续播' and not self.open_group)
        if self.open_group:
            matches=[f for f in matches if f['group']==self.open_group and f['season']==self.season.currentData()]
            matches.sort(key=lambda f:(f['episode'],f['title']))
        else:
            if kind not in ('收藏','续播'):
                matches=group_shows(matches)
            if self.last_filter==14 and not self.collection.currentIndex():
                sets={}
                for item in matches:
                    sets.setdefault(item['meta']['collection'],[]).append(item)
                matches=[dict(v[0],title=k,set_count=len(v)) for k,v in sets.items()]
            order='watched' if kind=='续播' else ['title','added','seconds','height','rating'][self.sort.currentIndex()]
            matches.sort(key=lambda f:f[order].casefold() if order=='title' else (f['meta'].get('rating') or 0) if order=='rating' else f[order],reverse=order!='title')
        self.page=max(0,min(self.page,max(0,(len(matches)-1)//60)))
        self.total.setText(f'共 {len(matches)} 部')
        for widget in (self.prev,self.next,self.pageLabel):
            widget.setVisible(len(matches)>60)
        self.grid.portrait=self.posters.isChecked() and any(f['poster'] for f in matches) and not self.open_group
        self.grid.fit()
        self.grid.setVisible(bool(matches))
        self.empty.setVisible(not matches)
        self.empty.setText('没有匹配的视频，请尝试其他关键词或分类' if self.items else '支持本地硬盘、移动硬盘和 NAS 共享目录')
        start=self.page*60
        self.prev.setEnabled(start>0)
        self.next.setEnabled(start+60<len(matches))
        self.pageLabel.setText(f'{self.page+1} / {max(1,(len(matches)+59)//60)}')
        with self.lib.connect() as db:
            for f in matches[start:start+60]:
                item=QListWidgetItem(('★ ' if f['fav'] else '')+f['title'])
                item.setData(Qt.UserRole,f)
                item.setToolTip(f['path'])
                row=db.execute('SELECT poster FROM metadata WHERE target=?',(mm.identity(f),)).fetchone() if f['poster'] and not self.open_group else None
                if not row or not row[0]:
                    row=db.execute('SELECT cover FROM films WHERE id=?',(f['id'],)).fetchone()
                pix=QPixmap()
                if row and row[0]:
                    pix.loadFromData(row[0])
                item.setData(Qt.UserRole+1,pix)
                self.grid.addItem(item)

        if self.grid.count():
            self.grid.setCurrentRow(0)
        else:
            self.describe(None,None)

    def describe(self,item,old):
        group=bool(item and item.data(Qt.UserRole).get('episodes'))
        is_set=bool(item and item.data(Qt.UserRole).get('set_count'))
        self.more.setVisible(bool(item) and not is_set)
        self.star.setVisible(bool(item) and not group and not is_set)
        self.reclassify.setVisible(bool(item) and not group and not is_set)
        if item:
            f=item.data(Qt.UserRole)
            self.banner.art=item.data(Qt.UserRole+1)
            self.tag.setText(f['kind']+('    /    '+str(f['seasons'])+' 季   '+str(len(f['episodes']))+' 集' if group else
                (f"    /    第 {f['season']} 季 · 第 {f['episode']} 集" if f['group'] else '')))
            name=f['title']
            self.detail.setText(f"{f['width']} × {f['height']}    ·    {f['codec'].upper()}    ·    {duration(f['seconds'])}")
            m=f['meta']
            if m:
                caption='   ·   '.join(filter(None,[m.get('year'),'★ '+str(m['rating']) if m.get('rating') else '',*m.get('genres',[])[:3],str(f['height'])+'p']))
                self.detail.setText(self.detail.fontMetrics().elidedText(caption,Qt.ElideRight,max(180,self.banner.width()-80)))
            self.star.setText('★ 已收藏' if f['fav'] else '☆ 收藏')
            self.start.setText('查看分集' if group else '▶  继续播放   '+duration(f['progress']) if f.get('progress') else '▶  播放')
            if is_set:
                self.tag.setText('电影合集')
                self.detail.setText(str(f['set_count'])+' 部作品')
                self.start.setText('浏览合集')
        else:
            self.banner.art=QPixmap()
            filtered=bool(getattr(self,'items',[]))
            self.tag.setText('C H E N G Y I N G    /    影视库')
            name='换个条件找找' if filtered else '建立你的私人影院'
            self.detail.setText('可以清空搜索，查看所有影片' if filtered else '添加影片所在的目录，自动生成封面与分类')
            self.start.setText('查看全部' if filtered else '＋ 添加影片目录')
        self.feature.setToolTip(name)
        self.feature.setText(self.feature.fontMetrics().elidedText(name,Qt.ElideRight,max(180,int(self.banner.width()*.68))))
        self.banner.update()

    def favorite(self):
        item=self.grid.currentItem()
        if item:
            with self.lib.connect() as db:
                db.execute('UPDATE films SET fav=1-fav WHERE id=?',(item.data(Qt.UserRole)['id'],))
            f=item.data(Qt.UserRole)
            f['fav']=not f['fav']
            for row in self.items:
                if row['id']==f['id']:
                    row['fav']=f['fav']
                    break
            if self.group.checkedId()==3:
                self.turn(0)
            else:
                item.setData(Qt.UserRole,f)
                self.describe(item,None)

    def play(self):
        item=self.grid.currentItem()
        if item:
            f=item.data(Qt.UserRole)
            if f.get('set_count'):
                return self.collection.setCurrentText(f['title'])
            if 'episodes' in f:
                return self.choose_show(f)
            path=f['path']
            if not Path(path).is_file():
                return self.note.setText('媒体源离线或影片已移动')
            self.player.add([path])
            self.accept()
