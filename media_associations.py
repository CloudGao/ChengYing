"""Per-user Windows application registration. UserChoice remains controlled by Windows."""
import os
import sys
from pathlib import Path

APP = 'ChengYing.Cinema'
PROG = APP+'.Video'
CAP = r'Software\ChengYing\Cinema\Capabilities'
CLASSES = r'Software\Classes'
REGISTERED = r'Software\RegisteredApplications'


def launch_command(base):
    exe=Path(base)/'澄映.exe'
    if exe.is_file():
        return f'"{exe}" "%1"',f'"{exe}",0'
    python=Path(sys.executable).with_name('pythonw.exe')
    return f'"{python}" "{Path(base)/"player.py"}" "%1"',f'"{python}",0'


def register(base,selected,allowed,reg=None):
    if reg is None:
        import winreg as reg
    if not set(selected)<=set(allowed):
        raise ValueError('不支持的扩展名')
    def put(key,name,value,kind=reg.REG_SZ):
        with reg.CreateKey(reg.HKEY_CURRENT_USER,key) as k:
            reg.SetValueEx(k,name,0,kind,value)
    def drop(key,name):
        try:
            with reg.OpenKey(reg.HKEY_CURRENT_USER,key,0,reg.KEY_SET_VALUE) as k:
                reg.DeleteValue(k,name)
        except FileNotFoundError:
            pass
    command,icon=launch_command(base)
    if selected:
        put(REGISTERED,APP,CAP)
        put(CAP,'ApplicationName','澄映')
        put(CAP,'ApplicationDescription','澄映视频播放器')
        put(CAP,'ApplicationIcon',icon)
        put(CLASSES+'\\'+PROG,'','澄映视频')
        put(CLASSES+'\\'+PROG+r'\DefaultIcon','',icon)
        put(CLASSES+'\\'+PROG+r'\shell\open\command','',command)
    else:
        drop(REGISTERED,APP)
    for ext in allowed:
        key=CLASSES+'\\'+ext+r'\OpenWithProgids'
        if ext in selected:
            put(CAP+r'\FileAssociations',ext,PROG)
            put(key,PROG,b'',reg.REG_NONE)
        else:
            drop(CAP+r'\FileAssociations',ext)
            drop(key,PROG)


def selected_types(allowed):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,CAP+r'\FileAssociations') as key:
            for ext in allowed:
                try:
                    if winreg.QueryValueEx(key,ext)[0]==PROG:
                        yield ext
                except FileNotFoundError:
                    pass
    except FileNotFoundError:
        pass


def apply_types(selected,allowed):
    import ctypes
    register(Path(__file__).resolve().parent,selected,allowed)
    ctypes.windll.shell32.SHChangeNotify(0x08000000,0,None,None)
    if selected:
        os.startfile('ms-settings:defaultapps?registeredAppUser='+APP)
