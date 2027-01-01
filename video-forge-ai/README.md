# video-forge-ai

Pipeline modular e multiplataforma para produção de **vídeos curtos virais (9:16)**, **minidramas realistas ("novelinhas")** e **vídeos longos widescreen (16:9)** — com ingestão multiplataforma antiplágio, áudio primeiro, encadeamento por último frame limpo, design sonoro normalizado (`-14 LUFS`), fila local de agendamento e loop opcional de aprendizado por métricas reais.

> **100% grátis no núcleo:** funciona com `Python 3.11–3.13`, `ffmpeg`, `yt-dlp[default]`, `deno`, `edge-tts`, `Pillow`, `NumPy`, `Playwright`, busca automática via **NASA** e **Wikimedia Commons** (`fetch_media.py`) e B-roll opcional **Pexels/Pixabay** com chave gratuita (`fetch_broll.py`). Fontes como Smithsonian Open Access e Internet Archive estão listadas apenas para download manual em `assets/guides/fontes_licenciadas.md`. Geradores pagos de imagem/vídeo e APIs oficiais de publicação/analytics são **totalmente opcionais (opt-in)** e sempre passam por prévia de custo e confirmação humana.

---

## O que este repositório consolida

1. **Lições práticas validadas em produção:** pipeline extraído e parametrizado do projeto documental *O Atalho de 193 km (Canal de Suez)* (`1080×1920`, `30 fps` / elementos `14 fps` *stop-motion*, `H.264 High yuv420p bt709`, `-14 LUFS`), corrigindo todos os 12 bugs registrados no relatório técnico.
2. **Inspiração clean-room de `paullabs/edit-labs-ai` (v2.2.0):** compatibilidade com plugins Claude Code / Codex (`.claude-plugin/` e `AGENTS.md`), execução no Windows via Git Bash + wrappers `.cmd`, ambientes isolados fora do plugin, portões humanos de aprovação e estilos clássicos (cortes de podcast, colagem em camadas, curiosidade histórica, explicador estilo Vox, documentário de arquivo e decupagem) evoluídos em código **100% original** (já que o repositório de referência não declara arquivo `LICENSE`).
3. **Seis módulos integrados (A–F):**
   - **Módulo A — Ingestor Multiplataforma (sem plágio):** YouTube, Instagram, TikTok (detecta carrossel `/photo/`), Facebook, Vimeo/X/Twitch/outros via `yt-dlp`, URLs diretas e arquivos locais, com fallback imediato, `curl_cffi` opcional e cookies estritamente opt-in.
   - **Módulo B — Fábrica de Vídeos Virais Originais:** roteiros ≤ ~90 palavras, hooks, open loops, zonas seguras `9:16` e renderização MapLibre/HTML/SVG.
   - **Módulo C — Gerador de Minidramas Realistas:** bíblia de continuidade, diálogos naturais, direção corporal/câmera, encadeamento por **último frame limpo** (`extract_last_frame.py`) e mixagem cinematográfica com SFX + ducking.
   - **Módulo D — Pipeline Dual-Format (`9:16` e `16:9`):** normalização e concatenação sem dessincronia, capítulos/timestamps e cortes verticais com crop estático parametrizado por foco (`--focus-x` em `assemble_video.py`).
   - **Módulo E — Redes Sociais e Loop de Aprendizado:** fila local e calendário desde o dia 1 (`America/Bahia`), importador CSV de métricas e adaptadores oficiais opt-in para YouTube Data/Analytics API, TikTok Content Posting API e Instagram Graph API.
   - **Módulo F — Setup, Governança e Testes:** setup idempotente multiplataforma, portões de aprovação em `REGRAS.md`, checklist de QA e suíte `unittest` (compatível com `pytest`).

---

## Pré-requisitos

| Ferramenta | Obrigatória? | Versão / Observação |
| --- | --- | --- |
| **Python** | Sim | **3.11–3.13** (`yt-dlp` encerrou suporte ao Python 3.10 em out/2026) |
| **FFmpeg / ffprobe** | Sim | Qualquer build recente com `libx264`, `aac` e filtro `loudnorm` |
| **yt-dlp[default]** | Sim | Mantém `yt-dlp-ejs` para YouTube; atualize com frequência |
| **Deno** | Sim (YouTube) | Runtime JS/EJS padrão do `yt-dlp` (`>= 2.3.0`) |
| **curl_cffi** | Opcional | Habilita `--impersonate` para plataformas com bloqueio TLS/JA3 |
| **faster-whisper + PyAV** | Opcional | Alinhamento real para `--engine muse` / `--audio-in` (`av>=11,<13` em `requirements-optional.txt`; PyAV 19+ quebra `faster-whisper<=1.2.1`) |
| **Playwright / Chromium** | Opcional | Renders HTML/WebGL (`render_map_short.py` e `render_build3d.py`, que aceita `--chromium-path` ou `VF_CHROMIUM_PATH`) |
| **Git Bash** | Windows | Recomendado no Windows para executar scripts `.sh` e plugin |

---

## Instalação Rápida (Mac, Linux e Windows)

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
Veja detalhes e solução de problemas em [`docs/WINDOWS.md`](docs/WINDOWS.md).

---

## Início Rápido — Exemplos de Comandos

Ative o ambiente virtual isolado (criado fora do diretório do plugin por padrão em `~/.local/share/video-forge-ai/venv`):

### 1. Ingerir vídeo de referência (Módulo A)
```bash
# YouTube (vídeo longo, Short ou youtu.be) — tenta sem cookies primeiro
python scripts/fetch_reference.py "https://www.youtube.com/watch?v=ID_DO_VIDEO" --out work/ref

# Instagram Reels (público; se exigir login, use --cookies-from-browser de forma explícita)
python scripts/fetch_reference.py "https://www.instagram.com/reel/CODIGO/" --out work/ref

# TikTok (link curto ou completo; detecta automaticamente se for carrossel /photo/)
python scripts/fetch_reference.py "https://vm.tiktok.com/CODIGO/" --out work/ref

# Facebook (Watch/Reel; usa --impersonate quando curl_cffi estiver instalado)
python scripts/fetch_reference.py "https://www.facebook.com/watch/?v=123456789" --out work/ref

# Fallback imediato com arquivo local
python scripts/fetch_reference.py "./raw/referencia.mp4" --out work/ref

# Verificar / atualizar yt-dlp
python scripts/fetch_reference.py --check-update
```

Gerar o **Blueprint de Estilo Abstrato** (JSON + Markdown, sem copiar conteúdo protegido):
```bash
python scripts/analyze_reference.py work/ref/metadata.json --out work/blueprint
```

### 2. Produzir um Short documental estilo mapa (Módulo B — exemplo Canal de Suez)
```bash
# 1) Áudio primeiro (narração + timestamps por palavra)
python scripts/generate_voice.py \
  --script templates/roteiro_suez_exemplo.md \
  --out work/suez/audio \
  --voice pt-BR-AntonioNeural --rate "+6%" --pitch "-2Hz"

# 2) Assets procedurais (papel fBM, grão, fitas e recortes P&B/sépia)
python scripts/build_assets.py --project templates/project_suez.json --out work/suez/assets

# 3) SFX sintetizados + cama sonora + ducking + loudnorm (-14 LUFS) + sfx_map.json
python scripts/build_audio.py \
  --voice work/suez/audio/voz.wav \
  --words work/suez/audio/palavras.json \
  --project templates/project_suez.json \
  --out work/suez/audio

# 4) Render MapLibre/HTML/SVG (Playwright -> FFmpeg BT.709 yuv420p direto)
python scripts/render_map_short.py \
  --scene templates/scene_map_base.html \
  --project templates/project_suez.json \
  --audio work/suez/audio/mix_final.wav \
  --words work/suez/audio/palavras.json \
  --assets work/suez/assets \
  --out out/canal_de_suez_short.mp4 --preview

# Atalho único (busca mídia livre + pipeline completo em modo autônomo + QA):
python scripts/fetch_media.py "Suez Canal Ever Given" --source both --download 3 --out work/suez/fotos
python scripts/run_pipeline.py \
  --project templates/project_suez.json \
  --script templates/roteiro_suez_exemplo.md \
  --work work/suez --out out/canal_de_suez_short.mp4 --auto
```

### 3. Minidrama: extrair último frame limpo para encadear a próxima cena (Módulo C)
```bash
python scripts/extract_last_frame.py \
  --input work/cena_01.mp4 \
  --output work/cena_01_last_clean.png \
  --tail-seconds 1.5 --report work/cena_01_frame_report.json
```

### 4. Montagem Dual-Format 16:9 / 9:16 e capítulos (Módulo D)
```bash
# Concatenar clipes com padronização (resolução, FPS, BT.709, 48kHz, -14 LUFS)
python scripts/assemble_video.py concat \
  --manifest templates/scene_plan_exemplo.json \
  --format 16:9 --out out/master_16x9.mp4 --chapters-out out/capitulos.txt

# Gerar corte vertical 9:16 com crop estático parametrizado por foco horizontal (nunca barras pretas)
python scripts/assemble_video.py reframe \
  --input out/master_16x9.mp4 --out out/corte_9x16.mp4 \
  --start 0 --duration 45 --focus-x 0.5
```

### 5. Fila local, calendário e loop de métricas (Módulo E)
```bash
# Adicionar à fila local (padrão America/Bahia, modo local_only)
python scripts/social_queue.py add \
  --title "O Atalho de 193 km" --file out/canal_de_suez_short.mp4 \
  --platform youtube --scheduled-for "2026-12-28T18:00:00-03:00"

# Exportar calendário ICS / CSV
python scripts/social_queue.py export-ics --out out/calendario.ics

# Processar CSV de métricas e atualizar analytics/learnings.md
python scripts/analytics_loop.py \
  --csv analytics/sample_metrics.example.csv \
  --learnings-out analytics/learnings.md \
  --report-out work/relatorio_metricas.md
```

### 6. Utilitários v2.0: Recorte local, B-roll, Cortes de Podcast e QA visual
```bash
# Remover fundo localmente (usa rembg se instalado, ou recorte estilo tesoura como fallback)
python scripts/remove_bg.py foto.jpg --out work/recorte.png

# Buscar B-roll em vídeo gratuito (Pexels/Pixabay opcionais via .env; fallback p/ fetch_media.py)
python scripts/fetch_broll.py "cargo ship aerial" --orientation portrait --download 3 --out work/broll

# Cortes de podcast: detectar silêncios, pontuar ganchos (EDL) e remover pausas em 9:16
python scripts/podcast_cutter.py analyze raw/podcast.mp4 --out-edl work/edl_podcast.json
python scripts/podcast_cutter.py cut raw/podcast.mp4 --edl work/edl_podcast.json --out out/corte_9x16.mp4

# Gerar legendas karaokê .ass (e queimar via FFmpeg se libass estiver disponível)
python scripts/ass_captions.py work/palavras.json --out-ass work/legendas.ass
python scripts/ass_captions.py work/palavras.json --out-ass work/legendas.ass --burn-video out/corte_9x16.mp4 --out-video out/corte_legendado.mp4

# Conferência visual: folha de quadros + forma de onda do áudio/SFX
python scripts/contact_sheet.py out/corte_9x16.mp4 --out work/folha_quadros.png
python scripts/waveform_plot.py work/suez/audio/mix_final.wav --sfx-map work/suez/audio/sfx_map.json --out work/waveform.png
```
Estilos e paletas curadas ficam em [`assets/styles/paletas_e_estilos.json`](assets/styles/paletas_e_estilos.json) e roteiros longos seguem [`templates/youtube_longo_exemplo.json`](templates/youtube_longo_exemplo.json).

### 7. Modo Comic / Storytelling 2D (v2.1 — sem APIs pagas)
```bash
# 1) Gerar pacote de prompts consistentes (para sua própria IA, SVG ou ComfyUI local)
python scripts/build_comic_prompts.py templates/comic_story_exemplo.json --out-dir work/comic_prompts

# 2) Gerar capa bold itálica com contorno grosso (100% FFmpeg + libass)
python scripts/build_comic_cover.py --top "NEM PERDEU" --accent "O FÔLEGO!" --out work/capa_comic.png

# 3) Renderizar Reel 9:16 em 2.5D (paralaxe bg/fg, panel_image ou fallback procedural)
python scripts/render_comic_reel.py templates/comic_story_exemplo.json \
  --audio work/comic_audio.wav --out out/comic_reel.mp4 --cover-out out/capa_final.png
```

### 8. Construção 3D Acumulativa (`build3d` — Three.js offline, v3.1)
```bash
# 1) Validar storyboard antes do render (zero custo: schema, peças, rótulos, payoff numérico, triggers)
python scripts/build3d_guard.py templates/build3d_exemplo.json \
  --template templates/scene_build3d_base.html --words work/ep/audio/palavras.json

# 2) Preview de quadros por beat + verificação de colisão de rótulo × legenda
python scripts/render_build3d.py templates/build3d_exemplo.json \
  --words work/ep/audio/palavras.json --preview --out work/ep/preview_frames

# 3) Render MP4 (default --viral-preset ritmo_narracao, interceptação de rota Playwright e --chromium-path opcional)
python scripts/render_build3d.py templates/build3d_exemplo.json \
  --words work/ep/audio/palavras.json --audio work/ep/audio/mix_final.wav --out out/ep_3d.mp4
```
Detalhes do formato em [`docs/BUILD3D.md`](docs/BUILD3D.md).

### 9. Voz Muse (`--engine muse` / `auto`), Presets Virais e Portão de QA Visual (v2.8–v3.2)
```bash
# Voz Muse pré-gerada (narracao_muse.mp3 + narracao_muse.json) com alinhamento faster-whisper obrigatório:
#   auto = muse válido → edge → piper/espeak (sem par Muse mantém fallback=false no edge)
#   par incompleto, hash/roteiro divergente ou faster-whisper ausente falham explicitamente
python scripts/generate_voice.py \
  --script roteiro.md --out work/ep/audio --engine auto \
  --viral-preset ritmo_narracao

# Equivalência numérica e de unidades pt-BR (ex.: "550" ↔ "quinhentos e cinquenta", "2 ,2 kW hora" ↔ "2,2 kWh")
# é aplicada automaticamente na cobertura e no colapso da legenda. Para instalar o alinhador:
pip install "faster-whisper>=1.1.0" "av>=11,<13"

# Guard pré-render comic + QA visual com folha de quadros e contrato .render.json (anti-legenda-dupla)
python scripts/storyboard_guard.py templates/comic_story_exemplo.json --viral-preset ritmo_narracao --strict
python scripts/qa_check.py out/video.mp4 --expect-captions-burned --strict
```
O `common.write_render_manifest()` grava `<video>.render.json` com `captions_burned`, `voice_engine` e `voice_id` (lidos de `palavras.json` quando informado); `ass_captions.py` bloqueia re-queima de legenda sem `--force`.

---

## Como usar como Plugin (Claude Code / Codex)

- O repositório inclui `.claude-plugin/marketplace.json` e `plugins/video-forge-ai/.claude-plugin/plugin.json` com wrappers em `plugins/video-forge-ai/bin/` (bash + `.cmd`).
- As **14 skills** seguem o padrão aberto `SKILL.md` em `skills/` (incluindo `construtor-3d`), e a orquestração dos subagentes (incluindo o roteador por tipo de vídeo) está documentada em [`AGENTS.md`](AGENTS.md).

## Estrutura e Documentação

- [`REGRAS.md`](REGRAS.md) — Regras inegociáveis (antiplágio, custos, portões, segurança, qualidade)
- [`AGENTS.md`](AGENTS.md) — Orquestração de agentes e skills
- [`ATRIBUICOES.md`](ATRIBUICOES.md) — Licenças e créditos de terceiros
- [`docs/ARQUITETURA.md`](docs/ARQUITETURA.md) — Fluxo ponta a ponta entre módulos A–F
- [`docs/REFERENCIAS.md`](docs/REFERENCIAS.md) — Projetos públicos e APIs oficiais verificados
- [`docs/PLATAFORMAS_ENTRADA.md`](docs/PLATAFORMAS_ENTRADA.md) — Limitações e troubleshooting por plataforma
- [`docs/WINDOWS.md`](docs/WINDOWS.md) — Guia específico para Windows (Git Bash e PowerShell)
- [`docs/SOCIAL_APIS.md`](docs/SOCIAL_APIS.md) — Requisitos reais de OAuth/auditoria (YouTube, TikTok, Instagram)
- [`docs/MINIDRAMA.md`](docs/MINIDRAMA.md) — Guia de novelinhas realistas e Scene Chaining
- [`docs/BUILD3D.md`](docs/BUILD3D.md) — Módulo Construção 3D acumulativa (Three.js offline + Playwright)
- [`docs/WIDESCREEN.md`](docs/WIDESCREEN.md) — Produção 16:9 longa, padronização e reframe 9:16

## Testes
Suíte atual: **124 testes** (`test_pipeline.py`: 82 · `test_minidrama_pipeline.py`: 10 · `test_build3d.py`: 16 · `test_muse_voice.py`: 16).
```bash
python3 -m unittest discover -s tests -v
# ou, se tiver pytest instalado:
pytest -v
```

## Licença
Código sob licença **MIT** ([`LICENSE`](LICENSE)). Mídias externas utilizadas nos seus vídeos seguem as licenças originais documentadas em [`ATRIBUICOES.md`](ATRIBUICOES.md).
