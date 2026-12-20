# Downloads the Android build tools into .local\tools and checks each archive's SHA-256.
# Works on Windows PowerShell 5.1 and PowerShell 7.
param([string]$Tools)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (!$Tools) { $Tools=Join-Path $root '.local\tools' }
$ProgressPreference='SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Directory]::CreateDirectory($Tools) | Out-Null

function Get-VerifiedFile([string]$Uri,[string]$Name,[string]$Digest,[string]$Subdir) {
    $path=Join-Path $Tools $Name
    if (!(Test-Path -LiteralPath $path)) {
        $partial="$path.partial"
        & curl.exe --fail --location --silent --show-error --retry 3 --output $partial $Uri
        if ($LASTEXITCODE -ne 0) { throw "Download failed: $Uri" }
        Move-Item -LiteralPath $partial -Destination $path -Force
    }
    if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $Digest) { throw "Checksum mismatch for $Name" }
    $target=Join-Path $Tools $Subdir
    $stamp=Join-Path $target '.archive-sha256'
    if ((Test-Path -LiteralPath $stamp) -and (Get-Content -Raw -LiteralPath $stamp).Trim() -eq $Digest) { return }
    if (Test-Path -LiteralPath $target) { Remove-Item -LiteralPath $target -Recurse -Force }
    [IO.Compression.ZipFile]::ExtractToDirectory($path,$target)
    [IO.File]::WriteAllText($stamp,$Digest)
}

Get-VerifiedFile 'https://dl.google.com/android/repository/platform-30_r03.zip' 'platform30.zip' 'F3F5B75744DBF6EE6ED3E8174A71E513BFEE502D0BC3463EA97E517BFF68D84E' 'platform'
Get-VerifiedFile 'https://dl.google.com/android/repository/build-tools_r34-windows.zip' 'tools34.zip' '9BE665AD74EF22BF0E489B37DB465074484DF79B95F26D759945D5C25A47B326' 'tools'
Get-VerifiedFile 'https://github.com/adoptium/temurin17-binaries/releases/download/jdk-17.0.21.1%2B2/OpenJDK17U-jdk_x64_windows_hotspot_17.0.21.1_2.zip' 'jdk17.zip' 'EAFBA0944F777ABDC74D5AAD16049C9B5A1275B6CE99E2939BA9F7F3E6F08C87' 'java'
Write-Output 'Tools ready.'
