# CLAUDE.md — Entrada para Claude Code

Antes de executar qualquer tarefa neste repositório, leia e siga:

1. **[`AGENTS.md`](AGENTS.md)** — Fluxo mestre, roteador por tipo de vídeo, mapa das 13 skills (`skills/*/SKILL.md`), scripts e schemas JSON.
2. **[`REGRAS.md`](REGRAS.md)** — Regras inegociáveis (antiplágio, custos, portões humanos 1–6, segurança e qualidade técnica).

## Convenções Rápidas
- **Plugin e wrappers:** o manifesto fica em `.claude-plugin/` e `plugins/video-forge-ai/`. Use `plugins/video-forge-ai/bin/vforge <script.py> [args...]` (ou `.cmd` no Windows) para rodar sempre no ambiente virtual isolado.
- **Stack 100% Python + FFmpeg:** não introduza Node/React/Remotion dentro deste repositório.
- **Custos e publicação:** mesmo em modo `--auto`, nunca gere mídia paga (Portão 3) nem publique em APIs externas (Portão 6) sem aprovação explícita.
- **Verificação:** após alterar scripts ou templates, rode `python3 -m unittest discover -s tests -v` (ou `pytest -v`).
- **Idioma:** responda e documente sempre em português (PT-BR).
