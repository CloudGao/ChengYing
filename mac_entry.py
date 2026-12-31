"""Finder entry point. Dispatch frozen child protocols before loading Qt."""
import multiprocessing
import sys
from pathlib import Path


def load_mpv(frameworks):
    """python-mpv 1.0.8 calls find_library even for a bundled libmpv."""
    import ctypes.util
    library=frameworks/'libmpv.2.dylib'
    if not library.is_file() or not library.resolve().is_relative_to(frameworks.resolve()):
        raise RuntimeError('Missing bundled libmpv.2.dylib')
    original=ctypes.util.find_library
    try:
        ctypes.util.find_library=lambda name: str(library) if name=='mpv' else original(name)
        import mpv
        return mpv
    finally:
        ctypes.util.find_library=original


def run():
    multiprocessing.freeze_support()
    args=sys.argv[1:]
    if getattr(sys,'frozen',False):
        if args==['--worker']:
            import worker
            worker.main()
            return 0
        if args==['--speech']:
            import speech
            speech.main()
            return 0
        load_mpv(Path(sys._MEIPASS))

    from PySide6.QtCore import QEvent, QTimer, QStandardPaths
    from PySide6.QtWidgets import QApplication
    import player

    class Application(QApplication):
        window=None
        pending=None

        def event(self,event):
            if event.type()!=QEvent.FileOpen:
                return super().event(event)
            url=event.url()
            if not url.isLocalFile(): return False
            if self.pending is None: self.pending=[]
            self.pending.append(url.toLocalFile())
            if self.window is not None: QTimer.singleShot(0,self.flush)
            return True

        def flush(self):
            if self.pending:
                files,self.pending=self.pending,[]
                self.window.add(list(dict.fromkeys(files)))

    app=Application(sys.argv)
    app.setApplicationName('ChengYing')
    if args==['--verify-bundle']:
        import mac_smoke
        QStandardPaths.setTestModeEnabled(True)
        mac_smoke.verify(app,player,menus)
        return 0
    app.window=player.Player()
    app.menu=menus(app.window)
    app.window.show()
    app.pending=[p for p in args if p!='--safe-mode']+(app.pending or [])
    app.flush()
    return app.exec()


def menus(window):
    from PySide6.QtGui import QKeySequence,QAction
    from PySide6.QtWidgets import QMenuBar
    from player import ShortcutEditor
    bar=QMenuBar()
    bar.setNativeMenuBar(True)
    def action(menu,name,slot,shortcut=None,role=None):
        item=menu.addAction(name)
        if role: item.setMenuRole(role)
        if shortcut: item.setShortcut(QKeySequence(shortcut))
        item.triggered.connect(lambda checked=False:slot())
    files=bar.addMenu('文件')
    action(files,'打开影片…',window.choose,QKeySequence.StandardKey.Open)
    action(files,'关闭窗口',window.close,QKeySequence.StandardKey.Close)
    action(files,'快捷键设置…',lambda:ShortcutEditor(window).exec(),
           QKeySequence.StandardKey.Preferences,QAction.MenuRole.PreferencesRole)
    action(files,'退出澄映',window.close,QKeySequence.StandardKey.Quit,QAction.MenuRole.QuitRole)
    play=bar.addMenu('播放')
    action(play,'播放或暂停',window.pause)
    action(play,'后退 5 秒',lambda:window.seek(window.position-5))
    action(play,'前进 5 秒',lambda:window.seek(window.position+5))
    view=bar.addMenu('显示')
    action(view,'切换全屏',window.full,'Ctrl+Meta+F')
    action(view,'增强面板',window.panel)
    action(view,'双语字幕',lambda:window.showSubs(2))
    return bar


if __name__=='__main__':
    sys.exit(run())
