"""Signed v1 packages. Validation never imports code from a package."""
from __future__ import annotations

import hashlib
import io
import json
import os
import platform
import re
import sys
import tempfile
import zipfile
from pathlib import Path

MAX_FILE = 512 * 1024
MAX_BUNDLE = 2 * 1024 * 1024
PARTS = ('manifest.json', 'plugin.py', 'LICENSE.txt')
SIGNATURE = ('publisher.der', 'signature.bin')
PERMISSIONS = {
    'video.transform': {'video.read', 'video.write', 'compute.request'},
    'subtitle.layout': {'subtitle.read', 'subtitle.write'},
}

def platform_id():
    arch = platform.machine().lower()
    arch = {'amd64': 'x64', 'x86_64': 'x64', 'aarch64': 'arm64'}.get(arch, arch)
    return {'win32':'windows', 'darwin':'macos', 'linux':'linux'}[sys.platform] + '-' + arch

def digest(data):
    return hashlib.sha256(data).hexdigest()

def signed_content(parts):
    return json.dumps({k:digest(parts[k]) for k in PARTS}, sort_keys=True).encode()

def check_manifest(m):
    fields = {'api','id','version','name','type','platforms','permissions','devices',
              'timeout_ms','before','after'}
    if not isinstance(m,dict) or set(m)!=fields or type(m['api'])!=int or m['api']!=1:
        raise ValueError('插件协议版本或清单字段不支持')
    if type(m['version'])!=int or not 1<=m['version']<=2147483647:
        raise ValueError('版本必须为正整数')
    if not isinstance(m['name'],str) or not re.fullmatch(r'[\w .-]{1,60}',m['name']):
        raise ValueError('名称无效')
    for key in ('platforms','devices','before','after','permissions'):
        items=m[key]
        if not isinstance(items,list) or len(items)>32 or not all(isinstance(s,str) for s in items) or len(set(items))!=len(items):
            raise ValueError('无效的插件列表字段')
    for identifier in [m['id'],*m['before'],*m['after']]:
        if not isinstance(identifier,str) or not re.fullmatch(r'[a-z][a-z0-9_]{1,39}',identifier):
            raise ValueError('插件 ID 无效')
        if identifier in {'con','prn','aux','nul'} or re.fullmatch(r'(com|lpt)[1-9]',identifier):
            raise ValueError('保留的插件 ID')
    if not isinstance(m['type'],str) or m['type'] not in PERMISSIONS or set(m['permissions'])!=PERMISSIONS[m['type']]:
        raise ValueError('类型与权限不匹配')
    if platform_id() not in m['platforms']:
        raise ValueError('当前平台不支持')
    if not m['devices'] or set(m['devices'])-{'cpu','cuda','mps'}:
        raise ValueError('设备类型不支持')
    if m['type']=='subtitle.layout' and m['devices']!=['cpu']:
        raise ValueError('字幕排版需要 CPU')
    if type(m['timeout_ms'])!=int or not 1<=m['timeout_ms']<=5000:
        raise ValueError('无效的时限')
    return m

def keygen(private_path):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization as s
    key=Ed25519PrivateKey.generate()
    with os.fdopen(os.open(private_path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'wb') as out:
        out.write(key.private_bytes(s.Encoding.PEM,s.PrivateFormat.PKCS8,s.NoEncryption()))
    return digest(key.public_key().public_bytes(s.Encoding.DER,s.PublicFormat.SubjectPublicKeyInfo))

def pack(folder,private_path,output):
    from cryptography.hazmat.primitives import serialization as s
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    key=s.load_pem_private_key(Path(private_path).read_bytes(),password=None)
    if not isinstance(key,Ed25519PrivateKey): raise ValueError('需要 Ed25519 密钥')
    parts={name:(Path(folder)/name).read_bytes() for name in PARTS}
    check_manifest(json.loads(parts['manifest.json']))
    parts['publisher.der']=key.public_key().public_bytes(s.Encoding.DER,s.PublicFormat.SubjectPublicKeyInfo)
    parts['signature.bin']=key.sign(signed_content(parts))
    result=io.BytesIO()
    with zipfile.ZipFile(result,'w') as archive:
        for name,value in parts.items(): archive.writestr(name,value)
    info,_=inspect_bundle(result.getvalue())
    with open(output,'xb') as f: f.write(result.getvalue())
    return info

def read_bundle(path):
    with open(path,'rb') as f: return f.read(MAX_BUNDLE+1)

def inspect_bundle(data):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.serialization import load_der_public_key
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    if len(data)>MAX_BUNDLE: raise ValueError('安装包过大')
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if sorted(archive.namelist())!=sorted(PARTS+SIGNATURE):
            raise ValueError('缺少文件、存在重复或非法路径')
        for part in archive.infolist():
            if part.file_size>MAX_FILE or part.flag_bits & 1 or part.compress_type!=zipfile.ZIP_STORED:
                raise ValueError('仅允许未压缩、未加密的限长文件')
        parts={name:archive.read(name) for name in PARTS+SIGNATURE}
    key=load_der_public_key(parts['publisher.der'])
    if not isinstance(key,Ed25519PublicKey): raise ValueError('签名类型不支持')
    try: key.verify(parts['signature.bin'],signed_content(parts))
    except InvalidSignature as e: raise ValueError('签名校验失败') from e
    manifest=check_manifest(json.loads(parts['manifest.json']))
    if not parts['LICENSE.txt'].decode().strip(): raise ValueError('未提供许可证')
    code=parts['plugin.py'].decode('utf-8-sig')
    if not code.strip(): raise ValueError('空插件')
    return dict(manifest=manifest,publisher=digest(parts['publisher.der']),sha256=digest(data)),code

def verified(descriptor):
    data=read_bundle(descriptor['path'])
    if digest(data)!=descriptor['sha256']: raise ValueError('插件内容已经变化，需要重新授权')
    info,code=inspect_bundle(data)
    if info['manifest']!=descriptor['manifest'] or info['publisher']!=descriptor['publisher']:
        raise ValueError('插件身份不匹配')
    return code

def atomic_write(path,data):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        scratch=Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            f.close()
            scratch.replace(path)
        finally:
            f.close()
            scratch.unlink(missing_ok=True)

def install(data,folder,approved_sha):
    info,_=inspect_bundle(data)
    if approved_sha!=info['sha256']: raise PermissionError('授权与安装包不一致')
    folder.mkdir(parents=True,exist_ok=True)
    target=folder/(info['manifest']['id']+'.cyp')
    if target.exists():
        old=read_bundle(target)
        current,_=inspect_bundle(old)
        if current['publisher']!=info['publisher']: raise PermissionError('升级签名者不一致')
        if current['manifest']['version']>=info['manifest']['version']: raise ValueError('版本未提升')
        atomic_write(target.with_suffix('.previous'),old)
    atomic_write(target,data)
    return dict(info,path=str(target))

def rollback(path):
    backup=path.with_suffix('.previous')
    old,_=inspect_bundle(read_bundle(backup))
    current,_=inspect_bundle(read_bundle(path))
    if old['publisher']!=current['publisher'] or old['manifest']['id']!=current['manifest']['id']:
        raise PermissionError('备份身份不匹配')
    backup.replace(path)

def order(descriptors):
    by_id={x['manifest']['id']:x for x in descriptors}
    if len(by_id)!=len(descriptors): raise ValueError('重复插件')
    pending={k:set() for k in by_id}
    for key,entry in by_id.items():
        m=entry['manifest']
        for target in m['before']+m['after']:
            if target not in by_id or by_id[target]['manifest']['type']!=m['type']:
                raise ValueError('插件依赖缺失或类型不符')
        pending[key].update(m['after'])
        for target in m['before']: pending[target].add(key)
    result=[]
    while pending:
        ready=sorted(k for k,deps in pending.items() if not deps)
        if not ready: raise ValueError('插件依赖成环')
        for key in ready:
            result.append(by_id[key])
            del pending[key]
        for deps in pending.values(): deps.difference_update(ready)
    return result

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    commands=parser.add_subparsers(dest='cmd',required=True)
    commands.add_parser('keygen').add_argument('key')
    build=commands.add_parser('pack')
    for name in ('folder','key','out'): build.add_argument(name)
    commands.add_parser('inspect').add_argument('file')
    args=parser.parse_args()
    if args.cmd=='keygen': print(keygen(args.key))
    elif args.cmd=='pack': print(json.dumps(pack(args.folder,args.key,args.out)))
    else: print(json.dumps(inspect_bundle(read_bundle(args.file))[0]))
