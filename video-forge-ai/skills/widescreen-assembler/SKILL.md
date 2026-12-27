---
name: widescreen-assembler
description: Monta vídeos longos 16:9 (1080p/4K) concatenando segmentos padronizados com capítulos/timestamps e gera cortes verticais 9:16 com crop parametrizado por --focus-x.
license: MIT
compatibility: Python 3.11+, ffmpeg/ffprobe
---

# Skill: `widescreen-assembler` (Módulo D)

## Objetivo
Produzir com segurança vídeos longos em `16:9` a partir de múltiplos clipes curtos e reaproveitá-los em `9:16` sem distorção ou barras pretas.

## Comandos
1. **Concatenação padronizada (`16:9` ou `9:16`):**
   ```bash
   python scripts/assemble_video.py concat \
     --manifest templates/scene_plan_exemplo.json \
     --out out/master_16x9.mp4 --chapters-out out/capitulos.txt
   ```
   Padroniza automaticamente resolução, `SAR 1:1`, FPS, `yuv420p bt709`, `AAC 48 kHz` estéreo e `-14 LUFS` antes de concatenar.
2. **Corte vertical `9:16` com crop estático (`--focus-x`):**
   ```bash
   python scripts/assemble_video.py reframe \
     --input out/master_16x9.mp4 --out out/corte_9x16.mp4 \
     --start 12 --duration 42 --focus-x 0.5
   ```
   Ajuste `--focus-x` (`0.0` esquerda → `1.0` direita) para manter o sujeito centralizado.
