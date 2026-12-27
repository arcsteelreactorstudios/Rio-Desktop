<#
.SYNOPSIS
  Shows ready-to-use client configuration with this installation's address and token filled in.
.PARAMETER Client
  claude-code, claude-desktop, codex, openclaw or json (the generic form many clients accept).
.PARAMETER Copy
  Put it on the clipboard instead of showing it, to keep the token off the screen.
#>
param(
    [Parameter(Mandatory)][ValidateSet('claude-code', 'claude-desktop', 'codex', 'openclaw', 'json')][string]$Client,
    [switch]$Copy
)
. "$PSScriptRoot\scripts\common.ps1"

Assert-Installed
$settings = Read-Settings
$port = if ($settings['KALIBRIDGE_PORT']) { $settings['KALIBRIDGE_PORT'] } else { '8765' }
$name = if ($settings['KALIBRIDGE_NAME']) { $settings['KALIBRIDGE_NAME'] } else { 'kalibridge' }
$file = @{
    'claude-code' = 'claude-code.txt'; 'claude-desktop' = 'claude-desktop.json'; 'codex' = 'codex.toml'
    'openclaw' = 'openclaw.txt'; 'json' = 'generic-http.json'
}[$Client]
$text = [IO.File]::ReadAllText((Join-Path $ProjectRoot "examples\$file"))
$text = $text.Replace('YOUR_TOKEN', $settings['KALIBRIDGE_TOKEN']).Replace('127.0.0.1:8765', "127.0.0.1:$port").Replace('kalibridge-server', "$name-server").Trim()
if ($Client -eq 'claude-desktop') {
    # Desktop apps do not always see the same PATH as a terminal, so name docker.exe in full.
    $docker = Get-Command docker -ErrorAction SilentlyContinue
    if ($docker) { $text = $text.Replace('"docker"', (ConvertTo-Json $docker.Source)) }
}
if ($Copy) { Set-Clipboard $text; Write-Host 'Copied to the clipboard.' } else { $text }
