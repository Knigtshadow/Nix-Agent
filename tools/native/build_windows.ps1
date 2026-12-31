# ============================================================================
#  Orion — Windows desktop build
#  Stack: C++ (WebView2 shell) + Go (supervisor) + Python (agent backend)
#         + TypeScript (native bridge) + JavaScript (app UI)
#
#  Run:  powershell -ExecutionPolicy Bypass -File tools\native\build_windows.ps1
#  Out:  dist\OrionAgent\OrionAgent.exe  (portable app folder)
# ============================================================================
$ErrorActionPreference = 'Stop'
$native = $PSScriptRoot
$tools  = Split-Path -Parent $native
$root   = Split-Path -Parent $tools
$stage  = Join-Path $root 'dist\OrionAgent'
$tc     = Join-Path $env:LOCALAPPDATA 'orion-toolchain'

Write-Host '== Orion desktop build ==' -ForegroundColor Cyan

# ---- 1. Toolchains ---------------------------------------------------------
$go = Join-Path $tc 'go\bin\go.exe'
if (-not (Test-Path $go)) {
  Write-Host 'Fetching Go toolchain (local, no admin)...'
  New-Item -ItemType Directory -Force -Path $tc | Out-Null
  [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
  $j = Invoke-RestMethod 'https://go.dev/dl/?mode=json'
  $v = $j[0].version
  $zip = Join-Path $tc 'go.zip'
  Invoke-WebRequest "https://go.dev/dl/$v.windows-amd64.zip" -OutFile $zip -UseBasicParsing
  & tar -xf $zip -C $tc
  if ($LASTEXITCODE -ne 0) { throw 'Go extraction failed' }
  Remove-Item $zip
}
$gpp = (Get-Command g++ -ErrorAction Stop).Source
$windres = Join-Path (Split-Path $gpp) 'x86_64-w64-mingw32-windres.exe'
if (-not (Test-Path $windres)) { $windres = (Get-Command windres -ErrorAction Stop).Source }
$sdk = Join-Path $native 'sdk\build\native'
if (-not (Test-Path (Join-Path $sdk 'include\WebView2.h'))) {
  Write-Host 'Fetching WebView2 SDK...'
  $zip = Join-Path $native 'webview2.zip'
  Invoke-WebRequest 'https://www.nuget.org/api/v2/package/Microsoft.WebView2' -OutFile $zip -UseBasicParsing
  Expand-Archive $zip -DestinationPath (Join-Path $native 'sdk') -Force
  Remove-Item $zip
}

# ---- 2. TypeScript -> native.js --------------------------------------------
Write-Host '[1/5] Compiling TypeScript bridge (native.ts)...'
Push-Location $native
try {
  & npx --yes -p typescript tsc -p tsconfig.json
  if ($LASTEXITCODE -ne 0) { throw 'tsc failed' }
} finally { Pop-Location }

# ---- 3. Render the app UI (injects native.js) -------------------------------
Write-Host '[2/5] Rendering app UI (make_app.py)...'
& python (Join-Path $tools 'make_app.py')
if ($LASTEXITCODE -ne 0) { throw 'make_app.py failed' }

# ---- 4. Go supervisor -------------------------------------------------------
Write-Host '[3/5] Building Go supervisor...'
$env:GOCACHE = Join-Path $tc 'gocache'
$env:GOPATH  = Join-Path $tc 'gopath'
$env:GOFLAGS = '-mod=mod'
if (-not (Test-Path (Join-Path $native 'go.mod'))) {
  Set-Content -Path (Join-Path $native 'go.mod') -Value "module orion-supervisor`n`ngo 1.21`n" -Encoding ascii
}
New-Item -ItemType Directory -Force -Path $stage | Out-Null
Push-Location $native
try {
  & $go build -trimpath -ldflags '-s -w -H windowsgui' -o (Join-Path $stage 'orion-supervisor.exe') supervisor.go
  if ($LASTEXITCODE -ne 0) { throw 'go build failed' }
} finally { Pop-Location }

# ---- 5. C++ shell -----------------------------------------------------------
Write-Host '[4/5] Building C++ shell (WebView2 host)...'
Copy-Item (Join-Path $root 'assets\orion-logo.ico') (Join-Path $native 'orion.ico') -Force
Push-Location $native
try {
  & $windres orion.rc -O coff -o orionres.o
  if ($LASTEXITCODE -ne 0) { throw 'windres failed' }
  & $gpp -std=c++17 -O2 -municode -mwindows -static -Wall `
    -I (Join-Path $sdk 'include') `
    orion_shell.cpp orionres.o -o (Join-Path $stage 'OrionAgent.exe') `
    -lole32 -loleaut32 -luser32 -lgdi32 -lshell32 -lshlwapi -ldwmapi -ladvapi32
  if ($LASTEXITCODE -ne 0) { throw 'g++ failed' }
} finally { Pop-Location }

# ---- 6. Package -------------------------------------------------------------
Write-Host '[5/5] Packaging dist\OrionAgent...'
Copy-Item (Join-Path $sdk 'x64\WebView2Loader.dll') $stage -Force
$app = Join-Path $stage 'app'
New-Item -ItemType Directory -Force -Path (Join-Path $app 'tools') | Out-Null
Copy-Item (Join-Path $root 'antigravity_ui.html') $app -Force
Copy-Item (Join-Path $root 'assets') $app -Recurse -Force
Copy-Item (Join-Path $tools 'server.py') (Join-Path $app 'tools') -Force
Copy-Item (Join-Path $tools 'agent_engine.py') (Join-Path $app 'tools') -Force
Copy-Item (Join-Path $tools 'hooks_engine.py') (Join-Path $app 'tools') -Force
Copy-Item (Join-Path $tools 'updater.py') (Join-Path $app 'tools') -Force
Copy-Item -Recurse -Force (Join-Path $root 'antigravity_mcp') (Join-Path $app 'antigravity_mcp')
# The agent works on this project by default; edit workspace.txt to redirect.
# (WriteAllText: UTF-8 without BOM — the shell parses this file literally.)
[IO.File]::WriteAllText((Join-Path $stage 'workspace.txt'), $root)
Set-Content -Path (Join-Path $stage 'README.txt') -Encoding utf8 -Value @'
Orion — Windows desktop app
===============================
Run: OrionAgent.exe

Stack: C++ WebView2 shell + Go supervisor + Python agent backend + TS/JS UI.
Requires: Python 3.10+ on PATH (or set ORION_PYTHON), Microsoft Edge WebView2
Runtime (preinstalled on Windows 10/11), and the Hermes model proxy on
127.0.0.1:8645 for model calls.

- Close (X) hides to tray so scheduled tasks keep running; tray > Quit exits.
- workspace.txt (next to the exe) sets the agent's working directory.
- App data: %LOCALAPPDATA%\OrionAgent (WebView2 profile, window bounds).
- F5 reload, F12 devtools.
'@

$exe = Join-Path $stage 'OrionAgent.exe'
Write-Host ''
Write-Host ("Built: " + $exe) -ForegroundColor Green
Write-Host ("Size:  {0:N1} MB shell + {1:N1} MB supervisor" -f `
  ((Get-Item $exe).Length / 1MB), ((Get-Item (Join-Path $stage 'orion-supervisor.exe')).Length / 1MB))
Write-Host 'Launch it from dist\OrionAgent\OrionAgent.exe'
