import av
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage,QPainter,QColor
from PySide6.QtWidgets import QWidget

def nearest(path,t):
    with av.open(path) as src:
        origin=(src.start_time or 0)/1e6
        src.seek(int((origin+t)*1e6))
        best=None
        for f in src.decode(video=0):
            if f.time is None: continue
            dt=f.time-origin-t
            if best is None or abs(dt)<abs(best[0]): best=dt,f
            if dt>=0: break
        if not best: raise ValueError('无可用帧')
        dt,f=best
        a=f.to_ndarray(format='rgb24')
        return QImage(a.data,f.width,f.height,a.strides[0],QImage.Format_RGB888).copy(),dt

class Compare(QWidget):
    def __init__(self,parent):
        super().__init__(parent,Qt.Tool|Qt.FramelessWindowHint|Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.split=1

    def begin(self,player,source,delta,split):
        screen=player.screen
        self.setGeometry(screen.mapToGlobal(screen.rect().topLeft()).x(),screen.mapToGlobal(screen.rect().topLeft()).y(),screen.width(),screen.height())
        self.original=source
        self.delta=delta
        self.split=split
        data=player.mp.command('screenshot-raw','video')
        self.processed=QImage(data['data'],data['w'],data['h'],data['stride'],QImage.Format_RGB32).copy()
        self.show()
        self.update()

    def mouseMoveEvent(self,e):
        if e.buttons()&Qt.LeftButton:
            self.split=e.position().x()/self.width()
            self.update()

    def paintEvent(self,e):
        p=QPainter(self)
        p.fillRect(self.rect(),Qt.black)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        for img in (self.processed,self.original):
            size=img.size().scaled(self.size(),Qt.KeepAspectRatio)
            rect=self.rect()
            rect.setSize(size)
            rect.moveCenter(self.rect().center())
            p.drawImage(rect,img)
            p.setClipRect(0,0,int(self.split*self.width()),self.height())
        p.setClipping(False)
        p.setPen(QColor('#69E3C0'))
        pos=int(self.split*self.width())
        p.drawLine(pos,0,pos,self.height())
        p.fillRect(8,8,232,32,QColor('#172230'))
        p.drawText(16,30,f'原片   {self.delta*1000:+.1f} ms    拖动分隔线')
