<#
.SYNOPSIS
  Prepares KaliBridge Pro: checks Docker, creates .env, builds the images, creates the volumes.
  Safe to run again; that is also how to update Kali and its tools.
.PARAMETER Update
  Rebuild from the newest Kali packages instead of using what was built before.
#>
param([switch]$Update)
. "$PSScriptRoot\scripts\common.ps1"

Start-DockerEngine
Initialize-Settings

$settings = Read-Settings
$package = if ($settings.Contains('KALI_METAPACKAGE')) { $settings['KALI_METAPACKAGE'] } else { 'kali-linux-headless' }
if ($package) {
    Write-Step "Building the images with $package. The first build downloads several GB and can take a while."
} else {
    Write-Step 'Building the images with a small Kali system.'
}
$options = @()
if ($Update) { $options = '--pull', '--no-cache' }
Invoke-Compose build @options kali server

Write-Step 'Creating the containers and persistent volumes'
Invoke-Compose create --no-build

Write-Host "`nInstalled. Start it with:  .\start.ps1" -ForegroundColor Green
