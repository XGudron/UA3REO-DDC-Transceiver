@echo off
cd /d "%~dp0windows"
call Build_Single_EXE.cmd
exit /b %errorlevel%
