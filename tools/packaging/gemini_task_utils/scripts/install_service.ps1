# Optional: Install Local Gemini Task Agent as a silent auto-start Windows Service via NSSM
# Run in an elevated (Administrator) PowerShell if you want auto-start on Windows boot.
$ServiceName = "GeminiTaskAgentLocal"
$Root = Split-Path -Parent $PSScriptRoot
$Py = (Get-Command python -ErrorAction Stop).Source
$Nssm = (Get-Command nssm -ErrorAction Stop).Source

& $Nssm stop $ServiceName 2>$null
& $Nssm remove $ServiceName confirm 2>$null
& $Nssm install $ServiceName $Py "-u" (Join-Path $Root "server.py") "8090"
& $Nssm set $ServiceName AppDirectory $Root
& $Nssm set $ServiceName AppStdout (Join-Path $Root "logs\service_stdout.log")
& $Nssm set $ServiceName AppStderr (Join-Path $Root "logs\service_stderr.log")
& $Nssm set $ServiceName Start SERVICE_AUTO_START
& $Nssm start $ServiceName
Write-Output "Installed and started $ServiceName on http://127.0.0.1:8090"
