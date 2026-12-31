import os,sys,json,subprocess,threading,tempfile,time
if __name__=='__main__':
    import multiprocessing
    multiprocessing.freeze_support()
from pathlib import Path
from process_launch import launch,EpochPipe
import general_models as gm
import asr_engines
BASE=Path(__file__).resolve().parent
os.environ['PATH']=str(BASE)+os.pathsep+os.environ['PATH']
if getattr(sys,'frozen',False) and sys.argv[1:]==['--worker']:
    from worker import main
    main()
    sys.exit(0)
if getattr(sys,'frozen',False) and sys.argv[1:]==['--speech']:
    from speech import main
    main()
    sys.exit(0)
SPEECH=[sys.executable,'--speech'] if getattr(sys,'frozen',False) else [sys.executable,str(BASE/'speech.py')]
WORKER=[sys.executable,'--worker'] if getattr(sys,'frozen',False) else [sys.executable,str(BASE/'worker.py')]
if sys.platform=='win32':
    # qwindows can release WinRT objects during DLL teardown after COM
    # unloaded their vtables. Keep the system libraries alive through exit.
    import ctypes
    _qt_winrt=[]
    for _dll in ('Windows.Graphics.dll','Windows.UI.dll'):
        try:
            _qt_winrt.append(ctypes.WinDLL(_dll,winmode=0x800))  # SYSTEM32 only
        except FileNotFoundError:
            pass  # Some Windows editions omit the corresponding component.
from PySide6.QtWidgets import *
from PySide6.QtCore import *
from PySide6.QtGui import QShortcut,QKeySequence,QCursor,QPixmap,QPainter,QColor,QIcon,QImage
from compare import Compare,nearest
import mpv, captions as cc,sdk
import theme_pack
import pysubs2 as sub
import assets,extension,translation_service
from policy import region_data,frame_data,SR_MODELS,SR_SCALES,display_scale,StageTimings,memory_pressure,AdaptiveQuality,AutoDisplay,preserve_source,STAGES,stage_data,buffer_ready
from storage import Store,TranslationPlan,fingerprint
from surface import VideoSurface
from services_ui import ServiceDialog
import vault

def clock(sec):
    m,s=divmod(int(sec),60)
    return f'{m:02}:{s:02}'

def button(layout,label,fn):
    w=QPushButton(label)
    w.clicked.connect(lambda:fn())
    layout.addWidget(w)
    return w

def combo(layout,values,fn=None):
    w=QComboBox()
    w.addItems(values)
    layout.addWidget(w)
    if fn: w.activated.connect(fn)
    return w

def skip_icon(forward,color,icon=None):
    pix=QPixmap(48,48)
    pix.fill(Qt.transparent)
    p=QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    if not icon and not forward:
        p.translate(48,0)
        p.scale(-1,1)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    if icon:
        for polygon in theme_pack.icon_points(icon):
            p.drawPolygon([QPoint(x,y) for x,y in polygon])
    else:
        p.drawConvexPolygon([QPoint(7,7),QPoint(32,24),QPoint(7,41)])
        p.drawRoundedRect(34,7,5,34,2,2)
    p.end()
    return QIcon(pix)


LAYOUTS=('cinema','reading','studio')

class ThemeEditor(QDialog):
    def __init__(self,parent,theme):
        super().__init__(parent)
        self.setWindowTitle('复制主题 · 预览')
        form=QFormLayout(self)
        self.name=QLineEdit()
        self.name.setMaxLength(24)
        form.addRow('新名称',self.name)
        self.slot=QComboBox()
        self.slot.addItems(['影院控制栏','逐句阅读','双层时间轴'])
        self.slot.setCurrentIndex(LAYOUTS.index(theme.get('layout','cinema')))
        form.addRow('布局',self.slot)
        self.colors=[]
        for label,value in zip(('底色','面板','文字','强调'),theme['colors']):
            field=QLineEdit(value)
            field.setMaxLength(7)
            self.colors.append(field)
            form.addRow(label,field)
        self.metrics={}
        for key,label in (('radius','圆角'),('padding','留白')):
            box=QSpinBox()
            box.setRange(0,16)
            box.setValue(theme[key])
            self.metrics[key]=box
            form.addRow(label,box)
        self.preview=QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        form.addRow(self.preview)
        self.message=QLabel()
        form.addRow(self.message)
        self.confirm=QPushButton('保存并切换')
        self.confirm.clicked.connect(self.accept)
        form.addRow(self.confirm)
        for field in self.colors: field.textChanged.connect(self.refresh)
        for box in self.metrics.values(): box.valueChanged.connect(self.refresh)
        self.refresh()

    def data(self):
        return sdk.validate_theme(dict(colors=[c.text() for c in self.colors],
            layout=LAYOUTS[self.slot.currentIndex()],**{k:v.value() for k,v in self.metrics.items()}))

    def refresh(self):
        try:
            data=self.data()
            bg,panel,fg,accent=data['colors']
            ratio=min(sdk.contrast(a,b) for a in (bg,panel) for b in (fg,accent))
            self.preview.setStyleSheet(f"background:{panel};color:{fg};border:2px solid {accent};"
                                      f"border-radius:{data['radius']}px;padding:{data['padding']}px")
            self.preview.setText('澄映     01:24 / 12:00')
            self.message.setText(f'最低文字对比度 {ratio:.2f} : 1')
            self.confirm.setEnabled(True)
        except ValueError as exc:
            self.message.setText(str(exc))
            self.confirm.setEnabled(False)


class MediaTimeline(QSlider):
    def __init__(self,owner):
        super().__init__(Qt.Horizontal,owner)
        self.owner=owner
        self.accent=QColor('#69E3C0')
        self.cached=[]
        self.setAccessibleName('播放进度')

    def paintEvent(self,event):
        super().paintEvent(event)
        w=self.owner
        if getattr(w,'themeLayout',0)!=2 or not w.duration: return
        painter=QPainter(self)
        scale=(self.width()-14)/w.duration
        def segment(start,end,y,color):
            if end<=0 or start>=w.duration: return
            x=round(max(0,start)*scale)
            painter.fillRect(7+x,y,max(1,round(min(end,w.duration)*scale)-x),3,color)
        for cue in w.cues:
            segment(cue.start/1000,cue.end/1000,1,self.accent)
        for start,end in self.cached:
            segment(start,end,self.height()-4,QColor('#A3DACE'))
        painter.end()


DEFAULT_KEYS={
    'pause':('播放或暂停','Space'),'full':('切换全屏','F'),
    'panel':('增强面板','A'),'subs':('双语字幕','B'),
    'back':('后退 5 秒','Left'),'forward':('前进 5 秒','Right'),
    'louder':('提高音量','Up'),'quieter':('降低音量','Down'),
    'compare':('按住对比','\\'),'escape':('分层退出','Esc')
}


def checked_keys(mapping):
    if not isinstance(mapping,dict) or set(mapping)!=set(DEFAULT_KEYS):
        raise ValueError('快捷键配置不完整')
    keys={}
    used={}
    for name,(label,_) in DEFAULT_KEYS.items():
        value=mapping[name]
        if not isinstance(value,str):
            raise ValueError('快捷键格式无效')
        seq=QKeySequence.fromString(value,QKeySequence.PortableText)
        if not value and name!='escape':
            keys[name]=''
            continue
        if seq.count()!=1 or seq[0].key() in (Qt.Key_unknown,Qt.Key_Tab,Qt.Key_Backtab,0):
            raise ValueError(label+' 需要一个有效按键，Tab 保留给焦点切换')
        key=seq.toString(QKeySequence.PortableText)
        if key in used:
            raise ValueError(f'{label} 与 {used[key]} 使用了相同按键')
        used[key]=label
        keys[name]=key
    return keys


class ShortcutEditor(QDialog):
    def __init__(self,parent):
        super().__init__(parent)
        self.setWindowTitle('快捷键设置')
        layout=QVBoxLayout(self)
        layout.addWidget(QLabel('选中操作后按键。清空可停用，分层退出必须保留。'))
        area=QScrollArea()
        area.setWidgetResizable(True)
        body=QWidget()
        form=QFormLayout(body)
        self.fields={}
        for name,(label,_) in DEFAULT_KEYS.items():
            field=QKeySequenceEdit()
            field.setAccessibleName(label)
            field.setMaximumSequenceLength(1)
            field.setClearButtonEnabled(True)
            field.setKeySequence(parent.shortcuts[name].key())
            form.addRow(label,field)
            self.fields[name]=field
        area.setWidget(body)
        layout.addWidget(area)
        self.error=QLabel()
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        buttons=QHBoxLayout()
        button(buttons,'恢复默认',self.reset)
        buttons.addStretch()
        button(buttons,'取消',self.reject)
        button(buttons,'保存',self.accept)
        layout.addLayout(buttons)
        self.resize(420,440)

    def reset(self):
        for name,(_,key) in DEFAULT_KEYS.items():
            self.fields[name].setKeySequence(QKeySequence.fromString(key))
        self.error.clear()

    def accept(self):
        try:
            self.parent().setKeys({k:f.keySequence().toString(QKeySequence.PortableText)
                                   for k,f in self.fields.items()})
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        super().accept()


class CacheEditor(QDialog):
    categories={'translations':'翻译缓存','captions':'字幕草稿','history':'播放进度','profiles':'增强设置'}

    def __init__(self,parent):
        super().__init__(parent)
        self.setWindowTitle('本地数据与隐私')
        layout=QVBoxLayout(self)
        self.counts={}
        for name,label in self.categories.items():
            row=QHBoxLayout()
            self.counts[name]=QLabel()
            row.addWidget(self.counts[name])
            row.addStretch()
            btn=button(row,'清除',lambda n=name:self.erase(n))
            btn.setAccessibleName('清除'+label)
            layout.addLayout(row)
        self.info=QLabel()
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        days,quota,_=parent.store.policy()
        form=QFormLayout()
        self.days=QSpinBox()
        self.days.setRange(1,3650)
        self.days.setValue(days)
        form.addRow('译文保留天数',self.days)
        self.limit=QSpinBox()
        self.limit.setRange(1,4096)
        self.limit.setValue(max(1,quota//1024**2))
        form.addRow('译文容量上限（MiB）',self.limit)
        layout.addLayout(form)
        button(layout,'应用译文缓存策略',self.applyPolicy)
        button(layout,'检查并清理导出分段…',self.cleanExports)
        button(layout,'关闭',self.reject)
        self.refresh()

    def refresh(self):
        player=self.parent()
        stats=player.store.usage()
        stats['history']+=len(player.legacyHistory())
        for name,label in self.categories.items():
            self.counts[name].setText(f'{label} · {stats[name]} 条')
        days,quota,used=player.store.policy()
        self.info.setText(f'磁盘译文正文 {used:,} 字节 / {quota//1024**2} MiB，保留 {days} 天。'
                          f'内存译文 {len(player.store.memory)} 条。超限先删除最早写入的译文。'
                          '手动保存的字幕草稿单独保留 90 天。')

    def erase(self,name):
        if QMessageBox.question(self,'清除本地数据',f'删除全部{self.categories[name]}？此操作无法撤销。')!=QMessageBox.Yes:
            return
        player=self.parent()
        if name=='translations': player.translationPlan=None
        if name=='history':
            for key in player.legacyHistory(): player.settings.remove(key)
            player.settings.sync()
            player.skipHistory=True
        player.store.clear_category(name)
        self.refresh()

    def cleanExports(self):
        from segments import inventory,discard,ExportBusy
        folder=QFileDialog.getExistingDirectory(self,'选择曾经导出增强副本的目录')
        if not folder: return
        try:
            items=inventory(folder)
        except OSError:
            QMessageBox.warning(self,'无法检查','请确认目录存在且可读取')
            return
        if not items:
            QMessageBox.information(self,'导出分段','未发现可清理的分段。正在处理的任务会自动跳过。')
            return
        size=sum(n for _,n,_ in items)
        if QMessageBox.question(self,'清除导出分段',
            f'发现 {len(items)} 个未完成任务，共 {size/1024**2:.2f} MiB。'
            '清除后这些任务需要重新预处理。保留原片与已导出文件，继续？')!=QMessageBox.Yes:
            return
        removed=0
        for path,_,_ in items:
            try:
                discard(path)
                removed+=1
            except (ExportBusy,ValueError,OSError):
                continue
        QMessageBox.information(self,'导出分段',f'清理完成 {removed} / {len(items)}。忙碌或无法访问的任务已跳过。')

    def applyPolicy(self):
        days,quota,_=self.parent().store.policy()
        new=(self.days.value(),self.limit.value()*1024**2)
        if (new[0]<days or new[1]<quota) and QMessageBox.question(
            self,'缩减缓存','将立即删除过期或超出上限的旧译文，继续？')!=QMessageBox.Yes:
            return
        self.parent().store.configure(*new)
        self.refresh()


class ModelCenter(QDialog):
    progress=Signal(str,int,int)
    finishedTask=Signal(str)

    def __init__(self,parent):
        super().__init__(parent)
        self.setWindowTitle('模型管理')
        self.resize(480,460)
        self.busy=False
        self.stop=threading.Event()
        outer=QVBoxLayout(self)
        self.options=QWidget()
        outer.addWidget(self.options)
        l=QVBoxLayout(self.options)
        self.choice=combo(l,['基础模型 · Tiny 与 Qwen 0.5B','听写 · Whisper large-v3-turbo','翻译 · Qwen 1.5B',
                             '历史听写 · Tiny 2023-03-23','历史翻译 · Qwen2 0.5B'])
        self.where=QLabel()
        self.where.setWordWrap(True)
        self.where.setTextFormat(Qt.PlainText)
        l.addWidget(self.where)
        self.browse=button(l,'选择可选模型目录…',self.choose)
        actions=QHBoxLayout()
        l.addLayout(actions)
        button(actions,'校验',lambda:self.start('verify'))
        button(actions,'离线导入…',lambda:self.start('import'))
        button(actions,'模型下载链接',self.links)
        row=QHBoxLayout()
        l.addLayout(row)
        self.optionalButtons=[button(row,label,lambda a=action:self.start(a)) for label,action in
                              [('移至回收区','retire'),('恢复','restore'),('永久删除回收项','remove')]]
        versions=QHBoxLayout()
        l.addLayout(versions)
        self.activate=button(versions,'校验并启用此版本',lambda:self.start('activate'))
        self.bundled=button(versions,'切回基础版本',lambda:self.start('bundled'))
        self.choice.currentIndexChanged.connect(self.refresh)
        self.bar=QProgressBar()
        outer.addWidget(self.bar)
        self.status=QLabel('模型需自行下载。查看链接和保存位置后，按目录放置或离线导入。')
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        outer.addWidget(self.status)
        self.pause=button(outer,'暂停传输',self.cancel)
        self.pause.setEnabled(False)
        button(outer,'关闭',self.reject)
        self.progress.connect(self.report)
        self.finishedTask.connect(self.doneTask)
        self.refresh()

    def refresh(self):
        self.name=[None,'turbo',assets.QUALITY,assets.TINY_OLD,assets.QWEN_OLD][self.choice.currentIndex()]
        version=self.name in (assets.TINY_OLD,assets.QWEN_OLD)
        self.activate.setVisible(version)
        self.bundled.setVisible(version)
        self.browse.setEnabled(bool(self.name))
        for btn in self.optionalButtons: btn.setEnabled(bool(self.name))
        if self.name:
            existing=assets.extra_path(self.name,self.parent().modelRoot)
            self.folder=Path(self.parent().modelRoot) if self.parent().modelRoot else (
                existing.parent if existing else Path.home()/'.chengying'/'Models')
            rows=assets.optional_entries(self.name)
        else:
            self.folder=assets.BASIC
            rows=list(assets.base_entries())
        total=sum(row['bytes'] for _,row,_ in rows)
        saved=sum(p.stat().st_size for rel,row,_ in rows
                  if (p:=assets.partial(self.folder/rel,row)).is_file())
        found=sum((self.folder/rel).is_file() for rel,_,_ in rows)
        self.where.setText(f'{self.folder}\n已有文件 {found}/{len(rows)} · 模型 {total/1024**2:.1f} MiB · 暂存 {saved/1024**2:.1f} MiB')

        if version:
            chosen=self.parent().tinyRevision if self.name==assets.TINY_OLD else self.parent().qwenRevision
            self.where.setText(self.where.text()+('\n当前默认使用此版本' if chosen else '\n当前默认使用基础版本'))

    def links(self):
        from PySide6.QtWidgets import QTextBrowser
        from html import escape
        dlg=QDialog(self)
        dlg.setWindowTitle('模型下载链接与保存位置')
        dlg.resize(730,540)
        view=QTextBrowser()
        view.setOpenExternalLinks(True)
        QVBoxLayout(dlg).addWidget(view)
        parts=['<h2>按需下载</h2>普通播放无需模型。点击文件名用浏览器下载，按显示的相对路径保存，必要时改名。请先阅读来源许可。放好后重启播放器。']
        def group(title,folder,entries):
            parts.append(f'<h3>{escape(title)}</h3><p>{escape(str(folder))}</p>')
            seen=set()
            for rel,size,url in entries:
                repo=url.split('/resolve/')[0].split('/releases/download/')[0]
                if repo not in seen:
                    parts.append(f'<p><a href="{escape(repo)}">{escape(repo)}</a></p>')
                    seen.add(repo)
                parts.append(f'<a href="{escape(url)}">{escape(str(rel))}</a> · {size/1048576:.2f} MiB<br>')
        rows=assets.optional_entries(self.name) if self.name else assets.base_entries()
        group(self.choice.currentText(),self.folder,((r,m['bytes'],u) for r,m,u in rows))
        for title,names in [('高质量视频处理 · 需全部五项',gm.VIDEO.values()),('Whisper large-v3',gm.ASR),('Qwen 7B',[gm.LLM])]:
            group(title,gm.ROOT,((n,gm.LOCK[n][0],gm.LOCK[n][2]) for n in names))
        parts.append('<p>轻量 .pt、定制 ArtCNN 和实时补帧派生文件暂无公开下载地址。以下扩展识别引擎还需相应运行库。</p>')
        from install_asr import lock
        for key,(repo,rev,files) in lock.items():
            group(asr_engines.NAMES[key],asr_engines.ROOT/key,
                  ((n,m[0],f'https://huggingface.co/{repo}/resolve/{rev}/{n}') for n,m in files.items()))
        view.setHtml(''.join(parts))
        dlg.exec()

    def choose(self):
        folder=QFileDialog.getExistingDirectory(self,'选择可选模型目录',str(self.folder))
        if folder:
            self.parent().modelRoot=folder
            self.parent().settings.setValue('models/folder',folder)
            self.parent().refreshModels()
            self.refresh()

    def start(self,action):
        if self.busy: return
        src=None
        folder,name=self.folder,self.name
        if action=='import':
            src=QFileDialog.getExistingDirectory(self,'选择包含模型文件或子目录的目录')
            if not src: return
        if action in ('retire','remove'):
            prompt='将所选模型移至同目录的回收区？' if action=='retire' else '永久删除回收区内所选模型的文件？此操作无法撤销。'
            if QMessageBox.question(self,'模型管理',prompt)!=QMessageBox.Yes: return
        if action!='verify' and self.parent().speech:
            self.status.setText('请先停止当前字幕任务')
            return
        self.action=action
        self.busy=True
        self.options.setEnabled(False)
        self.stop.clear()
        self.pause.setEnabled(action in ('import','verify'))
        self.status.setText('正在处理…')
        self.bar.setRange(0,0)
        def work():
            try:
                if action=='bundled':
                    for rel,row in assets.inventory():
                        if rel.parts[1]==('tiny' if name==assets.TINY_OLD else 'qwen.gguf'):
                            assets.verify(assets.BASIC/rel.relative_to('models'),row)
                    message='校验通过，已切回基础版本'
                elif action=='activate':
                    assets.optional(folder,name=name,progress=self.progress.emit)
                    message='校验通过，已启用历史版本'
                elif action in ('retire','remove','restore'):
                    assets.retire(folder,name,restore=action=='restore',remove=action=='remove')
                    message={'retire':'已移至回收区','remove':'已永久删除回收项','restore':'校验通过，已恢复'}[action]
                else:
                    args=dict(source=src,progress=self.progress.emit,cancel=self.stop)
                    if name: assets.optional(folder,name=name,**args)
                    else: assets.install_group(folder,list(assets.base_entries()),**args)
                    message='校验通过' if action=='verify' else '安装完成，校验通过'
            except assets.TransferPaused:
                message='操作已暂停。'
            except FileExistsError:
                message='目标已存在，请先处理当前版本或回收项'
            except FileNotFoundError:
                message='缺少模型文件，请检查所选模型目录'
            except ValueError as exc:
                message='校验失败 · '+str(exc)[:80]
            except Exception:
                message='处理失败，请检查可用空间和目录权限。'
            self.finishedTask.emit(message)
        threading.Thread(target=work,daemon=True).start()

    def report(self,name,count,total):
        self.bar.setRange(0,1000 if total else 0)
        if total: self.bar.setValue(int(1000*count/total))
        self.status.setText(f'{name} · {count/1024**2:.1f} / {total/1024**2:.1f} MiB' if total else '正在校验 '+name)

    def doneTask(self,message):
        self.busy=False
        self.options.setEnabled(True)
        self.pause.setEnabled(False)
        self.bar.setRange(0,1000)
        self.bar.setValue(1000 if '通过' in message else 0)
        if self.action in ('activate','bundled') and message.startswith('校验通过'):
            if self.parent().speech:
                message='字幕任务正在运行，暂未切换版本'
            else:
                self.parent().selectRevision(self.name,self.action=='activate')
        self.status.setText(message)
        self.parent().refreshModels()
        self.refresh()

    def cancel(self):
        self.stop.set()
        self.status.setText('等待当前读写结束…')

    def reject(self):
        if self.busy: self.cancel()
        else: super().reject()


class Player(QWidget):
    serviceTest=Signal(str)
    muxTrace=Signal(int,object)
    eventResult=Signal(int,str,object)
    def __init__(self,settings=None):
        super().__init__()
        self.setWindowTitle('澄映  /  CINEMA')
        if (BASE/'ChengYing.ico').is_file():
            QApplication.setWindowIcon(QIcon(str(BASE/'ChengYing.ico')))
            self.setWindowIcon(QApplication.windowIcon())
        self.resize(1200,740)
        self.setAcceptDrops(True)
        self.settings=settings if settings is not None else QSettings('ChengYing','Player')
        self.storage=Path(QStandardPaths.writableLocation(QStandardPaths.AppDataLocation))/'plugins'
        self.store=Store(self.storage.parent/'library.sqlite')
        self.temp=tempfile.TemporaryDirectory()
        self.path=''
        self.pending=False
        self.expected=self.pipeDrained=None
        self.skipHistory=False
        self.process=self.stream=None
        self.autoDisplay=AutoDisplay()
        self.adaptive=AdaptiveQuality()
        self.warming=False
        self.speech=None
        self.pacedJob=False
        self.translationPlan=None
        self.exporter=None
        self.tinyRevision=self.qwenRevision=None
        self.gguf=cc.ROOT/'qwen.gguf'
        self.epoch=self.job=self.offset=self.duration=self.position=0
        self.cues=sub.SSAFile()
        self.trans={}
        self.locked=set()
        self.eventResult.connect(self.result)
        self.subRefresh=QTimer(self)
        self.subRefresh.setSingleShot(True)
        self.subRetries=0
        self.subSlot=0
        self.subid=None
        self.subRefresh.timeout.connect(self.showSubs)
        main=QVBoxLayout(self)
        self.header=QWidget()
        top=QHBoxLayout(self.header)
        top.setContentsMargins(0,0,0,0)
        main.addWidget(self.header)
        button(top,'＋ 打开',self.choose)
        self.mediaDialog=None
        button(top,'影视库',self.showMedia)
        button(top,'列表',lambda:self.queue.setVisible(self.queue.isHidden()))
        self.title=QLabel('澄 映    /    拖入影片开始播放')
        self.title.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        top.addWidget(self.title,1)
        self.themeFolder=self.storage.parent/'themes'
        self.themeFiles=sorted([*self.themeFolder.glob('*.json'),*self.themeFolder.glob('*.cytheme')])
        self.theme=combo(top,['夜航','月白','赤陶']+[f.stem for f in self.themeFiles],self.changeTheme)
        self.theme.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.theme.setMinimumContentsLength(4)
        self.theme.setMaximumWidth(145)
        self.undoTheme=button(top,'撤销',self.restoreTheme)
        self.undoTheme.hide()
        self.undoTimer=QTimer(self)
        self.undoTimer.setSingleShot(True)
        self.undoTimer.timeout.connect(self.undoTheme.hide)
        button(top,'增强  ☷',self.panel)
        mid=QHBoxLayout()
        main.addLayout(mid,1)
        self.queue=QListWidget()
        self.queue.setMaximumWidth(195)
        mid.addWidget(self.queue)
        self.queue.hide()
        self.queue.itemActivated.connect(lambda item:self.open(item.data(Qt.UserRole)))
        self.comparison=Compare(self)
        self.rtShader=BASE/'shaders'/'ArtCNN_RT.glsl'
        self.nativeGPU=(sys.platform=='win32' and self.rtShader.is_file()
                        and (Path(os.environ.get('SystemRoot',''))/'System32/vulkan-1.dll').is_file()
                        and not QStandardPaths.isTestModeEnabled() and 'CHENGYING_SW' not in os.environ)
        self.shaderOn=self.appliedNative=False
        self.liveFlow=self.nativeGPU and (gm.ROOT/'rife_flow.onnx').is_file() and (gm.ROOT/'ort').is_dir()
        software=not self.nativeGPU and os.environ.get('CHENGYING_SW','1')=='1'
        self.screen=VideoSurface()
        self.speechTimes=StageTimings('cpu')
        self.nextMetrics=0
        if self.nativeGPU:
            for attr in (Qt.WA_NativeWindow,Qt.WA_OpaquePaintEvent,Qt.WA_NoSystemBackground):
                self.screen.setAttribute(attr)
        else: self.screen.setStyleSheet('background:#080C12')
        landing=QVBoxLayout(self.screen)
        self.welcome=QWidget()
        landing.addWidget(self.welcome)
        intro=QVBoxLayout(self.welcome)
        intro.addStretch()
        logo=QLabel('▷')
        logo.setAlignment(Qt.AlignCenter)
        logo.setStyleSheet('color:#69E3C0;font-size:72px')
        intro.addWidget(logo)
        banner=QLabel('澄 映')
        banner.setAlignment(Qt.AlignCenter)
        banner.setStyleSheet('color:#F3F7FA;font-size:34px;font-weight:600;letter-spacing:6px')
        intro.addWidget(banner)
        subtitle=QLabel('拖入影片或文件夹  ·  本地播放')
        subtitle.setStyleSheet('color:#A4B5CB;padding:12px')
        subtitle.setAlignment(Qt.AlignCenter)
        intro.addWidget(subtitle)
        pick=QPushButton('打开影片')
        pick.setStyleSheet('background:#69E3C0;color:#101822;border-radius:20px;padding:12px 40px')
        pick.clicked.connect(self.choose)
        intro.addWidget(pick,0,Qt.AlignCenter)
        intro.addStretch()
        mid.addWidget(self.screen,1)
        output=dict(vo='libmpv') if software else dict(wid=str(int(self.screen.winId())))
        if self.nativeGPU:
            output.update(vo='gpu-next',gpu_api='vulkan',target_trc='srgb',target_prim='bt.709')
        self.mp=mpv.MPV(**output,config=False,load_scripts=False,
            osc=False,input_default_bindings=False,keep_open=True,idle=True,cache=False,
            demuxer_readahead_secs=1,sub_auto='no',ytdl=False)
        if software: self.screen.attach(self.mp)
        self.tabs=QTabWidget()
        self.tabs.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Expanding)
        self.tabs.setMaximumWidth(350)
        mid.addWidget(self.tabs)
        self.tabs.hide()
        def page(title):
            w=QWidget()
            self.tabs.addTab(w,title)
            scroll=QScrollArea()
            scroll.setWidgetResizable(True)
            QVBoxLayout(w).addWidget(scroll)
            body=QWidget()
            scroll.setWidget(body)
            layout=QVBoxLayout(body)
            layout.setContentsMargins(5,5,5,5)
            return layout
        l=page('字幕')
        self.transcriptLayout=l
        self.sid=combo(l,['原生字幕轨'],self.trackSub)
        button(l,'导入 SRT / ASS / VTT',self.importSub)
        button(l,'读取所选内嵌文本',self.extract)
        self.language=combo(l,['自动识别','zh','en','ja','ko','fr','de'])
        self.asrDevice=combo(l,['听写 · CPU','听写 · NVIDIA CUDA'])
        self.asrClean=combo(l,['仅净化听写输入 · 关','仅净化听写输入 · 轻度',
                               '仅净化听写输入 · 中度','仅净化听写输入 · 强'])
        self.asrClean.setAccessibleName('仅净化听写输入')
        self.asrClean.setToolTip('下次听写时生效，不改变播放原声或导出音轨。需开启降噪插件。')
        self.asrCleanStatus=QLabel()
        self.asrCleanStatus.hide()
        l.addWidget(self.asrCleanStatus)
        self.modelRoot=self.settings.value('models/folder','')
        self.turboModel=assets.extra_path('turbo',self.modelRoot)
        self.useTurbo=QCheckBox('高精度听写 · Turbo')
        self.useTurbo.setToolTip('使用 Whisper large-v3-turbo 听写')
        l.addWidget(self.useTurbo)
        self.useTurbo.setVisible(bool(self.turboModel))
        self.largeASR=QCheckBox('通用听写 · Whisper large-v3')
        self.largeASR.setVisible(gm.installed(gm.ASR))
        self.largeASR.toggled.connect(self.useTurbo.setDisabled)
        l.addWidget(self.largeASR)
        self.autoListen=QCheckBox('无字幕轨时自动听译')
        self.liveWait=None
        self.liveStarted=None
        self.liveBar=QProgressBar()
        self.liveBar.setRange(0,100)
        self.liveDoneUntil=0
        self.liveBar.setTextVisible(False)
        self.liveBar.setFixedSize(150,10)
        self.liveBar.setAccessibleName('字幕准备进度')
        self.liveBar.setToolTip('按模型准备和听译阶段估算，首句译文或首段无对白结果就绪时达到 100%')
        self.liveBar.hide()
        self.autoListen.setChecked(self.settings.value('speech/autoListen',False,type=bool))
        self.autoListen.toggled.connect(lambda on:self.settings.setValue('speech/autoListen',on))
        self.autoTranslate=QCheckBox('听写时同步本地翻译')
        self.pacedSpeech=QCheckBox('跟随播放 · 预读 30 秒')
        self.pacedSpeech.setToolTip('下次听写时生效。暂停后只处理当前播放位置之后 30 秒内的音频窗口。')
        l.addWidget(self.autoListen)
        l.addWidget(self.autoTranslate)
        l.addWidget(self.pacedSpeech)
        button(l,'从此处离线听写',self.listen)
        button(l,'停止字幕任务',self.cancelJob)
        self.serviceUsage=QLabel('在线服务未调用')
        self.serviceUsage.setWordWrap(True)
        self.serviceTest.connect(self.serviceUsage.setText)
        l.addWidget(self.serviceUsage)
        self.glossary=QLineEdit()
        self.glossary.setPlaceholderText('锁定术语 · 原词=译词，分号分隔')
        l.addWidget(self.glossary)
        self.lang=QLineEdit('简体中文')
        l.addWidget(self.lang)
        button(l,'选择本地 GGUF',self.selectGGUF)
        self.translationDevice=combo(l,['本地翻译 · 默认','本地翻译 · 优先 GPU','本地翻译 · 仅 CPU'])
        self.translationDevice.setToolTip('默认在 macOS 尝试 Metal，其他平台使用 CPU。优先 GPU 需要支持卸载的 llama.cpp，初始化失败回退 CPU。')
        self.qualityModel=assets.extra_path(assets.QUALITY,self.modelRoot)
        self.useQuality=QCheckBox('翻译 · Qwen 1.5B')
        self.useQuality.setToolTip('本地翻译使用 Qwen 1.5B，较慢')
        self.useQuality.toggled.connect(self.switchQuality)
        l.addWidget(self.useQuality)
        self.useQuality.setVisible(bool(self.qualityModel))
        self.loadRevisions()
        self.largeTranslation=QCheckBox('通用翻译 · Qwen2.5 7B')
        self.largeTranslation.setVisible(gm.installed([gm.LLM]))
        self.largeTranslation.toggled.connect(self.useQuality.setDisabled)
        self.largeTranslation.toggled.connect(self.switchGeneral)
        l.addWidget(self.largeTranslation)
        button(l,'本地翻译 · GGUF',lambda:self.translate(False))
        button(l,'连接翻译服务…',lambda:self.translate(True))
        self.mode=combo(l,['原文','译文','双语'],self.showSubs)
        self.mode.setCurrentIndex(2)
        def refresh(*_):
            if self.cues: self.subRefresh.start(120)
        def number(label,lo,hi,value):
            box=QSpinBox()
            box.setPrefix(label+'   ')
            box.setRange(lo,hi)
            box.setValue(value)
            box.valueChanged.connect(refresh)
            l.addWidget(box)
            return box
        self.subLayout=combo(l,['原上译下','译上原下','原文在顶 · 译文在底'])
        self.subSize=number('字号',10,100,44)
        self.sourceDelay=number('原文偏移 ms',-60000,60000,0)
        self.targetDelay=number('译文偏移 ms',-60000,60000,0)
        self.subGap=number('双语行距',0,80,0)
        self.subFont=QFontComboBox()
        self.subFont.setCurrentFont(self.font())
        self.subFont.currentFontChanged.connect(refresh)
        l.addWidget(self.subFont)
        self.subBox=QCheckBox('字幕背景')
        self.subBox.toggled.connect(refresh)
        l.addWidget(self.subBox)
        search=QLineEdit()
        self.searchBox=search
        search.setPlaceholderText('搜索字幕 · 双击修改译文')
        search.textChanged.connect(self.search)
        l.addWidget(search)
        self.subColor=combo(l,['白色字幕','浅黄字幕','浅绿字幕'])
        self.subOutline=combo(l,['描边 · 标准','描边 · 加粗','描边 · 关闭'])
        self.subPosition=combo(l,['下方','中间','上方'])
        for selector in (self.subLayout,self.subColor,self.subOutline,self.subPosition):
            selector.currentIndexChanged.connect(refresh)
        self.lines=QListWidget()
        self.lines.setMinimumHeight(140)
        self.lines.itemClicked.connect(lambda i:self.seek(self.cues[self.lines.row(i)].start/1000))
        self.lines.itemDoubleClicked.connect(self.edit)
        l.addWidget(self.lines)
        self.lineSlot=l.indexOf(self.lines)
        self.searchSlot=l.indexOf(search)
        button(l,'校正时间与原文',self.editCue)
        button(l,'保存本片字幕草稿 · 90 天',self.saveCues)
        button(l,'载入本片字幕草稿',self.loadCues)
        button(l,'导出当前字幕',self.exportSub)
        l=page('画面')
        self.videoTab=self.tabs.count()-1
        self.engine=combo(l,['高质量导出 · Real-ESRGAN','轻量兼容','实时播放 · ArtCNN'])
        self.engine.setToolTip('实时播放在 GPU 渲染时执行 2× 超分。高质量导出使用 Real-ESRGAN 和 RIFE。')
        self.engine.model().item(2).setEnabled(self.nativeGPU)
        self.generalReady=gm.installed(gm.VIDEO.values())
        self.engine.model().item(0).setEnabled(self.generalReady)
        self.clean=combo(l,['画面降噪 · 关','轻度','中度','强'])
        self.repair=combo(l,['去马赛克 · 关','逐帧检测与修复','查看检测区域','自动去马赛克 · 多区域跟踪','查看跟踪区域'])
        self.repair.setToolTip('自动检测方块区域，跟踪并估算补全。无法恢复被遮挡的真实细节。')
        self.exclude=None
        button(l,'设置修复排除区',self.excludeRegion)
        l.addWidget(QLabel('AI 推测补全，细节可能不真实'))
        self.sr=combo(l,['超分 · 关','自动超分 · 2×','强制 2×','强制 1.5×','强制 3×','强制 4×'])
        self.srModel=combo(l,['超分模型 · 通用','超分模型 · 实景实验版','超分模型 · 动画线稿实验版'])
        self.srModel.setToolTip('模型原生 2×。其他倍率先运行模型，再用双三次插值调整尺寸。')
        self.srApplied=('general',2)
        self.sourcePar=1
        self.srInfo=QLabel()
        self.srInfo.setWordWrap(True)
        self.srInfo.hide()
        l.addWidget(self.srInfo)
        self.motion=combo(l,['补帧 · 关','自动补帧','2×','48 fps','50 fps','60 fps','120 fps'])
        self.motionMode=combo(l,['补帧对齐 · 默认','补帧对齐 · 局部运动实验版'])
        self.motionMode.setToolTip('补帧时增加 CPU 双向块匹配以减少遮挡重影，较慢，适合预处理。')
        self.flowApplied=False
        self.engineInfo=QLabel()
        l.addWidget(self.engineInfo)
        self.engine.currentIndexChanged.connect(self.updateEngine)
        self.defaultEngine=2 if self.nativeGPU else (0 if self.generalReady and not (cc.ROOT/'sr.pt').exists() else 1)
        self.appliedGeneral=False
        self.engine.setCurrentIndex(self.defaultEngine)
        self.updateEngine()
        self.applyVideo=button(l,'应用增强',self.apply)
        for control in (self.engine,self.clean,self.repair,self.sr,self.srModel,self.motion,self.motionMode):
            control.activated.connect(lambda *_: self.applyVideo.setText('设置已更改 · 点击应用增强'))
        button(l,'分屏对比 · 再按退出',lambda:self.compare(.5))
        button(l,'恢复原片',self.original)
        button(l,'分段预处理 · 导出增强副本',self.exportVideo)
        button(l,'暂停导出 · 保留已完成段',self.cancelExport)
        button(l,'旋转 90°',lambda:setattr(self.mp,'video_rotate',((self.mp.video_rotate or 0)+90)%360))
        combo(l,['原比例','16:9','4:3'],lambda i:setattr(self.mp,'video_aspect_override',[-1,16/9,4/3][i]))
        button(l,'截图',self.shot)
        l.addStretch()
        l=page('声音')
        self.aid=combo(l,['音轨'],self.audioTrack)
        self.voice=combo(l,['人声降噪 · 关','轻度','中度','强'])
        button(l,'应用增强',self.apply)
        l.addStretch()
        l=page('性能')
        button(l,'快捷键设置…',lambda:ShortcutEditor(self).exec())
        self.policy=combo(l,['流畅优先','画质优先 · 预缓冲'])
        self.qualityRule=combo(l,['保留手动倍率和帧率','另保留自动超分','另保留自动补帧','另保留局部修复','另保留画面降噪','严格测试 · 不降档','允许手动档自动降档与恢复'])
        self.qualityRule.setToolTip('手动超分和补帧默认同时保留。画质优先只提示性能压力。')
        self.policy.currentIndexChanged.connect(lambda index:self.qualityRule.setVisible(index==0))
        self.qualityStatus=QLabel()
        self.qualityStatus.setWordWrap(True)
        l.addWidget(self.qualityStatus)
        self.buffer=QSpinBox()
        self.buffer.setRange(1,10)
        self.buffer.setSuffix(' 秒')
        self.buffer.setValue(3)
        l.addWidget(self.buffer)
        self.buffer.hide()
        self.policy.currentIndexChanged.connect(lambda index:self.buffer.setVisible(index==1))
        button(l,'应用增强',self.apply)
        self.stats=QLabel()
        self.stats.setWordWrap(True)
        l.addWidget(self.stats)
        self.vram=None
        self.outputFrames={}
        self.regionStats={}
        self.stageData={}
        self.stageUpdated=0
        self.stageLabel=QLabel('开启增强后显示耗时')
        self.stageLabel.setWordWrap(True)
        l.addWidget(self.stageLabel)
        self.extraLabel=QLabel()
        self.extraLabel.setWordWrap(True)
        self.extraLabel.hide()
        l.addWidget(self.extraLabel)
        button(l,'导出脱敏性能报告',self.savePerformance)
        self.registry=sdk.OfficialRegistry(BASE/'plugins',self.storage.parent/'official')
        self.packageRuns={}
        self.official=QListWidget()
        self.official.setMinimumHeight(155)
        l.addWidget(self.official)
        self.packageStatus=QLabel()
        self.packageStatus.setWordWrap(True)
        l.addWidget(self.packageStatus)
        for pair in ((('安装或升级官方包','install'),('恢复随附版','restore')),
                     (('回退官方包','rollback'),('卸载官方包','remove'))):
            row=QHBoxLayout()
            l.addLayout(row)
            for label,action in pair:
                button(row,label,lambda a=action:self.manageOfficial(a))
        self.loadOfficial()
        self.official.itemChanged.connect(self.pluginChanged)
        self.official.currentRowChanged.connect(self.packageInfo)
        self.safeMode='--safe-mode' in sys.argv
        self.approved=set()
        self.extensionStatus=QLabel('安全模式 · 禁用第三方插件' if self.safeMode else '代码扩展默认停用')
        self.extensionStatus.setWordWrap(True)
        l.addWidget(self.extensionStatus)
        self.extensionDevice=combo(l,['扩展 · 优先同设备','扩展 · 仅 CPU','扩展 · 必须 CUDA','扩展 · 必须 Metal'])
        self.plugins=QListWidget()
        self.plugins.itemChanged.connect(self.trustExtension)
        l.addWidget(self.plugins)
        button(l,'安装或升级插件',self.install)
        button(l,'对当前字幕执行扩展',self.layoutExtension)
        button(l,'卸载所选插件',self.uninstall)
        button(l,'回滚所选插件',self.rollback)
        button(l,'导入主题',self.addTheme)
        button(l,'复制并调整主题',self.editTheme)
        button(l,'导出当前主题',self.saveTheme)
        button(l,'恢复夜航',lambda:self.changeTheme(0))
        button(l,'应用增强',self.apply)
        self.reload()
        button(l,'模型管理 · 下载、导入与校验',lambda:ModelCenter(self).exec())
        self.private=QCheckBox('隐私模式 · 不记录进度')
        l.addWidget(self.private)
        self.keepTranslations=QCheckBox('将翻译缓存到本机')
        l.addWidget(self.keepTranslations)
        self.private.toggled.connect(self.changeCache)
        self.keepTranslations.toggled.connect(self.changeCache)
        button(l,'本地数据与隐私…',lambda:CacheEditor(self).exec())
        self.scope=combo(l,['仅此影片','同一目录','全局'])
        button(l,'保存增强设置',self.saveProfile)
        button(l,'清除草稿、翻译缓存与增强设置',self.clearLibrary)
        self.fields=['clean','sr','srModel','motion','motionMode','repair','voice','policy','language','mode','asrClean','translationDevice']
        self.fields.append('engine')
        l.addStretch()
        for label in self.tabs.findChildren(QLabel):
            label.setWordWrap(True)
        for box in self.tabs.findChildren(QComboBox):
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            box.setMinimumContentsLength(8)
        self.note=QLabel('本地播放   ·   增强默认关闭')
        self.note.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.note.setTextFormat(Qt.PlainText)
        self.workStatus=QLabel()
        self.workStatus.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.workStatus.setAlignment(Qt.AlignRight|Qt.AlignVCenter)
        status=QHBoxLayout()
        status.addWidget(self.note,3)
        status.addWidget(self.liveBar)
        status.addWidget(self.workStatus,2)
        main.addLayout(status)
        self.timeline=MediaTimeline(self)
        self.timeline.setRange(0,100000)
        self.preview=QLabel(self,Qt.ToolTip|Qt.FramelessWindowHint)
        self.preview.setAttribute(Qt.WA_ShowWithoutActivating)
        self.previewBusy=False
        self.previewTime=None
        self.timeline.sliderMoved.connect(self.previewSeek)
        self.timeline.sliderReleased.connect(self.finishSeek)
        main.addWidget(self.timeline)
        self.footer=QWidget()
        self.footer.setObjectName('transport')
        self.footer.setAttribute(Qt.WA_StyledBackground,True)
        bar=QHBoxLayout(self.footer)
        bar.setContentsMargins(0,0,0,0)
        main.addWidget(self.footer)
        self.lastCursor=QCursor.pos()
        self.lastInput=time.monotonic()
        self.previousButton=button(bar,'上一项',lambda:self.moveItem(-1))
        self.toggle=button(bar,'播放',self.pause)
        self.nextButton=button(bar,'下一项',lambda:self.moveItem(1))
        button(bar,'单帧',lambda:self.mp.command('frame-step'))
        self.time=QLabel('00:00 / 00:00')
        bar.addWidget(self.time)
        bar.addStretch()
        button(bar,'静音',lambda:self.mp.cycle('mute'))
        volume=QSlider(Qt.Horizontal)
        volume.setAccessibleName('音量')
        volume.setRange(0,100)
        volume.setValue(85)
        volume.setMaximumWidth(105)
        volume.valueChanged.connect(lambda v:setattr(self.mp,'volume',v))
        self.mp.volume=85
        bar.addWidget(volume)
        speed=combo(bar,['0.5×','1×','1.25×','1.5×','2×'],lambda i:setattr(self.mp,'speed',[.5,1,1.25,1.5,2][i]))
        speed.setCurrentIndex(1)
        speed.setAccessibleName('播放速度')
        self.theme.setAccessibleName('界面主题')
        self.pictureButton=QPushButton('画质')
        bar.addWidget(self.pictureButton)
        self.pictureMenu=QMenu(self)
        self.pictureButton.setMenu(self.pictureMenu)
        self.pictureMenu.aboutToShow.connect(self.populatePictureMenu)
        self.subtitleButton=QPushButton('字幕')
        bar.addWidget(self.subtitleButton)
        self.subtitleMenu=QMenu(self)
        self.subtitleButton.setMenu(self.subtitleMenu)
        self.subtitleMenu.aboutToShow.connect(self.populateSubtitleMenu)
        button(bar,'全屏',self.full)
        self.heldKey=None
        actions=dict(pause=self.pause,full=self.full,panel=self.panel,subs=lambda:self.showSubs(2),
                     back=lambda:self.seek(self.position-5),forward=lambda:self.seek(self.position+5),
                     louder=lambda:volume.setValue(volume.value()+5),quieter=lambda:volume.setValue(volume.value()-5),
                     compare=self.holdCompare,escape=self.escape)
        self.shortcuts={}
        for name,fn in actions.items():
            shortcut=QShortcut(self)
            shortcut.activated.connect(fn)
            shortcut.setAutoRepeat(name in ('back','forward','louder','quieter'))
            self.shortcuts[name]=shortcut
        for control in self.findChildren(QWidget):
            if isinstance(control,(QComboBox,QAbstractSpinBox,QLineEdit,QAbstractButton,QAbstractItemView)):
                control.installEventFilter(self)
        self.skin(self.theme.findText(self.settings.value('skinName','夜航')))
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(250)
        if not QStandardPaths.isTestModeEnabled():
            self.largeASR.setChecked(gm.installed(gm.ASR) and not self.tinyRevision)
            self.largeTranslation.setChecked(gm.installed([gm.LLM]) and not self.qwenRevision)
            if self.largeASR.isChecked() and (gm.ROOT/'ort').exists():
                self.asrDevice.setCurrentIndex(1)
        default='tiny' if self.tinyRevision or QStandardPaths.isTestModeEnabled() else 'auto'
        self.language.setCurrentText(self.settings.value('speech/source','自动识别'))
        self.chooseAsr(self.settings.value('speech/model',default),False)
        self.asrDevice.currentIndexChanged.connect(self.updateAutoAsr)
        for box in (self.largeASR,self.useTurbo):
            box.clicked.connect(self.panelAsrChanged)
        translation=self.settings.value('speech/translation','')
        if translation in self.translationOptions():
            self.chooseTranslation(translation)
        for box in (self.largeTranslation,self.useQuality):
            box.clicked.connect(lambda _:self.settings.remove('speech/translation'))
        self.language.currentTextChanged.connect(self.saveSourceLanguage)
        # Model selection can replace the status text during startup.
        defaults={name:key for name,(_,key) in DEFAULT_KEYS.items()}
        try:
            self.setKeys(json.loads(self.settings.value('controls/keys',json.dumps(defaults))),False)
        except (ValueError,TypeError):
            self.setKeys(defaults,False)
            self.note.setText('快捷键配置损坏，已使用默认按键')

    def updateEngine(self,*_):
        general=self.engine.currentIndex()==0
        native=self.engine.currentIndex()==2
        self.srModel.setVisible(not (general or native))
        self.motionMode.setVisible(not general and not (native and self.liveFlow))
        self.engineInfo.setVisible(general or native)
        motion='RIFE 4.25 Lite 光流' if self.liveFlow else '轻量补帧'
        self.engineInfo.setText(f'实时 2× · Vulkan / ArtCNN C4F16\n{motion} · 其他倍率及导出使用轻量模型。' if native else
                                'Real-ESRGAN ×2 · RIFE 4.25 Lite\n降噪 General x4v3 · 修复 LaMa\n适合分段导出，播放可能缓冲。')

    def switchGeneral(self,enabled):
        if enabled:
            self.cancelJob()
            self.gguf=gm.ROOT/gm.LLM
            self.note.setText('本地翻译 · Qwen2.5 7B')
        else:
            self.switchQuality(self.useQuality.isChecked())

    def setKeys(self,mapping,persist=True):
        keys=checked_keys(mapping)
        for name,key in keys.items():
            self.shortcuts[name].setKey(QKeySequence.fromString(key))
        if persist:
            self.settings.setValue('controls/keys',json.dumps(keys))
            self.settings.sync()

    def holdCompare(self):
        if self.comparison.isVisible(): return
        self.compare()
        if self.comparison.isVisible():
            self.heldKey=self.shortcuts['compare'].key()[0].key()
            QApplication.instance().installEventFilter(self)

    def eventFilter(self,obj,event):
        if self.heldKey is not None and (
            (event.type()==QEvent.KeyRelease and not event.isAutoRepeat() and event.key()==self.heldKey)
            or (obj is self and event.type()==QEvent.WindowDeactivate)):
            self.compare()
        if event.type()==QEvent.ShortcutOverride:
            key=event.key()
            if ((isinstance(obj,(QLineEdit,QAbstractSpinBox)) and key!=Qt.Key_Escape)
                or (isinstance(obj,(QAbstractButton,QComboBox)) and key==Qt.Key_Space)
                or (isinstance(obj,(QComboBox,QAbstractItemView)) and
                    key in (Qt.Key_Up,Qt.Key_Down,Qt.Key_Left,Qt.Key_Right))):
                event.accept()
                return True
        return super().eventFilter(obj,event)

    def themePath(self,i):
        if i>=3: return self.themeFiles[i-3]
        return BASE/'themes'/(self.theme.itemText(i)+'.json')
    def installTheme(self,name,data,pack=None):
        import re
        if not re.fullmatch(r'[\w -]{1,24}',name) or not name.strip() or self.theme.findText(name)>=0:
            raise ValueError('主题名称重复或不合法')
        encoded=pack.encode() if pack else json.dumps(sdk.validate_theme(data)).encode()
        self.themeFolder.mkdir(exist_ok=True,parents=True)
        dest=self.themeFolder/(name+('.cytheme' if pack else '.json'))
        with dest.open('xb') as out: out.write(encoded)
        self.themeFiles.append(dest)
        self.theme.addItem(name)
        self.changeTheme(self.theme.count()-1)
    def editTheme(self):
        try:
            original=theme_pack.load(self.themePath(self.activeTheme))
            data=original.data.copy()
            data['layout']=LAYOUTS[self.themeLayout]
            dialog=ThemeEditor(self,data)
            try:
                if dialog.exec():
                    revised=dialog.data()
                    pack=None
                    if original.icons:
                        pack=theme_pack.create(revised,original.license)
                        pack.icons=original.icons
                        if data['layout']==revised['layout']: pack.slots=original.slots
                    self.installTheme(dialog.name.text().strip(),revised,pack)
            finally: dialog.deleteLater()
        except (ValueError,OSError) as exc:
            self.note.setText('无法保存主题 · '+str(exc))
    def confirmTheme(self,name,pack):
        dialog=QDialog(self)
        dialog.setWindowTitle('预览主题 · '+name)
        layout=QVBoxLayout(dialog)
        image=QLabel()
        rgb=pack.image[len(theme_pack.HEADER):]
        image.setPixmap(QPixmap.fromImage(QImage(rgb,320,180,960,QImage.Format_RGB888)))
        layout.addWidget(image,0,Qt.AlignCenter)
        row=QHBoxLayout()
        layout.addLayout(row)
        for forward,icon in enumerate(pack.icons):
            label=QLabel()
            label.setStyleSheet('background:'+pack.data['colors'][1])
            label.setAlignment(Qt.AlignCenter)
            label.setPixmap(skip_icon(forward,pack.data['colors'][2],icon).pixmap(32,32))
            row.addWidget(label)
        layout.addWidget(QLabel('许可证'))
        notice=QPlainTextEdit()
        notice.setReadOnly(True)
        notice.setPlainText(pack.license)
        layout.addWidget(notice)
        buttons=QDialogButtonBox(QDialogButtonBox.Cancel)
        buttons.addButton('安装并应用',QDialogButtonBox.AcceptRole)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        try: return dialog.exec()==QDialog.Accepted
        finally: dialog.deleteLater()
    def addTheme(self):
        f,_=QFileDialog.getOpenFileName(self,'导入主题','','主题包或配置 (*.cytheme *.json)')
        if not f: return
        try:
            p=Path(f)
            pack=theme_pack.load(p)
            if pack.icons and not self.confirmTheme(p.stem,pack): return
            self.installTheme(p.stem,pack.data,pack if pack.icons else None)
        except Exception: self.note.setText('主题重名或格式错误，未安装')
    def saveTheme(self):
        f,kind=QFileDialog.getSaveFileName(self,'导出主题','theme','主题包 (*.cytheme);;JSON (*.json)')
        if not f: return
        try:
            source=self.themePath(self.theme.currentIndex())
            pack=theme_pack.load(source)
            data=pack.data
            data['layout']=LAYOUTS[self.themeLayout]
            if not Path(f).suffix: f+='.json' if kind.startswith('JSON') else '.cytheme'
            if f.lower().endswith('.cytheme'):
                if not pack.icons:
                    notice,ok=QInputDialog.getMultiLineText(self,'主题许可证','请填写授权或使用范围','仅供个人使用')
                    if not ok: return
                    pack=theme_pack.create(data,notice)
                raw=pack.encode()
            elif f.lower().endswith('.json'): raw=json.dumps(data).encode()
            else: raise ValueError('未知格式')
            with open(f,'xb') as out: out.write(raw)
        except Exception: self.note.setText('导出失败，请使用新文件名')
    def changeTheme(self,i):
        self.lastTheme=self.activeTheme
        self.skin(i)
        self.undoTheme.show()
        self.undoTimer.start(15000)
    def restoreTheme(self):
        self.skin(self.lastTheme)
        self.undoTheme.hide()
    def skin(self,i):
        if i<0 or i>=self.theme.count(): i=0
        try:
            pack=theme_pack.load(self.themePath(i))
            data=pack.data
            bg,panel,fg,accent=data['colors']
            r,pad=data['radius'],data['padding']
            layoutIndex=i if i<3 else LAYOUTS.index(data.get('layout','cinema'))
        except Exception:
            i=layoutIndex=0
            pack=None
            bg,panel,fg,accent,r,pad='#0B1018','#172230','#F3F7FA','#69E3C0',12,9
            self.note.setText('主题损坏或对比度不足，已恢复夜航')
        self.activeTheme=i
        self.theme.setCurrentIndex(i)
        self.settings.setValue('skinName',self.theme.currentText())
        i=self.themeLayout=layoutIndex
        slots=pack.slots if pack else {}
        self.header.layout().setSpacing(slots.get('title',theme_pack.PRESETS[LAYOUTS[i]][0]))
        self.popupOffset=slots.get('popup',24)
        self.queueLimit=slots.get('playlist',[195,245,170][i])
        layout=self.transcriptLayout
        for control in (self.searchBox,self.lines): layout.removeWidget(control)
        layout.insertWidget(0 if i==1 else self.searchSlot,self.searchBox)
        layout.insertWidget(1 if i==1 else self.lineSlot,self.lines)
        self.lines.setWordWrap(i==1)
        self.lines.setMinimumHeight(215 if i==1 else 140)
        self.lines.setSpacing(slots.get('subtitles',5 if i==1 else 1))
        self.lines.setTextElideMode(Qt.ElideNone if i==1 else Qt.ElideRight)
        self.lines.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff if i==1 else Qt.ScrollBarAsNeeded)
        self.timeline.setFixedHeight(slots.get('timeline',[20,18,30][i]))
        self.timeline.accent=QColor(accent)
        self.timeline.setToolTip('上层 · 字幕段   下层 · 已缓存增强片段' if i==2 else '拖动定位')
        for control,name,forward in [(self.previousButton,'上一项',False),(self.nextButton,'下一项',True)]:
            control.setAccessibleName(name)
            control.setToolTip(name)
            icon=pack.icons[forward] if pack and pack.icons else None
            control.setText('' if icon or i==0 else name)
            control.setIcon(skip_icon(forward,fg,icon) if icon or i==0 else QIcon())
        self.workStatus.setVisible(i==2)
        self.footer.layout().setContentsMargins(*[(10,5,10,5),(0,3,0,3),(0,0,0,0)][i])
        self.footer.layout().setSpacing(slots.get('controls',[6,8,4][i]))
        self.footer.setMaximumWidth(960 if i==0 else 16777215)
        self.layout().setAlignment(self.footer,Qt.AlignHCenter if i==0 else Qt.Alignment())
        barStyle=[f'background:{panel};border-radius:20px;',
                  'background:#FFFFFF;border-top:1px solid #D9DAD5;','background:transparent;'][i]
        if self.activeTheme>=3: barStyle=f'background:{panel};border-radius:{r}px;'
        self.fitQueue()
        self.tabs.setFixedWidth(slots.get('panel',[350,380,336][i]))
        self.setStyleSheet(f"""
            QWidget {{background:{bg};color:{fg};font-size:14px;font-family:'Microsoft YaHei UI','PingFang SC','Noto Sans CJK SC',sans-serif;}}
            QWidget#transport {{{barStyle}}}
            QWidget#transport QLabel {{background:transparent}}
            QMenu {{background:{panel};padding:5px;border:1px solid {bg}}}
            QMenu::item {{padding:7px 24px}}
            QMenu::item:selected {{background:{bg};color:{accent}}}
            QMenu::item:disabled {{color:#80{QColor(fg).name()[1:]}}}
            QMenu::separator {{height:1px;background:{bg};margin:4px}}
            QPushButton,QComboBox,QLineEdit,QSpinBox,QListWidget,QTabBar::tab {{
                background:{panel};border:1px solid transparent;border-radius:{r}px;padding:{pad}px;}}
            QPushButton:hover,QPushButton:focus,QTabBar::tab:selected {{border:1px solid {accent};color:{accent}}}
            QLineEdit:focus,QComboBox:focus,QSpinBox:focus,QListWidget:focus,QCheckBox:focus,QSlider:focus {{border:1px solid {accent}}}
            QSlider::groove:horizontal {{background:{panel};height:{[3,5,4][i]}px}}
            QSlider::sub-page:horizontal {{background:{accent}}}
            QSlider::handle:horizontal {{background:{accent};width:13px;border-radius:6px;margin:-4px 0}}
            QScrollArea,QTabWidget::pane {{border:none}}
            QScrollBar:vertical {{background:{bg};width:11px}}
            QScrollBar::handle:vertical {{background:{accent};min-height:22px;border-radius:4px}}
            QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{height:0}}
            QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {{background:none}}
            QCheckBox::indicator {{width:13px;height:13px;border:1px solid {fg};border-radius:3px}}
            QCheckBox::indicator:checked {{background:{accent};border:2px solid {bg};outline:1px solid {accent}}}
            QListWidget::item:selected {{background:{accent};color:{bg}}}
        """)
        self.toggle.setStyleSheet(f'background:{accent};color:{bg};font-weight:bold')
        self.time.setStyleSheet('font:14px Consolas')
    def fitQueue(self):
        limit=self.queueLimit
        self.queue.setMaximumWidth(min(limit,138) if self.width()<960 and not self.tabs.isHidden() else limit)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'themeLayout'): self.fitQueue()
    def panel(self):
        self.tabs.setVisible(self.tabs.isHidden())
        self.fitQueue()
    def compare(self,split=1):
        if self.comparison.isVisible():
            if self.heldKey is not None:
                QApplication.instance().removeEventFilter(self)
                self.heldKey=None
            self.comparison.hide()
            self.mp.pause=self.wasPaused
        elif self.path and self.mp.time_pos is not None:
            self.wasPaused=self.mp.pause
            self.mp.pause=True
            try:
                img,delta=nearest(self.path,self.offset+self.mp.time_pos)
                self.comparison.begin(self,img,delta,split)
            except Exception as e:
                self.mp.pause=self.wasPaused
                self.note.setText('无法对比 '+str(e))
    def pause(self):
        self.liveWait=None
        self.mp.pause=not self.mp.pause
    def full(self): self.showNormal() if self.isFullScreen() else self.showFullScreen()
    def escape(self):
        if self.comparison.isVisible(): self.compare()
        elif self.tabs.isVisible(): self.tabs.hide()
        elif self.isFullScreen(): self.showNormal()
    def choose(self):
        paths,_=QFileDialog.getOpenFileNames(self,'打开影片')
        self.add(paths)
    def showMedia(self):
        if self.mediaDialog is None:
            from media_ui import MediaDialog
            self.mediaDialog=MediaDialog(self)
        self.mediaDialog.showNormal()
        self.mediaDialog.raise_()
        self.mediaDialog.activateWindow()

    def add(self,paths):
        items=[]
        for p in paths:
            if Path(p).is_dir():
                from media_library import EXT
                items.extend(str(f) for f in sorted(Path(p).iterdir()) if f.is_file() and f.suffix.lower() in EXT)
            elif Path(p).is_file(): items.append(str(Path(p).resolve()))
        if items:
            self.queue.setCurrentRow(-1)
            n=self.queue.count()
            for path in items:
                entry=QListWidgetItem(Path(path).name)
                entry.setData(Qt.UserRole,path)
                entry.setToolTip(path)
                self.queue.addItem(entry)
            self.queue.setCurrentRow(n)
            self.open(items[0])
    def dragEnterEvent(self,e):
        if e.mimeData().hasUrls(): e.acceptProposedAction()
    def dropEvent(self,e): self.add([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])
    def moveItem(self,d):
        i=self.queue.currentRow()+d
        if 0<=i<self.queue.count():
            self.queue.setCurrentRow(i)
            self.open(self.queue.item(i).data(Qt.UserRole))
    def legacyHistory(self):
        import re
        return [k for k in self.settings.childKeys() if re.fullmatch('[a-f0-9]{64}',k)]

    def resumePosition(self):
        if self.skipHistory or self.private.isChecked(): return 0
        if self.settings.contains(self.key):
            try: value=float(self.settings.value(self.key))
            except (TypeError,ValueError): value=0
            self.store.save_progress(self.key,value if 0<value<1e10 else 0)
            self.settings.remove(self.key)
            self.settings.sync()
        return self.store.progress(self.key)

    def remember(self):
        if self.path and not self.private.isChecked() and not self.skipHistory:
            self.store.save_progress(self.key,self.position if self.position<self.duration-2 else 0)
    def open(self,path):
        import hashlib
        self.remember()
        self.skipHistory=self.private.isChecked()
        self.autoDisplay.reset()
        self.adaptive.configure({})
        self.qualityStatus.clear()
        self.exclude=None
        self.welcome.hide()
        self.screen.timings.samples.clear()
        self.extraLabel.hide()
        self.nextMetrics=0
        self.path=path
        self.lastInput=time.monotonic()
        self.key=hashlib.sha256(path.encode()).hexdigest()
        self.title.setText(Path(path).name)
        defaults={} if self.private.isChecked() else self.store.get_profile(path)
        for k in self.fields:
            field=getattr(self,k)
            fallback={'mode':2,'engine':self.defaultEngine,'translationDevice':int(self.largeTranslation.isChecked())}
            index=defaults.get(k,fallback.get(k,0))
            if k=='engine' and (index==0 and not self.generalReady or index==2 and not self.nativeGPU):
                index=self.defaultEngine
            field.setCurrentIndex(index)
        self.applyVideo.setText('应用增强')
        self.cancelJob()
        self.clear()
        self.duration=self.position=0
        self.aid.clear()
        self.sid.clear()
        self.mp.pause=False
        self.play(self.resumePosition(),{})


    def stopWorker(self,retain=False):
        self.epoch+=1
        self.vram=None
        self.outputFrames={}
        self.regionStats={}
        self.stageData={}
        self.stageUpdated=0
        self.stageLabel.setText('开启增强后显示耗时')
        self.warming=False
        if self.process and not retain:
            old,self.process=self.process,None
            if old.poll() is None: old.kill()
            old.wait()
        if self.stream:
            self.stream.unregister()
            self.stream=None

    def canSave(self):
        if self.private.isChecked():
            self.note.setText('隐私模式下停用本地草稿和配置')
            return False
        return bool(self.path)
    def saveProfile(self):
        if self.canSave():
            self.store.set_profile(self.path,self.scope.currentIndex(),{k:getattr(self,k).currentIndex() for k in self.fields})
            self.note.setText('已保存，下次打开后点应用增强生效')
    def clearLibrary(self):
        if QMessageBox.question(self,'清除数据','清除所有字幕草稿、翻译缓存和增强设置？')==QMessageBox.Yes:
            self.translationPlan=None
            self.store.clear()
            self.note.setText('草稿和增强设置已清除')
    def saveCues(self):
        if self.canSave() and self.cues:
            self.store.save(self.path,self.aid.currentIndex(),self.cues,self.trans,self.locked)
            self.note.setText('已保存当前音轨的字幕草稿')
    def loadCues(self):
        if self.canSave():
            rows,translations,locked=self.store.load(self.path,self.aid.currentIndex(),with_locks=True)
            if not rows:
                self.note.setText('此音轨无草稿')
                return
            self.cancelJob()
            self.clear()
            self.trans=translations
            self.locked=locked
            for start,end,text in rows:
                self.cues.append(sub.SSAEvent(start=start,end=end,text=text))
            self.showSubs()
    def editCue(self):
        i=self.lines.currentRow()
        if i<0: return
        cue=self.cues[i]
        start,ok=QInputDialog.getInt(self,'校正','开始毫秒',cue.start,0,2147483646)
        if not ok: return
        end,ok=QInputDialog.getInt(self,'校正','结束毫秒',max(cue.end,start+1),start+1,2147483647)
        if not ok: return
        text,ok=QInputDialog.getMultiLineText(self,'校正','原文',cue.plaintext)
        if ok and text.strip():
            self.cancelJob()
            if text!=cue.plaintext:
                self.trans.pop(i,None)
                self.locked.discard(i)
            cue.start,cue.end,cue.plaintext=start,end,text
            self.showSubs()
    def selectRevision(self,name,enabled):
        if name not in (assets.TINY_OLD,assets.QWEN_OLD): raise ValueError('未知模型版本')
        key='models/tinyRevision' if name==assets.TINY_OLD else 'models/qwenRevision'
        self.settings.setValue(key,name if enabled else '')
        self.settings.sync()
        if name==assets.TINY_OLD:
            self.chooseAsr('tiny')
        else:
            self.settings.remove('speech/translation')
            self.largeTranslation.setChecked(False)
            self.useQuality.setChecked(False)
            self.gguf=cc.ROOT/'qwen.gguf'
        self.loadRevisions()

    def loadRevisions(self):
        old=self.qwenRevision
        for key,name,attr in [('models/tinyRevision',assets.TINY_OLD,'tinyRevision'),
                              ('models/qwenRevision',assets.QWEN_OLD,'qwenRevision')]:
            path=None
            if self.settings.value(key,'')==name:
                path=assets.extra_path(name,self.modelRoot)
                if not path: self.settings.remove(key)
            setattr(self,attr,path)
        if self.gguf in (old,cc.ROOT/'qwen.gguf'):
            self.gguf=self.qwenRevision or cc.ROOT/'qwen.gguf'

    def refreshModels(self):
        self.loadRevisions()
        for name,attribute,control in [('turbo','turboModel',self.useTurbo),
                                       (assets.QUALITY,'qualityModel',self.useQuality)]:
            path=assets.extra_path(name,self.modelRoot)
            if path!=getattr(self,attribute):
                control.setChecked(False)
                setattr(self,attribute,path)
            control.setVisible(bool(path))
        if hasattr(self,'autoAsr'):
            self.updateAutoAsr()

    def loadOfficial(self,row=0):
        self.official.blockSignals(True)
        self.official.clear()
        self.profiles={}
        for pid,(name,nodes,*_) in sdk.CATALOG.items():
            error=''
            try: d,previous=self.registry.state(pid)
            except (OSError,ValueError) as exc:
                d=previous=None
                error=str(exc)
            text=f"v{d['version']}" if d else ('校验失败' if error else '未安装')
            item=QListWidgetItem(f'{pid.upper()}  {name}  ·  {text}',self.official)
            item.setData(Qt.UserRole,d or dict(id=pid,nodes=[]))
            item.setToolTip(error or (f"可回退至 v{previous['version']}" if previous else text))
            if d:
                self.profiles[pid]=d['settings']
                item.setCheckState(Qt.Checked if int(self.settings.value(pid,1)) else Qt.Unchecked)
            else:
                item.setFlags(item.flags() & ~Qt.ItemIsUserCheckable)
        self.official.setCurrentRow(row)
        self.official.blockSignals(False)
        self.packageInfo()

    def packageInfo(self,*_):
        item=self.official.currentItem()
        if not item: return
        data=item.data(Qt.UserRole)
        pid=data['id']
        if not data['nodes']:
            self.packageStatus.setText(item.toolTip()+' · 可安装或恢复随附版')
            return
        device='待运行'
        if item.checkState()!=Qt.Checked: device='已禁用'
        elif pid in self.packageRuns: device='最近运行 · '+self.packageRuns[pid]
        elif pid=='p1': device='听写配置 · '+('CUDA' if self.asrDevice.currentIndex() else 'CPU')
        elif pid=='p2': device='本地 llama.cpp 或在线服务'
        elif pid=='p3': device='CPU 排版'
        self.packageStatus.setText(f"{item.toolTip()} · {device}")

    def manageOfficial(self,action):
        item=self.official.currentItem()
        if not item: return
        pid=item.data(Qt.UserRole)['id']
        path=None
        if action=='install':
            path,_=QFileDialog.getOpenFileName(self,'选择 '+pid.upper()+' 官方包','','澄映官方包 (*.json)')
            if not path: return
        if action in ('remove','restore') and QMessageBox.question(self,'确认更改',
                f"{item.text()} 将{'卸载' if action=='remove' else '恢复随附版本'}，清除该包的升级和回退记录。模型文件保留。")!=QMessageBox.Yes:
            return
        try: self.registry.change(pid,action,path)
        except (ValueError,OSError) as exc:
            self.packageStatus.setText(f'{pid.upper()} · {exc}')
            return
        self.packageRuns.pop(pid,None)
        self.loadOfficial(self.official.currentRow())
        self.pluginChanged(self.official.currentItem())

    def profile(self,pid,key,default):
        return self.profiles.get(pid,{}).get(key,default)

    def enabled(self,node):
        for i in range(self.official.count()):
            item=self.official.item(i)
            if node in item.data(Qt.UserRole)['nodes']:
                return item.checkState()==Qt.Checked
        return False
    def pluginChanged(self,item):
        data=item.data(Qt.UserRole)
        if data['nodes']:
            self.settings.setValue(data['id'],int(item.checkState()==Qt.Checked))
        self.packageInfo()
        self.cancelJob()
        if self.cues: self.showSubs()
        if self.path and (self.active or self.shaderOn or self.autoDisplay.sr or self.autoDisplay.motion): self.apply()
    def excludeRegion(self):
        value,ok=QInputDialog.getText(self,'排除区','左、上、右、下边界百分比（空格分隔），留空清除',text='0 80 100 100')
        if not ok: return
        if not value.strip():
            self.exclude=None
            self.note.setText('已清除排除区')
            return
        try:
            a,b,c,d=[float(v)/100 for v in value.split()]
            if not (0<=a<c<=1 and 0<=b<d<=1): raise ValueError()
            self.exclude=(a,b,c,d)
            self.note.setText('已设置修复排除区 · 应用增强后生效')
        except ValueError: self.note.setText('请输入四个有效百分比')
    def displayScale(self):
        return display_scale(self.w,self.h,self.sourcePar,self.screen.width(),
                             self.screen.height(),self.screen.devicePixelRatioF())

    def srChoice(self):
        if self.engine.currentIndex()!=1: return 'general',SR_SCALES[self.sr.currentIndex()]
        return tuple(SR_MODELS)[self.srModel.currentIndex()],SR_SCALES[self.sr.currentIndex()]

    def options(self):
        fps=self.sourcefps or 24
        rate=[0,min(120,round(self.screen.screen().refreshRate()/self.mp.speed)),2,48,50,60,120][self.motion.currentIndex()]
        if rate!=2 and rate<=fps: rate=0
        scale=self.displayScale()
        sr=self.sr.currentIndex()
        opts=dict(sr=sr>=2 or (sr==1 and scale>1.25),motion=rate,
            clean=self.clean.currentIndex()/3,voice=self.voice.currentIndex()/3,
            repair=self.repair.currentIndex()>0,mask=self.repair.currentIndex() in (2,4),
            plugins=[self.plugins.item(i).data(Qt.UserRole) for i in range(self.plugins.count())
                     if self.plugins.item(i).checkState()==Qt.Checked])

        opts['plugins']=[d for d in opts['plugins'] if 'op' in d]
        opts['extensions']=self.selectedExtensions('video.transform')
        for key in ('clean','voice','repair','sr','motion'):
            if not self.enabled(key): opts[key]=0
        if self.engine.currentIndex()==1 and any(opts[k] for k in gm.VIDEO) and not (cc.ROOT/'sr.pt').is_file():
            raise ValueError('缺少轻量模型，请在模型管理查看下载链接并配置高质量引擎')
        if not opts['repair']: opts['mask']=False
        elif self.exclude: opts['exclude']=self.exclude
        if opts['repair'] and self.repair.currentIndex()>=3: opts['_track']=True
        gain=self.profile('p4','strength',1)
        for key in ('clean','voice'): opts[key]*=gain
        return self.videoProfiles(opts,self.srChoice(),self.motionMode.currentIndex()==1)

    def videoProfiles(self,opts,choice=None,flow=None):
        general=self.appliedGeneral if choice is None else self.engine.currentIndex()==0
        if general and any(opts.get(k) for k in gm.VIDEO): opts['_general']=True
        else: opts.pop('_general',None)
        if not opts.get('repair'): opts.pop('_track',None)
        if not opts.get('_general') and opts.get('motion') and (self.flowApplied if flow is None else flow):
            opts['_flow']=True
        else: opts.pop('_flow',None)
        if opts.get('sr'):
            opts['_sr_model'],opts['_sr_scale']=choice or self.srApplied
        else:
            opts.pop('_sr_model',None)
            opts.pop('_sr_scale',None)
        for pid,node,param in [('p5','repair','threshold'),('p6','sr','detail'),('p7','motion','cut')]:
            if opts.get(node): opts['_'+param]=self.profiles[pid][param]
            else: opts.pop('_'+param,None)
        return opts

    def original(self):
        self.autoDisplay.reset()
        self.adaptive.configure({})
        self.qualityStatus.clear()
        if self.path: self.play(self.position,{})
    def preserveOriginal(self):
        if self.active or self.mp.path!=self.path: return False
        for info in (self.mp.video_dec_params,self.mp.video_params):
            if info and preserve_source(info.get('pixelformat'),info.get('gamma')):
                self.autoDisplay.reset()
                self.adaptive.configure({})
                self.qualityStatus.clear()
                self.note.setText('HDR 或高位深视频 · 保留原片，已跳过 8 位增强')
                return True
        return False
    def apply(self):
        if self.path and hasattr(self,'w'):
            self.autoDisplay.configure(self.sr.currentIndex()==1 and self.enabled('sr'),
                                       self.motion.currentIndex()==1 and self.enabled('motion'))
            try: o=self.options()
            except ValueError as exc:
                self.extensionStatus.setText(str(exc))
                self.note.setText(str(exc))
                return
            rule=self.qualityRule.currentIndex()
            mode='strict' if rule==5 else 'advise' if self.policy.currentIndex()==1 else 'auto'
            self.appliedGeneral=self.engine.currentIndex()==0
            self.appliedNative=self.engine.currentIndex()==2
            lock=AdaptiveQuality.ORDER[rule-1] if 1<=rule<=4 else None
            self.srApplied=self.srChoice()
            self.flowApplied=self.motionMode.currentIndex()==1
            if self.autoDisplay.sr and not self.active.get('sr'):
                # Require the same stable half-second on initial activation as on resize.
                o['sr']=False
                self.videoProfiles(o)
            manual={name for name,box in (('sr',self.sr),('motion',self.motion))
                    if box.currentIndex()>=2 and rule!=6}
            if self.repair.currentIndex()==3 and rule!=6:
                manual.add('repair')
            self.adaptive.configure(o,mode,lock,manual=manual)
            self.applyVideo.setText('应用增强')
            self.qualityStatus.clear()
            self.play(self.position,o if any(o.values()) else {})

    def adjustQuality(self,options,reason):
        labels={'sr':'超分','motion':'补帧','repair':'局部修复','clean':'画面降噪'}
        suspended='、'.join(labels[node] for node in self.adaptive.suspended)
        if not options:
            self.original()
            self.qualityStatus.setText(reason+' · 已恢复原片，可重新应用增强')
            return
        self.play(self.position,self.videoProfiles(options))
        if options.get('_tile'): reason+=' · 缩小分块'
        self.qualityStatus.setText(reason+(' · 暂停'+suspended if suspended else '' if options.get('_tile') else ' · 已恢复所选功能'))

    def play(self,pos,o,*,reuse=False):
        if o and self.preserveOriginal(): return
        native=bool(self.appliedNative and o.get('sr') and o.get('_sr_scale',2)==2 and not o.get('mask'))
        changed=native!=self.shaderOn
        if changed:
            if native: self.mp.command('change-list','glsl-shaders','append',str(self.rtShader))
            else: self.mp.command('change-list','glsl-shaders','clr','')
            self.shaderOn=native
        if native and not any(o.get(k) for k in ('motion','clean','voice','repair','plugins','extensions')):
            o={}
        if ((changed or native) and not o and self.duration and not self.active
                and not self.pending and self.mp.path==self.path):
            self.srInfo.setVisible(native)
            self.srInfo.setText('ArtCNN C4F16 · 实时 2×')
            self.note.setText('GPU 实时超分 · ArtCNN 2×' if native else '原片播放')
            return
        self.adaptive.reset_samples()
        if self.comparison.isVisible(): self.compare()
        warm=bool(o and not getattr(self,'active',{}) and self.mp.path==self.path)
        reuse=bool(reuse and self.process and self.process.poll() is None and
                   getattr(self.process,'packets',None) and not warm)
        self.stopWorker(retain=reuse)
        self.subRefresh.stop()
        self.subRetries=0
        self.warming=warm
        self.requestedStart=pos
        self.active=o
        self.srInfo.setVisible(bool(o.get('sr') or native))
        if native: self.srInfo.setText('ArtCNN C4F16 · 实时 2×')
        elif o.get('sr'):
            name={'general':'通用','scene':'实景','line':'动画线稿'}[o.get('_sr_model','general')]
            scale=o.get('_sr_scale',2)
            self.srInfo.setText(name+' · AI 2×'+(f' → 双三次缩放至 {scale}×' if scale!=2 else ''))
        self.offset=pos if o and not warm else 0
        self.position=pos
        self.pending=not warm
        self.timeline.cached=[]
        if not warm: self.subid=None
        self.device='原片'
        if o:
            args=dict(warm=warm,path=self.path,o=dict(o,_epoch=self.epoch,_telemetry=True,_monitor_memory=self.adaptive.mode!='strict',
                      _seek_cache=self.policy.currentIndex()==1),start=pos,track=max(self.aid.currentIndex(),0))
            if native:
                # The renderer consumes original-size frames, including intermediate frames.
                for key in ('sr','_sr_model','_sr_scale','_detail'): args['o'].pop(key,None)
            if self.appliedNative and self.liveFlow and o.get('motion'):
                args['o'].pop('_flow',None)
                args['o']['_live_flow']=True
            epoch=self.epoch
            self.nodeCounts={}
            self.pipeDrained=None
            if reuse:
                p=self.process
                p.packets.reset(epoch)
                try:
                    p.stdin.write(json.dumps([epoch,pos]).encode()+b'\n')
                    p.stdin.flush()
                except OSError:
                    return self.play(pos,o)
            else:
                args['session']=not o.get('extensions')
                p=launch(WORKER,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                self.process=p
                p.packets=EpochPipe(p,epoch) if args['session'] else None
                p.stdin.write(json.dumps(args).encode()+b'\n')
                p.stdin.flush()
                if not warm and not p.packets: p.stdin.close()
                def watch(epoch):
                    oom=False
                    for line in p.stderr:
                        if b'cuda out of memory' in line.lower() or b'torch.OutOfMemoryError' in line:
                            oom=True
                        if line.startswith(b'EPOCH '):
                            epoch=int(line.split()[1])
                            continue
                        if line.strip()==b'READY':
                            self.eventResult.emit(epoch,'ready',None)
                        if line.startswith(b'MUXED ') and len(line)<8192 and epoch==self.epoch:
                            try: self.muxTrace.emit(epoch,json.loads(line[6:]))
                            except ValueError: pass
                            continue
                        if line.startswith(b'VRAM ') and len(line)<64:
                            try:
                                free,total=map(int,line.split()[1:])
                            except ValueError:
                                continue
                            if 0<=free<=total and total>0:
                                self.eventResult.emit(epoch,'vram',(free,total))
                        if line.startswith(b'REGIONS ') and len(line)<256 and epoch==self.epoch:
                            try: self.eventResult.emit(epoch,'regions',region_data(json.loads(line[8:])))
                            except ValueError: pass
                            continue
                        if line.startswith(b'FRAMES ') and len(line)<256 and epoch==self.epoch:
                            try: self.eventResult.emit(epoch,'frames',frame_data(json.loads(line[7:])))
                            except ValueError: pass
                            continue
                        if line.startswith(b'PERF ') and len(line)<4096 and epoch==self.epoch:
                            try:
                                self.eventResult.emit(epoch,'performance',stage_data(json.loads(line[5:])))
                            except (ValueError,TypeError):
                                pass
                        if line.startswith(b'EXT ') and len(line)<1024 and epoch==self.epoch:
                            try:
                                info=json.loads(line[4:])
                                self.eventResult.emit(epoch,'ext',str(info['id'])+' · '+str(info['status']))
                            except (ValueError,TypeError,KeyError): pass
                        if line.startswith(b'{') and epoch==self.epoch:
                            try:
                                counts=json.loads(line)
                                if isinstance(counts,dict) and all(type(v)==int for v in counts.values()):
                                    self.nodeCounts=counts
                            except ValueError:
                                pass
                        if line.strip() in [b'cuda',b'cpu',b'mps'] and epoch==self.epoch:
                            self.device=line.decode().strip()
                    if p.wait() and p is self.process:
                        epoch=self.epoch
                        self.eventResult.emit(epoch,'oom' if oom else 'fallback','增强失败，已回退原片。请检查模型、显存和片源格式')
                threading.Thread(target=watch,args=(epoch,),daemon=True).start()
            @self.mp.python_stream()
            def frames():
                if p.packets:
                    yield from p.packets.frames(epoch)
                else:
                    while epoch==self.epoch:
                        b=p.stdout.read1(65536)
                        if not b: break
                        yield b
                if epoch==self.epoch: self.pipeDrained=time.monotonic()
            self.stream=frames
            self.note.setText('正在准备增强…')
            if warm:
                self.expected=self.path
                self.note.setText('正在加载推理环境 · 原片可继续播放')
                return
            self.startStream()
        else:
            self.mp.cache='no'
            self.mp.demuxer_seekable_cache='auto'
            self.mp.demuxer_readahead_secs=1
            self.note.setText('正在打开原片…')
            self.triedLavf=False
            self.mp.loadfile(self.path,start=str(pos))
            self.openedAt=time.monotonic()
        self.expected=self.stream.stream_uri if o else self.path

    def startStream(self):
        self.subRefresh.stop()
        self.subRetries=0
        self.pending=True
        self.subid=None
        self.expected=self.stream.stream_uri
        buffered=self.policy.currentIndex()==1
        self.mp.cache='yes' if buffered else 'no'
        self.mp.demuxer_seekable_cache='yes' if buffered else 'auto'
        self.mp.cache_pause_initial=buffered
        self.mp.cache_pause_wait=self.buffer.value()
        # Leave space for the demuxer to cross the playback threshold even
        # when the next audio packet straddles the requested duration.
        self.mp.demuxer_readahead_secs=self.buffer.value()+2 if buffered else 1
        self.mp.loadfile(self.expected)

    def bufferReady(self):
        if not self.path: return False
        return buffer_ready(self.mp,self.expected,self.buffer.value(),self.pipeDrained,
                            pending=self.pending,warming=self.warming)

    def seek(self,pos):
        if not self.path: return
        self.adaptive.reset_samples()
        pos=max(0,min(self.duration,pos))
        if self.speech and self.pacedJob and self.aid.count():
            self.position=pos
            self.listen(reposition=True)
        if self.active and not self.warming:
            # The live Matroska pipe cannot seek beyond retained packets.
            if not self.pending and self.mp.path==self.expected and self.mp.time_pos is not None:
                target=pos-self.offset
                ranges=(self.mp.demuxer_cache_state or {}).get('seekable-ranges',[])
                if any(r.get('start',float('inf'))<=target<r.get('end',0) for r in ranges):
                    try:
                        self.mp.seek(target,'absolute+exact')
                        return
                    except (ValueError,RuntimeError,SystemError):
                        pass
            self.play(pos,self.active,reuse=True)
        elif self.mp.time_pos is not None: self.mp.seek(pos,'absolute+exact')

    def previewSeek(self,value):
        if not self.path: return
        self.previewTime=self.duration*value/100000
        self.time.setText(clock(self.previewTime)+' / '+clock(self.duration))
        if self.previewBusy: return
        self.previewBusy=True
        path,epoch,t=self.path,self.epoch,self.previewTime
        def read():
            try:
                img,_=nearest(path,t)
                img=img.scaled(224,130,Qt.KeepAspectRatio,Qt.SmoothTransformation)
            except Exception:
                img=None
            try: self.eventResult.emit(epoch,'preview',(t,img))
            except RuntimeError: pass
        threading.Thread(target=read,daemon=True).start()
    def finishSeek(self):
        self.preview.hide()
        self.previewTime=None
        self.seek(self.duration*self.timeline.value()/100000)
    def controls(self):
        current=QCursor.pos()
        if current!=self.lastCursor or self.tabs.isVisible() or self.timeline.isSliderDown() or self.mp.pause:
            self.lastInput=time.monotonic()
        self.lastCursor=current
        visible=not self.isFullScreen() or time.monotonic()-self.lastInput<2.5
        for widget in (self.header,self.note,self.timeline,self.footer):
            if widget.isHidden()==visible: widget.setVisible(visible)
        self.workStatus.setVisible(visible and self.themeLayout==2)
        self.liveBar.setVisible(visible and (self.liveStarted is not None or time.monotonic()<self.liveDoneUntil))
    def subtitleStage(self,step):
        if self.liveStarted is None or step<=self.liveStep: return
        self.liveStep=step
        self.stageAt=time.monotonic()
        self.liveBar.setValue(self.liveBounds[step])
        if step==6: self.liveDoneUntil=self.stageAt+1.5
        self.liveStageText=('','校验模型','加载翻译模型','加载语音模型','识别首段语音','翻译首句','字幕就绪')[step]
        self.liveBar.setAccessibleDescription(self.liveStageText)
    def beginSubtitles(self,step):
        self.liveStarted=time.monotonic()
        self.liveDoneUntil=0
        self.liveStep=0
        # A resident worker skips both model loads when seeking.
        self.liveBounds=(0,0,35,45,90,97,100) if step==1 else (0,0,0,0,0,75,100)
        self.subtitleStage(step)
    def tick(self):
        if self.liveWait is not None:
            elapsed=int(time.monotonic()-self.liveWait)
            if not self.mp.pause or elapsed>=240:
                self.releaseLiveWait()
                self.note.setText('听译仍在后台准备中')
        if self.liveStarted is not None:
            elapsed=int(time.monotonic()-self.liveStarted)
            step=self.liveStep
            start,end=self.liveBounds[step:step+2]
            seconds=(0,37,7,50,5,2)[step]
            age=time.monotonic()-self.stageAt
            # Never cross the next milestone on elapsed time alone.
            self.liveBar.setValue(min(end-1,start+int((end-start)*age/(age+seconds*.4))))
            hint=' · 按播放跳过等待' if self.liveWait is not None else ''
            self.note.setText(f'{self.liveStageText} · 约 {self.liveBar.value()}% · {elapsed} 秒{hint}')
        elif time.monotonic()<self.liveDoneUntil:
            self.note.setText('听译就绪 · 100%' if self.cues else '听译就绪 · 100% · 等待对白')
        elif self.liveDoneUntil:
            self.liveDoneUntil=0
            if self.note.text().startswith('听译就绪 · 100%'):
                self.note.setText('AI 实时听译中' if self.cues else '听译已就绪 · 等待对白')
        self.controls()
        self.refreshMetrics(time.monotonic())
        if (self.path and self.pending and not self.active and
                time.monotonic()-self.openedAt > .5 and self.mp.idle_active):
            # Older native Matroska readers reject the V_FFV1 codec ID.
            # Retry a local file once with libavformat, preserving the seek.
            if (not self.triedLavf and Path(self.path).suffix.lower()=='.mkv'
                    and Path(self.path).is_file()):
                self.triedLavf=True
                self.openedAt=time.monotonic()
                self.mp.loadfile(self.path,start=str(self.position),demuxer='lavf')
                return
            self.pending=False
            self.note.setText('无法播放，请检查文件是否损坏或格式是否受支持')
            return
        if not self.path or self.mp.path!=self.expected or self.mp.time_pos is None: return
        m=self.mp
        if m.eof_reached and self.queue.currentRow()+1<self.queue.count():
            self.moveItem(1)
            return
        self.position=self.offset+m.time_pos
        if not self.active: self.duration=m.duration or 0
        if self.pending and m.track_list:
            self.pending=False
            if not self.active:
                self.note.setText('GPU 实时超分 · ArtCNN 2×' if self.shaderOn else '原片播放')
                self.w,self.h=m.width or 1,m.height or 1
                par=(m.video_dec_params or {}).get('par')
                self.sourcePar=par if isinstance(par,(int,float)) and 0<par<100 else 1
                self.sourcefps=m.container_fps
                if not self.aid.count() and not self.sid.count():
                    self.sid.addItem('关闭字幕')
                    for tr in m.track_list:
                        if tr['type'] in ('audio','sub'):
                            box=self.aid if tr['type']=='audio' else self.sid
                            box.addItem(f"{tr['id']}  {tr.get('lang','')}  {tr.get('codec','')}",tr)
                            if tr.get('selected'): box.setCurrentIndex(box.count()-1)
                    if self.sid.count()==1:
                        self.sid.setItemText(0,'无独立字幕轨')
                    if self.autoListen.isChecked() and self.sid.count()==1 and self.aid.count():
                        self.startLiveTranslation(max(0,self.position-1))
                if self.aid.currentData(): m.aid=self.aid.currentData()['id']
                if self.sid.currentData(): m.sid=self.sid.currentData()['id']
            else:
                modes=['通用高画质'] if self.active.get('_general') else []
                if self.shaderOn: modes.append('ArtCNN 2×')
                elif self.active.get('sr'): modes.append(f"超分 {self.active.get('_sr_scale',2)}×")
                if self.active.get('motion'):
                    name='RIFE' if self.appliedNative and self.liveFlow or self.active.get('_general') else '补帧'
                    modes.append(f"{name} {m.container_fps or 0:.2f} fps")
                self.note.setText(' · '.join(['增强播放',self.device]+modes))
            if self.cues: self.showSubs()
        if not self.pending and not self.warming and (self.autoDisplay.sr or self.autoDisplay.motion):
            ratio=self.displayScale()
            rate=min(120,round(self.screen.screen().refreshRate()/self.mp.speed))
            if rate<=(self.sourcefps or 24): rate=0
            graph=self.autoDisplay.next(time.monotonic(),ratio,rate,self.adaptive.requested or self.active)
            if graph is not None:
                self.adaptive.requested=graph
                graph=self.adaptive.options()
                self.videoProfiles(graph)
                self.play(self.position,graph if any(graph.values()) else {})
                return
        if not self.timeline.isSliderDown():
            self.timeline.setValue(int(100000*self.position/max(self.duration,.01)))
        self.toggle.setText('播放' if m.pause else '暂停')
        if not self.timeline.isSliderDown(): self.time.setText(clock(self.position)+' / '+clock(self.duration))
        av=m.avsync
        sync='—' if av is None else f'{av*1000:.1f} ms'
        label='输入' if self.shaderOn else self.device
        self.stats.setText(f'{label}    {m.width} × {m.height}\n{m.container_fps or 0:.2f} fps   A/V {sync}\n丢帧 {m.frame_drop_count or 0}')
        if self.active and not self.warming:
            ahead=m.demuxer_cache_duration or 0
            status='缓冲中' if m.paused_for_cache else '可播放'
            self.stats.setText(self.stats.text()+f'\n{status} · 缓冲 {ahead:.1f} 秒')
            if self.regionStats:
                r=self.regionStats
                self.stats.setText(self.stats.text()+f"\n跟踪 · 当前 {r['regions']} 区 · 最长 {r['longest_track']} 帧 · 累计匹配 {r['matched_regions']} · 跳过 {r['skipped_regions']}")
            if self.outputFrames:
                f=self.outputFrames
                self.stats.setText(self.stats.text()+f"\n输出 · 原帧 {f['original']} · 合成 {f['synthesized']} · 保持 {f['held']} · 局部对齐 {f['aligned']}")
            free=self.freeMiB(time.monotonic())
            if free is not None: self.stats.setText(self.stats.text()+f' · 可用显存 {free} MiB')
            governor=self.adaptive
            if self.pending or (m.pause and not m.paused_for_cache) or m.seeking or self.pipeDrained is not None:
                governor.reset_samples()
            elif governor.mode!='strict':
                if self.observeQuality(time.monotonic(),self.position,ahead,m.speed,
                                       m.frame_drop_count or 0,m.paused_for_cache): return
                if governor.ratio is not None:
                    self.stats.setText(self.stats.text()+f' · 供给 {governor.ratio:.2f}×')
                if governor.advice:
                    self.stats.setText(self.stats.text()+'\n建议降低增强档位或预处理')
            if self.stageUpdated and time.monotonic()-self.stageUpdated>10:
                self.stageLabel.setText('最近 10 秒没有新性能采样')
        status=f'{self.device}  ·  {m.width} × {m.height}'
        if self.shaderOn and m.width and m.height:
            passes=[p for p in (m.vo_passes or {}).get('fresh',[]) if 'ArtCNN' in p.get('desc','')]
            if len(passes)>=8 and any(p.get('avg') for p in passes):
                status=f'ArtCNN · {m.width*2} × {m.height*2}'
                self.stats.setText(self.stats.text()+f"\n{status} · GPU {sum(p.get('avg',0) for p in passes)/1e6:.2f} ms")
            else: status='ArtCNN · 等待渲染'
        if self.themeLayout==2:
            self.workStatus.setText(f'{status}  ·  {len(self.cues)} 条字幕')
            cache=(m.demuxer_cache_state or {}) if self.active and not self.warming else {}
            self.timeline.cached=[(self.offset+r['start'],self.offset+r['end'])
                                  for r in cache.get('seekable-ranges',[]) if 'start' in r and 'end' in r]
            self.timeline.update()

    def observeQuality(self,now,position,ahead,rate,drops,blocked):
        before=len(self.adaptive.suspended)
        low=self.freeMiB(now) is not None and memory_pressure(*self.vram[:2])
        change=self.adaptive.sample(now,position,ahead,rate,drops,blocked,low)
        if change is None: return False
        reason='播放压力持续' if len(self.adaptive.suspended)>before else '缓冲稳定'
        self.adjustQuality(change,'显存压力' if low else reason)
        return True

    def freeMiB(self,now):
        if self.vram and 0<=now-self.vram[2]<3: return self.vram[0]//1048576

    def otherTimings(self,now):
        return {**self.screen.timings.snapshot(now),**self.speechTimes.snapshot(now)}

    def refreshMetrics(self,now):
        if now<self.nextMetrics: return
        self.nextMetrics=now+1
        data=self.otherTimings(now)
        labels={'render':'软件绘制','asr':'听写窗口','llm':'本地翻译请求'}
        lines=['近 10 秒 · 次数 · p50 / p95 毫秒']
        for key,label in labels.items():
            if key in data:
                count,median,high=data[key]
                lines.append(f'{label}  {count} · {median:.2f} / {high:.2f}')
        self.extraLabel.setText('\n'.join(lines))
        self.extraLabel.setVisible(len(lines)>1)

    def performanceReport(self):
        m=self.mp
        age=time.monotonic()-self.stageUpdated if self.stageUpdated else None
        sync=m.avsync
        return dict(version=1,device=self.device if self.device in ('cuda','cpu','mps') else 'native',
                    width=m.width,height=m.height,container_fps=m.container_fps,
                    av_ms=None if sync is None else round(sync*1000,3),
                    drops=m.frame_drop_count,buffer_seconds=m.demuxer_cache_duration,
                    blocked=bool(m.paused_for_cache),snapshot_age_seconds=age,
                    quality=dict(mode=self.adaptive.mode,suspended=list(self.adaptive.suspended),
                                 locked=self.adaptive.locked,ratio=self.adaptive.ratio,
                                 free_mib=self.freeMiB(time.monotonic()),small_tiles=self.adaptive.small_tiles,
                                 memory_retry=self.adaptive.oom_retried),
                    output_frames=dict(self.outputFrames),region_stats=dict(self.regionStats),
                    extra_timings=self.otherTimings(time.monotonic()),
                    window_seconds=10,columns=['calls','p50_ms','p95_ms'],stages=stage_data(self.stageData))

    def savePerformance(self):
        name,_=QFileDialog.getSaveFileName(self,'保存性能快照','performance.json','JSON (*.json)')
        if not name: return
        try:
            data=json.dumps(self.performanceReport(),indent=2,allow_nan=False)
            with open(name,'x',encoding='utf-8') as file: file.write(data)
            self.note.setText('已保存性能快照')
        except (ValueError,OSError,TypeError):
            self.note.setText('无法保存性能快照，请选择未使用的文件名')

    def audioTrack(self,i):
        self.cancelJob()
        self.clear()
        if self.active: self.play(self.position,self.active)
        else: self.mp.aid=self.aid.currentData()['id']
        if self.autoListen.isChecked() and self.sid.count()==1: self.startLiveTranslation()

    def asrOptions(self):
        options={}
        if gm.installed(gm.ASR): options['large']='Whisper large-v3'
        if self.turboModel: options['turbo']='Whisper large-v3 Turbo'
        options['tiny']='Whisper Tiny'
        for key,label in asr_engines.NAMES.items():
            if asr_engines.installed(key):
                options[key]=label+(' · CPU' if key in asr_engines.CPU else '')
        return options

    def panelAsrChanged(self):
        self.extraAsr=None
        self.chooseAsr(self.currentAsr())

    def saveSourceLanguage(self,text):
        if self.language.isEnabled():
            self.settings.setValue('speech/source',text)

    def currentAsr(self):
        if getattr(self,'extraAsr',None): return self.extraAsr
        if self.largeASR.isChecked(): return 'large'
        return 'turbo' if self.turboModel and self.useTurbo.isChecked() else 'tiny'

    def chooseAsr(self,key,save=True):
        options=self.asrOptions()
        if key not in options: key='auto'
        self.autoAsr=key=='auto'
        if save: self.settings.setValue('speech/model',key)
        if self.autoAsr:
            order=('large','turbo','tiny') if self.asrDevice.currentIndex() else ('turbo','large','tiny')
            key=next(k for k in order if k in options)
        self.extraAsr=key if key in asr_engines.NAMES else None
        self.largeASR.setChecked(key=='large')
        self.useTurbo.setChecked(key=='turbo')
        with QSignalBlocker(self.language):
            self.language.setEnabled(key not in asr_engines.JAPANESE)
            source=self.settings.value('speech/source','自动识别')
            if key in asr_engines.JAPANESE: source='ja'
            if key=='sense' and source in ('fr','de'): source='自动识别'
            self.language.setCurrentText(source)

    def updateAutoAsr(self):
        if self.autoAsr: self.chooseAsr('auto',False)

    def translationOptions(self):
        options={}
        if gm.installed([gm.LLM]): options['large']=('Qwen2.5 7B',gm.ROOT/gm.LLM)
        if self.qualityModel: options['quality']=('Qwen2.5 1.5B',self.qualityModel)
        options['base']=('Qwen2.5 0.5B',self.qwenRevision or cc.ROOT/'qwen.gguf')
        return options

    def chooseTranslation(self,key):
        _,path=self.translationOptions()[key]
        self.largeTranslation.setChecked(key=='large')
        self.useQuality.setChecked(key=='quality')
        self.gguf=path
        self.settings.setValue('speech/translation',key)

    def modelMenus(self,menu,running):
        def choices(title,items,current,select):
            group=menu.addMenu(title)
            group.setEnabled(not running)
            for key,label in items.items():
                item=group.addAction(label)
                item.setCheckable(True)
                item.setChecked(key==current)
                item.triggered.connect(lambda _,k=key:select(k))
        options=self.asrOptions()
        selected=self.currentAsr()
        label=options.get(selected,'不可用')
        choices('语音识别 · '+('自动 / ' if self.autoAsr else '')+label,{'auto':'自动（按设备选择）',**options},
                'auto' if self.autoAsr else selected,self.chooseAsr)
        langs=dict(en='英语',ja='日语',zh='中文',ko='韩语',fr='法语',de='德语')
        source={i:langs.get(self.language.itemText(i),self.language.itemText(i))
                for i in range(self.language.count())}
        if selected in asr_engines.JAPANESE:
            source={self.language.findText('ja'):'日语'}
        elif selected=='sense':
            source={i:s for i,s in source.items() if self.language.itemText(i) not in ('fr','de')}
        choices('原声语言 · '+source.get(self.language.currentIndex(),'自动识别'),source,
                self.language.currentIndex(),self.language.setCurrentIndex)
        models=self.translationOptions()
        key=next((k for k,(_,path) in models.items() if path==self.gguf),None)
        choices('翻译模型 · '+(models[key][0] if key else self.gguf.name),
                {k:v[0] for k,v in models.items()},key,self.chooseTranslation)

    def populatePictureMenu(self):
        menu=self.pictureMenu
        menu.clear()
        ready=bool(self.path and self.duration and not self.pending)
        def action(parent,title,fn,enabled=True,selected=None):
            item=parent.addAction(title)
            item.setEnabled(enabled)
            if selected is not None:
                item.setCheckable(True)
                item.setChecked(selected)
            item.triggered.connect(lambda _=False:fn())
        action(menu,'一键增强 · 2× 超分 + 60 fps',self.quickEnhance,
               ready and self.enabled('sr') and self.enabled('motion') and (self.sourcefps or 0)<60)
        repairing=self.repair.currentIndex() in (1,3)
        action(menu,'自动去马赛克',lambda:self.quickPicture(self.repair,0 if repairing else 3),
               ready and self.enabled('repair'),repairing)
        menu.addSeparator()
        for title,node,box in [('超分','sr',self.sr),('插帧','motion',self.motion),
                               ('画面降噪','clean',self.clean),('马赛克修复','repair',self.repair)]:
            labels=[box.itemText(i) if i else '关闭' for i in range(box.count())]
            group=menu.addMenu(title+' · '+labels[box.currentIndex()])
            group.setEnabled(ready and self.enabled(node))
            for i,label in enumerate(labels):
                allowed=node!='motion' or i<3 or (48,50,60,120)[i-3]>(self.sourcefps or 0)
                action(group,label,lambda b=box,n=i:self.quickPicture(b,n),allowed,i==box.currentIndex())
        menu.addSeparator()
        action(menu,'关闭画面增强',self.clearPicture,ready)
        action(menu,'更多画面设置…',self.openVideoTab)

    def quickPicture(self,box,index):
        box.setCurrentIndex(index)
        self.apply()

    def quickEnhance(self):
        self.engine.setCurrentIndex(2 if self.nativeGPU else 1)
        self.sr.setCurrentIndex(2)
        self.motion.setCurrentIndex(5)
        self.apply()

    def clearPicture(self):
        for box in (self.sr,self.motion,self.clean,self.repair):
            box.setCurrentIndex(0)
        self.apply()

    def openVideoTab(self):
        self.tabs.setCurrentIndex(self.videoTab)
        if self.tabs.isHidden(): self.panel()

    def populateSubtitleMenu(self):
        menu=self.subtitleMenu
        menu.clear()
        def action(label,fn,enabled=True,checked=None):
            item=menu.addAction(label)
            item.setEnabled(bool(enabled))
            if checked is not None:
                item.setCheckable(True)
                item.setChecked(checked)
            item.triggered.connect(lambda _=False:fn())
        running=self.speech is not None and self.speech.poll() is None
        action('AI 实时听译',self.startLiveTranslation,self.aid.currentData() and not running)
        action('无字幕轨时自动听译',self.autoListen.toggle,True,self.autoListen.isChecked())
        if running:
            action('停止字幕任务',self.cancelJob)
            menu.addAction('停止后可切换模型和语言').setEnabled(False)
        action('加载外挂字幕…',self.importSub,self.path)
        menu.addSeparator()
        self.modelMenus(menu,running)
        menu.addSeparator()
        if self.sid.count()<2:
            menu.addAction('无独立字幕轨' if self.path else '请先打开视频').setEnabled(False)
        for i in range(1,self.sid.count()):
            action(self.sid.itemText(i),lambda i=i:self.selectSubtitleTrack(i),
                   checked=not self.subid and self.sid.currentIndex()==i)
        if self.cues:
            menu.addSeparator()
            for i in range(self.mode.count()):
                action(self.mode.itemText(i),lambda i=i:self.showSubs(i),
                       i==0 or bool(self.trans),self.mode.currentIndex()==i)
        menu.addSeparator()
        visible=self.mp.sub_visibility
        action('隐藏字幕' if visible else '显示字幕',
               lambda:setattr(self.mp,'sub_visibility',not visible),self.sid.count()>1 or self.subid)

    def selectSubtitleTrack(self,i):
        self.sid.setCurrentIndex(i)
        self.trackSub(i)
        self.mp.sub_visibility=True

    def startLiveTranslation(self,start=None):
        if not self.enabled('translation') or not self.enabled('asr'):
            self.note.setText('请先启用听写和翻译插件')
            return
        if not self.lang.text().strip():
            self.lang.setText('简体中文')
        self.pacedSpeech.setChecked(True)
        self.autoTranslate.setChecked(True)
        self.mode.setCurrentIndex(2)
        self.mp.sub_visibility=True
        self.listen(start)

    def releaseLiveWait(self):
        if self.liveWait is not None:
            self.liveWait=None
            self.mp.pause=False

    def trackSub(self,i):
        self.cancelJob()
        self.clear()
        if self.active: self.original()
        else: self.mp.sid=self.sid.currentData()['id'] if i else 'no'

    def clear(self):
        self.subRefresh.stop()
        self.cues=sub.SSAFile()
        self.trans={}
        self.locked=set()
        self.lines.clear()
        if getattr(self,'subid',None):
            try: self.mp.command('sub-remove',self.subid)
            except Exception: pass
        self.subid=None

    def presentation(self,ass=True):
        return cc.compose(self.cues,self.trans,self.mode.currentIndex() if self.enabled('subtitle') else 0,
            ass=ass,layout=self.subLayout.currentIndex(),source_ms=self.sourceDelay.value(),
            target_ms=self.targetDelay.value(),font=self.subFont.currentFont().family(),
            size=self.subSize.value(),color=self.subColor.currentIndex(),
            outline=[self.profile('p3','outline',2) if self.enabled('subtitle') else 2,4,0][self.subOutline.currentIndex()],position=self.subPosition.currentIndex(),
            background=self.subBox.isChecked(),gap=self.subGap.value())

    def showSubs(self,i=None):
        if i is not None: self.mode.setCurrentIndex(i)
        if not self.cues: return
        data=cc.render(self.cues,self.trans,self.mode.currentIndex() if self.enabled('subtitle') else 0)
        self.lines.clear()
        self.lines.addItems([clock(e.start/1000)+'  '+e.plaintext for e in data])
        # Results may arrive while libmpv is still replacing the demuxer. The
        # first ready tick will install the latest complete cue snapshot.
        if not self.path or self.pending or self.mp.path!=self.expected or self.mp.time_pos is None:
            return
        self.search(self.searchBox.text())
        data=self.presentation()
        data.shift(ms=-round(self.offset*1000))
        data.events=[e for e in data if e.end>0]
        for e in data: e.start=max(0,e.start)
        if not data:
            if self.subid:
                try: self.mp.command('sub-remove',self.subid)
                except Exception: pass
                self.subid=None
            return
        old=self.subid
        slot=1-self.subSlot
        file=Path(self.temp.name)/f'current-{slot}.ass'
        try:
            data.save(str(file))
            self.mp.sub_add(str(file),'select')
        except (SystemError,RuntimeError,OSError,ValueError):
            if self.subRetries<3:
                self.subRetries+=1
                self.subRefresh.start(150*self.subRetries)
            else:
                self.note.setText('字幕加载失败 · 切换字幕模式重试')
            return
        self.subRetries=0
        self.subSlot=slot
        self.subid=self.mp.sid
        if old and old!=self.subid:
            try: self.mp.command('sub-remove',old)
            except Exception: pass
        if not old: self.mp.sub_visibility=True

    def search(self,text):
        for i in range(self.lines.count()):
            item=self.lines.item(i)
            item.setHidden(text.casefold() not in item.text().casefold())

    def edit(self,item):
        i=self.lines.row(item)
        value,ok=QInputDialog.getMultiLineText(self,'校正译文','译文',self.trans.get(i,''))
        if ok:
            self.cancelJob()
            self.trans[i]=value
            self.locked.add(i)
            self.showSubs()

    def importSub(self):
        if not self.path: return
        f,_=QFileDialog.getOpenFileName(self,'字幕','','字幕 (*.srt *.ass *.vtt)')
        if f:
            self.mode.setCurrentIndex(0)
            self.run('load',lambda:cc.subtitles(f))

    def extract(self):
        tr=self.sid.currentData()
        path=self.path
        if tr: self.run('load',lambda:cc.subtitles(path,tr['ff-index']))

    def switchQuality(self,enabled):
        self.cancelJob()
        self.gguf=self.qualityModel if enabled else (self.qwenRevision or cc.ROOT/'qwen.gguf')
        self.note.setText('本地模型 · '+self.gguf.name)

    def selectGGUF(self):
        path,_=QFileDialog.getOpenFileName(self,'选择本地模型','','GGUF (*.gguf)')
        if path:
            self.cancelJob()
            self.settings.remove('speech/translation')
            self.largeTranslation.setChecked(False)
            if self.qualityModel: self.useQuality.setChecked(False)
            self.gguf=Path(path)
            self.note.setText('本地模型 · '+self.gguf.name)
    def cancelJob(self):
        self.liveDoneUntil=0
        self.liveStarted=None
        self.liveBar.hide()
        self.releaseLiveWait()
        self.translationPlan=None
        self.pacedJob=False
        self.asrCleanStatus.clear()
        self.asrCleanStatus.hide()
        self.job+=1
        self.speechTimes.samples.clear()
        if self.speech:
            if self.speech.poll() is None: self.speech.kill()
            self.speech=None
            self.note.setText('已停止字幕任务')
    def localJob(self,payload,plan=None,reposition=False):
        payload['general']=self.generalReady and self.engine.currentIndex()!=1
        payload['gguf']=str(self.gguf)
        payload['report']=True
        payload['timings']=True
        if payload['task']=='asr': payload['beam']=self.profile('p1','beam',3)
        if payload.get('lang'):
            payload['tokens']=self.profile('p2','tokens',128)
            payload.setdefault('translation_device',('auto','gpu','cpu')[self.translationDevice.currentIndex()])
        if payload.get('paced'):
            payload['resident']=True
            payload['progress']=bool(payload.get('lang'))
            args=payload['args']
            signature=dict(payload,args=args[:2]+args[3:])
            if (reposition and self.speech and self.speech.poll() is None and
                    getattr(self.speech,'signature',None)==signature):
                self.job+=1
                self.speechTimes.samples.clear()
                self.speech.target=(self.job,args[2])
                if payload['progress'] and (self.liveStarted is None or self.liveBar.value()>=4):
                    self.beginSubtitles(4)
                self.asrCleanStatus.clear()
                self.asrCleanStatus.hide()
                self.note.setText('正在从新位置听写…')
                return
        self.cancelJob()
        self.translationPlan=plan
        job=self.job
        process=launch(SPEECH,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                                 creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        self.speech=process
        process.target=(job,None)
        self.pacedJob=bool(payload.get('paced'))
        if self.pacedJob:
            if payload['progress']: self.beginSubtitles(1)
            process.signature=signature
            process.target=(job,args[2])
        self.note.setText('正在加载本地模型…')
        check=[]
        general_checks=[]
        if len(payload.get('args',()))>4:
            model=Path(payload['args'][4])
            if model==gm.ROOT: general_checks.extend(gm.ASR)
            else: check.append((model.parent,model.name))
        if payload.get('lang') and self.gguf==gm.ROOT/gm.LLM:
            general_checks.append(gm.LLM)
        if payload.get('lang') and self.qualityModel and self.gguf==self.qualityModel:
            check.append((self.gguf.parent,assets.QUALITY))
        if payload.get('lang') and self.qwenRevision and self.gguf==self.qwenRevision:
            check.append((self.gguf.parent,assets.QWEN_OLD))
        def finish(message):
            if process is self.speech:
                self.eventResult.emit(process.target[0],'status',message)
        def work():
            active=job
            windows=0
            rebased=False
            delivered=False
            try:
                try:
                    for filename in general_checks: gm.checked(filename)
                except (ValueError,OSError):
                    if process.poll() is None: process.kill()
                    finish('通用模型校验失败，请检查 dist/Models/general')
                    return
                for root,name in check:
                    try:
                        assets.check_optional(root,name)
                    except (ValueError,OSError):
                        if process.poll() is None: process.kill()
                        finish('可选模型校验失败，请到模型管理重新导入或下载')
                        return
                    if process is not self.speech: return
                process.stdin.write(json.dumps(payload).encode()+b'\n')
                process.stdin.flush()
                if not payload.get('paced'): process.stdin.close()
                for line in process.stdout:
                    if process is not self.speech: break
                    kind,data=json.loads(line)
                    if kind=='window' and payload.get('paced'):
                        # The viewer can bypass buffering while models are loading.
                        # Rebase only before the first window, before any cue IDs exist.
                        if (not windows and not rebased and active==process.target[0] and
                                isinstance(data,(int,float)) and data<self.position):
                            rebased=True
                            process.stdin.write(json.dumps({'seek':max(0,self.position-1)}).encode()+b'\n')
                            process.stdin.flush()
                            continue
                        if data is not None and active==process.target[0]:
                            windows+=1
                            if windows==2:
                                self.eventResult.emit(active,'liveReady',None)
                        while (process is self.speech and active==process.target[0] and data is not None and
                               (data=='end' or self.position+30<float(data))):
                            if process.poll() is not None: break
                            time.sleep(.05)
                        if process is not self.speech or process.poll() is not None: break
                        target,start=process.target
                        if target!=active:
                            active=target
                            windows=0
                            rebased=False
                            process.stdin.write(json.dumps({'seek':start}).encode()+b'\n')
                        else:
                            process.stdin.write(b'continue\n')
                        process.stdin.flush()
                        continue
                    if kind in ('cue','translation'): delivered=True
                    if kind=='cue':
                        data=sub.SSAEvent(start=data[0],end=data[1],text=data[2])
                    shared=kind in ('subtitleStage','backend')
                    self.eventResult.emit(process.target[0] if shared else active,kind,data)
                result=process.wait()
                if (result and not delivered and process is self.speech and
                        payload.get('translation_device')=='gpu'):
                    retry=dict(payload,translation_device='cpu')
                    target,start=process.target
                    if start is not None and payload.get('paced'):
                        retry['args']=list(payload['args'])
                        retry['args'][2]=start
                    self.eventResult.emit(target,'retry_translation',retry)
                    return
                finish('本地推理失败，请检查模型和所选设备' if result else '处理完毕')
            except (ValueError,OSError,RuntimeError):
                if process.poll() is None: process.kill()
                finish('字幕工作进程异常')
            finally:
                try: process.stdin.close()
                except BrokenPipeError: pass
                process.stdout.close()
        threading.Thread(target=work,daemon=True).start()
    def listen(self,start=None,*,reposition=False):
        if not self.enabled('asr'): return self.note.setText('听写插件未启用')
        if not self.aid.currentData():
            self.note.setText('无可用音轨')
            return
        key=self.extraAsr
        if key and not asr_engines.installed(key):
            return self.note.setText('所选模型已移除，请重新选择语音识别模型')
        language=self.language.currentText() if self.language.currentIndex() else None
        if key in asr_engines.JAPANESE: language='ja'
        if key=='sense' and language in ('fr','de'): language=None
        args=(self.path,self.aid.currentData()['ff-index'],self.position if start is None else start,language)
        if not key:
            if self.largeASR.isChecked(): args+= (str(gm.ROOT),)
            elif self.turboModel and self.useTurbo.isChecked(): args+= (str(self.turboModel),)
            elif self.tinyRevision: args+= (str(self.tinyRevision),)
            elif not (cc.ROOT/'tiny/model.bin').is_file():
                return self.note.setText('缺少听写模型，请到模型管理查看下载链接')
        if self.autoTranslate.isChecked() and not self.gguf.is_file():
            return self.note.setText('请先配置翻译模型，或关闭同步翻译')
        try: glossary=translation_service.parse_glossary(self.glossary.text()) if self.autoTranslate.isChecked() else {}
        except ValueError as exc: return self.note.setText(str(exc))
        self.clear()
        strength=self.asrClean.currentIndex()/3*self.profile('p4','strength',1) if self.enabled('voice') else 0
        waitForLive=self.pacedSpeech.isChecked() and self.autoTranslate.isChecked() and (
            self.liveWait is not None or not self.mp.pause)
        self.localJob(dict(task='asr',args=args,asr_model=key,denoise=strength,paced=self.pacedSpeech.isChecked(),glossary=glossary,device='cuda' if self.asrDevice.currentIndex() else 'cpu',
                           lang=self.lang.text() if self.autoTranslate.isChecked() and self.enabled('translation') else ''),reposition=reposition)
        if waitForLive and self.speech:
            self.mp.pause=True
            self.liveWait=time.monotonic()
        if self.asrClean.currentIndex() and not strength:
            self.asrCleanStatus.setText('降噪插件已关闭 · 使用原始听写输入')
            self.asrCleanStatus.show()

    def changeCache(self):
        if self.private.isChecked(): self.skipHistory=True
        self.keepTranslations.setEnabled(not self.private.isChecked())
        self.store.memory.clear()
        self.translationPlan=None

    def planTranslations(self,backend,glossary):
        return TranslationPlan(self.store,self.path,[self.aid.currentIndex(),self.sid.currentIndex()],
            self.cues,self.locked,self.language.currentText(),self.lang.text(),backend,glossary,
            self.keepTranslations.isChecked() and not self.private.isChecked())

    def applyHits(self,plan):
        self.trans={k:v for k,v in self.trans.items() if k in self.locked}
        self.trans.update(plan.hits)
        self.serviceUsage.setText(f'已复用 {len(plan.hits)} 条 · 待翻译 {len(plan.pending)} 条')
        self.showSubs()

    def translate(self,online):
        if not self.enabled('translation'): return self.note.setText('翻译插件未启用')
        if online:
            self.onlineTranslation()
            return
        if not self.cues: return
        if not self.gguf.is_file(): return self.note.setText('缺少翻译模型，请到模型管理查看下载链接')
        try:
            glossary=translation_service.parse_glossary(self.glossary.text())
            plan=self.planTranslations(['local',fingerprint(self.gguf),self.profile('p2','tokens',128),self.translationDevice.currentIndex()],glossary)
        except (ValueError,OSError) as exc: return self.note.setText(str(exc))
        self.applyHits(plan)
        if not plan.pending:
            self.cancelJob()
            return self.note.setText('已复用缓存并保留锁定字幕')
        self.localJob(dict(task='translate',lines=[s for _,s in plan.pending],ids=[i for i,_ in plan.pending],
                           lang=self.lang.text(),glossary=glossary),plan)

    def testService(self,url,model,key,stored,rates):
        prompt=QMessageBox(self)
        prompt.setTextFormat(Qt.PlainText)
        prompt.setWindowTitle('测试连接 · 使用系统密钥' if stored else '测试连接')
        prompt.setText(f'服务 {url}\n模型 {model}\n仅发送英文测试句 Hello world 和中文翻译指令。'
                       '最多请求一次，可能产生费用。是否继续？')
        prompt.setStandardButtons(QMessageBox.Yes|QMessageBox.No)
        prompt.setDefaultButton(QMessageBox.No)
        if prompt.exec()!=QMessageBox.Yes: return
        if stored:
            try: key=vault.access('get',url,model)
            except vault.VaultError as exc: return self.serviceUsage.setText(str(exc))
        self.serviceUsage.setText('正在测试翻译服务…')
        def check():
            usage=translation_service.Usage()
            try:
                result=list(translation_service.translate_online([(0,'Hello world')],'简体中文',
                             url,model,key,budget=1,timeout=10,usage=usage))
                status='服务测试通过' if result else '返回格式无效'
            except translation_service.BudgetExceeded: status='未得到有效译文'
            except Exception as exc: status='连接失败 · '+type(exc).__name__
            try: self.serviceTest.emit(status+' · '+usage.summary(rates))
            except RuntimeError: pass
        threading.Thread(target=check,daemon=True).start()

    def onlineTranslation(self):
        before=self.job
        dialog=ServiceDialog(self,self.settings,self.private.isChecked())
        try:
            if not dialog.exec(): return
            data=dialog.selection
            url,model,rates=data['url'],data['model'],data['rates']
            stored=dialog.stored.isChecked()
            key=dialog.key.text()
            testing=dialog.testing
        finally:
            dialog.key.clear()
            dialog.deleteLater()
        if testing:
            return self.testService(url,model,key,stored,rates)
        if not self.cues: return self.note.setText('请先加载文本字幕或完成听写')
        try: glossary=translation_service.parse_glossary(self.glossary.text())
        except ValueError as exc: return self.note.setText(str(exc))
        try: plan=self.planTranslations(['online',url,model],glossary)
        except OSError as exc: return self.note.setText(str(exc))
        entries=plan.pending
        if not entries:
            self.cancelJob()
            self.applyHits(plan)
            self.note.setText('无需发送，已复用缓存并保留锁定字幕')
            return
        estimated=sum(1 for _ in translation_service.batches(entries))
        budget,ok=QInputDialog.getInt(self,'请求上限',f'预计 {estimated} 批。含重试最多允许的请求次数',min(10000,estimated*2),1,10000)
        if not ok: return
        lang=self.lang.text()
        prompt=QMessageBox(self)
        prompt.setTextFormat(Qt.PlainText)
        prompt.setWindowTitle('发送授权 · 使用系统密钥' if stored else '发送授权')
        prompt.setText(f'服务 {url}\n模型 {model}\n发送 {len(entries)} 条未锁定字幕原文、句号编号、目标语言 {lang} 和 {len(glossary)} 个术语。'
                       f'最多 {budget} 次请求，可能产生费用。是否继续？')
        prompt.setStandardButtons(QMessageBox.Yes|QMessageBox.No)
        prompt.setDefaultButton(QMessageBox.No)
        if prompt.exec()!=QMessageBox.Yes: return
        if before!=self.job: return self.note.setText('字幕已变化，授权作废')
        if stored:
            try: key=vault.access('get',url,model)
            except vault.VaultError as exc: return self.note.setText(str(exc))
        if before!=self.job: return self.note.setText('字幕已变化，授权作废')
        self.cancelJob()
        job=self.job
        self.translationPlan=plan
        self.applyHits(plan)
        self.note.setText('正在翻译…')
        self.packageRuns['p2']='在线服务'
        self.packageInfo()
        def work():
            usage=translation_service.Usage()
            status='翻译完成'
            try:
                for result in translation_service.translate_online(entries,lang,url,model,key,usage=usage,
                        budget=budget,glossary=glossary,active=lambda:job==self.job):
                    self.eventResult.emit(job,'translation',result)
            except translation_service.BudgetExceeded: status='已达到请求上限'
            except Exception as exc: status='服务失败 · '+type(exc).__name__
            if job==self.job:
                details=f'成功 {usage.valid}/{len(entries)} · 原文回退 {len(entries)-usage.valid} · 请求 {usage.requests}/{budget}'
                details+=' · '+usage.summary(rates)
                self.eventResult.emit(job,'usage',details)
                self.eventResult.emit(job,'status',status)
        threading.Thread(target=work,daemon=True).start()

    def run(self,kind,fn):
        self.cancelJob()
        job=self.job
        self.note.setText('处理中…')
        def work():
            try:
                output=fn()
                if kind in ['cue','translation']:
                    for x in output:
                        if job!=self.job: return
                        self.eventResult.emit(job,kind,x)
                elif kind=='load': self.eventResult.emit(job,kind,output)
                self.eventResult.emit(job,'status','处理完毕')
            except Exception as e:
                self.eventResult.emit(job,'status','处理失败 · '+type(e).__name__)
        threading.Thread(target=work,daemon=True).start()

    def result(self,j,k,x):
        if k=='vram':
            if j==self.epoch: self.vram=(*x,time.monotonic())
            return
        if k=='regions':
            if j==self.epoch and x: self.regionStats=region_data(x)
            return
        if k=='frames':
            if j==self.epoch and x: self.outputFrames=frame_data(x)
            return
        if k=='performance':
            if j==self.epoch:
                for pid,(_,nodes,*_) in sdk.CATALOG.items():
                    if any(node in x and self.active.get(node) for node in nodes):
                        self.packageRuns[pid]=self.device.upper()
                self.packageInfo()
                self.stageData=x
                self.stageUpdated=time.monotonic()
                lines=['近 10 秒 · p50 / p95 毫秒']
                for name,label in STAGES.items():
                    if name in x:
                        _,median,high=x[name]
                        lines.append(f'{label}  {median:.2f} / {high:.2f}')
                self.stageLabel.setText('\n'.join(lines))
            return
        if k=='ext':
            if j==self.epoch: self.extensionStatus.setText(x)
            return
        if k in ('export','exportEnd'):
            if self.exporter and self.exporter.pid==j:
                self.note.setText(x)
                if k=='exportEnd': self.exporter=None
            return
        if k=='preview':
            self.previewBusy=False
            t,img=x
            if j==self.epoch and self.timeline.isSliderDown():
                if img is not None:
                    self.preview.setPixmap(QPixmap.fromImage(img))
                    self.preview.adjustSize()
                    self.preview.move(QCursor.pos()-QPoint(self.preview.width()//2,self.preview.height()+self.popupOffset))
                    self.preview.show()
                if self.previewTime!=t: self.previewSeek(self.timeline.sliderPosition())
            return
        if k=='ready':
            if j==self.epoch and self.warming:
                self.warming=False
                self.offset=self.mp.time_pos or 0
                if self.mp.eof_reached:
                    self.offset=self.requestedStart if self.requestedStart<self.duration-.1 else 0
                    self.mp.pause=False
                try:
                    self.process.stdin.write((str(self.offset)+'\n').encode())
                    self.process.stdin.flush()
                    if not self.process.packets: self.process.stdin.close()
                    self.startStream()
                except OSError:
                    self.play(self.position,{})
            return
        if k in ('oom','fallback'):
            if j==self.epoch:
                if k=='oom':
                    retry=self.adaptive.memory_retry(time.monotonic())
                    if retry is not None:
                        self.adjustQuality(retry,'显存不足 · 低档重试一次')
                        return
                for pid,(_,nodes,*_) in sdk.CATALOG.items():
                    if any(self.active.get(node) for node in nodes):
                        self.packageRuns[pid]='增强流失败，已回退'
                self.packageInfo()
                self.original()
                self.note.setText(x)
            return
        if j!=self.job: return
        if k=='subtitleStage':
            self.subtitleStage(x)
            return
        if k in ('liveReady','finished','status'):
            if k=='liveReady': self.subtitleStage(6)
            else: self.liveDoneUntil=0
            self.liveStarted=None
            self.liveBar.hide()
            self.releaseLiveWait()
        if k=='liveReady':
            self.note.setText('AI 实时听译中' if self.cues else '听译已就绪 · 等待对白')
            return
        if k=='retry_translation':
            waiting=self.liveWait is not None
            self.localJob(x,self.translationPlan)
            if waiting and self.speech:
                self.mp.pause=True
                self.liveWait=time.monotonic()
            self.note.setText('本地翻译 GPU 未能启动，已改用独立 CPU 进程重试')
            return
        if k=='timing':
            if (isinstance(x,list) and len(x)==2 and x[0] in ('asr','llm','asr_retry') and
                    type(x[1]) in (int,float) and 0<=x[1]<1e9):
                self.speechTimes.samples.append((time.monotonic(),'asr' if x[0]=='asr_retry' else x[0],x[1]))
                self.nextMetrics=0
            return
        if k=='backend':
            if x[0]=='p2': self.subtitleStage(3)
            if x[0]=='p1': self.subtitleStage(4)
            self.packageRuns[x[0]]=x[1]
            self.packageInfo()
            return
        if k=='finished':
            self.note.setText('跟随听写已到片尾')
            return
        if k=='filtered':
            backend,count=x
            self.packageRuns['p4']='听写输入 · '+backend.upper()
            self.packageInfo()
            self.asrCleanStatus.setText(f'已净化听写输入 · {backend.upper()} · {count/16000:.1f} 秒')
            self.asrCleanStatus.show()
            return
        if k=='usage':
            self.serviceUsage.setText(x)
            return
        if k=='status':
            self.speech=None
            self.note.setText(x)
            return
        if k=='load':
            self.clear()
            self.cues=x
        if k=='cue':
            self.subtitleStage(5)
            self.cues.append(x)
        if k=='translation' and x[0] not in self.locked:
            self.trans[x[0]]=x[1]
            if self.pacedJob and len(self.trans)==1:
                self.showSubs()
                self.subtitleStage(6)
                self.liveStarted=None
                self.liveBar.hide()
                self.releaseLiveWait()
                self.note.setText('AI 实时听译中')
            if self.translationPlan:
                self.translationPlan.record(*x)
        if k=='load' or len(self.cues)==1: self.showSubs()
        elif not self.subRefresh.isActive(): self.subRefresh.start(450)

    def exportSub(self):
        f,_=QFileDialog.getSaveFileName(self,'字幕','captions.srt','字幕 (*.srt *.ass)')
        if f:
            data=self.presentation(Path(f).suffix.lower()==".ass")
            self.run('export',lambda:cc.save(f,data))

    def cancelExport(self):
        if self.exporter and self.exporter.poll() is None:
            self.exporter.kill()
            self.exporter.wait()
            self.exporter=None
            self.note.setText('导出已暂停 · 同一目录与参数可恢复')
    def exportVideo(self):
        if not self.path or self.exporter: return
        if self.preserveOriginal(): return
        f,_=QFileDialog.getSaveFileName(self,'导出','enhanced.mkv','Matroska (*.mkv)')
        if not f: return
        if Path(f).exists():
            self.note.setText('目标已存在，请选择新文件名')
            return
        try: options=self.options()
        except ValueError as exc:
            self.note.setText(str(exc))
            return
        args=dict(path=self.path,o=options,track=max(0,self.aid.currentIndex()),export=f)
        p=launch(WORKER,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                           creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        self.exporter=p
        self.note.setText('预处理中…')
        def export():
            try:
                p.stdin.write(json.dumps(args).encode()+b'\n')
                p.stdin.close()
                for line in p.stdout:
                    n,total=json.loads(line)
                    self.eventResult.emit(p.pid,'export',f'预处理进度  {n} / {total}')
                rc=p.wait()
                message={0:'已导出增强副本',21:'相同的预处理任务正在运行，请稍后重试',
                         22:'目标已存在，请选择新文件名',
                         23:'导出空间不足 · 已完成段保留，释放空间后可恢复'}
                self.eventResult.emit(p.pid,'exportEnd',message.get(rc,'导出失败 · 已完成段保留'))
            except (ValueError,OSError,RuntimeError):
                if p.poll() is None: p.kill()
                if self.exporter==p: self.eventResult.emit(p.pid,'exportEnd','预处理失败')
        threading.Thread(target=export,daemon=True).start()

    def shot(self):
        f,_=QFileDialog.getSaveFileName(self,'截图','frame.png')
        if f and not Path(f).exists(): self.mp.command('screenshot-to-file',f)

    def trustExtension(self,item):
        d=item.data(Qt.UserRole)
        if not d or 'manifest' not in d or item.checkState()!=Qt.Checked: return
        if d['sha256'] in self.approved: return
        m=d['manifest']
        msg=(f"{m['name']}  v{m['version']}\n公钥指纹 {d['publisher']}\n"
             f"声明权限 {', '.join(m['permissions'])}\n"
             "此扩展以当前用户权限运行，未沙箱隔离，可以读写文件和联网。签名仅证明内容完整。"
             "请独立核对发布者指纹。允许在本次会话执行代码？")
        if not self.safeMode and QMessageBox.warning(self,'信任代码扩展',msg,
                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
            self.approved.add(d['sha256'])
        else: item.setCheckState(Qt.Unchecked)

    def selectedExtensions(self,kind):
        entries=[]
        if self.safeMode: return entries
        for i in range(self.plugins.count()):
            item=self.plugins.item(i)
            d=item.data(Qt.UserRole)
            if item.checkState()!=Qt.Checked or 'manifest' not in d or d['manifest']['type']!=kind: continue
            if d['sha256'] not in self.approved: raise ValueError('插件尚未授权')
            device=['preferred','cpu','cuda','mps'][self.extensionDevice.currentIndex()]
            entries.append(dict(d,device=device))
        return extension.order(entries)

    def layoutExtension(self):
        from extension_host import layout
        import copy
        try: selected=self.selectedExtensions('subtitle.layout')
        except ValueError as e:
            self.note.setText(str(e))
            return
        if not self.cues or not selected:
            self.note.setText('请先载入字幕并勾选字幕扩展')
            return
        snapshot=copy.deepcopy(self.cues)
        expected=self.job+1
        self.run('load',lambda:layout(selected,snapshot,lambda:self.job==expected))

    def reload(self):
        self.plugins.clear()
        if self.safeMode: return
        for p in sorted(self.storage.glob('*')):
            if p.suffix not in ('.json','.cyp') or p.is_symlink(): continue
            try:
                if p.suffix=='.cyp':
                    info,_=extension.inspect_bundle(extension.read_bundle(p))
                    if info['manifest']['id']!=p.stem: continue
                    d=dict(info,path=str(p))
                    title='代码 · '+info['manifest']['name']
                else:
                    d=sdk.validate(json.loads(p.read_bytes()))
                    if d['id']!=p.stem: continue
                    title=d['id']
            except Exception:
                self.extensionStatus.setText('无法校验一个已安装插件，已禁用')
                continue
            item=QListWidgetItem(title,self.plugins)
            item.setData(Qt.UserRole,d)
            item.setCheckState(Qt.Unchecked)

    def install(self):
        if self.safeMode: return
        f,_=QFileDialog.getOpenFileName(self,'插件','','扩展 (*.json *.cyp)')
        if not f: return
        try:
            if Path(f).suffix.lower()=='.cyp':
                data=extension.read_bundle(f)
                info,_=extension.inspect_bundle(data)
                m=info['manifest']
                msg=f"安装 {m['name']} v{m['version']}？\n签名公钥 {info['publisher']}\n安装后保持停用。"
                if QMessageBox.question(self,'安装代码扩展',msg,QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes: return
                extension.install(data,self.storage,info['sha256'])
            else: sdk.install(f,self.storage)
            self.reload()
        except Exception as e: self.note.setText('安装失败 '+str(e))

    def selectedPackage(self):
        item=self.plugins.currentItem()
        if item:
            d=item.data(Qt.UserRole)
            return Path(d['path']) if 'manifest' in d else self.storage/(d['id']+'.json')

    def rollback(self):
        path=self.selectedPackage()
        if path:
            try:
                if path.suffix=='.cyp': extension.rollback(path)
                else: sdk.rollback(path)
                self.reload()
                if self.path and self.active: self.apply()
            except Exception: self.note.setText('无可用备份')

    def uninstall(self):
        path=self.selectedPackage()
        if path:
            self.cancelJob()
            path.unlink(missing_ok=True)
            path.with_suffix('.previous' if path.suffix=='.cyp' else '.bak').unlink(missing_ok=True)
            self.reload()
            if self.path and self.active: self.apply()

    def closeEvent(self,e):
        if self.mediaDialog is not None:
            self.mediaDialog.shutdown()
        if self.heldKey is not None: self.compare()
        self.timer.stop()
        self.cancelExport()
        self.preview.hide()
        self.subRefresh.stop()
        self.cancelJob()
        self.remember()
        self.stopWorker()
        # Release the active video output before freeing the Render API context.
        # stop() requests teardown; idle-active confirms the decoder has exited.
        if self.screen.ctx is not None:
            self.mp.stop()
            deadline=time.monotonic()+3
            while not self.mp.idle_active and time.monotonic()<deadline:
                self.screen.request()
                time.sleep(.005)
        self.screen.detach()
        self.mp.terminate()
        self.store.close()
        self.temp.cleanup()
        e.accept()

if __name__=='__main__':
    app=QApplication(sys.argv)
    app.setApplicationName('ChengYing')
    win=Player()
    win.show()
    win.add([p for p in sys.argv[1:] if p!='--safe-mode'])
    sys.exit(app.exec())
