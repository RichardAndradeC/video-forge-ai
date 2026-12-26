---
name: analytics-optimizer
description: Coleta/importa métricas de desempenho (CSV ou APIs oficiais), gera relatório legível e atualiza analytics/learnings.md para melhorar continuamente roteiros, hooks e horários.
license: MIT
compatibility: Python 3.11+
---

# Skill: `analytics-optimizer` (Módulo E)

## Objetivo
Fechar o loop de aprendizado baseado em métricas reais, sem expor dados privados ou tokens.

## Procedimento
1. Importe o CSV exportado do YouTube Studio, TikTok ou Instagram (ou coletado via API oficial):
   ```bash
   python scripts/analytics_loop.py \
     --csv analytics/sample_metrics.example.csv \
     --learnings-out analytics/learnings.md \
     --report-out work/relatorio_metricas.md
   ```
2. Analise visualizações, retenção do hook (3 s), tempo médio assistido, taxa de conclusão, curtidas, comentários, salvamentos, compartilhamentos, CTR (quando disponível) e melhor janela em `America/Bahia`.
3. Antes do próximo briefing na `viral-factory` ou `minidrama-director`, leia obrigatoriamente `analytics/learnings.md`.
