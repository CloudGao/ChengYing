"""播放器通用控件与媒体时间轴。"""

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QComboBox, QPushButton, QSlider
import theme_pack


def clock(sec):
    m, s = divmod(int(sec), 60)
    return f"{m:02}:{s:02}"


def button(layout, label, fn):
    w = QPushButton(label)
    w.clicked.connect(lambda: fn())
    layout.addWidget(w)
    return w


def combo(layout, values, fn=None):
    w = QComboBox()
    w.addItems(values)
    layout.addWidget(w)
    if fn:
        w.activated.connect(fn)
    return w


def skip_icon(forward, color, icon=None):
    pix = QPixmap(48, 48)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    if not icon and not forward:
        p.translate(48, 0)
        p.scale(-1, 1)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    if icon:
        for polygon in theme_pack.icon_points(icon):
            p.drawPolygon([QPoint(x, y) for x, y in polygon])
    else:
        p.drawConvexPolygon([QPoint(7, 7), QPoint(32, 24), QPoint(7, 41)])
        p.drawRoundedRect(34, 7, 5, 34, 2, 2)
    p.end()
    return QIcon(pix)


class MediaTimeline(QSlider):
    def __init__(self, owner):
        super().__init__(Qt.Horizontal, owner)
        self.owner = owner
        self.accent = QColor("#69E3C0")
        self.cached = []
        self.setAccessibleName("播放进度")

    def paintEvent(self, event):
        super().paintEvent(event)
        w = self.owner
        if getattr(w, "themeLayout", 0) != 2 or not w.duration:
            return
        painter = QPainter(self)
        scale = (self.width() - 14) / w.duration

        def segment(start, end, y, color):
            if end <= 0 or start >= w.duration:
                return
            x = round(max(0, start) * scale)
            painter.fillRect(7 + x, y, max(1, round(min(end, w.duration) * scale) - x), 3, color)

        for cue in w.cues:
            segment(cue.start / 1000, cue.end / 1000, 1, self.accent)
        for start, end in self.cached:
            segment(start, end, self.height() - 4, QColor("#A3DACE"))
        painter.end()
