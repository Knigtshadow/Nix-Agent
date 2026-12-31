@echo off
REM Orion — Windows Manual Setup (Uninstalls old app & installs new Orion)
setlocal
cd /d "%~dp0"
python setup.py %*
pause
