# Takes a Gemini key from the clipboard, checks it with Google, and saves it only if it works.
# The key is never displayed. Anything that does not look like a Gemini key is not sent anywhere.
function Stop-Unsaved($why) { Write-Host "NOT SAVED: $why" -ForegroundColor Red; exit 1 }
$key = ([string](Get-Clipboard -Raw)).Trim().Trim('"', "'")
if (-not $key) { Stop-Unsaved 'the clipboard is empty. Press the copy button next to the key in AI Studio, then run this again.' }
if ($key -match '\*|\u2022|\u2026|\.\.\.') { Stop-Unsaved 'the clipboard holds a shortened key. Use the copy button in AI Studio, not the text shown in the list.' }
if ($key -cnotmatch '^(AIza|AQ\.)[\w.\-]{20,}$') { Stop-Unsaved "the clipboard does not hold a Gemini key ($($key.Length) characters; keys start with AIza or AQ.). Copy the key last, then run this again." }
$same = $key -ceq [Environment]::GetEnvironmentVariable('GEMINI_API_KEY', 'User')
try {
    $null = Invoke-RestMethod 'https://generativelanguage.googleapis.com/v1beta/models?pageSize=1' -Headers @{ 'x-goog-api-key' = $key } -TimeoutSec 20
} catch {
    $why = $_.Exception.Message
    $body = [string]$_.ErrorDetails.Message
    if (-not $body -and $_.Exception.Response -is [Net.HttpWebResponse]) {   # Windows PowerShell 5 leaves the reply in the stream
        try { $s = $_.Exception.Response.GetResponseStream(); if ($s.CanSeek) { $s.Position = 0 }; $body = (New-Object IO.StreamReader($s)).ReadToEnd() } catch { }
    }
    if ($body) { try { $e = (ConvertFrom-Json $body).error; if ($e.message) { $why = "$($e.code) $($e.message) [$(@($e.details.reason) -join ',')]" } } catch { } }
    if ($same) { $why = 'this is the old key that is already saved. ' + $why }
    Stop-Unsaved ("Google said: " + $why.Replace($key, '***'))
}
[Environment]::SetEnvironmentVariable('GEMINI_API_KEY', $key, 'User')
if ([Environment]::GetEnvironmentVariable('GEMINI_API_KEY', 'User') -cne $key) { Stop-Unsaved 'Windows did not keep the setting.' }
Write-Host 'SAVED: the key works. Now quit Orion fully and open it again.' -ForegroundColor Green
