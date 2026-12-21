# Install the APK only. Certificates are approved on the two physical screens.
param([string]$Device='', [switch]$NoHome, [switch]$SideBySide)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$package='com.jaebinary.tokenmonitor'
if ($SideBySide) { $package='com.jaebinary.tokenmonitor.secure' }
$activity="$package/com.jaebinary.tokenmonitor.MainActivity"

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
$apk=Join-Path $root '.local\dist\token-monitor.apk'
if (!(Test-Path -LiteralPath $apk)) { throw "Build first: $apk not found" }

Adb @('install','-r',$apk) | Out-Null
if ($SideBySide -and ((Adb @('shell','pm list packages -e com.jaebinary.tokenmonitor')) -contains 'package:com.jaebinary.tokenmonitor')) {
    throw 'The old package is enabled. Disable it before starting the side-by-side build.'
}
if ($NoHome) {
    Adb @('shell',"am start -n $activity") | Out-Null
} else {
    # Start it only as the home screen; an extra launcher start would add a second activity.
    Adb @('shell',"cmd package set-home-activity $activity") | Out-Null
    Adb @('shell','input keyevent KEYCODE_HOME') | Out-Null
}
Write-Output "Installed Token Monitor $($release.version). Pair on the PC and confirm the certificate comparison on both screens."
