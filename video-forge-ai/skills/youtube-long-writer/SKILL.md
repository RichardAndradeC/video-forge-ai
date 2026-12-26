---
name: youtube-long-writer
description: Estrutura roteiros de vídeos longos para YouTube em PT-BR com ângulo editorial, 3 opções de título, conceito de thumbnail, abertura de 30 segundos, blocos de retenção, CTAs naturais e validação por schema JSON.
---

# Skill: `youtube-long-writer`

## Objetivo
Criar roteiros completos de YouTube longo (8–20 minutos) orientados à retenção real — não apenas texto corrido — conectando **promessa do título + thumbnail + abertura de 30s + progressão de blocos + plano visual/B-roll**.

## Entradas Esperadas
- Tema central, público-alvo, duração desejada e tom editorial (referência em `assets/styles/paletas_e_estilos.json`).
- Fontes verificadas, dados factuais ou `style_blueprint.json` (quando houver vídeo de referência).
- Aprendizados acumulados em `analytics/learnings.md` (se existirem).

## Estrutura Obrigatória (`schemas/youtube_long_script.schema.json`)
1. **Posicionamento (`central_angle` e `audience`):** uma tese clara e o público-alvo do episódio.
2. **Embalagem antes do roteiro:**
   - **3 opções de título (`title_options`)** com `text` e `trigger` distintos (curiosidade factual, escala/contraste, impacto pessoal) — sem clickbait mentiroso.
   - **Conceito de thumbnail (`thumbnail_concept`):** `focal_subject`, `overlay_text` (curto, até 40 chars), `contrast_palette` e `composition`.
3. **Abertura de 30 segundos (`opening_30s`):**
   - `hook_line`: confirmação imediata da promessa (sem vinheta nem "oi pessoal").
   - `visual_proof`: prova visual concreta logo nos primeiros segundos.
   - `open_loop`: loop aberto claro e transição para o Bloco 1.
4. **Blocos de retenção (`blocks`):**
   - Cada bloco precisa de `id`, `chapter_title`, `goal`, `target_sec`, `micro_hook`, `narration_outline` e `visual_assets`.
   - Insira reenganchos ("pattern interrupts") a cada 60–90 segundos para evitar queda na curva de retenção.
5. **Fechamento (`closing`):**
   - `payoff` direto da promessa aberta no início, `next_video_bridge` para o próximo vídeo e `natural_cta`.
6. **Cortes Derivados (`short_cut_candidates`):** sugestões de ganchos para extrair Shorts `9:16` e termos de busca prontos para `scripts/fetch_media.py` / `scripts/fetch_broll.py`.

## Exemplo de Referência
Consulte `templates/youtube_longo_exemplo.json` como modelo validado para temas documentais e explicativos.

## Regras de Qualidade
- Escreva em português natural (PT-BR), frases curtas para locução em voz alta.
- Marque qualquer dado numérico ou histórico com a fonte correspondente para checagem no Portão 2.
- Nunca invente estatísticas, citações ou fontes.
- Se for gerar mídia paga (imagem/vídeo externo), exiba prévia de custo e aguarde aprovação no Portão 3.
