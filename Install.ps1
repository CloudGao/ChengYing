[CmdletBinding()]
param(
    [ValidateSet('Install','Rollback','Recover')]
    [string]$Action='Install',
    [string]$Root=(Join-Path $env:LOCALAPPDATA 'ChengYing'),
    [string]$ShortcutDirectory=[Environment]::GetFolderPath('Desktop'),
    [switch]$NoShortcut
)
$ErrorActionPreference='Stop'
$appName=([string][char]0x6F84)+[char]0x6620+'.exe'
$Root=[IO.Path]::GetFullPath($Root).TrimEnd('\')
if (-not $Root -or $Root -match '^[A-Za-z]:$') { throw 'Choose an application directory.' }
$target=Join-Path $Root 'app'
$previous=Join-Path $Root 'previous'
$swap=Join-Path $Root '.chengying-swap'
$source=[IO.Path]::GetFullPath($PSScriptRoot).TrimEnd('\')
if ($Root.StartsWith($source+'\',[StringComparison]::OrdinalIgnoreCase) -or $Root -eq $source) {
    throw 'The installation root must be outside the portable folder.'
}
function Assert-PlayerFolder([string]$Directory) {
    $item=Get-Item -LiteralPath $Directory -Force
    if (-not $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Unexpected directory type at $Directory"
    }
    foreach ($name in 'player.py','python.exe','pythonw.exe','assets.py','models.lock.json','Install.ps1') {
        if (-not (Test-Path -LiteralPath (Join-Path $Directory $name) -PathType Leaf)) {
            throw "Missing $name in $Directory"
        }
    }
    if (-not (Test-Path -LiteralPath (Join-Path $Directory $appName) -PathType Leaf) -and
        -not (Test-Path -LiteralPath (Join-Path $Directory 'Start.cmd') -PathType Leaf)) {
        throw "Missing application launcher in $Directory"
    }
}
function Test-PlayerModels([string]$Directory) {
    Assert-PlayerFolder $Directory
    & (Join-Path $Directory 'python.exe') (Join-Path $Directory 'assets.py') --manifest-only
    if ($LASTEXITCODE -ne 0) { throw 'Model verification failed' }
}
function Complete-PlayerSwap {
    if (-not (Test-Path -LiteralPath $swap)) { return }
    if (-not (Test-Path -LiteralPath $target)) {
        [IO.Directory]::Move($swap,$target)
        return
    }
    if (Test-Path -LiteralPath $previous) {
        $archive=Join-Path $Root ('archive-'+[guid]::NewGuid().ToString('N'))
        [IO.Directory]::Move($previous,$archive)
        Write-Output "Older version retained in $archive"
    }
    [IO.Directory]::Move($swap,$previous)
}
if ($Action -eq 'Install') { Assert-PlayerFolder $source }
[IO.Directory]::CreateDirectory($Root) | Out-Null
if ((Get-Item -LiteralPath $Root -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
    throw 'Choose a local installation directory without a junction.'
}
$lock=[IO.File]::Open((Join-Path $Root '.chengying-lock'),'OpenOrCreate','ReadWrite','None')
try {
    foreach ($path in $target,$previous,$swap) {
        if (Test-Path -LiteralPath $path) { Assert-PlayerFolder $path }
    }
    Complete-PlayerSwap
    if ($Action -eq 'Recover') {
        Assert-PlayerFolder $target
        Write-Output "Active directory $target"
        return
    }
    if (-not $NoShortcut) {
        if (-not (Test-Path -LiteralPath $ShortcutDirectory -PathType Container)) {
            throw 'Invalid shortcut location'
        }
        $linkPath=Join-Path $ShortcutDirectory 'ChengYing.lnk'
        $link=(New-Object -ComObject WScript.Shell).CreateShortcut($linkPath)
        if ((Test-Path -LiteralPath $linkPath) -and $link.TargetPath -notin @((Join-Path $target 'pythonw.exe'),(Join-Path $target $appName))) {
            throw 'A shortcut for another installation already exists.'
        }
    }
    if ($Action -eq 'Rollback') {
        Assert-PlayerFolder $target
        Test-PlayerModels $previous
        $candidate=$previous
    } else {
        $candidate=Join-Path $Root ('staging-'+[guid]::NewGuid().ToString('N'))
        Write-Output "Staging in $candidate"
        Copy-Item -LiteralPath $source -Destination $candidate -Recurse -Force
        Test-PlayerModels $candidate
    }
    if (Test-Path -LiteralPath $target) { [IO.Directory]::Move($target,$swap) }
    try { [IO.Directory]::Move($candidate,$target) }
    finally { Complete-PlayerSwap }
    if (-not $NoShortcut) {
        $modern=Test-Path -LiteralPath (Join-Path $target $appName)
        $link.TargetPath=if ($modern) {Join-Path $target $appName} else {Join-Path $target 'pythonw.exe'}
        $link.WorkingDirectory=$target
        $link.Arguments=if ($modern) {''} else {'player.py'}
        $link.IconLocation=$link.TargetPath+',0'
        $link.Save()
    }
    Write-Output "Active directory $target"
}
finally { $lock.Dispose() }
