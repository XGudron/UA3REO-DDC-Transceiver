@echo off
cd /d "%~dp0"
if not defined FQBN set FQBN=esp32:esp32:esp32p4
arduino-cli compile --fqbn "%FQBN%" --output-dir build WolfP4_AT
exit /b %errorlevel%
