# Starts the research application with Windows' normal local Ollama endpoint.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Test-Path '.venv\Scripts\python.exe')) { throw 'Run setup_windows.ps1 first.' }
$env:LOCAL_LLM_BASE_URL = 'http://127.0.0.1:11434/v1'
$env:LOCAL_LLM_MODEL = 'qwen3:8b'
$env:EXPERIMENT_BASE_MODEL = 'qwen3:8b'
try {
    $null = Invoke-RestMethod 'http://127.0.0.1:11434/api/version' -TimeoutSec 3
} catch {
    Start-Process -FilePath 'ollama' -ArgumentList 'serve' -WindowStyle Hidden
    Start-Sleep -Seconds 5
    try { $null = Invoke-RestMethod 'http://127.0.0.1:11434/api/version' -TimeoutSec 5 }
    catch { throw 'Ollama is not responding. Start the Ollama Windows app and retry.' }
}
$models = Invoke-RestMethod 'http://127.0.0.1:11434/api/tags'
if (-not ($models.models | Where-Object { $_.name -eq 'qwen3:8b' })) { throw 'Model missing; run ollama pull qwen3:8b.' }
$mode = if ($args.Count -gt 0) { $args[0] } else { 'web' }
switch ($mode) {
    'web' { Write-Host 'Open http://127.0.0.1:3001'; & '.\.venv\Scripts\python.exe' server.py }
    'tests' { & '.\.venv\Scripts\python.exe' -m pytest -q -m 'not real_ollama' }
    'real-test' { $env:RUN_REAL_OLLAMA = '1'; & '.\.venv\Scripts\python.exe' -m pytest -q -m real_ollama }
    default { throw 'Usage: .\start_windows.ps1 [web|tests|real-test]' }
}
