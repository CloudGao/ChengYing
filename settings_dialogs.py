"""主题、快捷键和缓存设置。"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QComboBox,
    QPushButton,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QMessageBox,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)
import sdk
from player_widgets import button


LAYOUTS = ("cinema", "reading", "studio")


class ThemeEditor(QDialog):
    def __init__(self, parent, theme):
        super().__init__(parent)
        self.setWindowTitle("复制主题 · 预览")
        form = QFormLayout(self)
        self.name = QLineEdit()
        self.name.setMaxLength(24)
        form.addRow("新名称", self.name)
        self.slot = QComboBox()
        self.slot.addItems(["影院控制栏", "逐句阅读", "双层时间轴"])
        self.slot.setCurrentIndex(LAYOUTS.index(theme.get("layout", "cinema")))
        form.addRow("布局", self.slot)
        self.colors = []
        for label, value in zip(("底色", "面板", "文字", "强调"), theme["colors"]):
            field = QLineEdit(value)
            field.setMaxLength(7)
            self.colors.append(field)
            form.addRow(label, field)
        self.metrics = {}
        for key, label in (("radius", "圆角"), ("padding", "留白")):
            box = QSpinBox()
            box.setRange(0, 16)
            box.setValue(theme[key])
            self.metrics[key] = box
            form.addRow(label, box)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        form.addRow(self.preview)
        self.message = QLabel()
        form.addRow(self.message)
        self.confirm = QPushButton("保存并切换")
        self.confirm.clicked.connect(self.accept)
        form.addRow(self.confirm)
        for field in self.colors:
            field.textChanged.connect(self.refresh)
        for box in self.metrics.values():
            box.valueChanged.connect(self.refresh)
        self.refresh()

    def data(self):
        return sdk.validate_theme(
            dict(
                colors=[c.text() for c in self.colors],
                layout=LAYOUTS[self.slot.currentIndex()],
                **{k: v.value() for k, v in self.metrics.items()},
            )
        )

    def refresh(self):
        try:
            data = self.data()
            bg, panel, fg, accent = data["colors"]
            ratio = min(sdk.contrast(a, b) for a in (bg, panel) for b in (fg, accent))
            self.preview.setStyleSheet(
                f"background:{panel};color:{fg};border:2px solid {accent};"
                f"border-radius:{data['radius']}px;padding:{data['padding']}px"
            )
            self.preview.setText("澄映     01:24 / 12:00")
            self.message.setText(f"最低文字对比度 {ratio:.2f} : 1")
            self.confirm.setEnabled(True)
        except ValueError as exc:
            self.message.setText(str(exc))
            self.confirm.setEnabled(False)


DEFAULT_KEYS = {
    "pause": ("播放或暂停", "Space"),
    "full": ("切换全屏", "F"),
    "panel": ("增强面板", "A"),
    "subs": ("双语字幕", "B"),
    "back": ("后退 5 秒", "Left"),
    "forward": ("前进 5 秒", "Right"),
    "louder": ("提高音量", "Up"),
    "quieter": ("降低音量", "Down"),
    "compare": ("按住对比", "\\"),
    "escape": ("分层退出", "Esc"),
}


def checked_keys(mapping):
    if not isinstance(mapping, dict) or set(mapping) != set(DEFAULT_KEYS):
        raise ValueError("快捷键配置不完整")
    keys = {}
    used = {}
    for name, (label, _) in DEFAULT_KEYS.items():
        value = mapping[name]
        if not isinstance(value, str):
            raise ValueError("快捷键格式无效")
        seq = QKeySequence.fromString(value, QKeySequence.PortableText)
        if not value and name != "escape":
            keys[name] = ""
            continue
        if seq.count() != 1 or seq[0].key() in (Qt.Key_unknown, Qt.Key_Tab, Qt.Key_Backtab, 0):
            raise ValueError(label + " 需要一个有效按键，Tab 保留给焦点切换")
        key = seq.toString(QKeySequence.PortableText)
        if key in used:
            raise ValueError(f"{label} 与 {used[key]} 使用了相同按键")
        used[key] = label
        keys[name] = key
    return keys


class ShortcutEditor(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("快捷键设置")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("选中操作后按键。清空可停用，分层退出必须保留。"))
        area = QScrollArea()
        area.setWidgetResizable(True)
        body = QWidget()
        form = QFormLayout(body)
        self.fields = {}
        for name, (label, _) in DEFAULT_KEYS.items():
            field = QKeySequenceEdit()
            field.setAccessibleName(label)
            field.setMaximumSequenceLength(1)
            field.setClearButtonEnabled(True)
            field.setKeySequence(parent.shortcuts[name].key())
            form.addRow(label, field)
            self.fields[name] = field
        area.setWidget(body)
        layout.addWidget(area)
        self.error = QLabel()
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        buttons = QHBoxLayout()
        button(buttons, "恢复默认", self.reset)
        buttons.addStretch()
        button(buttons, "取消", self.reject)
        button(buttons, "保存", self.accept)
        layout.addLayout(buttons)
        self.resize(420, 440)

    def reset(self):
        for name, (_, key) in DEFAULT_KEYS.items():
            self.fields[name].setKeySequence(QKeySequence.fromString(key))
        self.error.clear()

    def accept(self):
        try:
            self.parent().setKeys(
                {
                    k: f.keySequence().toString(QKeySequence.PortableText)
                    for k, f in self.fields.items()
                }
            )
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        super().accept()


class CacheEditor(QDialog):
    categories = {
        "translations": "翻译缓存",
        "captions": "字幕草稿",
        "history": "播放进度",
        "profiles": "增强设置",
    }

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("本地数据与隐私")
        layout = QVBoxLayout(self)
        self.counts = {}
        for name, label in self.categories.items():
            row = QHBoxLayout()
            self.counts[name] = QLabel()
            row.addWidget(self.counts[name])
            row.addStretch()
            btn = button(row, "清除", lambda n=name: self.erase(n))
            btn.setAccessibleName("清除" + label)
            layout.addLayout(row)
        self.info = QLabel()
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        days, quota, _ = parent.store.policy()
        form = QFormLayout()
        self.days = QSpinBox()
        self.days.setRange(1, 3650)
        self.days.setValue(days)
        form.addRow("译文保留天数", self.days)
        self.limit = QSpinBox()
        self.limit.setRange(1, 4096)
        self.limit.setValue(max(1, quota // 1024**2))
        form.addRow("译文容量上限（MiB）", self.limit)
        layout.addLayout(form)
        button(layout, "应用译文缓存策略", self.applyPolicy)
        button(layout, "检查并清理导出分段…", self.cleanExports)
        button(layout, "关闭", self.reject)
        self.refresh()

    def refresh(self):
        player = self.parent()
        stats = player.store.usage()
        stats["history"] += len(player.legacyHistory())
        for name, label in self.categories.items():
            self.counts[name].setText(f"{label} · {stats[name]} 条")
        days, quota, used = player.store.policy()
        self.info.setText(
            f"磁盘译文正文 {used:,} 字节 / {quota // 1024**2} MiB，保留 {days} 天。"
            f"内存译文 {len(player.store.memory)} 条。超限先删除最早写入的译文。"
            "手动保存的字幕草稿单独保留 90 天。"
        )

    def erase(self, name):
        if (
            QMessageBox.question(
                self, "清除本地数据", f"删除全部{self.categories[name]}？此操作无法撤销。"
            )
            != QMessageBox.Yes
        ):
            return
        player = self.parent()
        if name == "translations":
            player.translationPlan = None
        if name == "history":
            for key in player.legacyHistory():
                player.settings.remove(key)
            player.settings.sync()
            player.skipHistory = True
        player.store.clear_category(name)
        self.refresh()

    def cleanExports(self):
        from segments import inventory, discard, ExportBusy

        folder = QFileDialog.getExistingDirectory(self, "选择曾经导出增强副本的目录")
        if not folder:
            return
        try:
            items = inventory(folder)
        except OSError:
            QMessageBox.warning(self, "无法检查", "请确认目录存在且可读取")
            return
        if not items:
            QMessageBox.information(
                self, "导出分段", "未发现可清理的分段。正在处理的任务会自动跳过。"
            )
            return
        size = sum(n for _, n, _ in items)
        if (
            QMessageBox.question(
                self,
                "清除导出分段",
                f"发现 {len(items)} 个未完成任务，共 {size / 1024**2:.2f} MiB。"
                "清除后这些任务需要重新预处理。保留原片与已导出文件，继续？",
            )
            != QMessageBox.Yes
        ):
            return
        removed = 0
        for path, _, _ in items:
            try:
                discard(path)
                removed += 1
            except (ExportBusy, ValueError, OSError):
                continue
        QMessageBox.information(
            self, "导出分段", f"清理完成 {removed} / {len(items)}。忙碌或无法访问的任务已跳过。"
        )

    def applyPolicy(self):
        days, quota, _ = self.parent().store.policy()
        new = (self.days.value(), self.limit.value() * 1024**2)
        if (new[0] < days or new[1] < quota) and QMessageBox.question(
            self, "缩减缓存", "将立即删除过期或超出上限的旧译文，继续？"
        ) != QMessageBox.Yes:
            return
        self.parent().store.configure(*new)
        self.refresh()
