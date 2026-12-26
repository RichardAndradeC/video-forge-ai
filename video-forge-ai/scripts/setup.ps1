# Setup idempotente do video-forge-ai para Windows 10/11 (PowerShell)
param(
  [switch]$Optional
)

$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

$RepoRoot = (Resolve-Path "$PSScriptRoot\..").Path
$VenvBase = if ($env:VIDEO_FORGE_HOME) { $env:VIDEO_FORGE_HOME } else { Join-Path $HOME ".local\share\video-forge-ai" }
$VenvDir = Join-Path $VenvBase "venv"

Write-Host "== video-forge-ai setup (Windows) =="
Write-Host "Repositorio: $RepoRoot"
Write-Host "Ambiente isolado: $VenvDir"

$PyCmd = $null
foreach ($cand in @("py -3.12", "py -3.11", "python")) {
  try {
    $parts = $cand.Split(" ")
    $exe = $parts[0]
    $args = if ($parts.Length -gt 1) { $parts[1..($parts.Length-1)] } else { @() }
    $ver = & $exe @args -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
    if ($ver -match "^3\.(11|12|13)$") {
      $PyCmd = @{ Exe = $exe; Args = $args; Ver = $ver }
      Write-Host "[OK] Python $ver encontrado ($cand)"
      break
    }
  } catch {}
}

if (-not $PyCmd) {
  Write-Host "[ERRO] Python 3.11+ nao encontrado. Instale com:"
  Write-Host "  winget install Git.Git Python.Python.3.12 Gyan.FFmpeg yt-dlp.yt-dlp DenoLand.Deno"
  exit 1
}

foreach ($tool in @("ffmpeg", "ffprobe", "yt-dlp", "deno", "bash")) {
  $found = Get-Command $tool -ErrorAction SilentlyContinue
  if ($found) {
    Write-Host "[OK] $tool : $($found.Source)"
  } else {
    Write-Host "[PENDENTE] $tool nao encontrado no PATH."
  }
}

New-Item -ItemType Directory -Force -Path $VenvBase | Out-Null
if (-not (Test-Path $VenvDir)) {
  & $PyCmd.Exe @($PyCmd.Args) -m venv $VenvDir
}

$VenvPy = Join-Path $VenvDir "Scripts\python.exe"
& $VenvPy -m pip install --upgrade pip
& $VenvPy -m pip install -r (Join-Path $RepoRoot "requirements.txt")

if ($Optional) {
  & $VenvPy -m pip install -r (Join-Path $RepoRoot "requirements-optional.txt")
}

Write-Host "`nSetup concluido! Para ativar no PowerShell:"
Write-Host "  & `"$VenvDir\Scripts\Activate.ps1`""
