[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$SeedsFile,
    [string]$WorkerId = $env:VAI_WORKER_ID,
    [string]$OllamaModel = $env:VAI_OLLAMA_MODEL
)
$ErrorActionPreference = 'Stop'
if (-not (Test-Path -LiteralPath $SeedsFile -PathType Leaf)) { throw 'A trusted seeds file is required. Obtain pinned seeds from your network operator.' }
if (-not $WorkerId) { $WorkerId = $env:COMPUTERNAME.ToLowerInvariant() }
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw 'Git for Windows is required; install Git and rerun.' }
$Python = Get-Command py -ErrorAction SilentlyContinue
if (-not $Python) { $Python = Get-Command python -ErrorAction SilentlyContinue }
if (-not $Python) { throw 'Python 3.10+ is required; install it from python.org and enable the launcher/PATH.' }
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
if (-not (Test-Path (Join-Path $Root 'pyproject.toml'))) {
    $Root = Join-Path $env:LOCALAPPDATA 'VentilatingAI\source'
    if (-not (Test-Path (Join-Path $Root '.git'))) {
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Root) | Out-Null
        git clone --depth 1 https://github.com/Limkco/VentilatingAi.git $Root
    } else {
        git -C $Root pull --ff-only origin main
        if ($LASTEXITCODE -ne 0) { throw 'Could not safely fast-forward the VentilatingAI installation. Back up local source changes and retry.' }
    }
}
$State = Join-Path $env:LOCALAPPDATA 'VentilatingAI'
$Config = Join-Path $State 'config'
New-Item -ItemType Directory -Force -Path $Config | Out-Null
$SeedsDestination = Join-Path $Config 'seeds.txt'
Copy-Item -LiteralPath (Resolve-Path $SeedsFile) -Destination $SeedsDestination -Force
$Venv = Join-Path $State 'venv'
if (Get-Command py -ErrorAction SilentlyContinue) { & py -3 -m venv $Venv } else { & python -m venv $Venv }
$VenvPython = Join-Path $Venv 'Scripts\python.exe'
$env:PYTHONPATH = Join-Path $Root 'src'
$env:VAI_INSTALL_SEEDS = $SeedsDestination
& $VenvPython -c "import os,sys; from pathlib import Path; from ventilating_ai.federation import read_seed_entries; assert sys.version_info >= (3,10), 'Python 3.10+ is required'; e=read_seed_entries(Path(os.environ['VAI_INSTALL_SEEDS'])); assert e and all(x.coordinator_id and x.fingerprint for x in e), 'Seeds require URL COORDINATOR_ID SHA256_FINGERPRINT'; print('Pinned seeds validated:',len(e))"
if ($LASTEXITCODE -ne 0) { throw 'Python version or seed validation failed.' }
Remove-Item Env:\VAI_INSTALL_SEEDS
& $VenvPython -m pip install --upgrade pip
& $VenvPython -m pip install -e $Root
$OllamaTags = $null
try { $OllamaTags = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 2 } catch {}
if ($OllamaTags) {
    if (-not $OllamaModel -and $OllamaTags.models.Count -gt 0) {
        $OllamaModel = $OllamaTags.models[0].name
        Write-Host "Ollama detected; automatically selecting installed model $OllamaModel."
    } elseif ($OllamaTags.models.Count -eq 0) { Write-Host 'Ollama detected but no model is installed; install one or pass -OllamaModel TAG.' }
} else { Write-Host 'Ollama not detected. Install/start Ollama and pass -OllamaModel TAG; otherwise placeholder fallback is used.' }
$NodeArgs = @('-m','ventilating_ai.node','--worker-id',$WorkerId,'--seeds-file',$SeedsDestination,'--data-dir',(Join-Path $State 'node-data'),'--dashboard')
if ($OllamaModel) { $NodeArgs += @('--ollama-model',$OllamaModel) }
Write-Host "Starting node $WorkerId. Dashboard: http://127.0.0.1:8765/ (Ctrl-C stops the node)."
Push-Location $Root
try { & $VenvPython @NodeArgs } finally { Pop-Location }
