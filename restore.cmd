@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul

set "PYTHONHOME="
set "PYTHONPATH="
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
set "PYTHONNOUSERSITE=1"

if exist "%~dp0runtime\python.exe" (
    set "PYTHON=%~dp0runtime\python.exe"
    set "APP=%~dp0app"
) else (
    set "PYTHON=python"
    set "APP=%~dp0"
)

if not exist "%APP%\installer\restore.py" goto :incomplete

"%PYTHON%" "%APP%\installer\restore.py" %* --pause
exit /b %errorlevel%

:incomplete
echo.
echo   Архів розпаковано не повністю.
echo   Розпакуйте весь ZIP, а не лише цей файл, і повторіть.
echo.
pause
exit /b 2
