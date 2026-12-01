@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto notinstalled
".venv\Scripts\python.exe" -m pytest
pause
exit /b 0

:notinstalled
echo The app's packages are not installed yet. Double-click install_requirements.bat first.
pause
exit /b 1
