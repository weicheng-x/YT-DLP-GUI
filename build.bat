@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\pyinstaller.exe" (
    echo Installing PyInstaller into .venv...
    ".venv\Scripts\pip.exe" install pyinstaller
)
".venv\Scripts\pyinstaller.exe" --noconfirm --clean "yt-dlp-gui.spec"
echo.
echo Build complete: %~dp0dist\yt-dlp-gui.exe
