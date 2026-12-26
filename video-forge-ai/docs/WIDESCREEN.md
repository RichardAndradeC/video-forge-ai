# Pipeline Widescreen Longo (`16:9`) e Dual-Format (`docs/WIDESCREEN.md`)

## 1. Quando usar `16:9` vs `9:16`
- **`9:16` (`1080×1920`):** TikTok, Reels e YouTube Shorts. Ritmo rápido, legendas literais em `y=1345px`, margens laterais `96px`.
- **`16:9` (`1920×1080` ou `3840×2160`):** YouTube longo, documentários e séries de episódios. Construído a partir de múltiplos segmentos curtos (respeitando o limite de duração de cada ferramenta ou gerador de IA).

## 2. Padronização na Concatenação (`assemble_video.py concat`)
Antes de juntar os segmentos com `concat demuxer`, cada clipe passa por normalização obrigatória:
- Resolução e `SAR 1:1` (`force_original_aspect_ratio=increase` + `crop`)
- FPS constante (ex.: `30 fps`)
- Codec `H.264 High`, `yuv420p`, tags `bt709`
- Áudio `AAC-LC`, `48 kHz`, estéreo (gera silêncio estéreo automaticamente se um clipe vier mudo)
- Normalização `loudnorm=I=-14:TP=-1.0:LRA=9`
- Flags `+faststart` para reprodução imediata em streaming

Isso evita congelamentos, dessincronia de áudio ou saltos bruscos de volume entre cenas.

## 3. Capítulos / Timestamps
Adicione `chapter_title` em cada bloco relevante do `scene_plan.json` e passe `--chapters-out out/capitulos.txt`. O script gera automaticamente o bloco começando em `00:00` pronto para colar na descrição do YouTube (ou enviar via API).

## 4. Reaproveitamento Inteligente (`16:9` → `9:16`)
Nunca aplique barras pretas nem estique a imagem. Use:
```bash
python scripts/assemble_video.py reframe \
  --input out/master_16x9.mp4 --out out/corte_9x16.mp4 \
  --start 45 --duration 38 --focus-x 0.5
```
`focus-x` controla o enquadramento horizontal (`0.0` = esquerda, `0.5` = centro, `1.0` = direita), garantindo dimensões pares para `yuv420p`.
