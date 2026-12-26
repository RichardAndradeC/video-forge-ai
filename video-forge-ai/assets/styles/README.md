# Fichas de Estilo e Paletas (`assets/styles/`)

Use `paletas_e_estilos.json` para variar a identidade visual entre vídeos sem reescrever o motor.

| ID | Estilo | Melhor uso |
| --- | --- | --- |
| `colagem_documental` | Colagem Documental (Papel e Mapa) | Geopolítica, engenharia, infraestrutura (estilo Suez) |
| `vox_editorial` | Explicador Editorial (Limpo e Gráfico) | Economia, dados e explicações diretas |
| `gravura_bw_acento` | Gravura Histórica P&B com Acento Único | Curiosidades históricas e inventos antigos |
| `documentario_dramatico` | Documentário Dramático (Noir / Crise) | Investigações, desastres e mistérios reais |
| `papel_camadas` | Papel Cortado em Camadas | Corpo humano, objetos por dentro e mecânica |
| `minimalismo_tech` | Minimalismo Tech e Futuro | IA, software, hardware e comparativos |

## Como aplicar em um novo `project.json`
Copie `palette`, `motion` e `grade_default` do estilo escolhido para o seu `project.json`. Se usar recortes de pessoas ou objetos com fundo transparente, processe-os antes com `scripts/remove_bg.py`.
