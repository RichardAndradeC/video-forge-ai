# Safe Zones — Vertical `9:16` e Widescreen `16:9`

## 1. Vertical `9:16` (`1080×1920` — TikTok, Reels, YouTube Shorts)
- **Margens laterais seguras:** `x: 96px` até `984px` (evita ícones de curtir/comentar/compartilhar à direita).
- **Topo (barra de progresso / título):** barra de progresso em `y=96px`; títulos principais entre `y=240px` e `y=520px`.
- **Área nobre de cena / recortes:** `y=320px` até `y=1240px`.
- **Legendas (máx. 2 linhas, literais):** centradas em `y=1345px` (corpo `54–58 px`).
- **Créditos compactos:** `y=1618px` (fonte monoespaçada `18 px`).
- **Limite inferior absoluto:** **nenhuma** informação crítica abaixo de `y=1660px` (coberto por legenda nativa da plataforma e barra de áudio).

## 2. Widescreen `16:9` (`1920×1080` ou `3840×2160` — YouTube longo)
- **Action safe (5%):** `96px` lateral, `54px` vertical (em `1080p`).
- **Title safe (10%):** `192px` lateral, `108px` vertical (em `1080p`).
- **Lower thirds / legendas:** manter acima de `y=940px` (em `1080p`) para não colidir com a barra de progresso do player.
- **Planejamento para corte `9:16`:** mantenha o sujeito principal próximo ao terço central horizontal (`focus_x` entre `0.35` e `0.65`) sempre que pretender reaproveitar o vídeo em Shorts/Reels.
