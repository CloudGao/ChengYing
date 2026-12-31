"""Opt-in PyPI metadata audit for the macOS 14.4 arm64 CPython 3.11 lock."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import urllib.request
from packaging.tags import mac_platforms,cpython_tags,compatible_tags
from packaging.utils import parse_wheel_filename

platforms=list(mac_platforms((14,4),'arm64'))
tags=set(cpython_tags((3,11),['cp311'],platforms))|set(compatible_tags((3,11),'cp311',platforms))


def matching(name,hashes,files):
    for item in files:
        if item['yanked'] or item['digests']['sha256'] not in hashes: continue
        filename=item['filename']
        if name=='llama-cpp-python':
            if item['packagetype']=='sdist': return filename
        elif filename.endswith('.whl') and tags & parse_wheel_filename(filename)[3]:
            return filename
    raise ValueError(f'No compatible pinned distribution for {name}')


def check(line):
    parts=line.split()
    name,version=parts[0].split('==')
    hashes={part.split(':',1)[1] for part in parts[1:] if part.startswith('--hash=sha256:')}
    with urllib.request.urlopen(f'https://pypi.org/pypi/{name}/{version}/json',timeout=30) as reply:
        return matching(name,hashes,json.load(reply)['urls'])


if __name__=='__main__':
    text=Path('macos.lock').read_text('utf8').replace('\\\n',' ')
    pins=[line for line in text.splitlines() if re.match(r'^[\w.-]+==',line)]
    if not pins: raise ValueError('Empty lock')
    with ThreadPoolExecutor(5) as pool:
        for result in pool.map(check,pins): print(result,flush=True)
