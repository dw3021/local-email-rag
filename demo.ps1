[CmdletBinding()]
param([switch]$Setup, [switch]$Serve, [switch]$Drive)
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
$oldHostSetting = $env:OLLAMA_HOST
try {
    $env:OLLAMA_HOST = '127.0.0.1:11434'
    $mamba = (Get-Command micromamba.exe).Source
    $models = (Invoke-RestMethod -NoProxy -TimeoutSec 10 -Uri 'http://127.0.0.1:11434/api/tags').models
    if ($Setup) {
        if (!$env:MAMBA_ROOT_PREFIX) { throw 'Set MAMBA_ROOT_PREFIX as shown in README.md' }
        $target = Join-Path $env:MAMBA_ROOT_PREFIX 'envs/local-email-rag'
        if (Test-Path -LiteralPath $target) {
            throw 'Environment already exists. Omit -Setup or use a fresh MAMBA_ROOT_PREFIX.'
        }
        foreach ($tag in 'nomic-embed-text:latest', 'qwen3:14b') {
            if ($tag -notin $models.name) {
                & ollama.exe pull $tag
                if ($LASTEXITCODE) { throw "Could not pull $tag" }
            }
        }
        & $mamba create -y -n local-email-rag -f environment.yml
        if ($LASTEXITCODE) { throw 'Environment creation failed' }
    }
    $entry = if ($Serve) { 'app.demo' } else { 'scripts.walkthrough' }
    $options = @()
    if ($Drive -and $Serve) { $options += '--drive' }
    elseif ($Drive) { $entry = 'scripts.drive_demo' }
    & $mamba run -n local-email-rag python -u -m $entry @options
    if ($LASTEXITCODE) { throw "Failed running $entry" }
}
finally {
    $env:OLLAMA_HOST = $oldHostSetting
    Pop-Location
}
