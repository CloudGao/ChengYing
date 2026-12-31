import copy
import io
import json
from pathlib import Path
import shutil
import zipfile

import numpy as np
import pytest
import pysubs2

import extension as ext
from extension_host import VideoExtensions,layout
from plugin_ipc import Client

@pytest.fixture
def package(tmp_path):
    key=tmp_path/'publisher.pem'
    ext.keygen(key)
    install_dir=tmp_path/'installed'
    def make(sample='typography',body=None,new_key=False,**fields):
        folder=tmp_path/sample
        shutil.copytree(Path('sdk-examples')/sample,folder,dirs_exist_ok=True)
        if body: (folder/'plugin.py').write_text(body,encoding='utf8')
        manifest=folder/'manifest.json'
        m=json.loads(manifest.read_bytes())
        m.update(fields)
        manifest.write_text(json.dumps(m))
        file=tmp_path/(m['id']+str(m['version'])+'.cyp')
        signer=key
        if new_key:
            signer=tmp_path/'another.pem'
            ext.keygen(signer)
        info=ext.pack(folder,signer,file)
        return ext.install(file.read_bytes(),install_dir,info['sha256'])
    return make

def test_signer_and_rollback(package):
    one=package()
    two=package(version=2)
    assert one['publisher']==two['publisher']
    with pytest.raises(PermissionError): package(version=3,new_key=True)
    with pytest.raises(ValueError): ext.verified(one)
    ext.rollback(Path(two['path']))
    assert 'cue' in ext.verified(one)
    with pytest.raises(PermissionError):
        ext.install(Path(one['path']).read_bytes(),Path(one['path']).parent,'0'*64)

def test_reject_modified_and_extra_files(package):
    path=Path(package()['path'])
    with zipfile.ZipFile(path) as archive:
        parts={name:archive.read(name) for name in archive.namelist()}
    for key in ['plugin.py','manifest.json','LICENSE.txt','../plugin.py','/tmp/bad']:
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,'w') as archive:
            for name,data in {**parts,key:b'bad'}.items(): archive.writestr(name,data)
        with pytest.raises(ValueError): ext.inspect_bundle(buf.getvalue())
    with pytest.raises(ValueError): ext.inspect_bundle(b' '*(ext.MAX_BUNDLE+1))

@pytest.mark.parametrize('bad',[dict(api=2),dict(api=True),dict(id='con'),dict(permissions=['network']),
                                dict(devices=['cuda']),dict(platforms=['invalid']),dict(timeout_ms=0)])
def test_manifest_errors(package,bad):
    with pytest.raises(ValueError): package(**bad)

def test_topology(package):
    a=package(id='first',before=['second'])
    b=package(id='second')
    assert ext.order([b,a])==[a,b]
    with pytest.raises(ValueError): ext.order([a])
    b['manifest']['before']=['first']
    with pytest.raises(ValueError): ext.order([a,b])

def test_subtitles(package):
    item=package()
    cues=pysubs2.SSAFile()
    cues.append(pysubs2.SSAEvent(start=137,end=824,text='你好!'))
    result=layout([item],copy.deepcopy(cues),lambda:True)
    assert result[0].plaintext=='你好！'
    assert (result[0].start,result[0].end)==(137,824)
    assert cues[0].plaintext=='你好!'
    with pytest.raises(ValueError): Client(item,'cuda')
    with pytest.raises(InterruptedError): layout([item],cues,lambda:False)

def test_frame_time_and_pool_reconfiguration(package):
    body="""def frame(x,m):
    assert not x.flags.writeable
    assert x.strides[0]==m['stride']
    out=x.copy()
    out[:,:,0]=m['pts_us']//1000
    return out
"""
    item=package('cooltone',body)
    with Client(item,'cpu',epoch=9) as c:
        assert c.call('ping')=={}
        for w in [13,13,22]:
            rgb=np.zeros((19,w,3),np.uint8)
            out=c.frame(rgb,.123,.04)
            assert np.all(out[:,:,0]==123)
            assert rgb.sum()==0
        assert c.generation==5
    assert c.closed and c.pool is None

@pytest.mark.parametrize('body',[
    'def frame(x,m): raise MemoryError()',
    'def frame(x,m): return x[:1]',
    'def frame(x,m):\n import os\n os._exit(51)',
    'def frame(x,m):\n import time\n if m["generation"]>1: time.sleep(2)\n return x'
])
def test_failure_passthrough(package,body):
    d=package('cooltone',body,timeout_ms=50)
    group=VideoExtensions([d],'cpu')
    x=np.arange(300,dtype=np.uint8).reshape(10,10,3)
    try:
        assert group.frame(x,0,.033) is x
        assert group.status['cooltone'].startswith('bypassed')
        assert not group.items
        assert group.frame(x,.033,.033) is x
    finally:
        group.close()

def test_gpu_or_cpu_extension(package):
    from graph import Graph
    d=package('cooltone')
    graph=Graph({'extensions':[d]})
    try:
        x=np.full((17,23,3),100,np.uint8)
        out=graph.finish(graph.tensor(x))
        print('delegated device',graph.device,graph.extensions.status,flush=True)
        assert np.all(out==[90,100,112])
        assert graph.extensions.status['cooltone']=='ready '+graph.device
    finally:
        graph.extensions.close()
