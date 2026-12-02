@echo off
rem Launch Nix-Agent-2 shared backend on 0.0.0.0:8082 (accessible from PC & Android tablet on LAN)
setlocal
cd /d "%~dp0.."
set NIX_HOST=0.0.0.0
set NIX_PORT=8082
set NIX_WORKSPACE=%CD%
rem Route native engine through local authenticated Hermes/Nous Portal free proxy
set NIX_ENGINE_PROXY=http://127.0.0.1:8645
echo Starting Nix-Agent-2 Backend on http://0.0.0.0:8082 (PC: http://127.0.0.1:8082)
python tools\server.py
pause
