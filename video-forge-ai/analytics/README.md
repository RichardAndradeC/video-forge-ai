# Loop de Aprendizado (`analytics/`)

Este diretório mantém o ciclo de melhoria contínua do `video-forge-ai` baseado em **métricas reais**, sem depender de scraping e funcionando desde o dia 1 por importação manual de CSV.

- `sample_metrics.example.csv` — exemplo sintético (sem dados reais ou privados) demonstrando as colunas aceitas.
- `learnings.md` — arquivo vivo de **Aprendizados Ativos** atualizado por `scripts/analytics_loop.py` e lido pelas skills `viral-factory` e `minidrama-director` antes de novos roteiros.

## Como atualizar
```bash
python scripts/analytics_loop.py \
  --csv analytics/seu_export.csv \
  --learnings-out analytics/learnings.md \
  --report-out work/relatorio_metricas.md
```
