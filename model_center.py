"""模型管理窗口及后台下载任务。"""

import threading
from pathlib import Path
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)
import asr_engines
import assets
import general_models as gm
from player_widgets import button, combo


class ModelCenter(QDialog):
    progress = Signal(str, int, int)
    finishedTask = Signal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("模型管理")
        self.resize(480, 460)
        self.busy = False
        self.stop = threading.Event()
        outer = QVBoxLayout(self)
        self.options = QWidget()
        outer.addWidget(self.options)
        l = QVBoxLayout(self.options)
        self.choice = combo(
            l,
            [
                "基础模型 · Tiny 与 Qwen 0.5B",
                "听写 · Whisper large-v3-turbo",
                "翻译 · Qwen 1.5B",
                "历史听写 · Tiny 2023-03-23",
                "历史翻译 · Qwen2 0.5B",
            ],
        )
        self.where = QLabel()
        self.where.setWordWrap(True)
        self.where.setTextFormat(Qt.PlainText)
        l.addWidget(self.where)
        self.browse = button(l, "选择可选模型目录…", self.choose)
        actions = QHBoxLayout()
        l.addLayout(actions)
        button(actions, "校验", lambda: self.start("verify"))
        button(actions, "离线导入…", lambda: self.start("import"))
        button(actions, "模型下载链接", self.links)
        row = QHBoxLayout()
        l.addLayout(row)
        self.optionalButtons = [
            button(row, label, lambda a=action: self.start(a))
            for label, action in [
                ("移至回收区", "retire"),
                ("恢复", "restore"),
                ("永久删除回收项", "remove"),
            ]
        ]
        versions = QHBoxLayout()
        l.addLayout(versions)
        self.activate = button(versions, "校验并启用此版本", lambda: self.start("activate"))
        self.bundled = button(versions, "切回基础版本", lambda: self.start("bundled"))
        self.choice.currentIndexChanged.connect(self.refresh)
        self.bar = QProgressBar()
        outer.addWidget(self.bar)
        self.status = QLabel("模型需自行下载。查看链接和保存位置后，按目录放置或离线导入。")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        outer.addWidget(self.status)
        self.pause = button(outer, "暂停传输", self.cancel)
        self.pause.setEnabled(False)
        button(outer, "关闭", self.reject)
        self.progress.connect(self.report)
        self.finishedTask.connect(self.doneTask)
        self.refresh()

    def refresh(self):
        self.name = [None, "turbo", assets.QUALITY, assets.TINY_OLD, assets.QWEN_OLD][
            self.choice.currentIndex()
        ]
        version = self.name in (assets.TINY_OLD, assets.QWEN_OLD)
        self.activate.setVisible(version)
        self.bundled.setVisible(version)
        self.browse.setEnabled(bool(self.name))
        for btn in self.optionalButtons:
            btn.setEnabled(bool(self.name))
        if self.name:
            existing = assets.extra_path(self.name, self.parent().modelRoot)
            self.folder = (
                Path(self.parent().modelRoot)
                if self.parent().modelRoot
                else (existing.parent if existing else Path.home() / ".chengying" / "Models")
            )
            rows = assets.optional_entries(self.name)
        else:
            self.folder = assets.BASIC
            rows = list(assets.base_entries())
        total = sum(row["bytes"] for _, row, _ in rows)
        saved = sum(
            p.stat().st_size
            for rel, row, _ in rows
            if (p := assets.partial(self.folder / rel, row)).is_file()
        )
        found = sum((self.folder / rel).is_file() for rel, _, _ in rows)
        self.where.setText(
            f"{self.folder}\n已有文件 {found}/{len(rows)} · 模型 {total / 1024**2:.1f} MiB · 暂存 {saved / 1024**2:.1f} MiB"
        )

        if version:
            chosen = (
                self.parent().tinyRevision
                if self.name == assets.TINY_OLD
                else self.parent().qwenRevision
            )
            self.where.setText(
                self.where.text() + ("\n当前默认使用此版本" if chosen else "\n当前默认使用基础版本")
            )

    def links(self):
        from PySide6.QtWidgets import QTextBrowser
        from html import escape

        dlg = QDialog(self)
        dlg.setWindowTitle("模型下载链接与保存位置")
        dlg.resize(730, 540)
        view = QTextBrowser()
        view.setOpenExternalLinks(True)
        QVBoxLayout(dlg).addWidget(view)
        parts = [
            "<h2>按需下载</h2>普通播放无需模型。点击文件名用浏览器下载，按显示的相对路径保存，必要时改名。请先阅读来源许可。放好后重启播放器。"
        ]

        def group(title, folder, entries):
            parts.append(f"<h3>{escape(title)}</h3><p>{escape(str(folder))}</p>")
            seen = set()
            for rel, size, url in entries:
                repo = url.split("/resolve/")[0].split("/releases/download/")[0]
                if repo not in seen:
                    parts.append(f'<p><a href="{escape(repo)}">{escape(repo)}</a></p>')
                    seen.add(repo)
                parts.append(
                    f'<a href="{escape(url)}">{escape(str(rel))}</a> · {size / 1048576:.2f} MiB<br>'
                )

        rows = assets.optional_entries(self.name) if self.name else assets.base_entries()
        group(self.choice.currentText(), self.folder, ((r, m["bytes"], u) for r, m, u in rows))
        for title, names in [
            ("高质量视频处理 · 需全部五项", gm.VIDEO.values()),
            ("Whisper large-v3", gm.ASR),
            ("Qwen 7B", [gm.LLM]),
        ]:
            group(title, gm.ROOT, ((n, gm.LOCK[n][0], gm.LOCK[n][2]) for n in names))
        parts.append(
            "<p>轻量 .pt、定制 ArtCNN 和实时补帧派生文件暂无公开下载地址。以下扩展识别引擎还需相应运行库。</p>"
        )
        from install_asr import lock

        for key, (repo, rev, files) in lock.items():
            group(
                asr_engines.NAMES[key],
                asr_engines.ROOT / key,
                (
                    (n, m[0], f"https://huggingface.co/{repo}/resolve/{rev}/{n}")
                    for n, m in files.items()
                ),
            )
        view.setHtml("".join(parts))
        dlg.exec()

    def choose(self):
        folder = QFileDialog.getExistingDirectory(self, "选择可选模型目录", str(self.folder))
        if folder:
            self.parent().modelRoot = folder
            self.parent().settings.setValue("models/folder", folder)
            self.parent().refreshModels()
            self.refresh()

    def start(self, action):
        if self.busy:
            return
        src = None
        folder, name = self.folder, self.name
        if action == "import":
            src = QFileDialog.getExistingDirectory(self, "选择包含模型文件或子目录的目录")
            if not src:
                return
        if action in ("retire", "remove"):
            prompt = (
                "将所选模型移至同目录的回收区？"
                if action == "retire"
                else "永久删除回收区内所选模型的文件？此操作无法撤销。"
            )
            if QMessageBox.question(self, "模型管理", prompt) != QMessageBox.Yes:
                return
        if action != "verify" and self.parent().speech:
            self.status.setText("请先停止当前字幕任务")
            return
        self.action = action
        self.busy = True
        self.options.setEnabled(False)
        self.stop.clear()
        self.pause.setEnabled(action in ("import", "verify"))
        self.status.setText("正在处理…")
        self.bar.setRange(0, 0)

        def work():
            try:
                if action == "bundled":
                    for rel, row in assets.inventory():
                        if rel.parts[1] == ("tiny" if name == assets.TINY_OLD else "qwen.gguf"):
                            assets.verify(assets.BASIC / rel.relative_to("models"), row)
                    message = "校验通过，已切回基础版本"
                elif action == "activate":
                    assets.optional(folder, name=name, progress=self.progress.emit)
                    message = "校验通过，已启用历史版本"
                elif action in ("retire", "remove", "restore"):
                    assets.retire(
                        folder, name, restore=action == "restore", remove=action == "remove"
                    )
                    message = {
                        "retire": "已移至回收区",
                        "remove": "已永久删除回收项",
                        "restore": "校验通过，已恢复",
                    }[action]
                else:
                    args = dict(source=src, progress=self.progress.emit, cancel=self.stop)
                    if name:
                        assets.optional(folder, name=name, **args)
                    else:
                        assets.install_group(folder, list(assets.base_entries()), **args)
                    message = "校验通过" if action == "verify" else "安装完成，校验通过"
            except assets.TransferPaused:
                message = "操作已暂停。"
            except FileExistsError:
                message = "目标已存在，请先处理当前版本或回收项"
            except FileNotFoundError:
                message = "缺少模型文件，请检查所选模型目录"
            except ValueError as exc:
                message = "校验失败 · " + str(exc)[:80]
            except Exception:
                message = "处理失败，请检查可用空间和目录权限。"
            self.finishedTask.emit(message)

        threading.Thread(target=work, daemon=True).start()

    def report(self, name, count, total):
        self.bar.setRange(0, 1000 if total else 0)
        if total:
            self.bar.setValue(int(1000 * count / total))
        self.status.setText(
            f"{name} · {count / 1024**2:.1f} / {total / 1024**2:.1f} MiB"
            if total
            else "正在校验 " + name
        )

    def doneTask(self, message):
        self.busy = False
        self.options.setEnabled(True)
        self.pause.setEnabled(False)
        self.bar.setRange(0, 1000)
        self.bar.setValue(1000 if "通过" in message else 0)
        if self.action in ("activate", "bundled") and message.startswith("校验通过"):
            if self.parent().speech:
                message = "字幕任务正在运行，暂未切换版本"
            else:
                self.parent().selectRevision(self.name, self.action == "activate")
        self.status.setText(message)
        self.parent().refreshModels()
        self.refresh()

    def cancel(self):
        self.stop.set()
        self.status.setText("等待当前读写结束…")

    def reject(self):
        if self.busy:
            self.cancel()
        else:
            super().reject()
