---
name: construtor-3d
description: Produz vídeos verticais 9:16 no formato "Construção 3D acumulativa" (cenário único low-poly crescendo peça por peça na espinha problema→solução, rótulo gigante com número concreto, narração sem música e legenda cinética) usando apenas Three.js vendorizado offline, Playwright local e FFmpeg.
---

# Skill: `construtor-3d`

## Objetivo
Criar vídeos explicativos verticais (`9:16`, 60–150 s) de alta retenção onde **um único sistema 3D cresce peça por peça** seguindo a cadeia **problema → solução** (*"só que… então você…"*), com números concretos, rótulo grande por etapa e **zero CDN ou API paga em tempo de execução**.

## Quando Acionar
Acione esta skill quando o pedido envolver:
- Explicar como construir ou como funciona um sistema físico em etapas (captação de chuva, fossa, energia solar, ponte, drenagem, motor, etc.);
- Visual low-poly limpo em cenário único acumulativo com câmera orbitando entre peças;
- Formato com números objetivos, cortes rápidos de problema/solução e narração sem cama musical.

## Fluxo Obrigatório (Zero Edição no Restante do Repo)
1. **Storyboard (`schemas/build3d_storyboard.schema.json`):**
   - Parta de `templates/build3d_exemplo.json` (exemplo genérico de energia solar residencial — 100% original, nunca copie tema, personagem ou roteiro de terceiros).
   - Prefira as primitivas genéricas compostas (`base`, `panel`, `tap`, `tree`, `character`, `house`, `box`, `cylinder`, `pipe`, `cone`, `slab`, `arch`, `image_plane`, `pipe_run`, `particles`). Tipos desconhecidos **reprovam** no guard e lançam erro no template (sem fallback silencioso para `box`).
   - Para visuais gerados por IA específicos do tema, use `image_plane` com `params.asset` relativo ao diretório do storyboard (`.png`/`.jpg`/`.jpeg`/`.webp`, até 4 MB). Para sprite sheets, adicione `params.frames: {cols, rows, count, fps, loop}` (dimensões devem ser divisíveis por `cols`/`rows`).
   - Para dutos/canos conectáveis com movimento interno, use `pipe_run` com `params.points` locais e `params.flow: {enabled_from_beat, speed, color, particle_size, spacing, direction}`. Para efeitos contínuos genéricos, use `particles` (orçamento global ≤ 800 partículas).
   - Para cópias em série, use `params.repeat: {count, step, stagger_sec}` (1–64) e `anim_delay_sec` opcional. Para animações contínuas por peça, use `beats[].motions[]` (`loop: none|loop|pingpong`, `pos_offset`, `rot_deg`, `rot_y_deg`, `scale`, `opacity`).
   - Para câmera viva, use `beats[].camera.move` (`to_pos`, `to_look_at`, `to_fov`, `delay_sec`, `duration_sec`, `ease`, `arc_height`), `drift_amp` (`0` desliga), `transition_sec` e `shake` (proibido no beat 0). Para transições de beat, use `beats[].transition` (`none|punch_in|whip|dip`, `dip` proibido no beat 0, máx 15%).
   - Ative o personagem reativo via `scene.character.enabled: true` (com `scale` opcional) e dirija atuação/locomoção com `beats[].character` (`gesture`: `wave|point|think|worried|celebrate|scared|carry|push|inspect|idle`, `target_part`, `pos`, `rot_y`, `move_duration_sec`, `at: beat_start|trigger`).
   - Destaque peças com `effects.highlight_part` + `highlight_style` (`pulse|glow|ring|dim_others`). Anime rótulos com `label.enter` (`fade|pop|slide|stamp`), `at_trigger` e contador pt-BR (`count_from`, `count_to`, `count_decimals`, `count_prefix`, `count_suffix`).
   - Todo beat exige `kind` explícito (`"hook" | "problem" | "solution" | "payoff"`) sem dois `problem` seguidos; todo beat com `parts_add` exige `label.text` e todo `payoff` exige número concreto.
   - Use `trigger_word` para cravar a entrada da peça e do SFX exatamente na palavra falada.
   - Em `sfx_cue` ou `beats[].sfx_events[]` (`at: "trigger" | "beat_start" | "part:<id>"`, `offset_sec`, `gain_db`), use **apenas** tipos reais de `scripts/build_audio.py`: `none`, `click`, `paper_land`, `whoosh`, `whoosh_long`, `sub_hit`, `marker`, `chalk`, `horn_distant` (não existe `"pop"`).
2. **Portão Pré-Render (`scripts/build3d_guard.py`):**
   ```bash
   python3 video-forge-ai/scripts/build3d_guard.py work/build3d_sb.json \
     --template video-forge-ai/templates/scene_build3d_base.html
   ```
   Para testes curtos ou spike Fase 0 (< 60 s), passe `--allow-short`.
3. **Narração em PT-BR (usar `--flow narration`, NÃO `--flow build3d`):**
   - As CLIs `generate_voice.py` e `audio_rhythm.py` têm `choices` fechados que aceitam `narration`.
   ```bash
   python3 video-forge-ai/scripts/generate_voice.py roteiro.txt \
     --out work/audio --flow narration --viral-preset ritmo_narracao
   ```
4. **Exportar `project.json` alinhado ao `trigger_time_sec` e mixar sem música:**
   ```bash
   python3 video-forge-ai/scripts/render_build3d.py \
     --storyboard work/build3d_sb.json \
     --words work/audio/palavras.json \
     --out work/build3d.mp4 \
     --dry-run \
     --emit-project work/audio/project.json

   python3 video-forge-ai/scripts/build_audio.py \
     --voice work/audio/voz.wav \
     --words work/audio/palavras.json \
     --project work/audio/project.json \
     --no-bed \
     --viral-preset ritmo_narracao \
     --out work/audio
   ```
   Com `--no-bed` e preset viral ativo, o `build_audio.py` aplica room tone rosa a `-50 dBFS` e normaliza em `-14 LUFS`.
   **Regra de consistência:** use o **mesmo** `--viral-preset` nas três etapas (`generate_voice.py`, `build_audio.py` e `render_build3d.py`). Se trocar para `retencao_dinamica`, troque nas três.
5. **Preview temporal e de quadros-chave (checagem de rótulos, ritmo e legenda):**
   ```bash
   python3 video-forge-ai/scripts/render_build3d.py \
     --storyboard work/build3d_sb.json \
     --words work/audio/palavras.json \
     --out work/preview \
     --preview \
     --preview-frames 3 \
     --preview-clip
   ```
   O preview sempre grava `frame_00_initial.png`, `beat_XX_<id>.png`, `preview_montage.png`, `preview.md` (tabela semântica + tabela de ritmo visual) e `label_bounds.json` (`overlapsCaption`, `anchorInFrame`, `rhythm` e SHA-256 dos assets). Com `--preview-frames 3`, gera também `preview_temporal.png` (início/meio/fim por beat); com `--preview-clip`, gera `preview_clip.mp4` leve (540×960 @ 12 fps).
6. **Render final BT.709 + legenda cinética + manifesto `.render.json` + QA:**
   ```bash
   python3 video-forge-ai/scripts/render_build3d.py \
     --storyboard work/build3d_sb.json \
     --words work/audio/palavras.json \
     --audio work/audio/mix_final.wav \
     --out work/build3d.mp4 \
     --viral-preset ritmo_narracao \
     --strict
   ```
   - O render já queima a legenda ASS cinética na mesma passada e grava `<out>.render.json` com `captions_burned: true`. **Nunca** rode `ass_captions.py` por cima de um vídeo já marcado com `captions_burned: true`.
   - O `qa_check.py` roda automaticamente gerando `<out>.qa.json` e `<out>.folha.png`.

## Pré-Requisito Local de WebGL
- Requer `playwright` + Chromium (`pip install playwright && python -m playwright install chromium`) apenas para `--preview` e render real. Para usar um Chromium já instalado no sistema, passe `--chromium-path /caminho/chromium` ou defina `VF_CHROMIUM_PATH`, `CHROMIUM_PATH` ou `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH`.
- O bundle é servido via interceptação de rota do Playwright (`page.route`), sem servidor HTTP local.
- O Three.js (`assets/vendor/three/`) e as fontes (`assets/fonts/`) já estão vendorizados localmente — zero dependência de internet em tempo de render.
