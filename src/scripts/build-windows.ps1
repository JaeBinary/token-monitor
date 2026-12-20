# Builds .local\dist\token-monitor-setup.exe for publish-release.ps1: the PC program (window, agent and command line, Python and Qt
# included) wrapped into one installer. Needs Python 3.14 on PATH to build; PyInstaller and PySide6 are installed
# into .local\tools\pyinstaller from src\windows\packaging\requirements-build.txt (pinned, hash-checked).
param([string]$Tools)
$ErrorActionPreference='Stop'
$source=Split-Path -Parent $PSScriptRoot
$root=Split-Path -Parent $source
if (!$Tools) { $Tools=Join-Path $root '.local\tools' }
$packaging=Join-Path $source 'windows\packaging'

function Invoke-Checked([string]$Exe, [string[]]$Parameters) {
    & $Exe @Parameters
    if ($LASTEXITCODE -ne 0) { throw "Build command failed ($LASTEXITCODE): $Exe" }
}

$release=Get-Content -Raw -Encoding UTF8 -LiteralPath "$root\release.json" | ConvertFrom-Json
$agentVersion=(Select-String -LiteralPath "$source\windows\agent.py" -Pattern '^VERSION = "(.+)"').Matches[0].Groups[1].Value
if ($agentVersion -cne $release.version) {
    throw "release.json ($($release.version)) and src\windows\agent.py ($agentVersion) disagree on the version"
}

$venv=Join-Path $Tools 'pyinstaller'
$py=Join-Path $venv 'Scripts\python.exe'
if (!(Test-Path -LiteralPath $py)) {
    $python=(Get-Command python.exe -ErrorAction SilentlyContinue).Source
    if (!$python) { throw 'Python 3.14 is not on PATH.' }
    Invoke-Checked $python @('-m','venv',$venv)
}
Invoke-Checked $py @('-m','pip','install','--disable-pip-version-check','--quiet','-r',"$packaging\requirements-build.txt")

$work=Join-Path $root ('.local\build\pc-'+[guid]::NewGuid().ToString('N'))
[IO.Directory]::CreateDirectory($work) | Out-Null
$env:TOKEN_MONITOR_BUILD=$work
$env:QT_QPA_PLATFORM='offscreen'
try {
    Invoke-Checked $py @('-I','-B','-m','unittest','discover','-s',"$source\windows\tests")
    Invoke-Checked $py @('-I','-B',"$packaging\make_icon.py","$work\token-monitor.ico")
    Invoke-Checked $py @('-B','-m','PyInstaller','--noconfirm','--clean','--log-level','WARN',
        '--distpath',"$work\dist",'--workpath',"$work\build","$packaging\tokenmonitor.spec")
    # Single quotes inside: Windows PowerShell drops double quotes from native arguments.
    Invoke-Checked $py @('-c','import shutil, sys; shutil.make_archive(sys.argv[1], ''zip'', sys.argv[2])',
        "$work\payload","$work\dist\TokenMonitor")
    Invoke-Checked $py @('-B','-m','PyInstaller','--noconfirm','--log-level','WARN',
        '--distpath',"$work\setup",'--workpath',"$work\setup-build","$packaging\setup.spec")
    $out=Join-Path $root '.local\dist'
    [IO.Directory]::CreateDirectory($out) | Out-Null
    Copy-Item -LiteralPath "$work\setup\token-monitor-setup.exe" -Destination $out -Force
    $size=[math]::Round((Get-Item -LiteralPath "$out\token-monitor-setup.exe").Length / 1MB, 1)
    Write-Output "Setup: $out\token-monitor-setup.exe ($size MB)"
} finally {
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}
