@echo off
REM Nix Agent — Windows Manual Setup (Uninstalls old app & installs new Nix Agent)
setlocal
cd /d "%~dp0"
python setup.py %*
pause
