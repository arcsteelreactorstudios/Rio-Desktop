<#
.SYNOPSIS
  Starts KaliBridge Pro and the Kali container, checks that MCP answers, shows how to connect.
.PARAMETER Open
  Also open the dashboard in the browser, already signed in.
#>
param([switch]$Open)
. "$PSScriptRoot\scripts\common.ps1"

Start-DockerEngine
if (-not (Test-Path $SettingsFile)) {
    & "$PSScriptRoot\install.ps1"
    if (-not $?) { exit 1 }
}

Write-Step 'Starting KaliBridge and Kali'
Invoke-Compose up --detach --wait

Write-Step 'Checking the MCP server'
Invoke-Compose exec -T server python -m app.main check

$settings = Read-Settings
$port = if ($settings['KALIBRIDGE_PORT']) { $settings['KALIBRIDGE_PORT'] } else { '8765' }
$address = "http://127.0.0.1:$port"
Write-Host "`nKaliBridge Pro is running." -ForegroundColor Green
Write-Host "  MCP endpoint   $address/mcp"
Write-Host "  Dashboard      $address"
Write-Host "  Access token   the KALIBRIDGE_TOKEN line in $SettingsFile"
Write-Host "  Shared folder  $(Join-Path $ProjectRoot 'workspace')  (/workspace in Kali)"
Write-Host "  Client setup   docs\clients.md, or run .\connect.ps1"
if ($settings['KALIBRIDGE_BIND'] -and $settings['KALIBRIDGE_BIND'] -ne '127.0.0.1') {
    Write-Host "  Listening on $($settings['KALIBRIDGE_BIND']): other machines can reach it, and traffic is not encrypted. See docs\clients.md." -ForegroundColor Yellow
}
if ($Open) { Start-Process "$address/#token=$($settings['KALIBRIDGE_TOKEN'])" }
