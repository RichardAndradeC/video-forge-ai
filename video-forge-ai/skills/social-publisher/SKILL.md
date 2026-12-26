---
name: social-publisher
description: Gerencia a fila local de publicação (America/Bahia), exportação de calendário ICS/CSV e adaptadores oficiais opt-in para YouTube, TikTok e Instagram após o Portão 6.
license: MIT
compatibility: Python 3.11+
---

# Skill: `social-publisher` (Módulo E)

## Fluxo Padrão (Funciona no Dia 1)
1. Adicione o vídeo aprovado no Portão 5 à fila local:
   ```bash
   python scripts/social_queue.py add --title "Título" --file out/video.mp4 \
     --platform youtube --scheduled-for "2026-12-28T18:00:00-03:00" --mode local_only
   ```
2. Exporte o calendário (`.ics` ou `.csv`) para revisão semanal:
   `python scripts/social_queue.py export-ics --out out/calendario.ics`

## Publicação via APIs Oficiais (OPT-IN)
1. Rode o diagnóstico sem expor credenciais:
   `python scripts/publish_adapters.py doctor`
2. Teste sempre em dry-run primeiro (sem `--execute`).
3. Só use `--execute` após:
   - Credenciais OAuth válidas em `.env`
   - `gate_approved_by_user=true` (**Portão 6**)
   - Ciência das exigências da plataforma (ex.: auditoria do TikTok Direct Post e URL HTTPS pública + conta Profissional no Instagram).
