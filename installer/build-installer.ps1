# Build Cloak-Setup-<version>.exe
# Needs: dist\Cloak from packaging\build.ps1 (for THIS version), and Inno Setup 6:
#        winget install JRSoftware.InnoSetup
$ErrorActionPreference = "Stop"
$repo = Split-Path $PSScriptRoot -Parent
Set-Location $repo

$exe = "dist\Cloak\Cloak.exe"
if (-not (Test-Path $exe)) { throw "$exe not found. Run .\packaging\build.ps1 first." }

# Refuse to package a build that is older than the source code (a stale dist folder).
$newestSource = Get-ChildItem src -Recurse -Filter *.py | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ((Get-Item $exe).LastWriteTime -lt $newestSource.LastWriteTime) {
    throw "dist\Cloak is older than $($newestSource.Name). Run .\packaging\build.ps1 again first."
}

$version = (python -c "import cloak; print(cloak.__version__)").Trim()

$iscc = @(
    (Get-Command ISCC.exe -ErrorAction SilentlyContinue | ForEach-Object Source),
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 not found. Install it with:  winget install JRSoftware.InnoSetup" }

$out = Join-Path (Split-Path $repo -Parent) "Cloak-releases"
New-Item -ItemType Directory -Force $out | Out-Null

$setup = Join-Path $out "Cloak-Setup-$version.exe"
$stage = Join-Path $env:TEMP ("Cloak-Setup-$version-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $stage | Out-Null

try {
    & $iscc "/DMyAppVersion=$version" "/O$stage" "installer\cloak.iss"
    $compileExitCode = $LASTEXITCODE
    if ($compileExitCode -ne 0) { throw "Inno Setup failed" }

    $stagedSetup = Join-Path $stage "Cloak-Setup-$version.exe"
    if (-not (Test-Path $stagedSetup)) { throw "Inno Setup did not create $stagedSetup" }
    Move-Item -LiteralPath $stagedSetup -Destination $setup -Force
}
finally {
    if (Test-Path $stage) {
        Remove-Item -LiteralPath $stage -Recurse -Force
    }
}

Write-Host "Built: $setup"
Get-FileHash $setup -Algorithm SHA256
