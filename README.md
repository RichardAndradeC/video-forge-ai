# video-forge-ai

Pipeline modular e multiplataforma para produção de **vídeos curtos virais (9:16)**, **minidramas realistas ("novelinhas")** e **vídeos longos widescreen (16:9)** — com ingestão multiplataforma antiplágio, áudio primeiro, encadeamento por último frame limpo, design sonoro normalizado (`-14 LUFS`), fila local de agendamento e loop opcional de aprendizado por métricas reais.

> **100% grátis no núcleo (Python + FFmpeg):** funciona com `Python 3.11–3.12`, `ffmpeg`, `yt-dlp[default]`, `deno`, `edge-tts`, `Pillow`, `NumPy`, `Playwright` e fontes de mídia abertas (NASA, Wikimedia Commons, Smithsonian, Internet Archive). Geradores pagos de imagem/vídeo, bancos opcionais com chave gratuita (`Pexels`/`Pixabay`) e APIs oficiais de publicação/analytics são **totalmente opcionais (opt-in)** e sempre passam por prévia de custo e confirmação humana.

---

## Estrutura deste Repositório

| Caminho | O que contém |
| --- | --- |
| **[`video-forge-ai/`](video-forge-ai/)** | **Pipeline principal completo** (100% Python + FFmpeg): 24 scripts, 13 skills, 10 schemas JSON, catálogo de 7 estilos, templates, docs e testes automatizados. |
| [`src/`](src/) · [`index.html`](index.html) | Painel web leve de visão geral (React + Vite) que acompanha este projeto. |

> **Dica para agentes de IA (Claude Code, Codex, Gemini/Antigravity):** os arquivos de instrução ficam em [`video-forge-ai/AGENTS.md`](video-forge-ai/AGENTS.md), [`video-forge-ai/REGRAS.md`](video-forge-ai/REGRAS.md), [`video-forge-ai/CLAUDE.md`](video-forge-ai/CLAUDE.md) e [`video-forge-ai/GEMINI.md`](video-forge-ai/GEMINI.md) (com ponteiros automáticos também nesta raiz).

---

## O que o `video-forge-ai/` consolida

1. **Lições práticas validadas em produção:** pipeline extraído e parametrizado do projeto documental *O Atalho de 193 km (Canal de Suez)* (`1080×1920`, `30 fps` / elementos `14 fps` *stop-motion*, `H.264 High yuv420p bt709`, `-14 LUFS`), corrigindo todos os 12 bugs registrados no relatório técnico.
2. **Inspiração clean-room de `paullabs/edit-labs-ai` (v2.2.0):** compatibilidade com plugins Claude Code / Codex (`.claude-plugin/` e `AGENTS.md`), execução no Windows via Git Bash + wrappers `.cmd`, ambientes isolados fora do plugin, portões humanos de aprovação e estilos clássicos (cortes de podcast, colagem em camadas, curiosidade histórica, explicador estilo Vox, documentário de arquivo e decupagem) evoluídos em código **100% original**.
3. **Seis módulos integrados (A–F):**
   - **Módulo A — Ingestor Multiplataforma (sem plágio):** YouTube, Instagram, TikTok (detecta carrossel `/photo/`), Facebook, Vimeo/X/Twitch/outros via `yt-dlp`, URLs diretas e arquivos locais, com fallback imediato, `curl_cffi` opcional e cookies estritamente opt-in.
   - **Módulo B — Fábrica de Vídeos Virais Originais:** roteiros ≤ ~90 palavras, hooks, open loops, zonas seguras `9:16`, catálogo de 7 estilos/paletas (incluindo **`comic_story_2d`**), busca NASA/Wikimedia, B-roll Pexels/Pixabay opcional e recorte local (`rembg` + fallback tesoura).
   - **Módulo C — Minidramas, Comic 2D e Cortes de Podcast:** bíblia de continuidade, encadeamento por **último frame limpo** (`extract_last_frame.py`), modo **Storytelling / Comic 2D** sem API paga (`build_comic_prompts.py`, `build_comic_cover.py`, `render_comic_reel.py`), cortes de podcast (`podcast_cutter.py`), legendas karaokê `.ass` (`ass_captions.py`) e mixagem `-14 LUFS`.
   - **Módulo D — Pipeline Dual-Format (`9:16` / `16:9`) e YouTube Longo:** normalização e concatenação sem dessincronia, capítulos/timestamps, cortes verticais sem barras pretas (`assemble_video.py`) e template de roteiro longo PT-BR.
   - **Módulo E — Redes Sociais e Loop de Aprendizado:** fila local e calendário desde o dia 1 (`America/Bahia`), importador CSV de métricas e adaptadores oficiais opt-in para YouTube Data/Analytics API, TikTok Content Posting API e Instagram Graph API.
   - **Módulo F — Setup, Modo `--auto` e QA Visual:** setup idempotente multiplataforma, portões de aprovação em `REGRAS.md`, auditoria técnica (`bt709` / `-14 LUFS`), folha de quadros PNG, gráfico de waveform/SFX e suíte de testes (`26` testes automatizados).

---

## Pré-requisitos

| Ferramenta | Obrigatória? | Versão / Observação |
| --- | --- | --- |
| **Python** | Sim | **3.11 ou 3.12** (`yt-dlp` encerrou suporte ao Python 3.10 em out/2026) |
| **FFmpeg / ffprobe** | Sim | Build recente com `libx264`, `aac`, `loudnorm` e `libass` (para queima de `.ass`) |
| **yt-dlp[default]** | Sim | Mantém `yt-dlp-ejs` para YouTube; atualize com frequência |
| **Deno** | Sim (YouTube) | Runtime JS/EJS padrão do `yt-dlp` (`>= 2.3.0`) |
| **curl_cffi** | Opcional | Habilita `--impersonate` para plataformas com bloqueio TLS/JA3 |
| **Git Bash** | Windows | Recomendado no Windows para executar scripts `.sh` e plugin |

---

## Instalação Rápida (Mac, Linux e Windows)

Todos os comandos abaixo devem ser executados dentro da pasta `video-forge-ai/`:

```bash
cd video-forge-ai
```

### macOS (Homebrew)
```bash
brew install python@3.12 ffmpeg yt-dlp deno
bash scripts/setup.sh
```

### Linux (Debian / Ubuntu)
```bash
sudo apt update && sudo apt install -y ffmpeg python3.11 python3.11-venv curl
# Instale Deno: https://deno.com
bash scripts/setup.sh
```

### Windows 10/11 (PowerShell + Git Bash)
```powershell
winget install Git.Git Python.Python.3.12 Gyan.FFmpeg yt-dlp.yt-dlp DenoLand.Deno
# Reinicie o terminal e execute (Git Bash ou PowerShell):
powershell -ExecutionPolicy Bypass -File scripts/setup.ps1
```
Veja detalhes e solução de problemas em [`video-forge-ai/docs/WINDOWS.md`](video-forge-ai/docs/WINDOWS.md).

---

## Início Rápido — Exemplos de Comandos

Com o terminal em `video-forge-ai/` e o ambiente virtual isolado ativado (criado por padrão em `~/.local/share/video-forge-ai/venv`):

### 1. Ingerir vídeo de referência (Módulo A)
```bash
python scripts/fetch_reference.py "https://www.youtube.com/watch?v=ID_DO_VIDEO" --out work/ref
python scripts/fetch_reference.py "https://www.instagram.com/reel/CODIGO/" --out work/ref
python scripts/fetch_reference.py "https://vm.tiktok.com/CODIGO/" --out work/ref
python scripts/fetch_reference.py "./raw/referencia.mp4" --out work/ref
python scripts/analyze_reference.py work/ref/metadata.json --out work/blueprint
```

### 2. Produzir um Short documental estilo mapa (Módulo B — Canal de Suez)
```bash
python scripts/fetch_media.py "Suez Canal Ever Given" --source both --download 3 --out work/suez/fotos
python scripts/run_pipeline.py \
  --project templates/project_suez.json \
  --script templates/roteiro_suez_exemplo.md \
  --work work/suez --out out/canal_de_suez_short.mp4 --auto
```

### 3. Utilitários v2.0: Recorte local, B-roll, Cortes de Podcast e QA visual
```bash
# Remover fundo localmente (rembg opcional + fallback estilo tesoura)
python scripts/remove_bg.py foto.jpg --out work/recorte.png

# Buscar B-roll em vídeo gratuito (Pexels/Pixabay opcionais via .env; fallback p/ fetch_media.py)
python scripts/fetch_broll.py "cargo ship aerial" --orientation portrait --download 3 --out work/broll

# Cortes de podcast: detectar silêncios (EDL) e remover pausas em 9:16
python scripts/podcast_cutter.py analyze raw/podcast.mp4 --out-edl work/edl_podcast.json
python scripts/podcast_cutter.py cut raw/podcast.mp4 --edl work/edl_podcast.json --out out/corte_9x16.mp4

# Legendas karaokê .ass (e queima via FFmpeg se libass estiver disponível)
python scripts/ass_captions.py work/palavras.json --out-ass work/legendas.ass
python scripts/ass_captions.py work/palavras.json --out-ass work/legendas.ass --burn-video out/corte_9x16.mp4 --out-video out/corte_legendado.mp4

# Conferência visual: folha de quadros + forma de onda do áudio/SFX
python scripts/contact_sheet.py out/corte_9x16.mp4 --out work/folha_quadros.png
python scripts/waveform_plot.py work/suez/audio/mix_final.wav --sfx-map work/suez/audio/sfx_map.json --out work/waveform.png

# Modo Comic / Storytelling 2D (v2.1 — zero API paga)
python scripts/build_comic_prompts.py templates/comic_story_exemplo.json --out-dir work/comic_prompts
python scripts/build_comic_cover.py --top "NEM PERDEU" --accent "O FÔLEGO!" --out work/capa_comic.png
python scripts/render_comic_reel.py templates/comic_story_exemplo.json --out out/comic_reel.mp4 --cover-out out/capa_final.png
```

Veja os exemplos completos de minidrama (`extract_last_frame.py`), montagem `16:9`/`9:16` (`assemble_video.py`), fila local (`social_queue.py`) e loop de métricas (`analytics_loop.py`) em [`video-forge-ai/README.md`](video-forge-ai/README.md).

---

## Como usar como Plugin / Multi-Agente

- **Claude Code / Codex:** manifestos em `video-forge-ai/.claude-plugin/` e `video-forge-ai/plugins/video-forge-ai/` com wrappers em `video-forge-ai/plugins/video-forge-ai/bin/` (`vforge` e `vforge.cmd`).
- **Gemini CLI / Antigravity / Outras IAs:** leem [`AGENTS.md`](AGENTS.md), [`CLAUDE.md`](CLAUDE.md) e [`GEMINI.md`](GEMINI.md) automaticamente, e seguem as 13 skills no padrão aberto `SKILL.md` em [`video-forge-ai/skills/`](video-forge-ai/skills/).

## Documentação Principal

- [`video-forge-ai/REGRAS.md`](video-forge-ai/REGRAS.md) — Regras inegociáveis (antiplágio, custos, portões, segurança, qualidade)
- [`video-forge-ai/AGENTS.md`](video-forge-ai/AGENTS.md) — Orquestração completa de agentes e skills
- [`video-forge-ai/ATRIBUICOES.md`](video-forge-ai/ATRIBUICOES.md) — Licenças e créditos de terceiros
- [`video-forge-ai/docs/ARQUITETURA.md`](video-forge-ai/docs/ARQUITETURA.md) — Fluxo ponta a ponta entre módulos A–F
- [`video-forge-ai/docs/REFERENCIAS.md`](video-forge-ai/docs/REFERENCIAS.md) — Projetos públicos e APIs oficiais verificados
- [`video-forge-ai/docs/PLATAFORMAS_ENTRADA.md`](video-forge-ai/docs/PLATAFORMAS_ENTRADA.md) — Limitações e troubleshooting por plataforma
- [`video-forge-ai/docs/WINDOWS.md`](video-forge-ai/docs/WINDOWS.md) — Guia específico para Windows (Git Bash e PowerShell)
- [`video-forge-ai/docs/SOCIAL_APIS.md`](video-forge-ai/docs/SOCIAL_APIS.md) — Requisitos reais de OAuth/auditoria (YouTube, TikTok, Instagram)
- [`video-forge-ai/docs/MINIDRAMA.md`](video-forge-ai/docs/MINIDRAMA.md) — Guia de novelinhas realistas e Scene Chaining
- [`video-forge-ai/docs/WIDESCREEN.md`](video-forge-ai/docs/WIDESCREEN.md) — Produção 16:9 longa, padronização e reframe 9:16
- [`video-forge-ai/assets/styles/paletas_e_estilos.json`](video-forge-ai/assets/styles/paletas_e_estilos.json) — Catálogo curado de 6 estilos e paletas
- [`video-forge-ai/templates/youtube_longo_exemplo.json`](video-forge-ai/templates/youtube_longo_exemplo.json) — Modelo de roteiro longo PT-BR

## Testes
```bash
cd video-forge-ai
python3 -m unittest discover -s tests -v
```

## Licença
Código sob licença **MIT** ([`LICENSE`](LICENSE)). Mídias externas utilizadas nos seus vídeos seguem as licenças originais documentadas em [`video-forge-ai/ATRIBUICOES.md`](video-forge-ai/ATRIBUICOES.md).
