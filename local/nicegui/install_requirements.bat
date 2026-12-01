@echo off
cd /d "%~dp0"
echo This sets up the demo's own Python environment in the folder ".venv" next to this file.
echo Nothing outside this folder is changed. It needs internet once and takes a few minutes.
echo.
where python >nul 2>nul
if errorlevel 1 goto nopython
python -c "import os, sys; sys.exit(len(os.getcwd()) > 140)"
if errorlevel 1 call :longwarning
if exist ".venv\Scripts\python.exe" goto install
echo Creating .venv ...
python -m venv .venv
if errorlevel 1 goto failed

:install
echo Installing the packages listed in requirements.txt ...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto failed
echo.
echo Checking that the packages load ...
".venv\Scripts\python.exe" -c "import nicegui, plotly, openpyxl, pandas, numpy, yaml"
if errorlevel 1 goto broken
echo.
echo Finished. You can now double-click run_demo.bat
pause
exit /b 0

:longwarning
echo WARNING: this folder's location is long for Windows:
echo   %CD%
echo If the install or the app fails, move the whole folder to a short place such as
echo C:\gt_diag_nicegui, delete the .venv folder inside it, and run this file again from there.
echo.
exit /b 0

:nopython
echo Python was not found. See step 1 in README.md.
pause
exit /b 1

:broken
echo.
echo The packages were installed but do not load from this folder.
echo Usually this folder's location is too long for Windows:
echo   %CD%
echo Move the whole folder to a short place such as C:\gt_diag_nicegui, delete the .venv
echo folder inside it, and double-click install_requirements.bat again from there.
pause
exit /b 1

:failed
echo.
echo Something went wrong. See "Common errors" in README.md.
pause
exit /b 1
