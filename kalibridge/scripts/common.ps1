# Shared by the scripts in the project folder. Works in Windows PowerShell 5.1 and PowerShell 7.
$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$SettingsFile = Join-Path $ProjectRoot '.env'

function Write-Step([string]$Text) { Write-Host "==> $Text" -ForegroundColor Cyan }

function Stop-WithMessage([string]$Text) {
    Write-Host $Text -ForegroundColor Red
    exit 1
}

function Test-DockerEngine {
    # Windows PowerShell turns a native program's stderr into errors, so silence it via cmd.
    cmd /c 'docker info >nul 2>&1'
    return $LASTEXITCODE -eq 0
}

function Find-DockerDesktop {
    $folders = @()
    # A per-user installation registers itself under HKCU, an ordinary one under HKLM.
    foreach ($hive in 'HKCU:', 'HKLM:') {
        $key = "$hive\Software\Microsoft\Windows\CurrentVersion\Uninstall\Docker Desktop"
        if (Test-Path $key) { $folders += (Get-ItemProperty $key).InstallLocation }
    }
    $folders += "$env:ProgramFiles\Docker\Docker", "$env:LOCALAPPDATA\Programs\DockerDesktop"
    foreach ($folder in $folders) {
        if ($folder) {
            $program = Join-Path $folder 'Docker Desktop.exe'
            if (Test-Path $program) { return $program }
        }
    }
}

function Start-DockerEngine {
    $desktop = Find-DockerDesktop
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        if (-not $desktop) {
            Stop-WithMessage "Docker was not found. Install Docker Desktop from https://www.docker.com/products/docker-desktop/ and run this again."
        }
        $env:Path += ';' + (Join-Path (Split-Path $desktop) 'resources\bin')
    }
    cmd /c 'docker compose version >nul 2>&1'
    if ($LASTEXITCODE -ne 0) { Stop-WithMessage 'Docker Compose is missing. Update Docker Desktop.' }
    if (Test-DockerEngine) { return }
    if (-not $desktop) { Stop-WithMessage 'The Docker engine is not running. Start it and run this again.' }

    Write-Step 'Starting Docker Desktop'
    Start-Process $desktop
    $deadline = (Get-Date).AddMinutes(3)
    while (-not (Test-DockerEngine)) {
        if ((Get-Date) -gt $deadline) { Stop-WithMessage 'Docker Desktop did not become ready within 3 minutes. Open it to see why.' }
        Start-Sleep 2
    }
}

function New-Token {
    $bytes = New-Object byte[] 32
    $random = [Security.Cryptography.RandomNumberGenerator]::Create()
    $random.GetBytes($bytes)
    $random.Dispose()
    return [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+', '-').Replace('/', '_')
}

function Save-Text([string]$Path, [string]$Text) {
    # Without a byte order mark, which docker compose would read as part of the first line.
    [IO.File]::WriteAllText($Path, $Text, (New-Object Text.UTF8Encoding $false))
}

function Initialize-Settings {
    if (-not (Test-Path $SettingsFile)) {
        Write-Step 'Creating .env'
        Copy-Item (Join-Path $ProjectRoot '.env.example') $SettingsFile
    }
    $text = [IO.File]::ReadAllText($SettingsFile)
    if ($text -match '(?m)^KALIBRIDGE_TOKEN=[ \t]*\r?$') {
        Write-Step 'Generating an access token'
        Save-Text $SettingsFile ($text -replace '(?m)^KALIBRIDGE_TOKEN=[ \t]*(\r?)$', "KALIBRIDGE_TOKEN=$(New-Token)`$1")
    }
}

function Read-Settings {
    $settings = @{}
    foreach ($line in [IO.File]::ReadAllLines($SettingsFile)) {
        if ($line -match '^\s*([A-Z_]+)\s*=\s*(.*?)\s*$') { $settings[$Matches[1]] = $Matches[2] }
    }
    return $settings
}

function Assert-Installed {
    if (-not (Test-Path $SettingsFile)) { Stop-WithMessage 'KaliBridge is not installed yet. Run .\install.ps1 first.' }
}

function Invoke-Compose {
    # Compose reports progress on stderr. Under 'Stop', Windows PowerShell can mistake that for
    # a failure when output is redirected, so only the exit code decides.
    $ErrorActionPreference = 'Continue'
    & docker compose --project-directory $ProjectRoot @args
    if ($LASTEXITCODE -ne 0) { Stop-WithMessage "docker compose $($args[0]) failed; see the messages above." }
}
