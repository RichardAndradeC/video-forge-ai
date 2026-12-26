@echo off
setlocal
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
where bash >nul 2>nul
if errorlevel 1 (
  echo [ERRO] Git Bash nao encontrado no PATH. Instale Git for Windows: winget install Git.Git
  exit /b 1
)
bash "%~dp0vforge" %*
