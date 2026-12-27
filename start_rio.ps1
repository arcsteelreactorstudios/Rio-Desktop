# Starts Rio: the llama.cpp model server (port 8090) and the web UI (http://127.0.0.1:7860).
# Usage:  .\start_rio.ps1            (web UI)
#         .\start_rio.ps1 -Cli       (terminal chat)
param([switch]$Cli, [string]$Model = "$PSScriptRoot\models\gguf\rio-9b-q4_k_m.gguf")
# Qwen3.5 needs llama.cpp b13544 or newer; this copy lives in tools\ (older global installs cannot load Rio).
$llama = "$PSScriptRoot\tools\llama-b13544\llama-server.exe"

# Your global LLAMA_ARG_*MOE* settings are for MoE models and stop dense models from loading;
# clear them for this process only (your user environment is not changed).
Remove-Item Env:LLAMA_ARG_CPU_MOE, Env:LLAMA_ARG_MOE_CACHE_MIB, Env:LLAMA_ARG_MOE_CACHE_CPU_SHARE -ErrorAction SilentlyContinue

$server = Start-Process $llama -PassThru -WindowStyle Minimized -ArgumentList @(
    "-m", "`"$Model`"", "-dev", "Vulkan1", "-ngl", "99", "-c", "49152", "-np", "2", "-fa", "on", "--cache-type-k", "q8_0", "--cache-type-v", "q8_0",
    "--jinja", "--reasoning", "off", "--port", "8090", "--host", "127.0.0.1")
Write-Host "Loading Rio's model..."
do { Start-Sleep 1; try { $ok = (Invoke-RestMethod http://127.0.0.1:8090/health).status -eq "ok" } catch { $ok = $false } }
until ($ok -or $server.HasExited)
if ($server.HasExited) { Write-Error "llama-server failed to start"; exit 1 }

try {
    if ($Cli) { & "$PSScriptRoot\.venv\Scripts\python.exe" "$PSScriptRoot\chat.py" }
    else {
        Start-Process "http://127.0.0.1:7860"
        & "$PSScriptRoot\.venv\Scripts\python.exe" "$PSScriptRoot\app.py"
    }
} finally { Stop-Process -Id $server.Id -ErrorAction SilentlyContinue }
