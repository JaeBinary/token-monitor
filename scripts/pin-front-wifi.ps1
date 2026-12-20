# Pins the Front's current Wi-Fi network to one access point (BSSID), so Android stops roaming between the
# router's 2.4 GHz and 5 GHz radios, or removes the pin. Builds tools\WifiPin.java and runs it on the Front.
#   .\scripts\pin-front-wifi.ps1                            show the network and its pin
#   .\scripts\pin-front-wifi.ps1 -Bssid aa:bb:cc:dd:ee:ff   pin it (BSSIDs: adb shell cmd wifi list-scan-results)
#   .\scripts\pin-front-wifi.ps1 -Clear                     remove the pin
param([string]$Bssid='', [switch]$Clear, [string]$Device='', [string]$Tools=(Join-Path (Split-Path -Parent $PSScriptRoot) '.tools'))
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot      # the project folder above scripts\
$platform=Join-Path $Tools 'platform\android-11\android.jar'
$toolsDir=Join-Path $Tools 'tools\android-14'
$javaDir=Join-Path $Tools 'java\jdk-17.0.21.1+2\bin'
if (!(Test-Path -LiteralPath $platform) -or !(Test-Path -LiteralPath "$javaDir\java.exe")) { throw 'Run scripts\prepare-tools.ps1 first.' }
if ($Bssid -and $Clear) { throw 'Use -Bssid or -Clear, not both.' }
$action = if ($Clear) { @('clear') } elseif ($Bssid) { @('pin', $Bssid) } else { @('show') }

$adb=(Get-Command adb.exe -ErrorAction SilentlyContinue).Source
if (!$adb) { $adb=Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Packages\Google.PlatformTools_Microsoft.Winget.Source_8wekyb3d8bbwe\platform-tools\adb.exe' }
function Invoke-Checked([string]$Exe, [string[]]$Parameters) {
    $output=& $Exe @Parameters
    if ($LASTEXITCODE -ne 0) { throw "Command failed ($LASTEXITCODE): $Exe $($Parameters -join ' ') $output" }
    $output
}

if (!$Device) {
    # As in deploy-front.ps1: one device may be attached twice (ip:port and mDNS), so count hardware serials.
    $online = @(& $adb devices | ForEach-Object { if ($_ -match '^(\S+)\s+device\s*$') { $Matches[1] } })
    $devices = @($online | Group-Object {
        $serial = ''
        try { $serial = (& $adb -s $_ shell getprop ro.serialno | Out-String).Trim() } catch { }
        if ($serial) { $serial } else { $_ }
    })
    if ($devices.Count -ne 1) { throw "Expected one connected device, found $($devices.Count). Select the Front with -Device <adb-serial>." }
    $Device = $devices[0].Group[0]
    if ((Invoke-Checked $adb @('-s',$Device,'shell','settings get global device_name') | Out-String).Trim() -ne 'JBK-Front') {
        throw 'The connected device is not named JBK-Front. Check the target and use -Device <adb-serial>.'
    }
}

$work=Join-Path $root ('.build\wifi-pin-'+[guid]::NewGuid().ToString('N'))
$remote='/data/local/tmp/wifi-pin.jar'
[IO.Directory]::CreateDirectory("$work\classes") | Out-Null
try {
    Invoke-Checked "$javaDir\javac.exe" @('-encoding','UTF-8','-source','8','-target','8','-Xlint:-options',
        '-bootclasspath',$platform,'-d',"$work\classes","$root\tools\WifiPin.java") | Out-Null
    Invoke-Checked "$javaDir\jar.exe" @('--create','--file',"$work\classes.jar",'-C',"$work\classes",'.') | Out-Null
    Invoke-Checked "$javaDir\java.exe" @('-cp',"$toolsDir\lib\d8.jar",'com.android.tools.r8.D8','--release',
        '--min-api','30','--lib',$platform,'--output',"$work\wifi-pin.jar","$work\classes.jar") | Out-Null
    Invoke-Checked $adb @('-s',$Device,'push',"$work\wifi-pin.jar",$remote) | Out-Null
    try {
        Invoke-Checked $adb @('-s',$Device,'shell',"CLASSPATH=$remote app_process / WifiPin $($action -join ' ')")
    } finally {
        & $adb -s $Device shell rm -f $remote
    }
} finally {
    Remove-Item -LiteralPath $work -Recurse -Force
}
