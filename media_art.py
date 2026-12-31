"""Cinema library artwork, rendered locally without network metadata."""
import math
from PySide6.QtCore import Qt,QRect,QPointF,QSize
from PySide6.QtGui import QPainter,QPainterPath,QColor,QLinearGradient,QFont,QPixmap,QPen
from PySide6.QtWidgets import QStyledItemDelegate,QStyle,QWidget,QListWidget,QListView

ACCENT='#80e5c4'
CSS="""
QWidget {background:#0d1218;color:#edf2f6;font:14px 'Microsoft YaHei UI';}
QWidget#rail {background:#121a22;border-right:1px solid #222e39}
QLabel,QCheckBox {background:transparent;border:none}
QLabel#brand {color:#81e5c4;font-size:23px;font-weight:700;letter-spacing:3px}
QLabel#caption {color:#8f9fae;font-size:12px}
QLabel#heading {font-size:21px;font-weight:600}
QLabel#feature {font-size:27px;font-weight:700}
QPushButton,QLineEdit,QComboBox,QSpinBox,QListWidget {background:#1b2631;border:1px solid #2b3846;padding:8px 13px;border-radius:8px}
QPushButton:hover,QPushButton:focus,QLineEdit:focus,QComboBox:focus {background:#243441;border:1px solid #5ec3a6;color:#f0fffa}
QPushButton:disabled {color:#718191;background:#18202a}
QPushButton#primary {background:#80e5c4;color:#08261e;font-weight:600;border:none;padding:10px 20px}
QPushButton#primary:hover {background:#b3f7de}
QPushButton#nav {text-align:left;background:transparent;color:#aab8c5;padding:8px;border:0}
QPushButton#nav:checked {background:#1b3c39;color:#92f1d0;font-weight:600}
QPushButton#nav:hover {background:#23313d;color:white}
QListWidget#wall,QListWidget#wall:focus {background:transparent;padding:0;border:none}
QListWidget::item:selected {background:#214442}
QCheckBox {spacing:8px;padding:5px}
QScrollBar:vertical {width:8px;background:#121b24}
QScrollBar::handle:vertical {background:#344351;border-radius:4px;min-height:32px}
QToolTip {color:white;background:#202d38;padding:6px}
"""


def duration(sec):
    m,s=divmod(int(sec),60)
    return (f'{m//60}:{m%60:02d}:{s:02d}' if m>=60 else f'{m}:{s:02d}') if sec else '时长未知'


def fill_art(p,r,pix):
    if not pix.isNull():
        size=pix.size().scaled(r.size(),Qt.KeepAspectRatioByExpanding)
        dest=QRect(r.topLeft(),size)
        dest.moveCenter(r.center())
        p.drawPixmap(dest,pix)
        return
    p.save()
    p.translate(r.topLeft())
    p.scale(r.width()/920,r.height()/240)
    sky=QLinearGradient(0,0,0,240)
    sky.setColorAt(0,QColor('#294459'))
    sky.setColorAt(.65,QColor('#c49271'))
    sky.setColorAt(1,QColor('#13273a'))
    p.fillRect(0,0,920,240,sky)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor('#ffe3ae'))
    p.drawEllipse(QPointF(696,98),41,41)
    for i,c in enumerate(('#52606b','#324958','#1e3846','#132837')):
        path=QPainterPath()
        path.moveTo(0,240)
        for x in range(0,925,3):
            y=112+i*28+27*math.sin(x*.014+i*4)+9*math.cos(x*.042+i)+3*math.sin(x*.19+i)
            path.lineTo(x,y)
        path.lineTo(925,240)
        p.fillPath(path,QColor(c))
    p.restore()


class Banner(QWidget):
    def __init__(self):
        super().__init__()
        self.art=QPixmap()
        self.setFixedHeight(208)

    def paintEvent(self,e):
        p=QPainter(self)
        p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform)
        path=QPainterPath()
        path.addRoundedRect(self.rect(),16,16)
        p.setClipPath(path)
        fill_art(p,self.rect(),self.art)
        shade=QLinearGradient(0,0,self.width(),0)
        for x,c in [(0,'#ff111e28'),(.35,'#eb111e28'),(.75,'#55111e28'),(1,'#11111e28')]:
            shade.setColorAt(x,QColor(c))
        p.fillPath(path,shade)
        p.end()


class Cards(QStyledItemDelegate):
    def sizeHint(self,option,index):
        return self.parent().gridSize()

    def paint(self,p,opt,index):
        p.save()
        p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform)
        f=index.data(Qt.UserRole)
        r=opt.rect.adjusted(6,5,-6,-64)
        selected=bool(opt.state & QStyle.State_Selected)
        hover=bool(opt.state & QStyle.State_MouseOver)
        shape=QPainterPath()
        shape.addRoundedRect(r,11,11)
        p.setClipPath(shape)
        fill_art(p,r,index.data(Qt.UserRole+1))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#c0091017'))
        p.drawRoundedRect(r.right()-65,r.bottom()-29,59,22,5,5)
        font=QFont('Microsoft YaHei UI')
        font.setPixelSize(12)
        p.setFont(font)
        p.setPen(Qt.white)
        p.drawText(QRect(r.right()-65,r.bottom()-29,59,22),Qt.AlignCenter,(str(len(f['episodes']))+' 集') if 'episodes' in f else duration(f['seconds']))
        score=f.get('meta',{}).get('rating')
        if score:
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(r.right()-59,r.top()+7,52,22,6,6)
            p.setPen(QColor('#ffdb82'))
            p.drawText(QRect(r.right()-59,r.top()+7,52,22),Qt.AlignCenter,'★ '+str(score))
        if f['fav']:
            p.setPen(QColor('#ffe09c'))
            font.setPixelSize(21)
            p.setFont(font)
            p.drawText(r.left()+11,r.top()+28,'★')
        if hover:
            p.fillPath(shape,QColor('#50071117'))
            p.setBrush(QColor(ACCENT))
            p.setPen(Qt.NoPen)
            p.drawEllipse(r.center(),20,20)
            p.setPen(QColor('#0d2824'))
            p.drawText(r,Qt.AlignCenter,'▶')
        if f.get('progress') and f['seconds']:
            p.fillRect(r.left(),r.bottom()-4,int(r.width()*min(1,f['progress']/f['seconds'])),5,QColor(ACCENT))
        p.setClipping(False)
        if selected or hover:
            p.setPen(QPen(QColor(ACCENT if selected else '#688f94'),2))
            p.setBrush(Qt.NoBrush)
            p.drawPath(shape)
        font.setPixelSize(15)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor(ACCENT if selected else '#edf2f6'))
        p.drawText(r.left()+1,r.bottom()+24,p.fontMetrics().elidedText(f['title'],Qt.ElideRight,r.width()-4))
        font.setPixelSize(12)
        font.setBold(False)
        p.setFont(font)
        p.setPen(QColor('#90a1b3'))
        p.drawText(r.left()+1,r.bottom()+45,f"{f['kind']}   ·   {f['height']}p   ·   {f['codec'].upper()}")
        p.restore()


class Wall(QListWidget):
    def __init__(self):
        super().__init__()
        self.portrait=False
        self.setObjectName('wall')
        self.setViewMode(QListView.IconMode)
        self.setMovement(QListView.Static)
        self.setResizeMode(QListView.Adjust)
        self.setUniformItemSizes(False)
        self.setMouseTracking(True)
        self.setItemDelegate(Cards(self))
        self.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

    def resizeEvent(self,e):
        super().resizeEvent(e)
        self.fit()

    def fit(self):
        w=max(100,self.viewport().width()-4)
        width=w//max(1,w//(156 if self.portrait else 212))
        self.setGridSize(QSize(width,round((width-12)*(1.48 if self.portrait else 9/16))+69))
