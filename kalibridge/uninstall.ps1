<#
.SYNOPSIS
  Removes the KaliBridge containers. Persistent data is only deleted when asked for and confirmed.
.PARAMETER RemoveVolumes
  Also delete the Docker volumes: Kali's /root and the Python environment.
.PARAMETER RemoveImages
  Also delete the built images.
#>
param([switch]$RemoveVolumes, [switch]$RemoveImages)
. "$PSScriptRoot\scripts\common.ps1"

Assert-Installed
Start-DockerEngine

$options = @()
if ($RemoveVolumes) {
    Write-Host 'This permanently deletes the volumes with Kali''s /root folder and every installed Python package.' -ForegroundColor Yellow
    if ((Read-Host "Type 'delete' to confirm") -ceq 'delete') {
        $options += '--volumes'
    } else {
        Write-Host 'Not confirmed: the volumes are kept.'
    }
}
if ($RemoveImages) { $options += '--rmi', 'all' }

Write-Step 'Removing the containers'
Invoke-Compose down @options

Write-Host 'Removed.' -ForegroundColor Green
if ($options -notcontains '--volumes') {
    Write-Host 'The volumes are kept, so .\install.ps1 brings your environment back. Delete them with: .\uninstall.ps1 -RemoveVolumes'
}
Write-Host "Your files in $(Join-Path $ProjectRoot 'workspace') and the settings in .env were not touched."
