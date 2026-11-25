$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$pyinstaller = Join-Path $PSScriptRoot ".venv\Scripts\pyinstaller.exe"
if (-not (Test-Path $pyinstaller)) {
    Write-Host "Installing PyInstaller into .venv..."
    & (Join-Path $PSScriptRoot ".venv\Scripts\pip.exe") install pyinstaller
}

& $pyinstaller --noconfirm --clean "yt-dlp-gui.spec"
Write-Host ""
Write-Host "Build complete:" (Join-Path $PSScriptRoot "dist\yt-dlp-gui.exe")
