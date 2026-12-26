@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
    echo Create .venv and install requirements.txt and requirements-dev.txt first. See README.md.
    popd
    exit /b 1
)
".venv\Scripts\python.exe" -m tools.build_release
set "result=%ERRORLEVEL%"
popd
exit /b %result%
