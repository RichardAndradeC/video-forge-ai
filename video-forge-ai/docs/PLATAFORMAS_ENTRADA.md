# Plataformas de Entrada e Troubleshooting (`docs/PLATAFORMAS_ENTRADA.md`)

Guia prático para o **Módulo A** (`scripts/fetch_reference.py`).

| Plataforma | URLs suportadas | Requisito especial | Erros comuns e solução |
| --- | --- | --- | --- |
| **YouTube** | `youtube.com/watch`, `/shorts/`, `youtu.be/` | **Deno** no `PATH` + `yt-dlp[default]` (`yt-dlp-ejs`) | `No supported JavaScript runtime` ou `403`: instale Deno e rode `--update`. |
| **TikTok** | `tiktok.com/@user/video/...`, `vm.tiktok.com/...` | **Tentar sem cookies primeiro** (cookies incompatíveis podem causar HTTP 403) | Links **`/photo/`** são carrosséis de imagens (não vídeo) — o ingestor detecta e orienta fallback local. |
| **Instagram** | `instagram.com/reel/...`, posts públicos de vídeo | Conteúdo público funciona às vezes; *login wall* é frequente | `login_required`: apenas para conteúdo próprio/autorizado, use `--cookies-from-browser chrome` (opt-in) ou envie arquivo local. |
| **Facebook** | `facebook.com/watch`, `/reel/...`, `fb.watch/...` | **`curl_cffi`** opcional (`--impersonate chrome`) | `Cannot parse data` / bloqueio TLS: instale `curl_cffi` ou use fallback local. |
| **Vimeo, X/Twitter, Twitch, Dailymotion** | URLs públicas suportadas pelo `yt-dlp` | Manter `yt-dlp` atualizado | Se falhar por extrator antigo, rode `--update` ou forneça o arquivo local. |
| **URL direta** | `.mp4`, `.mov`, `.mkv`, `.webm` autorizados | Acesso HTTPS direto | Verifique se o servidor não exige token temporário. |
| **Arquivo local** | `.mp4`, `.mov`, `.mkv`, `.webm`, `.m4v`, `.avi` | Sempre funciona offline | Fallback recomendado em qualquer bloqueio ou restrição regional. |

## Política Estrita de Cookies
1. Por padrão, **zero cookies** são usados.
2. Cookies são exclusivamente **opt-in** via `--cookies-from-browser` ou `--cookies-file` (arquivo fora do repositório).
3. **Nunca** commite `cookies*.txt`, nem compartilhe em issues, PRs ou serviços externos.
4. O script mascara automaticamente valores de cookies/tokens em logs e JSON.
