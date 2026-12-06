@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -m tools.harness %*
) else (
  python -m tools.harness %*
)
exit /b %ERRORLEVEL%
