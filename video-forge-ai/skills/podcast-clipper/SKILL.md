---
name: podcast-clipper
description: Decupa podcasts, entrevistas e vídeos falados longos em cortes verticais (9:16) virais usando detecção de silêncio via FFmpeg, transcrição opcional com faster-whisper, rubrica editorial de gancho/retenção e legendas karaokê em ASS.
---

# Skill: `podcast-clipper`

## Objetivo
Transformar vídeos falados longos (podcasts, entrevistas, aulas, lives autorizadas) em clipes curtos `9:16` com ritmo apertado, gancho forte nos primeiros segundos e legendas dinâmicas seguras para Reels, TikTok e Shorts — **100% em Python + FFmpeg**.

## Entradas Esperadas
- Arquivo de vídeo ou áudio local autorizado (`.mp4`, `.mov`, `.mkv`, `.wav`, `.mp3`), ou URL já ingerida via `fetch_reference.py` respeitando direitos de uso.
- Parâmetros opcionais: número máximo de cortes, duração alvo (`25s–60s`), limite de silêncio (`-35 dB` / `0.45s`), paleta do catálogo `assets/styles/paletas_e_estilos.json`.

## Fluxo Obrigatório
1. **Análise e EDL (`scripts/podcast_cutter.py analyze`):**
   - Detecta silêncios com `ffmpeg silencedetect` e inverte para segmentos de fala com respiro natural (`pad`).
   - Se `faster-whisper` estiver instalado (opcional em `requirements-optional.txt`), gera transcrição com timestamps por palavra e sugere janelas candidatas.
   - Sem `faster-whisper`, aceita arquivo `.srt` ou `palavras.json` externo, ou segmenta por blocos contínuos de fala para triagem editorial.
   - Avalia cada corte com rubrica viral (`hook_strength`, `clarity_standalone`, `emotional_tension`, `payoff_or_twist`) e valida a saída contra `schemas/podcast_edl.schema.json`.
2. **Revisão / Portão Editorial:**
   - Exiba os cortes propostos com `viral_score`, `start`, `end`, `title` e justificativa da rubrica.
   - Rejeite trechos que dependem de contexto ausente ou começam com "então...", "é...", "tipo assim...".
3. **Renderização (`scripts/podcast_cutter.py cut`):**
   - Remove pausas mortas entre os segmentos mantidos, reenquadra para `9:16` (`1080×1920`) e entrega clipe limpo pronto para legendagem.
4. **Legendas Karaokê (`scripts/ass_captions.py`):**
   - Converte `.srt` ou `palavras.json` em arquivo `.ass` dentro da zona segura (`assets/guides/safe_zones.md`), destacando a palavra ativa conforme o estilo escolhido.
   - Queima as legendas via filtro `ass=` do FFmpeg mantendo `yuv420p` e `bt709` (verifique se o FFmpeg local possui `libass`).
5. **Conferência Visual e QA:**
   - Gere folha de quadros com `scripts/contact_sheet.py` e valide áudio/vídeo (`-14 LUFS`, `bt709`, proporção `9:16`) com `scripts/qa_check.py`.

## Saídas Esperadas
- `edl_podcast.json` (validado contra `schemas/podcast_edl.schema.json`).
- Clipes individuais `9:16` em `output/cortes/`.
- Legendas `.ass` e folha de quadros PNG para aprovação antes da fila de publicação.

## Regras de Segurança e Qualidade
- Só corte conteúdo próprio ou explicitamente autorizado (não replique clipes de terceiros sem permissão).
- Nunca invente transcrições quando `faster-whisper` ou `.srt` não estiverem disponíveis; informe claramente a limitação.
- Não force `libass` se o build do FFmpeg local não tiver suporte — entregue o arquivo `.ass` pronto junto ao vídeo limpo e avise o usuário.
