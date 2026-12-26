---
name: sound-designer
description: Projeta camadas sonoras cinematográficas (SFX pontuais, ambiência/room tone, trilha com ducking automático, cortes J/L e masterização -14 LUFS).
license: MIT
compatibility: Python 3.11+, NumPy, ffmpeg
---

# Skill: `sound-designer` (Módulos B e C)

## Objetivo
Dar peso emocional e clareza à narração e aos diálogos sem mascarar a voz.

## Regras
- Todos os SFX do núcleo são sintetizados localmente via `scripts/build_audio.py` (`whoosh`, `whoosh_long`, `marker`, `paper_land`, `sub_hit`, `horn_distant`, `chalk`, `click`), com proteção contra `NaN`.
- Cama sonora com **ducking automático** sob a voz (RMS ~18–20 dB abaixo da narração antes do `loudnorm`).
- Em minidramas, use `room_tone` contínuo, pausas dramáticas de silêncio antes de revelações e cortes em **J-cut / L-cut** quando suavizar a transição.
- Masterize para **`-14.0 LUFS` integrado** e **`True Peak ≤ -1.0 dBFS`** (ajustável via `--target-lufs`).
- `sfx_map.json` deve ser **sempre** gerado na mesma execução do `mix_final.wav` para evitar divergência de ganhos.
