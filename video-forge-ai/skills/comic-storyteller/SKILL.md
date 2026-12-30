---
name: comic-storyteller
description: Produz Reels/Shorts narrativos em 2ª pessoa com humor e didática no estilo ilustração 2D / quadrinho (cel-shading, traço grosso, capa bold itálica e animação 2.5D) usando apenas ferramentas gratuitas/locais (Python + FFmpeg, IA nativa, SVG em camadas ou ComfyUI local).
---

# Skill: `comic-storyteller`

## Objetivo
Criar vídeos curtos verticais (`9:16`) de alta retenção baseados em **storytelling ilustrado em 2ª pessoa** (humor cotidiano + contraste de personagens + aprendizado prático + pergunta final), **sem depender de APIs externas pagas**.

## Quando Acionar (Roteador)
Acione esta skill sempre que o pedido envolver:
- História bem-humorada ou dramática em 2ª pessoa (*"Você tenta X, mas..."*);
- Visual de quadrinho, cartoon 2D, *cel-shading* ou animação estilizada;
- Personagens recorrentes caricatos/contrastantes (ex.: iniciante vs. veterana).

## Fluxo Obrigatório (Zero Ferramenta Paga)
1. **Roteiro e Storyboard (`schemas/comic_storyboard.schema.json`):**
   - Use `templates/comic_story_exemplo.json` como modelo estrutural (nunca copie texto nem personagem de terceiros).
   - Defina `art_direction.global_style_prompt`, `cover` (`line_top` + `line_accent` curtos e fortes), `characters[]` com `visual_anchor` fixo e `scenes[]` (`duration_sec`, `camera_motion`, `onomatopoeia`, `comic_caption`, `sfx_cue`, `flash_in`, `speed_lines`).
   - Feche com `cta_question` simples para estimular comentários.
2. **Pacote de Prompts Consistentes (`scripts/build_comic_prompts.py`):**
   - Gere `prompts_quadros.json` e `prompts_quadros.md` combinando direção global + âncora visual de cada personagem + cena.
   - **Opções gratuitas para criar os quadros (`panels/sc_01.png`, ...):**
     - **A) Ferramenta nativa de imagem da própria IA** (gerando primeiro uma folha de referência do personagem e reusando-a em cada cena);
     - **B) Modelo local gratuito** (ComfyUI / SDXL / Flux na GPU do usuário via `--local-comfy-url http://127.0.0.1:8188 --workflow ...`);
     - **C) Ilustração vetorial SVG em camadas** (`bg_layer` + `fg_layer` PNG transparentes) gerada pela própria IA quando não houver modelo de difusão;
     - **D) Fallback procedural automático** em `render_comic_reel.py` (cards estilizados + selos + onomatopeias + câmera) caso as imagens ainda não existam.
3. **Áudio Primeiro + SFX (`scripts/generate_voice.py` + `scripts/build_audio.py`):**
   - Gere a narração em PT-BR com pausas curtas entre o gancho, a virada cômica e a revelação didática.
   - Se tiver múltiplas vozes/personagens, use `voice_hint` da `character_bible` / storyboard e normalize tudo em `-14 LUFS`.
4. **Capa Bold e Render 2.5D (`scripts/build_comic_cover.py` + `scripts/render_comic_reel.py`):**
   - O renderizador aplica paralaxe 2.5D (quando houver `bg_layer` + `fg_layer`), `zoom_in`, `zoom_out`, `pan_left`, `pan_right`, `punch_shake`, `hold_breathe`, `flash_in`, linhas de ação e título de capa bold itálico com contorno grosso via `libass`.
   - Use `--cover-out out/capa.png` para exportar a miniatura pronta.
5. **Legendas, Portão Pré-Render e QA Visual:**
   - Siga as regras de [`AGENTS.md`](../../AGENTS.md) ("Regras de Produção Anti-Erro"): não coloque `flash_in` na cena 1, deixe `comic_caption` vazio com preset viral ativo (`storyboard_guard.py`) e confira `<video>.render.json` antes de rodar `ass_captions.py` (se `captions_burned: true`, não queime legenda novamente).
   - O `render_comic_reel.py` já executa `qa_check.py` (incluindo checagens de frame em `t=0`, `0,5s`, meio e fim + folha `<video>.folha.png` com frame `0`). Para entrega final, rode com `--strict` e revise o relatório JSON.

## Regra de Honestidade
- Nunca prometa que o código Python/FFmpeg puro "desenha anatomia estilo anime" sozinho sem imagens ou SVGs; quando não houver gerador de imagem disponível no ambiente, entregue o MP4 em fallback procedural **e** o pacote `prompts_quadros.md` pronto para gerar as ilustrações na sua IA ou ComfyUI local e re-renderizar com um único comando.
- Nunca acione APIs pagas de imagem/vídeo por conta própria.
