@echo off
cd /d "%~dp0windows"
call Build_Windows.cmd
exit /b %errorlevel%
