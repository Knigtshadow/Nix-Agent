@echo off
setlocal
cd /d "%~dp0.."
if exist "electron-runtime\Antigravity.exe" (
  start "" "electron-runtime\Antigravity.exe" "%CD%\electron\main.js"
) else (
  npx electron "%CD%\electron\main.js"
)
