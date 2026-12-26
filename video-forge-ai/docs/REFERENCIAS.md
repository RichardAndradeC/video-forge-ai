# Referências Verificadas (`docs/REFERENCIAS.md`)

Todos os projetos e APIs abaixo foram verificados diretamente no GitHub ou em documentação oficial durante a auditoria de `2026-12-26`.

| Projeto / API | URL Oficial | Propósito | Licença | Status / Prós e Contras |
| --- | --- | --- | --- | --- |
| **`paullabs/edit-labs-ai`** | `https://github.com/paullabs/edit-labs-ai` | Plugin Claude Code de vídeo vertical (v2.2.0, 167 ★) | **Sem `LICENSE` explícito** | Ativo (`2026-11-08`). Ótima arquitetura de plugin e portões; **não** copiamos código/mídia (reimplementação *clean-room*). |
| **`yt-dlp/yt-dlp`** | `https://github.com/yt-dlp/yt-dlp` | Ingestão multiplataforma de vídeo/áudio | The Unlicense | Muito ativo. Encerrou suporte ao Python 3.10 em out/2026; exige `deno` para EJS do YouTube. |
| **`denoland/deno`** | `https://github.com/denoland/deno` | Runtime JavaScript/EJS padrão do `yt-dlp` | MIT | Muito ativo. Rápido, zero config, resolve desafios de assinatura do YouTube. |
| **`lexiforest/curl_cffi`** | `https://github.com/lexiforest/curl_cffi` | Impersonação TLS/JA3 (`--impersonate`) | MIT | Ativo. Ajuda em bloqueios anti-bot (ex.: Facebook/TikTok); dependência opcional. |
| **`rany2/edge-tts`** | `https://github.com/rany2/edge-tts` | Síntese de voz + `WordBoundary` | MIT | Ativo. Gratuito e natural (`pt-BR-AntonioNeural`, `pt-BR-FranciscaNeural`); depende de endpoint online da Microsoft. |
| **`hexgrad/kokoro`** | `https://github.com/hexgrad/kokoro` | TTS local open-weights (82M) | Apache-2.0 | Ativo. Roda offline e uso comercial permitido; exige PyTorch/espeak. |
| **`SYSTRAN/faster-whisper`** | `https://github.com/SYSTRAN/faster-whisper` | Transcrição rápida via CTranslate2 | MIT | Ativo. Excelente custo-benefício CPU/GPU; ótimo para legendas de vídeo bruto. |
| **`m-bain/whisperX`** | `https://github.com/m-bain/whisperX` | Alinhamento temporal por palavra | BSD-2-Clause | Ativo. Precisão superior em timestamps; instalação mais pesada. |
| **`Breakthrough/PySceneDetect`** | `https://github.com/Breakthrough/PySceneDetect` | Detecção automática de cortes de cena | BSD-3-Clause | Ativo. Ótima alternativa ao filtro `gt(scene,...)` do FFmpeg; opcional. |
| **`opencv/opencv-python`** | `https://github.com/opencv/opencv-python` | Visão computacional e nitidez | MIT (wrapper) / Apache-2.0 (lib) | Ativo. No núcleo usamos NumPy puro para Laplaciano leve; OpenCV é opcional. |
| **`maplibre/maplibre-gl-js`** | `https://github.com/maplibre/maplibre-gl-js` | Mapas animados WebGL | BSD-3-Clause | Muito ativo. Base do formato Mapa Documental; exige pré-aquecimento de tiles no render. |
| **`microsoft/playwright-python`** | `https://github.com/microsoft/playwright-python` | Captura determinística HTML/SVG/WebGL | Apache-2.0 | Muito ativo. Permite render 100% em código com SwiftShader ou GPU. |
| **`imageio/imageio-ffmpeg`** | `https://github.com/imageio/imageio-ffmpeg` | Binário FFmpeg fallback em Python | BSD-2-Clause | Ativo. Facilita execução sem instalação manual; binário FFmpeg segue LGPL/GPL conforme build. |
| **`kkroening/ffmpeg-python`** | `https://github.com/kkroening/ffmpeg-python` | Wrapper Python para FFmpeg | Apache-2.0 | Estável. Não embute binários FFmpeg. |
| **`csteinmetz1/pyloudnorm`** | `https://github.com/csteinmetz1/pyloudnorm` | Medição ITU-R BS.1770 em Python | MIT | Estável. Útil para auditoria automática de LUFS em testes. |
| **`spotify/pedalboard`** | `https://github.com/spotify/pedalboard` | Processamento DSP de áudio | **GPL-3.0** | Ativo. Poderoso para EQ/compressão, mas copyleft — não incluído no núcleo MIT. |
| **`motion-canvas/motion-canvas`** | `https://github.com/motion-canvas/motion-canvas` | Animação vetorial em código | **GPL-3.0** | Ativo. Vídeos gerados são livres; framework é copyleft. |
| **`remotion-dev/remotion`** | `https://github.com/remotion-dev/remotion` | Vídeo programático em React | Dual (grátis até 3 pessoas) | Muito ativo. Exige licença paga para empresas maiores. |
| **`googleapis/google-api-python-client`** | `https://github.com/googleapis/google-api-python-client` | SDK oficial YouTube Data/Analytics API | Apache-2.0 | Muito ativo. Opcional (opt-in) em `publish_adapters.py`. |
| **`agentskills/agentskills`** | `https://github.com/agentskills/agentskills` | Padrão aberto `SKILL.md` | Aberto | Interoperável entre Claude Code, Codex e outros agentes. |
| **`harry0703/MoneyPrinterTurbo`** | `https://github.com/harry0703/MoneyPrinterTurbo` | Automação de Shorts com B-roll de bancos gratuitos (150.9k ★) | MIT | Muito ativo (`2026-12-26`). Inspirou o padrão opcional Pexels/Pixabay de `fetch_broll.py`. |
| **`danielgatis/rembg`** | `https://github.com/danielgatis/rembg` | Remoção local de fundo por IA (26.4k ★) | MIT | Muito ativo (`2026-12-26`). Integração opcional em `remove_bg.py` com fallback tesoura. |
| **`FujiwaraChoki/MoneyPrinterV2`** | `https://github.com/FujiwaraChoki/MoneyPrinterV2` | Pipeline automatizado para vídeos curtos (32.7k ★) | **AGPL-3.0** | Ativo (`2026-12-25`). Copyleft forte — apenas referência conceitual, sem reuso de código. |
| **`RayVentura/ShortGPT`** | `https://github.com/RayVentura/ShortGPT` | Framework de edição automatizada para Shorts (8.2k ★) | MIT | Manutenção mais lenta (`2025-02-10`); referência histórica de fluxos de B-roll. |
| **`social-media-skills/video-to-shorts-skill`** | `https://github.com/social-media-skills/video-to-shorts-skill` | Skill para cortes de podcast com rubrica viral (7 ★) | MIT | Ativo (`2026-11-11`). Inspirou critérios editoriais de `podcast_cutter.py` e `podcast-clipper`. |
| **`paullabs/roteiro-youtube`** | `https://github.com/paullabs/roteiro-youtube` | Estrutura de roteiro longo PT-BR (1 ★) | MIT | Ativo (`2026-11-18`). Inspirou o schema e a skill `youtube-long-writer`. |
| **`nateherkai/herk-edit-kit`** | `https://github.com/nateherkai/herk-edit-kit` | Kit de edição programática (3.8k ★) | **`NOASSERTION`** | Ativo (`2026-10-14`). Licença indefinida — apenas referência conceitual, sem reuso de código. |

## Referência do Estudo de Caso (Canal de Suez)
- Tutorial analisado: *Como Recriar QUALQUER Short Viral com IA (100% Grátis)* — `https://www.youtube.com/watch?v=Ei2Lf3fP_6I` (canal LABS, `25/12/2026`).
- Curva de movimento: `cubic-bezier(0.82, 0, 0.3, 1)`.
