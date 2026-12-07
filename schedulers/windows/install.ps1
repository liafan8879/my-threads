# Register a Task Scheduler task that runs the approved queue every 5 minutes, without a console window.
# Usage: install.ps1 -Storage C:\path\to\storage [-Autoposter C:\path\to\venv\Scripts\autoposter.exe]
param(
  [Parameter(Mandatory=$true)][string]$Storage,
  [string]$Autoposter = ""
)
$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path $Storage).Path
if (-not (Test-Path (Join-Path $Root 'autoposter.yaml'))) { throw "No autoposter.yaml in $Root" }
if (-not $Autoposter) {
  $Found = Get-Command autoposter -ErrorAction SilentlyContinue
  if (-not $Found) { throw "autoposter is not on PATH; pass -Autoposter <venv>\Scripts\autoposter.exe" }
  $Autoposter = $Found.Source
}
$Pythonw = Join-Path (Split-Path (Resolve-Path $Autoposter).Path) 'pythonw.exe'
if (-not (Test-Path $Pythonw)) { throw "No pythonw.exe next to $Autoposter" }
New-Item -ItemType Directory -Force (Join-Path $Root '.autoposter') | Out-Null
$Action = New-ScheduledTaskAction -Execute $Pythonw -Argument '-m autoposter.scheduled post run' -WorkingDirectory $Root
$Trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5) `
  -RepetitionDuration (New-TimeSpan -Days 3650)
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries `
  -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName 'Autoposter' -Action $Action -Trigger $Trigger -Settings $Settings `
  -Description "Run the approved Autoposter queue in $Root" -Force | Out-Null
Write-Host "Installed the Autoposter task for $Root; log: $Root\.autoposter\scheduler.log"
Write-Host "Remove it with: Unregister-ScheduledTask -TaskName Autoposter -Confirm:`$false"
