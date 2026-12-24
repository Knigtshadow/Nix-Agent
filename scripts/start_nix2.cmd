@echo off
rem Launch Nix-Agent-2 shared backend (default loopback 127.0.0.1:8082; set NIX_HOST=0.0.0.0 for LAN tablet access)
setlocal
cd /d "%~dp0.."
if "%NIX_HOST%"=="" set NIX_HOST=127.0.0.1
if "%NIX_PORT%"=="" set NIX_PORT=8082
set NIX_WORKSPACE=%CD%
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
rem Route native engine through local authenticated Hermes/Nous Portal free proxy
set NIX_ENGINE_PROXY=http://127.0.0.1:8645
echo Starting Nix-Agent-2 Backend on http://%NIX_HOST%:%NIX_PORT%
python tools\server.py
pause
