# AGENTS.md — Guia de Orquestração de Agentes e Skills

Este arquivo orienta agentes de IA (Claude Code, Codex ou equivalentes) sobre como orquestrar as skills e scripts do `video-forge-ai` respeitando [`REGRAS.md`](REGRAS.md).

## Fluxo Mestre

```text
Briefing (Portão 1)
  ├── [Com referência]  → reference-ingestor → style-analyzer (Blueprint JSON/MD)
  ├── [Sem referência]  → viral-factory (lê analytics/learnings.md + paletas_e_estilos.json)
  ├── [Comic / História 2D] → comic-storyteller (build_comic_prompts.py + render_comic_reel.py)
  ├── [Podcast / Entrevista] → podcast-clipper (podcast_cutter.py + ass_captions.py)
  ├── [YouTube Longo]   → youtube-long-writer (youtube_long_script.schema.json)
  └── [Minidrama]       → minidrama-director (Bíblia + Roteiro + Plano de Cenas)
            ↓
Portão 2 (Aprovação do Roteiro / Blueprint / Diálogos)
            ↓
Áudio primeiro: generate_voice.py  →  Mídia licenciada / build_assets.py / prompts locais (sem API paga obrigatória)
            ↓
Portão 3 (Aprovação de Assets, Atribuições e Custos)
            ↓
  ├── [Minidrama / Cenas encadeadas] → frame-continuity (extract_last_frame.py)
  ├── [Design sonoro]                → sound-designer (build_audio.py)
  └── [Montagem / Render]            → render_map_short.py OU render_comic_reel.py OU widescreen-assembler (assemble_video.py)
            ↓
Portão 4 (Preview de quadros-chave + revisão de mix)
            ↓
qa-reviewer (Portão 5 — Checklist técnico, legendas, cores BT.709, -14 LUFS)
            ↓
social-publisher (Portão 6 — local_only / draft / scheduled)
            ↓
analytics-optimizer → atualiza analytics/learnings.md para os próximos vídeos
```

## Mapa de Skills e Scripts

| Skill | Quando acionar | Script(s) principal(is) | Schema(s) |
| --- | --- | --- | --- |
| `reference-ingestor` | Usuário envia URL (YT/IG/TT/FB/outros) ou arquivo local de referência | `scripts/fetch_reference.py` | — |
| `style-analyzer` | Extrair Blueprint abstrato antiplágio do vídeo ingerido | `scripts/analyze_reference.py` | `schemas/style_blueprint.schema.json` |
| `viral-factory` | Criar vídeo original curto (documentário, mapa, Vox, colagem, curiosidade, decupagem) | `scripts/fetch_media.py`, `scripts/fetch_broll.py`, `scripts/generate_voice.py`, `scripts/build_assets.py`, `scripts/remove_bg.py`, `scripts/render_map_short.py`, `scripts/run_pipeline.py` | `schemas/style_catalog.schema.json` |
| `comic-storyteller` | História em 2ª pessoa ilustrada/comic 2D com humor, capa bold e animação 2.5D (grátis/local) | `scripts/build_comic_prompts.py`, `scripts/build_comic_cover.py`, `scripts/render_comic_reel.py` | `schemas/comic_storyboard.schema.json` |
| `podcast-clipper` | Decupar podcast/entrevista em cortes `9:16` virais com legendas karaokê `.ass` | `scripts/podcast_cutter.py`, `scripts/ass_captions.py` | `schemas/podcast_edl.schema.json` |
| `youtube-long-writer` | Roteiro longo PT-BR (ângulo, 3 títulos, thumbnail, abertura 30s e blocos de retenção) | `templates/youtube_longo_exemplo.json` | `schemas/youtube_long_script.schema.json` |
| `minidrama-director` | Criar novelinha realista (arco dramático, diálogos, bíblia de continuidade) | — | `schemas/character_bible.schema.json`, `schemas/minidrama_script.schema.json` |
| `frame-continuity` | Encadear cena N → cena N+1 usando último frame limpo | `scripts/extract_last_frame.py` | `schemas/scene_plan.schema.json` |
| `sound-designer` | SFX, ambiência, ducking, cortes J/L, waveform PNG e master `-14 LUFS` | `scripts/build_audio.py`, `scripts/waveform_plot.py` | — |
| `widescreen-assembler` | Montar `16:9` longo por segmentos, capítulos ou corte `9:16` (`--focus-x`) | `scripts/assemble_video.py` | `schemas/scene_plan.schema.json` |
| `social-publisher` | Fila local, calendário ICS/CSV ou adaptadores oficiais opt-in | `scripts/social_queue.py`, `scripts/publish_adapters.py` | `schemas/schedule_queue.schema.json` |
| `analytics-optimizer` | Importar métricas reais/CSV e atualizar `analytics/learnings.md` | `scripts/analytics_loop.py` | `schemas/metrics_report.schema.json` |
| `qa-reviewer` | Validar tecnicamente e visualmente (folha de quadros, waveform, `-14 LUFS`) | `scripts/qa_check.py`, `scripts/contact_sheet.py`, `scripts/waveform_plot.py` + `unittest` | Todos |

## Papéis Recomendados (Subagentes Lógicos)
- **Pesquisador/Ingestor:** roda `fetch_reference.py`, `analyze_reference.py` e checa licenças de mídia externa (NASA/Wikimedia via `fetch_media.py`; Pexels/Pixabay opcionais via `fetch_broll.py`).
- **Roteirista/Diretor:** consulta `analytics/learnings.md`, escreve roteiros originais ou minidramas e valida os Portões 1 e 2.
- **Engenheiro de Mídia e Som:** gera voz primeiro, constrói assets procedurais, extrai último frame limpo e executa `build_audio.py`.
- **Montador/Renderizador:** produz `--preview`, aguarda Portão 4, executa render/concatenação final BT.709.
- **Auditor de QA:** valida checklist completo (sem sobreposição de texto, zonas seguras, `sfx_map.json` coerente, `-14 LUFS`, atribuições CC).
- **Distribuidor/Analista:** gerencia fila local (`America/Bahia`), publica somente após Portão 6 e fecha o ciclo em `analytics/learnings.md`.

## Roteador Automático por Tipo de Vídeo
| Tipo pedido pelo usuário | Pipeline / Skill | Motor principal |
| --- | --- | --- |
| Documentário de mapa, geopolítica, crise | `viral-factory` (`colagem_documental`) | `render_map_short.py` |
| História em 2ª pessoa, humor, cartoon/quadrinho 2D | `comic-storyteller` (`comic_story_2d`) | `build_comic_prompts.py` + `render_comic_reel.py` |
| Podcast, entrevista, vídeo falado longo | `podcast-clipper` | `podcast_cutter.py` + `ass_captions.py` |
| Vídeo longo YouTube `16:9` | `youtube-long-writer` + `widescreen-assembler` | `assemble_video.py` |
| Minidrama / novelinha realista encadeada | `minidrama-director` + `frame-continuity` | `extract_last_frame.py` + `assemble_video.py` |
| Vídeo de referência (URL / arquivo local) | `reference-ingestor` + `style-analyzer` | `fetch_reference.py` + `analyze_reference.py` |

## Regras Rápidas para Agentes
1. Leia sempre `REGRAS.md` antes de iniciar um trabalho novo.
2. Em caso de falha de download em rede social, execute `--check-update`, classifique o erro ao usuário e ofereça imediatamente o fallback de arquivo local — **não** tente contorno abusivo.
3. No Windows, invoque scripts via Git Bash ou use os wrappers `.cmd` em `plugins/video-forge-ai/bin/`.
4. Mantenha `analytics/learnings.md` livre de segredos ou dados pessoais sensíveis.
5. Nunca conecte APIs externas pagas sem confirmação explícita: no modo `comic_story_2d`, priorize imagem nativa da própria IA, SVG em camadas, ComfyUI local ou fallback procedural.

## Regras de Produção Anti-Erro (Portão Visual & Manifesto)
1. **Gancho vivo no frame 1:** nunca use `flash_in`, fade-in branco/preto ou capa morta na cena 1 (`no_flash_first_scene`, `first_frame_not_blank`, `hook_frame_has_content`).
2. **Legenda queimada exatamente uma vez:** o render com preset viral (`render_comic_reel.py`) e o `minidrama_pipeline.py` com `palavras.json` já queimam legenda e gravam `<video>.render.json` com `captions_burned: true`. Nunca queime `.ass` novamente por cima sem checar o manifesto (ou usar `--force` conscientemente).
3. **Sem caixa sobre legenda cinética:** mantenha `comic_caption` vazio quando o preset ativar legenda cinética com `palavras.json` (`comic_caption_vs_kinetic`).
4. **Preset consistente nas 3 etapas:** use o mesmo `--viral-preset` em `generate_voice.py`, `build_audio.py` e `render_comic_reel.py` (o check cruzado avisa em `stderr` se divergir).
5. **Entrega só com QA aprovado + folha de quadros:** toda entrega exige `qa_check.py` (recomendado `--strict` na versão final) aprovado e conferência da folha `<video>.folha.png` contendo o frame `0`.
6. **Nome honesto para intermediários:** nunca chame um arquivo com legenda queimada de `*-sem-legenda.mp4`; padronize intermediários como `render_bruto.mp4` e reserve o nome final apenas para o arquivo aprovado.

