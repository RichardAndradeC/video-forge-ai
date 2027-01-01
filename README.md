# video-forge-ai

Pipeline modular e multiplataforma (**100% Python + FFmpeg no núcleo, sem APIs pagas obrigatórias**) para produção de **vídeos curtos virais (9:16)**, **construção 3D acumulativa**, **storytelling / comic 2D**, **minidramas realistas**, **cortes de podcast** e **vídeos longos widescreen (16:9)**.

## Estrutura do Repositório

| Caminho | Descrição |
| --- | --- |
| **[`video-forge-ai/`](video-forge-ai/)** | **Pipeline principal** (scripts Python + FFmpeg, skills `SKILL.md`, schemas JSON, fontes OFL, templates, docs e testes). |
| [`src/`](src/) · [`index.html`](index.html) | Painel web leve de visão geral (React + Vite) que acompanha este repositório. |

## Como começar

Toda a documentação operacional, catálogo de estilos, comandos completos e guia de instalação ficam concentrados em **[`video-forge-ai/README.md`](video-forge-ai/README.md)** (fonte única da verdade):

```bash
cd video-forge-ai
python3 -m unittest discover -s tests -v
```

## Links Diretos

- **Guia completo e comandos:** [`video-forge-ai/README.md`](video-forge-ai/README.md)
- **Regras inegociáveis (antiplágio, custos, QA, portões):** [`video-forge-ai/REGRAS.md`](video-forge-ai/REGRAS.md)
- **Orquestração para agentes de IA:** [`video-forge-ai/AGENTS.md`](video-forge-ai/AGENTS.md) · [`CLAUDE.md`](CLAUDE.md) · [`GEMINI.md`](GEMINI.md)
- **Documentação técnica:** [`video-forge-ai/docs/`](video-forge-ai/docs/)
- **Atribuições e licenças de terceiros:** [`video-forge-ai/ATRIBUICOES.md`](video-forge-ai/ATRIBUICOES.md)

## Licença

Código sob licença **MIT** ([`LICENSE`](LICENSE)).
