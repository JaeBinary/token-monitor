# Installs Token Monitor on the Toss Front over adb, hands it the access key and makes it the home app.
# Creates %LOCALAPPDATA%\TokenMonitor\agent.json (Front address + access key) for the PC agent.
param([string]$Device='', [switch]$NoHome)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot      # the project folder above scripts\
$package='com.jaebinary.tokenmonitor'
$activity="$package/.MainActivity"

$adb=(Get-Command adb.exe -ErrorAction SilentlyContinue).Source
if (!$adb) { $adb=Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Packages\Google.PlatformTools_Microsoft.Winget.Source_8wekyb3d8bbwe\platform-tools\adb.exe' }
function Adb([string[]]$Arguments) {
    $output=& $adb -s $Device @Arguments
    if ($LASTEXITCODE -ne 0) { throw "adb $($Arguments -join ' ') failed: $output" }
    $output
}

# One Front can be attached twice: by "adb connect <ip:port>" and by adb's own mDNS connection
# (adb-<serial>-xxxxxx._adb-tls-connect._tcp). Group the online connections by hardware serial.
function Get-OnlineDevices {
    $online = @(& $adb devices | ForEach-Object {
        if ($_ -match '^(\S+)\s+device\s*$') { $Matches[1] }
    })
    $online | Group-Object {
        $transport = $_
        $serial = ''
        try { $serial = (& $adb -s $transport shell getprop ro.serialno | Out-String).Trim() } catch { }
        if ($serial) { $serial } else { $transport }    # unreadable serial: count the connection on its own
    }
}

# Only retry discovery and read-only checks. Never repeat an install after an ambiguous failure.
$autoSelect = !$Device
$ip = $null
$aliases = @()
foreach ($attempt in 1..3) {
    if ($attempt -gt 1) { Start-Sleep -Seconds 2 }
    if ($autoSelect) {
        $devices = @(Get-OnlineDevices)
        if (!$devices.Count) { continue }
        if ($devices.Count -gt 1) {
            throw "Multiple devices connected ($(($devices | ForEach-Object { $_.Group[0] }) -join ', ')). Select the Front with -Device <adb-serial>."
        }
        $Device = $devices[0].Group[0]
        $aliases = @($devices[0].Group | Select-Object -Skip 1)
    }
    try {
        $name = (Adb @('shell','settings get global device_name') | Out-String).Trim()
        $address = (Adb @('shell','ip -4 -o addr show wlan0')) -join ' '
    } catch {
        if ($attempt -eq 3) { throw }
        continue
    }
    if ($autoSelect -and $name -ne 'JBK-Front') {
        throw 'The connected device is not named JBK-Front. Check the target and use -Device <adb-serial>.'
    }
    if ($address -match '\binet (\d+\.\d+\.\d+\.\d+)\b') { $ip = $Matches[1]; break }
}
if (!$Device) { throw 'No device connected. Enable wireless debugging on the Front and connect with adb first.' }
if (!$ip) { throw 'Could not read the Front Wi-Fi address. Check adb devices and the Wi-Fi connection.' }
if ($aliases.Count) { Write-Output "Using $Device; the same device is also connected as $($aliases -join ', ')." }
$release=Get-Content -Raw -Encoding UTF8 -LiteralPath "$root\release.json" | ConvertFrom-Json
$apk=Join-Path $root ('dist\'+$release.version+'\token-monitor.apk')
if (!(Test-Path -LiteralPath $apk)) { throw "Build first: $apk not found" }

# Access key and Front address for the agent.
$dataDir=Join-Path $env:LOCALAPPDATA 'TokenMonitor'
$config=Join-Path $dataDir 'agent.json'
[IO.Directory]::CreateDirectory($dataDir) | Out-Null
$settings=[PSCustomObject]@{}
if (Test-Path -LiteralPath $config) { $settings=Get-Content -Raw -Encoding UTF8 -LiteralPath $config | ConvertFrom-Json }
$key=$settings.key
if (!$key) {
    $bytes=New-Object byte[] 32
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $key=[Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+','-').Replace('/','_')
}
Adb @('install','-r',$apk) | Out-Null
if ($NoHome) {
    Adb @('shell',"am start -n $activity") | Out-Null
} else {
    # Start it only as the home screen; an extra launcher start would add a second activity.
    Adb @('shell',"cmd package set-home-activity $activity") | Out-Null
    Adb @('shell','input keyevent KEYCODE_HOME') | Out-Null
}
Start-Sleep -Seconds 2
# The key travels on stdin so it never appears in a command line. adb push fails here (Android 11 refuses
# its fchown inside Android/data) and Windows PowerShell pipes to native programs unreliably, hence a file.
$target="/sdcard/Android/data/$package/files/access-key.txt"
$keyFile=[IO.Path]::GetTempFileName()
try {
    [IO.File]::WriteAllText($keyFile, $key)
    $cat=Start-Process -FilePath $adb -ArgumentList @('-s',$Device,'shell',"cat > $target") -RedirectStandardInput $keyFile -WindowStyle Hidden -PassThru
    $null=$cat.Handle
    $cat.WaitForExit()
    if ($cat.ExitCode -ne 0) { throw 'Could not hand the access key to the app' }
} finally {
    Remove-Item -LiteralPath $keyFile -Force
}
# The app moves the key into private storage and deletes the file within a few seconds.
$accepted=$false
foreach ($i in 1..10) {
    Start-Sleep -Seconds 1
    if ((Adb @('shell',"[ -e $target ] && echo waiting || echo taken")) -match 'taken') { $accepted=$true; break }
}
if (!$accepted) { throw 'The app did not pick up the access key; is it running?' }
Write-Output 'Access key accepted by the app.'
# Preserve custom agent options and the previous working endpoint if deployment fails.
$settings | Add-Member -NotePropertyName front -NotePropertyValue "http://${ip}:9000" -Force
$settings | Add-Member -NotePropertyName key -NotePropertyValue $key -Force
[IO.File]::WriteAllText($config, ($settings | ConvertTo-Json -Depth 8))
Write-Output "Agent config: $config (front $($settings.front))"
Write-Output "Installed $($release.product) $($release.version) on $Device$(if (!$NoHome) {' as the home app'})."
