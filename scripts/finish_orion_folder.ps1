# Gives the project folder its new name. Close Orion, Claude and Gemini first, then run:
#   powershell -ExecutionPolicy Bypass -File "D:\AI projects\Nix-Agent-2\scripts\finish_orion_folder.ps1"
# The old path stays as a shortcut folder (junction) so saved chats and tool settings keep working.
param([string]$Parent = 'D:\AI projects')
$ErrorActionPreference = 'Stop'
$old = Join-Path $Parent 'Nix-Agent-2'
$new = Join-Path $Parent 'Orion'
Set-Location $Parent

$link = Get-Item -LiteralPath $new -Force -ErrorAction SilentlyContinue
if ($link -and $link.LinkType -ne 'Junction') { throw "$new is a real folder; nothing changed." }
if ((Get-Item -LiteralPath $old -Force).LinkType) { Write-Host "Already renamed."; return }
if ($link) { $link.Delete() }   # removes only the link, not what it points to
try { Rename-Item -LiteralPath $old -NewName 'Orion' }
catch {
    New-Item -ItemType Junction -Path $new -Target $old | Out-Null
    throw "The folder is still in use. Close Orion, Claude and any terminal inside it, then run this again."
}
New-Item -ItemType Junction -Path $old -Target $new | Out-Null
Write-Host "Done: the folder is now $new"
