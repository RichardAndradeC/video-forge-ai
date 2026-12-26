#!/usr/bin/env bash
# Setup idempotente do video-forge-ai para macOS, Linux e Windows (Git Bash).
set -euo pipefail

export PYTHONUTF8=1
export PYTHONIOENCODING=utf-8

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
VENV_BASE="${VIDEO_FORGE_HOME:-$HOME/.local/share/video-forge-ai}"
VENV_DIR="$VENV_BASE/venv"
WITH_OPTIONAL=0

for arg in "$@"; do
  case "$arg" in
    --optional) WITH_OPTIONAL=1 ;;
    -h|--help)
      echo "Uso: bash scripts/setup.sh [--optional]"
      exit 0
      ;;
  esac
done

echo "== video-forge-ai setup =="
echo "Repositorio: $REPO_ROOT"
echo "Ambiente isolado: $VENV_DIR"

# 1. Localizar Python 3.11+ (yt-dlp encerrou suporte ao 3.10 em out/2026)
PY_BIN=""
for cand in python3.12 python3.11 python3 python; do
  if command -v "$cand" >/dev/null 2>&1; then
    VER="$("$cand" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || true)"
    case "$VER" in
      3.11|3.12|3.13)
        PY_BIN="$(command -v "$cand")"
        echo "[OK] Python $VER encontrado: $PY_BIN"
        break
        ;;
      *)
        echo "[AVISO] $cand ($VER) fora da faixa recomendada 3.11-3.12."
        ;;
    esac
  fi
done

if [ -z "$PY_BIN" ]; then
  echo "[ERRO] Python 3.11+ nao encontrado."
  echo "  Mac:     brew install python@3.12"
  echo "  Linux:   sudo apt install python3.12 python3.12-venv"
  echo "  Windows: winget install Python.Python.3.12"
  exit 1
fi

# 2. Checar ferramentas externas
check_tool() {
  local name="$1" hint="$2"
  if command -v "$name" >/dev/null 2>&1; then
    echo "[OK] $name: $(command -v "$name")"
  else
    echo "[PENDENTE] $name nao encontrado. Instale: $hint"
  fi
}

check_tool ffmpeg "brew install ffmpeg | sudo apt install ffmpeg | winget install Gyan.FFmpeg"
check_tool ffprobe "acompanha o pacote ffmpeg"
check_tool yt-dlp "pipx install yt-dlp | winget install yt-dlp.yt-dlp (tambem sera instalado no venv)"
check_tool deno "https://deno.com (runtime JS/EJS padrao do yt-dlp para YouTube)"

# 3. Criar venv isolado fora do plugin/repositorio
mkdir -p "$VENV_BASE"
if [ ! -d "$VENV_DIR" ]; then
  echo "Criando ambiente virtual em $VENV_DIR ..."
  "$PY_BIN" -m venv "$VENV_DIR"
else
  echo "[OK] Ambiente virtual ja existe."
fi

if [ -f "$VENV_DIR/Scripts/python.exe" ]; then
  VENV_PY="$VENV_DIR/Scripts/python.exe"
else
  VENV_PY="$VENV_DIR/bin/python"
fi

"$VENV_PY" -m pip install --upgrade pip
"$VENV_PY" -m pip install -r "$REPO_ROOT/requirements.txt"

if [ "$WITH_OPTIONAL" -eq 1 ]; then
  echo "Instalando dependencias opcionais (curl_cffi, faster-whisper, scenedetect, APIs oficiais)..."
  "$VENV_PY" -m pip install -r "$REPO_ROOT/requirements-optional.txt"
fi

echo ""
echo "== Diagnostico final =="
"$VENV_PY" -c "import yt_dlp; print('[OK] yt-dlp:', yt_dlp.version.__version__)" || true
"$VENV_PY" -c "import curl_cffi; print('[OK] curl_cffi disponivel (impersonacao ativa)')" 2>/dev/null || echo "[INFO] curl_cffi nao instalado (opcional)."
echo "Setup concluido! Ative com:"
if [ -f "$VENV_DIR/Scripts/activate" ]; then
  echo "  source \"$VENV_DIR/Scripts/activate\""
else
  echo "  source \"$VENV_DIR/bin/activate\""
fi
