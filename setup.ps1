$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$true
Set-Location $PSScriptRoot
if (!(Test-Path .venv/Scripts/python.exe)) { python -m venv .venv }
$python='.venv/Scripts/python.exe'
& $python -m pip install -r requirements.lock --extra-index-url https://download.pytorch.org/whl/cu128 --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu --only-binary=llama-cpp-python
if (!(Test-Path libmpv-2.dll)) {
    curl.exe -fsSL -o mpv.7z https://github.com/shinchiro/mpv-winbuild-cmake/releases/download/20261210/mpv-dev-x86_64-20261210-git-afd386480c.7z
    if ((Get-FileHash mpv.7z).Hash -ne '9F7CB0C52E4E1297AA5AB2E33FE59273B81646A8D93B9361042D8D4C875D3AF5') { throw 'mpv archive mismatch' }
    tar -xf mpv.7z libmpv-2.dll
}
if ((Get-FileHash libmpv-2.dll).Hash -ne '0CDEA144D82472C0FA7B74E6184D30CBEA123D2BCAD9F4F8DEC9BDED4FCCB62A') { throw 'libmpv mismatch' }
if (!(Test-Path embed.zip)) { curl.exe -fsSL -o embed.zip https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip }
