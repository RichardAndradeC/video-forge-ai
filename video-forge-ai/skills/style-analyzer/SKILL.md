---
name: style-analyzer
description: Analisa um vídeo ingerido e gera um Blueprint de Estilo Abstrato (JSON e Markdown) sem copiar roteiro, voz, música ou mídia protegida.
license: MIT
compatibility: Python 3.11+, ffmpeg/ffprobe
---

# Skill: `style-analyzer` (Módulo A)

## Objetivo
Transformar `work/ref/metadata.json` (ou vídeo local) em `style_blueprint.json` e `style_blueprint.md` validados contra `schemas/style_blueprint.schema.json`.

## Procedimento
1. Execute:
   `python scripts/analyze_reference.py work/ref/metadata.json --out work/blueprint`
2. Revise e complemente qualitativamente o Blueprint com o usuário (sem transcrever falas para cópia):
   - Proporção original (`9:16`, `16:9`, `1:1`, `4:5`)
   - Gancho nos primeiros 3 segundos (qual *categoria* de gancho foi usada)
   - Ritmo de cortes e duração média de plano
   - Uso de colagem, motion graphics, mapas, B-roll ou legendas
   - Design sonoro (cama sonora, ducking, categorias SFX)
3. **Portão 2:** apresente o Blueprint + proposta de tema **100% original** e aguarde aprovação antes de gerar roteiro final e voz.
