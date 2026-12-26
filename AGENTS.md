# AGENTS.md

O pipeline principal de produção de vídeo deste repositório fica na subpasta [`video-forge-ai/`](video-forge-ai/).

Antes de executar qualquer tarefa relacionada a vídeos, roteiros, áudio ou publicação, leia e siga:
1. [`video-forge-ai/AGENTS.md`](video-forge-ai/AGENTS.md) — Orquestração completa, roteador por tipo de vídeo, mapa das 13 skills (`video-forge-ai/skills/*/SKILL.md`), scripts e schemas JSON.
2. [`video-forge-ai/REGRAS.md`](video-forge-ai/REGRAS.md) — Regras inegociáveis (antiplágio, custos, portões 1–6, segurança e qualidade).

Execute os comandos Python/FFmpeg com diretório de trabalho em `video-forge-ai/`. A pasta `src/` na raiz contém apenas o painel web leve de visão geral.
