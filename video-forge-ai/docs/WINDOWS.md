# Guia para Windows 10/11 (`docs/WINDOWS.md`)

O `video-forge-ai` roda nativamente no Windows 10/11 via **Git Bash** (scripts `.sh` e wrapper `vforge`) ou **PowerShell** (`scripts/setup.ps1` e `vforge.cmd`).

## 1. Instalação única de pré-requisitos
Abra o PowerShell e execute:
```powershell
winget install Git.Git Python.Python.3.12 Gyan.FFmpeg yt-dlp.yt-dlp DenoLand.Deno
```
> **Por que Python 3.12 (e não 3.10)?** O `yt-dlp` encerrou o suporte ao Python 3.10 após o EOL oficial de outubro/2026.

Depois de instalar, **feche e reabra** o terminal (e o Claude Code, se usar como plugin) para carregar o novo `PATH`.

## 2. Rodar o setup isolado
Via PowerShell:
```powershell
powershell -ExecutionPolicy Bypass -File scripts/setup.ps1
# Com opcionais (curl_cffi, faster-whisper, scenedetect, APIs Google):
powershell -ExecutionPolicy Bypass -File scripts/setup.ps1 -Optional
```
Via Git Bash:
```bash
bash scripts/setup.sh
```
O ambiente virtual é criado fora do plugin/repositório em `C:\Users\<voce>\.local\share\video-forge-ai\venv`.

## 3. Cuidados internos adotados no projeto
- **UTF-8 forçado:** `PYTHONUTF8=1` e `PYTHONIOENCODING=utf-8` evitam erros `cp1252` ao imprimir acentos.
- **LF nos scripts bash:** `.gitattributes` impede que o Git for Windows converta `.sh` e `bin/vforge` para CRLF (o que causa `bash\r: No such file or directory`).
- **Wrappers `.cmd`:** `plugins/video-forge-ai/bin/vforge.cmd` delega para o Git Bash.
- **Processos:** nunca use `os.kill(pid, 0)` no Windows para testar se um processo está vivo (isso encerra o processo no Windows).
- **Caminhos portáteis:** todos os scripts usam `pathlib.Path` — zero caminhos absolutos pessoais.

## 4. Problemas comuns
| Sintoma | Solução |
| --- | --- |
| `python` abre a Microsoft Store | Desligue o alias em *Configurações → Aplicativos → Aliases de execução de aplicativo*. |
| `bash\r: No such file or directory` | Rode `git config --global core.autocrlf input` e restaure o arquivo (`git checkout -- scripts/`). |
| `'bash' não é reconhecido` | Instale o Git for Windows (`winget install Git.Git`) e reinicie o terminal. |
| `No supported JavaScript runtime` no YouTube | Confirme `deno --version` no PATH. |
