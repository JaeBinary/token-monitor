# Publishes .local\dist\token-monitor.apk and .local\dist\token-monitor-setup.exe as the GitHub release
# v<version> (release.json), tagged on the current commit. Build both first and push the commit; needs the GitHub
# CLI signed in (gh auth login). The notes are -NotesFile (this release's changes, Markdown), then
# release-notes.md (install steps), then the SHA-256 of both files.
param([string]$NotesFile='', [switch]$Draft)
$ErrorActionPreference='Stop'
$source=Split-Path -Parent $PSScriptRoot
$root=Split-Path -Parent $source

$gh=(Get-Command gh.exe -ErrorAction SilentlyContinue).Source
if (!$gh) { $gh=Join-Path $env:ProgramFiles 'GitHub CLI\gh.exe' }
if (!(Test-Path -LiteralPath $gh)) { throw 'Install the GitHub CLI and run gh auth login.' }

$version=(Get-Content -Raw -Encoding UTF8 -LiteralPath "$root\release.json" | ConvertFrom-Json).version
$dist=Join-Path $root '.local\dist'
$files=@("$dist\token-monitor.apk", "$dist\token-monitor-setup.exe")
foreach ($file in $files) { if (!(Test-Path -LiteralPath $file)) { throw "Build first: $file not found" } }
$setupVersion=(Get-Item -LiteralPath $files[1]).VersionInfo.FileVersion
if ($setupVersion -cne $version) { throw "token-monitor-setup.exe is $setupVersion but release.json says $version. Rebuild it." }
$aapt=Join-Path $root '.local\tools\tools\android-14\aapt2.exe'
if (Test-Path -LiteralPath $aapt) {
    $apkVersion=(& $aapt dump badging $files[0] | Select-String "versionName='([^']+)'").Matches[0].Groups[1].Value
    if ($apkVersion -cne $version) { throw "token-monitor.apk is $apkVersion but release.json says $version. Rebuild it." }
}

Push-Location -LiteralPath $root
try {
    $commit=(git rev-parse HEAD).Trim()
    git fetch -q origin
    git merge-base --is-ancestor $commit origin/main
    if ($LASTEXITCODE -ne 0) { throw "Push $commit first: the release tag must point to a published commit." }

    $notes=@()
    if ($NotesFile) { $notes += (Get-Content -Raw -Encoding UTF8 -LiteralPath $NotesFile).Trim(), '' }
    $notes += (Get-Content -Raw -Encoding UTF8 -LiteralPath "$PSScriptRoot\release-notes.md").Trim(), ''
    $notes += '## SHA-256', '', '| File | SHA-256 |', '| --- | --- |'
    foreach ($file in $files) {
        $notes += ('| `{0}` | `{1}` |' -f (Split-Path -Leaf $file), (Get-FileHash -Algorithm SHA256 -LiteralPath $file).Hash.ToLower())
    }
    $notesPath=Join-Path $root ".local\release-notes-$version.md"
    [IO.File]::WriteAllText($notesPath, ($notes -join "`n") + "`n", (New-Object Text.UTF8Encoding $false))

    $ghArgs=@('release','create',"v$version") + $files + @('--title',"Token Monitor $version",'--notes-file',$notesPath,
        '--target',$commit,'--latest')
    if ($Draft) { $ghArgs += '--draft' }
    & $gh @ghArgs
    if ($LASTEXITCODE -ne 0) { throw 'gh release create failed.' }
} finally {
    Pop-Location
}
