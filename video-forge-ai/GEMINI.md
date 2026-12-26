# GEMINI.md — Entrada para Gemini CLI / Antigravity

Antes de executar qualquer tarefa neste repositório, leia e siga:

1. **[`AGENTS.md`](AGENTS.md)** — Fluxo mestre, roteador por tipo de vídeo, mapa das 13 skills (`skills/*/SKILL.md`), scripts e schemas JSON.
2. **[`REGRAS.md`](REGRAS.md)** — Regras inegociáveis (antiplágio, custos, portões humanos 1–6, segurança e qualidade técnica).

## Convenções Rápidas
- **Skills abertas:** cada especialidade está em `skills/<nome>/SKILL.md` com instruções diretas de entrada, execução e saída.
- **Execução local:** use o ambiente virtual isolado (`~/.local/share/video-forge-ai/venv`) ou os wrappers em `plugins/video-forge-ai/bin/` (`vforge` / `vforge.cmd`).
- **Stack 100% Python + FFmpeg:** não introduza Node/React/Remotion dentro deste repositório.
- **Custos e publicação:** mesmo em modo `--auto`, nunca gere mídia paga (Portão 3) nem publique em APIs externas (Portão 6) sem aprovação explícita.
- **Fallback honesto:** pacotes opcionais (`rembg`, `faster-whisper`, `curl_cffi`) estão em `requirements-optional.txt`; se algum não estiver instalado, use o fallback documentado e informe claramente.
- **Verificação:** após alterar scripts ou templates, rode `python3 -m unittest discover -s tests -v` (ou `pytest -v`).
- **Idioma:** responda e documente sempre em português (PT-BR).
