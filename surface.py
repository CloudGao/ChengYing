"""Cross-platform libmpv software Render API for Wayland and Cocoa."""
import ctypes as C
import time
from policy import StageTimings
import mpv
import numpy as np
from PySide6.QtCore import Qt,Slot,QTimer
from PySide6.QtWidgets import QWidget
from PySide6.QtGui import QImage,QPainter

class VideoSurface(QWidget):
    def __init__(self):
        super().__init__()
        self.ctx=None
        self.backing=None
        self.shape=None
        # Poll the render flag on the GUI thread. python-mpv replaces the
        # ctypes trampoline before unregistering the old callback, allowing
        # an mpv thread to enter freed Python code during teardown.
        self.refresh=QTimer(self)
        self.refresh.setTimerType(Qt.PreciseTimer)
        self.refresh.timeout.connect(self.request)
        self.rendered=0
        self.timings=StageTimings("cpu")
    def attach(self,player):
        # Ubuntu libmpv 0.37 SW can crop a rotated image using the original
        # dimensions and abort. Keep decoder metadata and rotate at display.
        self.decoder = player
        player.video_rotate = 'no'
        # The pinned binding omits software parameter IDs 17–20.
        mpv.MpvRenderParam.TYPES.update(sw_size=(17,C.c_void_p),sw_format=(18,str),
                                        sw_stride=(19,C.c_void_p),sw_pointer=(20,C.c_void_p))
        self.ctx=mpv.MpvRenderContext(player,'sw')
        self.refresh.start(8)
    @Slot()
    def request(self):
        if self.ctx and self.ctx.update(): self.update()
    def paintEvent(self,event):
        if not self.ctx: return super().paintEvent(event)
        started=time.perf_counter_ns()
        dpr=self.devicePixelRatioF()
        w,h=round(self.width()*dpr),round(self.height()*dpr)
        if min(w,h)<1: return
        rotation = 0
        if self.decoder is not None:
            rotation = (self.decoder.video_dec_params or {}).get('rotate', 0) % 360
            if rotation in (90, 270):
                w,h=h,w
        stride=(4*w+63)&~63
        if self.shape!=(w,h):
            data=np.empty(h*stride+64,np.uint8)
            offset=(-data.ctypes.data)%64
            self.backing=data[offset:offset+h*stride]
            self.shape=w,h
        size=(C.c_int*2)(w,h)
        pitch=C.c_size_t(stride)
        self.ctx.render(sw_size=size,sw_stride=C.pointer(pitch),sw_format='bgr0',
                        sw_pointer=C.c_void_p(self.backing.ctypes.data),block_for_target_time=False)
        image=QImage(self.backing.data,w,h,stride,QImage.Format_RGB32)
        painter=QPainter(self)
        if rotation:
            painter.translate(self.width()/2, self.height()/2)
            painter.rotate(rotation)
            painter.scale(1/dpr, 1/dpr)
            painter.drawImage(-w//2,-h//2,image)
        else:
            painter.drawImage(self.rect(),image)
        painter.end()
        self.timings.samples.append((time.monotonic(),'render',(time.perf_counter_ns()-started)/1e6))
        self.rendered+=1
    def detach(self):
        self.decoder=None
        self.refresh.stop()
        ctx,self.ctx=self.ctx,None
        if ctx: ctx.free()
