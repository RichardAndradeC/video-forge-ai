---
name: reference-ingestor
description: Ingere vídeos de referência de YouTube, Instagram, TikTok, Facebook, Vimeo, X, Twitch, URL direta ou arquivo local com política segura de cookies e fallback imediato.
license: MIT
compatibility: Python 3.11+, ffmpeg, yt-dlp[default], deno, curl_cffi (opcional)
---

# Skill: `reference-ingestor` (Módulo A)

## Objetivo
Obter localmente um vídeo de referência **exclusivamente** para extração de Blueprint abstrato (ritmo, proporção, cortes e estrutura narrativa), respeitando termos de uso e direitos autorais.

## Procedimento
1. Rode primeiro a verificação de ambiente se houver qualquer dúvida sobre extratores:
   `python scripts/fetch_reference.py --check-update`
2. Ingerir **sempre sem cookies** primeiro:
   `python scripts/fetch_reference.py "<URL_OU_ARQUIVO>" --out work/ref`
3. Se o link for `/photo/` do TikTok, informe claramente ao usuário que é um carrossel de imagens (não vídeo) e peça um link de vídeo ou arquivo local.
4. Se houver `login_required` em conteúdo **próprio ou legitimamente acessível**, pergunte antes de usar `--cookies-from-browser` ou `--cookies-file`. **Nunca** exiba ou versione cookies.
5. Em caso de `http_403_or_signature`, `extractor_outdated`, `geo_blocked` ou `private_account`, classifique o erro ao usuário e ofereça imediatamente o **fallback de upload de arquivo local**.
6. Entregue `work/ref/metadata.json` para a skill `style-analyzer`.

## Proibições
- Não usar serviços de terceiros duvidosos ou scraping abusivo.
- Não fixar User-Agents antigos.
- Não prosseguir sem o aviso antiplágio registrado em `metadata.json`.
