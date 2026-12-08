@echo off
setlocal
cd /d "%~dp0"
set "WOLF_ONEFILE=0"
call Prepare_Windows.cmd || goto :fail
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean WolfLink_P4.spec || goto :fail
".venv\Scripts\python.exe" verify_build.py dist\WolfLink-P4\WolfLink-P4.exe || goto :fail
echo Ready: dist\WolfLink-P4\WolfLink-P4.exe
echo Keep the whole WolfLink-P4 directory, including _internal.
pause
exit /b 0
:fail
echo BUILD FAILED. See the messages above.
pause
exit /b 1
