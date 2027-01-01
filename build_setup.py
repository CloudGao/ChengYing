"""Build the small Windows installer from a clean public checkout."""
import hashlib
import os
from pathlib import Path
import subprocess
from urllib.parse import urlsplit
import zipfile

import windows_app


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def mpv_archive(out):
    archives = []
    for row in Path('windows-downloads.txt').read_text().splitlines():
        expected, url = row.split()
        parsed = urlsplit(url)
        if parsed.scheme != 'https' or len(bytes.fromhex(expected)) != 32:
            raise ValueError(row)
        if parsed.path.endswith('.7z') and url.startswith('https://github.com/shinchiro/mpv-winbuild-cmake/releases/download/'):
            archives.append((expected.lower(), url))
        elif parsed.hostname not in ('www.python.org', 'files.pythonhosted.org') or not parsed.path.endswith(('.zip', '.whl')):
            raise ValueError(row)
    (expected, url), = archives
    cache = Path(os.environ.get('CHENGYING_DOWNLOAD_CACHE', out / 'cache'))
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / expected
    if not archive.exists():
        temp = archive.with_suffix('.part')
        subprocess.run(['curl.exe', '-q', '-fsSL', '--proto', '=https', '--proto-redir', '=https',
                        '--retry', '2', '--max-time', '900', '-o', temp, url], check=True)
        if digest(temp) != expected:
            raise ValueError('mpv download checksum mismatch')
        temp.replace(archive)
    if digest(archive) != expected:
        raise ValueError('mpv cache checksum mismatch')
    return archive


def build():
    out = Path('dist')
    out.mkdir(exist_ok=True)
    archive = mpv_archive(out)
    windows_app.build(out)
    # Only use a clean checkout. Models, runtime wheels and test media stay out.
    with zipfile.ZipFile(out/'payload.zip', 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.write(out/'澄映.exe', '澄映.exe')
        for mask in ['*.py', '*.json', '*.txt', 'LICENSE', 'THIRD_PARTY.md', 'README.md',
                     'themes/*.json', 'themes/*.cytheme', 'plugins/*.json', 'docs/*.md', 'face_assets/*.txt']:
            for path in sorted(Path('.').glob(mask)):
                if not path.name.startswith('test_'):
                    z.write(path)
    compiler = Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    exe = out/'ChengYing-Windows-x64-Setup.exe'
    subprocess.run([compiler, '/nologo', '/platform:x64', '/optimize+', '/target:exe',
                    '/define:EMBED_MPV', '/r:System.IO.Compression.dll', '/r:System.IO.Compression.FileSystem.dll',
                    '/resource:dist\\payload.zip,payload', f'/resource:{archive},mpv',
                    '/win32icon:dist\\ChengYing.ico', f'/out:{exe}', 'Setup.cs'], check=True)
    (out/'SHA256SUMS').write_text(f'{digest(exe)}  {exe.name}\n', encoding='ascii')
    print(exe, exe.stat().st_size)


if __name__ == '__main__':
    build()
