# Build dist\Cloak\Cloak.exe   (needs:  pip install -e ".[build]")
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

if (-not (Test-Path "assets\cloak.ico")) {
    python packaging\make_icon.py
}

pyinstaller --noconfirm --clean --windowed --onedir `
    --name Cloak `
    --icon assets\cloak.ico `
    --add-data "assets\cloak.ico;assets" `
    --paths src `
    --collect-all argon2 `
    --collect-all _argon2_cffi_bindings `
    packaging\gui_entry.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

Write-Host "Built: $PWD\dist\Cloak\Cloak.exe"
