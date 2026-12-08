@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" call Prepare_Windows.cmd || exit /b 1
if not exist "WolfFTx.exe" call Prepare_Windows.cmd || exit /b 1
if not exist "WolfOlivia.exe" call Prepare_Windows.cmd || exit /b 1
".venv\Scripts\python.exe" wolflink.py
if errorlevel 1 pause
