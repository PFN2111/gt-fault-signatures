@echo off
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" goto notinstalled
"%PY%" -c "import streamlit, plotly, openpyxl, pandas, numpy, yaml" >nul 2>nul
if errorlevel 1 goto broken

echo Generating synthetic demo data ...
"%PY%" scripts\generate_demo_data.py
if errorlevel 1 goto nodata
echo.
echo Starting the app on http://127.0.0.1:8501
echo Your browser opens in a few seconds. Keep this window open. Close it to stop the app.
echo.
if /i not "%~1"=="--no-browser" start "" /min cmd /c "timeout /t 6 /nobreak >nul & start http://127.0.0.1:8501"
"%PY%" -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501 --server.headless true --browser.gatherUsageStats false
echo.
echo The app has stopped.
pause
exit /b 0

:notinstalled
echo.
echo The app's packages are not installed yet.
echo   1. Double-click install_requirements.bat and wait for "Finished".
echo   2. Then double-click run_demo.bat again.
echo.
pause
exit /b 1

:broken
echo.
echo The app's packages are in the .venv folder but do not load. The error was:
echo.
"%PY%" -c "import streamlit, plotly, openpyxl, pandas, numpy, yaml"
echo.
echo Usually this means this folder's location is too long for Windows:
echo   %CD%
echo Move the whole folder to a short place such as C:\gt_diag, delete the .venv
echo folder inside it, and double-click install_requirements.bat again from there.
echo If that does not help, double-click install_requirements.bat once more.
pause
exit /b 1

:nodata
echo.
echo Could not generate the demo data. See "Common errors" in README.md.
pause
exit /b 1
