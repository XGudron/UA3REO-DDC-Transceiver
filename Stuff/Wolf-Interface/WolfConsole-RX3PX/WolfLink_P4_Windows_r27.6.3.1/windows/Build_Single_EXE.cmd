@echo off
setlocal
cd /d "%~dp0"
set "WOLF_ONEFILE=1"
call Prepare_Windows.cmd || goto :fail
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --distpath dist-single --workpath build-single WolfLink_P4.spec || goto :fail
".venv\Scripts\python.exe" verify_build.py dist-single\WolfLink-P4.exe --single || goto :fail
echo Ready: dist-single\WolfLink-P4.exe
pause
exit /b 0
:fail
echo BUILD FAILED. See the messages above.
pause
exit /b 1
