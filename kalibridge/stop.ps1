<#
.SYNOPSIS
  Stops KaliBridge Pro gracefully. Nothing is deleted; .\start.ps1 brings everything back.
#>
. "$PSScriptRoot\scripts\common.ps1"

Assert-Installed
if (-not (Test-DockerEngine)) { Write-Host 'The Docker engine is not running, so neither is KaliBridge.'; exit }
Write-Step 'Stopping KaliBridge and Kali'
Invoke-Compose stop
Write-Host 'Stopped. Files, packages and settings are kept.' -ForegroundColor Green
