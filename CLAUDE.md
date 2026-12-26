# CLAUDE.md

O pipeline principal de produção de vídeo fica em [`video-forge-ai/`](video-forge-ai/).

Antes de executar qualquer tarefa neste repositório, leia e siga:
- [`video-forge-ai/CLAUDE.md`](video-forge-ai/CLAUDE.md)
- [`video-forge-ai/AGENTS.md`](video-forge-ai/AGENTS.md)
- [`video-forge-ai/REGRAS.md`](video-forge-ai/REGRAS.md)

Mantenha o núcleo do pipeline em `video-forge-ai/` 100% Python + FFmpeg (não misture dependências Node/React da pasta `src/` dentro de `video-forge-ai/`).
