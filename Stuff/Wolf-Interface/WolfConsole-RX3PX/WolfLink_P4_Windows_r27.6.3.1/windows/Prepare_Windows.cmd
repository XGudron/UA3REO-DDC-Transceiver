@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul || (echo Install Python 3.12 x64 from python.org & exit /b 1)
py -3.12 -c "import struct; assert struct.calcsize('P')==8" || exit /b 1
if not exist ".venv\Scripts\python.exe" (py -3.12 -m venv .venv || exit /b 1)
".venv\Scripts\python.exe" -c "import sys,struct; assert sys.version_info[:2]==(3,12) and struct.calcsize('P')==8" || exit /b 1
".venv\Scripts\python.exe" -m pip install --upgrade pip || exit /b 1
".venv\Scripts\python.exe" -m pip install -r requirements.txt || exit /b 1
".venv\Scripts\python.exe" build_native.py || exit /b 1
echo Prepare complete.
