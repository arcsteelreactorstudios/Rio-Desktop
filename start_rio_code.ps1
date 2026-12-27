# Runs Claude Code on Rio instead of Claude: starts llama-server with Rio (Anthropic-compatible
# /v1/messages endpoint, port 8095) and launches `claude` pointed at it, with sub-agents and the
# background model on Rio too. Every setting applies to this process only and is restored on exit.
#
# Usage:  .\start_rio_code.ps1                      (interactive Claude Code on Rio, current folder)
#         .\start_rio_code.ps1 -p "fix the failing test"
#         .\start_rio_code.ps1 -Slots 2             (two parallel slots, e.g. for parallel sub-agents; needs more VRAM)
#         .\start_rio_code.ps1 -Server https://...  (use a remote Rio server instead, e.g. Colab; set RIO_SERVER_KEY)
param(
    [string]$Model = "$PSScriptRoot\models\gguf\rio-9b-q4_k_m.gguf",
    [int]$Context = 32768,          # tokens per slot; Claude Code's prompt alone is ~8k
    [int]$Slots = 1,
    [string]$Server = "",
    [Parameter(ValueFromRemainingArguments = $true)] $ClaudeArgs
)
$names = "ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_MODEL",
         "ANTHROPIC_DEFAULT_HAIKU_MODEL", "CLAUDE_CODE_SUBAGENT_MODEL", "CLAUDE_CODE_MAX_CONTEXT_TOKENS",
         "CLAUDE_CODE_MAX_OUTPUT_TOKENS", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
         "LLAMA_ARG_CPU_MOE", "LLAMA_ARG_MOE_CACHE_MIB", "LLAMA_ARG_MOE_CACHE_CPU_SHARE"
$saved = @{}; foreach ($n in $names) { $saved[$n] = [Environment]::GetEnvironmentVariable($n, "Process") }
$proc = $null
# Qwen3.5 needs llama.cpp b13544 or newer; this copy lives in tools\ (older global installs cannot load Rio).
$llama = "$PSScriptRoot\tools\llama-b13544\llama-server.exe"
try {
    # Your global LLAMA_ARG_*MOE* settings are for MoE models and break dense ones: cleared for this run only.
    Remove-Item Env:LLAMA_ARG_CPU_MOE, Env:LLAMA_ARG_MOE_CACHE_MIB, Env:LLAMA_ARG_MOE_CACHE_CPU_SHARE -ErrorAction SilentlyContinue
    if ($Server) {
        $base = $Server.TrimEnd("/")
        $env:ANTHROPIC_AUTH_TOKEN = if ($env:RIO_SERVER_KEY) { $env:RIO_SERVER_KEY } else { "rio-local" }
    } else {
        $base = "http://127.0.0.1:8095"
        $env:ANTHROPIC_AUTH_TOKEN = "rio-local"
        $proc = Start-Process $llama -PassThru -WindowStyle Minimized -ArgumentList @(
            "-m", "`"$Model`"", "-dev", "Vulkan1", "-ngl", "99", "-c", ($Context * $Slots), "-np", $Slots,
            "-fa", "on", "--cache-type-k", "q8_0", "--cache-type-v", "q8_0", "--jinja", "--reasoning", "off",
            "--alias", "rio", "--host", "127.0.0.1", "--port", "8095")
        Write-Host "Loading Rio..."
        do { Start-Sleep 1; try { $ok = (Invoke-RestMethod "$base/health").status -eq "ok" } catch { $ok = $false } }
        until ($ok -or $proc.HasExited)
        if ($proc.HasExited) { throw "llama-server failed to start (try a smaller -Context)" }
    }
    $env:ANTHROPIC_BASE_URL = $base
    Remove-Item Env:ANTHROPIC_API_KEY -ErrorAction SilentlyContinue
    $env:ANTHROPIC_MODEL = "rio"; $env:ANTHROPIC_DEFAULT_HAIKU_MODEL = "rio"; $env:CLAUDE_CODE_SUBAGENT_MODEL = "rio"
    $env:CLAUDE_CODE_MAX_CONTEXT_TOKENS = $Context
    $env:CLAUDE_CODE_MAX_OUTPUT_TOKENS = 8192       # default 32000 would leave no room in a 32k window
    $env:CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC = "1"
    # The tool set Rio was trained on (the full default set is ~20k tokens of schemas).
    & claude --tools "Bash,Read,Edit,Write,Glob,Grep,WebFetch,Agent" @ClaudeArgs
} finally {
    if ($proc) { Stop-Process -Id $proc.Id -ErrorAction SilentlyContinue }
    foreach ($n in $names) { [Environment]::SetEnvironmentVariable($n, $saved[$n], "Process") }
}
