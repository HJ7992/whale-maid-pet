@echo off
setlocal

set "APP=%~dp0app\whale_pet.py"
set "PYTHONW="
for /f "delims=" %%I in ('where pythonw 2^>nul') do (
    if not defined PYTHONW set "PYTHONW=%%I"
)
if not defined PYTHONW if exist "E:\python\pythonw.exe" set "PYTHONW=E:\python\pythonw.exe"

if not defined PYTHONW (
    echo [ERROR] pythonw.exe not found in PATH or E:\python\pythonw.exe
    pause
    exit /b 1
)

if not exist "%APP%" (
    echo [ERROR] whale_pet.py not found at "%APP%"
    pause
    exit /b 1
)

start "" "%PYTHONW%" "%APP%"
endlocal
exit /b 0
