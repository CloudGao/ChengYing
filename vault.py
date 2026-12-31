"""Native, per-account secret storage. No file or plaintext fallback."""
import ctypes as C
import hashlib
import subprocess
import sys
from translation_service import endpoint


class VaultError(Exception):
    pass


def target(url,model):
    endpoint(url)
    if not model or '\0' in model: raise ValueError('模型名称无效')
    return 'ChengYing/Translation/'+hashlib.sha256((url+'\0'+model).encode()).hexdigest()


def access(action,url,model,key=''):
    name=target(url,model)
    if action not in ('save','get','delete'): raise ValueError('未知操作')
    if action=='save' and not valid_key(key): raise ValueError('密钥为空、过长或含非法字符')
    try:
        method={'win32':_windows,'darwin':_mac,'linux':_linux}[sys.platform]
        result=method(action,name,key)
        if action=='get' and not valid_key(result): raise VaultError()
        return result
    except (OSError,ValueError,KeyError,AttributeError,subprocess.SubprocessError,VaultError):
        raise VaultError('系统密钥库不可用、未找到密钥或操作失败。可改用本次输入。') from None


def valid_key(key):
    return isinstance(key,str) and 0<len(key)<=2048 and key.isascii() and all(33<=ord(c)<=126 for c in key)


def _windows(action,name,key):
    from ctypes.wintypes import DWORD,FILETIME,LPWSTR
    class Credential(C.Structure):
        _fields_=[('Flags',DWORD),('Type',DWORD),('TargetName',LPWSTR),('Comment',LPWSTR),
                  ('LastWritten',FILETIME),('CredentialBlobSize',DWORD),('CredentialBlob',C.c_void_p),
                  ('Persist',DWORD),('AttributeCount',DWORD),('Attributes',C.c_void_p),
                  ('TargetAlias',LPWSTR),('UserName',LPWSTR)]
    api=C.WinDLL('Advapi32.dll',use_last_error=True)
    ptr=C.POINTER(Credential)
    api.CredReadW.argtypes=[LPWSTR,DWORD,DWORD,C.POINTER(ptr)]
    api.CredWriteW.argtypes=[ptr,DWORD]
    api.CredDeleteW.argtypes=[LPWSTR,DWORD,DWORD]
    api.CredFree.argtypes=[C.c_void_p]
    api.CredFree.restype=None
    if action=='get':
        item=ptr()
        if not api.CredReadW(name,1,0,C.byref(item)): raise VaultError()
        try:
            entry=item.contents
            if not entry.CredentialBlob or not 0<entry.CredentialBlobSize<=2048: raise VaultError()
            return C.string_at(entry.CredentialBlob,entry.CredentialBlobSize).decode('ascii')
        finally: api.CredFree(item)
    if action=='delete':
        if not api.CredDeleteW(name,1,0): raise VaultError()
        return
    blob=C.create_string_buffer(key.encode('ascii'))
    entry=Credential(Type=1,TargetName=name,CredentialBlobSize=len(key),Persist=2,
                     CredentialBlob=C.addressof(blob),UserName='ChengYing')
    try:
        if not api.CredWriteW(C.byref(entry),0): raise VaultError()
    finally: C.memset(blob,0,C.sizeof(blob))


def _linux(action,name,key):
    cmd={'save':['store','--label=ChengYing Translation'],'get':['lookup'],'delete':['clear']}[action]
    result=subprocess.run(['/usr/bin/secret-tool',*cmd,'application','ChengYing','profile',name],
                          input=key.encode('ascii') if action=='save' else b'',
                          stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=30,check=True)
    if action=='get': return result.stdout.rstrip(b'\n').decode('ascii')


def _mac(action,name,key):
    sec=C.CDLL('/System/Library/Frameworks/Security.framework/Security')
    core=C.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
    void,uint,string=C.c_void_p,C.c_uint32,C.c_char_p
    profile=name.encode()
    args=(None,len(profile),profile,len(b'ChengYing'),b'ChengYing')
    prefix=[void,uint,string,uint,string]
    sec.SecKeychainFindGenericPassword.argtypes=prefix+[C.POINTER(uint),C.POINTER(void),C.POINTER(void)]
    sec.SecKeychainAddGenericPassword.argtypes=prefix+[uint,string,void]
    sec.SecKeychainItemModifyAttributesAndData.argtypes=[void,void,uint,string]
    sec.SecKeychainItemDelete.argtypes=[void]
    sec.SecKeychainItemFreeContent.argtypes=[void,void]
    core.CFRelease.argtypes=[void]
    core.CFRelease.restype=None
    length,data,item=uint(),void(),void()
    get=action=='get'
    code=sec.SecKeychainFindGenericPassword(*args,C.byref(length) if get else None,
                                            C.byref(data) if get else None,C.byref(item))
    if code==-25300 and action=='save':
        if sec.SecKeychainAddGenericPassword(*args,len(key),key.encode(),None): raise VaultError()
        return
    if code: raise VaultError()
    try:
        if get:
            if not data or not 0<length.value<=2048: raise VaultError()
            return C.string_at(data,length.value).decode('ascii')
        if action=='delete': code=sec.SecKeychainItemDelete(item)
        else: code=sec.SecKeychainItemModifyAttributesAndData(item,None,len(key),key.encode())
        if code: raise VaultError()
    finally:
        if data: sec.SecKeychainItemFreeContent(None,data)
        if item: core.CFRelease(item)
