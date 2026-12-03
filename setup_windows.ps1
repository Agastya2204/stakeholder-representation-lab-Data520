# Run in Windows PowerShell from the extracted project folder.
# If PowerShell blocks scripts, use: powershell -ExecutionPolicy Bypass -File .\setup_windows.ps1
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Get-Command py -ErrorAction SilentlyContinue) -and -not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw 'Python 3.11 or newer is required. Install it from python.org, then reopen PowerShell.'
}
if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
    throw 'Ollama is required. Install from https://ollama.com/download/windows and reopen PowerShell.'
}
$pythonCmd = if (Get-Command py -ErrorAction SilentlyContinue) { 'py' } else { 'python' }
if (-not (Test-Path '.venv\Scripts\python.exe')) { & $pythonCmd -m venv .venv }
if ($LASTEXITCODE -ne 0) { throw 'Could not create Python virtual environment.' }
& '.\.venv\Scripts\python.exe' -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw 'Pip update failed.' }
& '.\.venv\Scripts\python.exe' -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
if (-not (Test-Path '.env')) { Copy-Item '.env.example' '.env' }
Write-Host 'Downloading required Qwen3 8B model; this may take some time...'
& ollama pull qwen3:8b
if ($LASTEXITCODE -ne 0) { throw 'Ollama model download failed.' }
Write-Host 'Setup complete. Run: powershell -ExecutionPolicy Bypass -File .\start_windows.ps1'
