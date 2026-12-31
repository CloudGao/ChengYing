"""Development publisher. Private key stays outside the distributable tree."""
import json
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization


def main():
    keyfile=Path('build/keys/official-development.key')
    keyfile.parent.mkdir(exist_ok=True,parents=True)
    if not keyfile.exists():
        with keyfile.open('xb') as f:
            f.write(Ed25519PrivateKey.generate().private_bytes_raw())
    key=Ed25519PrivateKey.from_private_bytes(keyfile.read_bytes())
    public=key.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)
    print('Development public key',public.hex())
    import sdk
    if sdk.OFFICIAL_KEY!=public.hex(): raise SystemExit('Pin the development public key before signing')
    versions={'p1':(1,3),'p2':(96,128),'p3':(1,2),'p4':(.8,1),
              'p5':(.88,.83),'p6':(.75,1),'p7':(.18,.22)}
    for pid,(name,nodes,parameter,low,high) in sdk.CATALOG.items():
        previous,current=versions[pid]
        for version,value in ((1,previous),(2,current)):
            dest=Path('sdk-examples/official-v1' if version==1 else 'plugins')
            dest.mkdir(parents=True,exist_ok=True)
            data=dict(api=1,id=pid,name=name,nodes=nodes,version=version,settings={parameter:value})
            data['signature']=key.sign(sdk.official_bytes(data)).hex()
            sdk.verify_official(data,pid)
            (dest/(pid+'.json')).write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf8')


if __name__=='__main__': main()
