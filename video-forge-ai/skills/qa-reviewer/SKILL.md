---
name: qa-reviewer
description: Executa checklist técnico e editorial pré-entrega (resolução, bt709, yuv420p, -14 LUFS, zonas seguras, legendas literais, atribuições CC e ausência de segredos).
license: MIT
compatibility: Python 3.11+, ffprobe, pytest
---

# Skill: `qa-reviewer` (Módulo F — Portão 5)

## Auditoria Automática
Execute primeiro:
```bash
python scripts/qa_check.py out/video.mp4 --format 9:16 --target-lufs -14 \
  --sfx-map work/audio/sfx_map.json --words work/audio/palavras.json --report-out work/qa_report.json
```

## Checklist Obrigatório antes de Entregar ou Agendar
- [ ] Vídeo em `H.264 High`, `yuv420p` (`tv`, `bt709`), `SAR 1:1`, `+faststart`.
- [ ] Áudio em `AAC-LC`, `48 kHz`, estéreo, loudness próximo de `-14 LUFS`, `True Peak ≤ -1.0 dBFS`, zero `NaN` ou clipping.
- [ ] `sfx_map.json` coerente com o `mix_final.wav` final.
- [ ] Zonas seguras respeitadas (`9:16`: margens laterais `≥ 96px`, nada crítico abaixo de `y=1660px`).
- [ ] Legendas 100% literais à narração, máx. 2 linhas, sem tocar créditos ou bordas.
- [ ] Sem marcas d'água indevidas, sem sobreposição de rótulos ou erros de idioma no mapa.
- [ ] Créditos/atribuições Creative Commons (ex.: CC BY 2.0) registrados em `ATRIBUICOES.md`.
- [ ] Regra antiplágio respeitada (zero cópia de falas, clipes ou música da referência).
- [ ] Zero `.env`, tokens ou cookies no repositório (`git status` limpo de segredos).
- [ ] Suíte `pytest -v` passando.
