---
name: viral-factory
description: Cria vídeos virais originais (documentário em mapa estilo Suez, explicador estilo Vox, colagem em camadas, curiosidade histórica, cortes de podcast, arquivo e decupagem) mesmo sem vídeo de referência.
license: MIT
compatibility: Python 3.11+, edge-tts, Pillow, NumPy, Playwright, ffmpeg
---

# Skill: `viral-factory` (Módulo B)

## Objetivo
Produzir vídeos originais de alta retenção com **custo zero por padrão**, usando busca automática sem chave (NASA e Wikimedia Commons via `fetch_media.py`), B-roll opcional com chave gratuita (Pexels/Pixabay via `fetch_broll.py`), cenas em código e narração `edge-tts`. Fontes como Smithsonian e Internet Archive constam apenas como consulta manual em `assets/guides/fontes_licenciadas.md`.

## Formatos Disponíveis
1. **Mapa Documental (estilo Canal de Suez):** MapLibre GL JS + papel fBM + recortes tesoura + `14 fps` *stop-motion* + `cubic-bezier(0.82, 0, 0.3, 1)`.
2. **Explicador estilo Vox com voz:** gráficos em código, marca-texto e fotos reais dessaturadas/sépia.
3. **Colagem em camadas / Curiosidade histórica:** camadas de papel, fitas crepe e profundidade visual.
4. **Cortes de podcast / entrevista:** crop vertical estático parametrizado por foco horizontal (`--focus-x`, sem barras pretas), remoção de respiros excessivos e legendas literais.
5. **Documentário de arquivo e decupagem do bruto ao master:** triagem factual, créditos obrigatórios e narrativa concisa.

## Passo a Passo
1. Consulte `analytics/learnings.md` para aplicar os melhores ganchos, ritmo e duração recentes.
2. Escreva roteiro original (até ~90 palavras para Shorts de 35–45 s): contradição → pergunta → fatos verificados → pergunta final.
3. **Portão 2:** aprove o roteiro e os dados factuais (ou pule automaticamente quando `--auto` for solicitado).
4. **Áudio primeiro:** execute `scripts/generate_voice.py` para gerar `voz.wav` + `palavras.json`.
5. Busque mídia licenciada com `scripts/fetch_media.py` (NASA / Wikimedia Commons) e registre créditos em `ATRIBUICOES.md` (atenção especial a **CC BY 2.0**). Se faltar alguma cena e houver gerador pago disponível, mostre **prévia de custo** antes (**Portão 3**, sempre obrigatório).
6. Parametrize `project.json` com rotas animadas, marcadores/comboios, recortes com fita crepe, `swap_flash_at`, anéis desenhados à mão e grading por cena (`neutral`, `warm`, `sepia`, `dark_crisis`).
7. Execute `scripts/run_pipeline.py --project ... --script ... --out ...` (adicione `--auto` para rodar voz, assets, áudio, preview, render BT.709 e `qa_check.py` de ponta a ponta).
