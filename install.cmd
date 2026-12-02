@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul

set "PYTHONHOME="
set "PYTHONPATH="
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
set "PYTHONNOUSERSITE=1"

rem Release archive: runtime\ + app\. Source checkout: installer\ next to this file.
if exist "%~dp0runtime\python.exe" (
    set "PYTHON=%~dp0runtime\python.exe"
) else (
    set "PYTHON=python"
)
if exist "%~dp0app\installer\install.py" (
    set "APP=%~dp0app"
) else (
    set "APP=%~dp0"
)

if not exist "%APP%\installer\install.py" goto :incomplete
if not exist "%APP%\translations\uk" goto :incomplete

"%PYTHON%" "%APP%\installer\install.py" %* --pause
exit /b %errorlevel%

:incomplete
echo.
echo   Архів розпаковано не повністю.
echo   Розпакуйте весь ZIP, а не лише цей файл, і повторіть.
echo.
pause
exit /b 2
