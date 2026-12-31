from pathlib import Path
import struct,os,subprocess
from PySide6.QtCore import QBuffer,QIODevice
from PySide6.QtGui import QImage,QPainter
from PySide6.QtSvg import QSvgRenderer

def build(root):
    svg=QSvgRenderer('ChengYing.svg')
    assert svg.isValid()
    sizes=[16,20,24,32,40,48,64,96,128,256]
    header=struct.pack('<HHH',0,1,len(sizes))
    pixels=bytearray()
    for size in sizes:
        image=QImage(size,size,QImage.Format_ARGB32)
        image.fill(0)
        painter=QPainter(image)
        svg.render(painter)
        painter.end()
        buffer=QBuffer()
        buffer.open(QIODevice.WriteOnly)
        assert image.save(buffer,'PNG')
        data=bytes(buffer.data())
        header+=struct.pack('<BBBBHHII',size%256,size%256,0,0,1,32,len(data),6+16*len(sizes)+len(pixels))
        pixels.extend(data)
    icon=root/'ChengYing.ico'
    icon.write_bytes(header+pixels)
    compiler=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    subprocess.run([compiler,'/nologo','/platform:x64','/target:winexe','/optimize+',f'/win32icon:{icon}',f'/out:{root/"澄映.exe"}','ChengYing.cs'],check=True)

if __name__=='__main__': build(Path('dist/ChengYing'))
