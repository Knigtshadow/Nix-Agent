$ErrorActionPreference = "Stop"
$ProjectRoot = "D:\AI projects\Gemini-Task-Agent"
$RuntimeSrc = "D:\AI projects\Nix-Agent-2\electron-runtime"
$DistDir = Join-Path $ProjectRoot "dist\GeminiTaskAgent-win32-x64"
$AppDir = Join-Path $DistDir "resources\app"
$ExePath = Join-Path $DistDir "Gemini Task Agent.exe"

if (!(Test-Path $RuntimeSrc)) {
  throw "Local Electron runtime not found at $RuntimeSrc"
}

# Clean target app dir while reusing cached runtime files if already copied
New-Item -ItemType Directory -Force -Path $DistDir | Out-Null
New-Item -ItemType Directory -Force -Path $AppDir | Out-Null

# Copy Electron runtime DLLs, paks, icudtl, locales (0 KB internet download)
$Skip = @("Antigravity.exe", "Uninstall Antigravity.exe", "resources")
Get-ChildItem -Path $RuntimeSrc -Force | Where-Object { $Skip -notcontains $_.Name } | ForEach-Object {
  $dest = Join-Path $DistDir $_.Name
  if ($_.PSIsContainer) {
    if (!(Test-Path $dest)) { Copy-Item $_.FullName $dest -Recurse -Force }
  } else {
    if (!(Test-Path $dest)) { Copy-Item $_.FullName $dest -Force }
  }
}

# Copy Electron executable as "Gemini Task Agent.exe"
if (!(Test-Path $ExePath)) {
  Copy-Item (Join-Path $RuntimeSrc "Antigravity.exe") $ExePath -Force
}

# Copy our Electron app into resources\app
Copy-Item (Join-Path $ProjectRoot "electron\package.json") (Join-Path $AppDir "package.json") -Force
Copy-Item (Join-Path $ProjectRoot "electron\main.cjs") (Join-Path $AppDir "main.cjs") -Force
Copy-Item (Join-Path $ProjectRoot "electron\preload.cjs") (Join-Path $AppDir "preload.cjs") -Force

# Create Desktop shortcut "Gemini Task Agent.lnk"
$Wsh = New-Object -ComObject WScript.Shell
$Desktop = "C:\Users\amr22\Desktop"
$Sc = $Wsh.CreateShortcut((Join-Path $Desktop "Gemini Task Agent.lnk"))
$Sc.TargetPath = $ExePath
$Sc.WorkingDirectory = $DistDir
$Sc.Description = "Local Gemini Task Agent (Offline-First Desktop App)"
$Sc.Save()

$size = (Get-Item $ExePath).Length
Write-Output "BUILT_OK exe=$ExePath bytes=$size"













