@echo off
rem Launch Orion shared backend (default loopback 127.0.0.1:8082; set ORION_HOST=0.0.0.0 for LAN tablet access)
setlocal
cd /d "%~dp0.."
if "%ORION_HOST%"=="" set ORION_HOST=127.0.0.1
if "%ORION_PORT%"=="" set ORION_PORT=8082
set ORION_WORKSPACE=%CD%
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
rem Route native engine through local authenticated Hermes/Nous Portal free proxy
set ORION_ENGINE_PROXY=http://127.0.0.1:8645
echo Starting Orion Backend on http://%ORION_HOST%:%ORION_PORT%
python tools\server.py
pause
