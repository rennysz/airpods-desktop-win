param([string]$Action = "status", [string]$Hint = "")
# NOTE: keep this file ASCII-only. Windows PowerShell 5.1 reads a UTF-8 file
# without BOM as ANSI, and non-ASCII comments can break the script silently.
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Await($op, $type) {
    $m = $asTaskGeneric.MakeGenericMethod($type)
    $t = $m.Invoke($null, @($op))
    if (-not $t.Wait(10000)) { return $null }
    return $t.Result
}
$null = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]
# WinRT init can be slow on a cold start; retry instead of reporting "none" wrongly.
$mgr = $null
for ($i = 0; $i -lt 3 -and $null -eq $mgr; $i++) {
    $mgr = Await ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
    if ($null -eq $mgr) { Start-Sleep -Milliseconds 300 }
}
if ($null -eq $mgr) { Write-Output "error"; exit 0 }

# There may be several sessions at once (browser tabs, music app, video app...).
# GetCurrentSession() often points at an already-paused session, so pick the
# session that actually matches what we want to do.
$sessions = @($mgr.GetSessions())
if ($sessions.Count -eq 0) { Write-Output "none"; exit 0 }

function Get-Status($s) { return $s.GetPlaybackInfo().PlaybackStatus.ToString() }
function Alnum([string]$s) { return ($s -replace '[^A-Za-z0-9]', '').ToLower() }

$target = $null
$pool = @()
if ($Action -eq "pause") {
    $pool = @($sessions | Where-Object { (Get-Status $_) -eq "Playing" })
} elseif ($Action -eq "play") {
    $pool = @($sessions | Where-Object { (Get-Status $_) -in @("Paused", "Stopped") })
}
# Hint comes from Python (WASAPI active audio process). Prefer the session that
# matches it, otherwise we may pick a leftover "Playing" session with no sound.
if ($Hint -and $pool.Count -gt 0) {
    $h = Alnum $Hint
    $target = $pool | Where-Object { (Alnum $_.SourceAppUserModelId) -like "*$h*" } | Select-Object -First 1
}
if (-not $target -and $pool.Count -gt 0) { $target = $pool[0] }
if (-not $target) { $target = $mgr.GetCurrentSession() }
if (-not $target) { $target = $sessions[0] }

$status = Get-Status $target
$result = "-"
switch ($Action) {
    "pause"  { if ($status -eq "Playing") { $result = Await ($target.TryPauseAsync()) ([bool]) } else { $result = "skip" } }
    "play"   { if ($status -ne "Playing") { $result = Await ($target.TryPlayAsync()) ([bool]) } else { $result = "skip" } }
    "toggle" { $result = Await ($target.TryTogglePlayPauseAsync()) ([bool]) }
}
Start-Sleep -Milliseconds 150
$p = Get-Status $target
Write-Output ("{0}|{1}|{2}|{3}" -f $status, $p, $result, $target.SourceAppUserModelId)