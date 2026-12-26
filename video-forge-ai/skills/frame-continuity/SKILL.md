---
name: frame-continuity
description: Garante continuidade visual entre cenas consecutivas extraindo o último frame limpo (com checagem de nitidez e fade) para usar como first_frame da próxima cena.
license: MIT
compatibility: Python 3.11+, ffmpeg, Pillow, NumPy
---

# Skill: `frame-continuity` (Módulo C)

## Objetivo
Conectar planos contínuos de um minidrama ou vídeo longo sem saltos bruscos de pose, luz ou figurino.

## Procedimento
1. Ao concluir a cena N, execute:
   ```bash
   python scripts/extract_last_frame.py \
     --input work/cena_01.mp4 \
     --output work/frames/cena_01_last_clean.png \
     --tail-seconds 1.5 --report work/frames/cena_01_report.json
   ```
2. Verifique `fallback_used` no relatório JSON:
   - Se `false`, o último frame passou no teste de luminância e nitidez Laplaciana.
   - Se `true`, o script selecionou automaticamente o frame válido mais próximo do fim (evitando fade/preto/borrão).
3. Use `cena_01_last_clean.png` como `first_frame_source` da cena seguinte somente quando `continuity_mode` for `chain_last_frame`.
4. Para mudanças deliberadas de ângulo, contraplano ou salto temporal, declare `intentional_cut_angle` ou `intentional_cut_time` no `scene_plan.json`.
