# Builds .local\dist\token-monitor.apk with the JDK and Android tools from prepare-tools.ps1.
# publish-release.ps1 then attaches it to a GitHub release; binaries are not committed.
# The signing key is created on first use under %LOCALAPPDATA%\TokenMonitor\signing, outside the source tree.
param([string]$Tools, [switch]$SideBySide)
$ErrorActionPreference='Stop'
$source=Split-Path -Parent $PSScriptRoot
$root=Split-Path -Parent $source
if (!$Tools) { $Tools=Join-Path $root '.local\tools' }
$platform=Join-Path $Tools 'platform\android-11\android.jar'
$toolsDir=Join-Path $Tools 'tools\android-14'
$javaDir=Join-Path $Tools 'java\jdk-17.0.21.1+2\bin'
if (!(Test-Path -LiteralPath $platform) -or !(Test-Path -LiteralPath "$javaDir\java.exe")) { throw 'Run src\scripts\prepare-tools.ps1 first.' }

function Invoke-Checked([string]$Exe, [string[]]$Parameters) {
    & $Exe @Parameters
    if ($LASTEXITCODE -ne 0) { throw "Build command failed ($LASTEXITCODE): $Exe" }
}

$release=Get-Content -Raw -Encoding UTF8 -LiteralPath "$root\release.json" | ConvertFrom-Json
[xml]$manifest=Get-Content -Raw -Encoding UTF8 -LiteralPath "$source\android\AndroidManifest.xml"
if ($manifest.manifest.versionName -cne $release.version -or [int]$manifest.manifest.versionCode -ne $release.androidCode) {
    throw 'release.json and AndroidManifest.xml disagree on the version'
}

$keyDir=Join-Path $env:LOCALAPPDATA 'TokenMonitor\signing'
$ks=Join-Path $keyDir 'token-monitor.p12'
$pw=Join-Path $keyDir 'token-monitor.pass'
if (!(Test-Path -LiteralPath $ks)) {
    [IO.Directory]::CreateDirectory($keyDir) | Out-Null
    $bytes=New-Object byte[] 24
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    [IO.File]::WriteAllText($pw, [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+','-').Replace('/','_'))
    Invoke-Checked "$javaDir\keytool.exe" @('-genkeypair','-keystore',$ks,'-storetype','PKCS12','-storepass:file',$pw,
        '-alias','tokenmonitor','-keyalg','RSA','-keysize','3072','-validity','10000','-dname','CN=Token Monitor, O=jaebinary')
}

$work=Join-Path $root ('.local\build\android-'+[guid]::NewGuid().ToString('N'))
[IO.Directory]::CreateDirectory($work) | Out-Null
try {
    $classes=Join-Path $work 'classes'
    $dex=Join-Path $work 'dex'
    $assets=Join-Path $work 'assets'
    foreach ($p in @($classes,$dex,$assets)) { [IO.Directory]::CreateDirectory($p) | Out-Null }

    Copy-Item -Recurse -LiteralPath "$source\android\assets\ui" -Destination "$assets\ui"
    [IO.Directory]::CreateDirectory("$assets\ui\fonts") | Out-Null
    foreach ($font in 'Pretendard-Regular.ttf','Pretendard-Medium.ttf','Pretendard-SemiBold.ttf','Pretendard-Bold.ttf','OFL.txt') {
        Copy-Item -LiteralPath "$root\assets\fonts\$font" -Destination "$assets\ui\fonts"
    }
    [IO.Directory]::CreateDirectory("$assets\ui\icons") | Out-Null
    foreach ($icon in 'claude-96.png','codex-96.png') {
        Copy-Item -LiteralPath "$root\assets\icons\$icon" -Destination "$assets\ui\icons"
    }

    $src=@(Get-ChildItem -LiteralPath "$source\android\src" -Filter '*.java' | ForEach-Object { $_.FullName })
    Invoke-Checked "$javaDir\javac.exe" (@('-encoding','UTF-8','-source','8','-target','8','-Xlint:-options',
        '-bootclasspath',"$platform;$toolsDir\core-lambda-stubs.jar",'-d',$classes)+$src)
    Invoke-Checked "$javaDir\jar.exe" @('--create','--file',"$work\app.jar",'-C',$classes,'.')
    Invoke-Checked "$javaDir\java.exe" @('-cp',"$toolsDir\lib\d8.jar",'com.android.tools.r8.D8','--release',
        '--min-api','30','--lib',$platform,'--output',$dex,"$work\app.jar")
    Invoke-Checked "$toolsDir\aapt2.exe" @('compile','--dir',"$source\android\res",'-o',"$work\res.zip")
    $rename=@()
    if ($SideBySide) { $rename=@('--rename-manifest-package','com.jaebinary.tokenmonitor.secure') }
    Invoke-Checked "$toolsDir\aapt2.exe" (@('link','-o',"$work\input.apk",'-I',$platform,
        '--manifest',"$source\android\AndroidManifest.xml","$work\res.zip")+$rename)
    # Assets go in with jar: aapt2 -A on Windows stores nested paths with backslashes.
    Invoke-Checked "$javaDir\jar.exe" @('--update','--no-manifest','--file',"$work\input.apk",'-C',$dex,'classes.dex','-C',$work,'assets')
    Invoke-Checked "$toolsDir\zipalign.exe" @('-f','4',"$work\input.apk","$work\aligned.apk")
    Invoke-Checked "$javaDir\java.exe" @('-jar',"$toolsDir\lib\apksigner.jar",'sign','--ks',$ks,'--ks-pass',"file:$pw",
        '--ks-key-alias','tokenmonitor','--v4-signing-enabled','false','--out',"$work\signed.apk","$work\aligned.apk")
    Invoke-Checked "$javaDir\java.exe" @('-jar',"$toolsDir\lib\apksigner.jar",'verify',"$work\signed.apk")

    $out=Join-Path $root '.local\dist'
    [IO.Directory]::CreateDirectory($out) | Out-Null
    $apk=Join-Path $out 'token-monitor.apk'
    Copy-Item -LiteralPath "$work\signed.apk" -Destination $apk -Force
    & "$toolsDir\aapt2.exe" dump badging $apk | Select-String 'package:|application-label:|launchable-activity:|sdkVersion'
    Write-Output "APK: $apk ($([math]::Round((Get-Item -LiteralPath $apk).Length / 1MB, 1)) MB)"
} finally {
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}
