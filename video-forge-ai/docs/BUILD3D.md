# Módulo `build3d` — Construção 3D Acumulativa

Adição **estritamente aditiva** ao `video-forge-ai`: nenhum script, schema, skill ou preset existente foi alterado.

## Arquivos Adicionados
- `assets/vendor/three/` — `three@0.188.0` (`three.module.js`, `three.core.js`, `LICENSE` MIT, `README.md`), 100% offline/zero-CDN.
- `schemas/build3d_storyboard.schema.json` — contrato Draft 2020-12 para storyboards 3D acumulativos.
- `templates/build3d_exemplo.json` — episódio original genérico (~84 s, 9 beats, energia solar residencial) usando `base`, `house`, `panel`, `pipe`, `box`, `cylinder`, `tap`, `tree` e personagem reativo.
- `templates/scene_build3d_base.html` — template Three.js determinístico (`window.prewarm`, `window.renderAt(t)`, `window.getLabelBounds`), PRNG com semente (`Mulberry32`), fontes locais `@font-face` (`Oswald`, `Anton`, `Inter`), primitivas genéricas compostas (`base`, `panel`, `tap`, `tree`, `character`, `house`, `box`, `cylinder`, `pipe`, `cone`, `slab`, `arch`), erro explícito para tipo desconhecido (sem fallback silencioso para `box`), personagem reativo por `kind` e clamp vertical de rótulos acima da legenda cinética.
- `scripts/build3d_guard.py` — portão pré-render em Python stdlib (custo zero) incluindo `valid_part_types`, `every_part_labeled`, `payoff_has_number` e bloqueio de dois `problem` consecutivos.
- `scripts/render_build3d.py` — renderizador Three.js → FFmpeg BT.709 (`yuv420p`, `tv`), com `--dry-run`, `--emit-project`, `--preview`, `--allow-short`, manifesto `.render.json` e QA visual automático.
- `skills/construtor-3d/SKILL.md` — guia de operação passo a passo com o mesmo preset (`ritmo_narracao`) nas três etapas.
- `tests/test_build3d.py` — suíte stdlib sem dependência de Playwright/Pillow/NumPy.

## Contratos & Travas de Consistência
1. **SFX reais apenas:** `build3d_guard.py` e o schema aceitam apenas os tipos existentes em `scripts/build_audio.py::synthesize_sfx()` (`click`, `paper_land`, `whoosh`, `whoosh_long`, `sub_hit`, `marker`, `chalk`, `horn_distant`) ou `none`. Para narração sem música, use `--no-bed` (ativa room tone rosa `-50 dBFS` com preset viral).
2. **`--flow` e preset nas CLIs existentes:** `generate_voice.py`, `audio_rhythm.py` e `ass_captions.py` têm listas fechadas; use `--flow narration` nessas ferramentas e o **mesmo** `--viral-preset` (`ritmo_narracao`) nas três etapas. Internamente, `render_build3d.py` chama `resolve_viral_preset(..., flow="build3d")` normalmente.
3. **`trigger_word` por beat:** `resolve_beat_timeline()` normaliza acentos/caixa/pontuação e busca `beats[].trigger_word` dentro da janela do beat em `palavras.json`, sincronizando entrada da peça 3D e evento SFX no mesmo `trigger_time_sec`.
4. **Cadeia determinística, peças válidas e rótulos:** `beats[].kind` (`hook | problem | solution | payoff`) alimenta `beat_chain_alternates` (proíbe dois `problem` seguidos); `valid_part_types` impede fallback silencioso para `box`; `every_part_labeled` exige `label.text` em todo beat com peça nova; `payoff_has_number` exige número concreto no `payoff`; os rótulos DOM são pré-validados pelo guard e **limitados verticalmente em tempo de render** acima de `height - margin_v - band_height_px`.
5. **Rota interceptada + `--chromium-path` (zero porta local):** `render_build3d.py` serve `.render_stage/` via `page.route` (origem virtual `https://build3d.local`, MIME explícito `.js`/`.mjs`/`.ttf` e `abort()` para URLs externas), sem abrir servidor HTTP local. O executável Chromium pode ser informado via `--chromium-path` ou pelas variáveis `VF_CHROMIUM_PATH`, `CHROMIUM_PATH` e `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH`. O preset padrão do renderizador é `ritmo_narracao` (alinhado com `skills/construtor-3d/SKILL.md`).
6. **Determinismo e Loudness:** `scene_build3d_base.html` não usa `Math.random()`, `Date.now()` nem `performance.now()`. Para áudio ainda não normalizado, `render_build3d.py --apply-loudnorm` reutiliza `common.build_two_pass_loudnorm_filter(..., target_lufs=-14.0)`.
7. **Fontes offline & `--allow-short`:** `stage_build3d_bundle()` copia `assets/vendor/three/` e `assets/fonts/` para `.render_stage/`. Use `--allow-short` no guard/render para spikes da Fase 0 e testes < 60 s.

## Instalação do Playwright (para `--preview` e render WebGL)
```bash
pip install playwright
python -m playwright install chromium
```
Enquanto o Playwright não estiver instalado, o fluxo de validação (`build3d_guard.py`), exportação de `project.json` (`--emit-project`), planejamento (`--dry-run`) e toda a suíte `tests/test_build3d.py` funcionam normalmente.
