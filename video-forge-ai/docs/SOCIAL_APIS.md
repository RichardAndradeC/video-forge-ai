# APIs Sociais Oficiais e Transparência (`docs/SOCIAL_APIS.md`)

Todas as integrações externas do Módulo E são **opt-in** e usam exclusivamente **APIs oficiais**. Proibido scraping ou automações que violem os termos de uso das plataformas.

## O que funciona desde o Dia 1 (SEM aprovação externa)
- Fila local de agendamento (`scripts/social_queue.py`, fuso `America/Bahia`).
- Exportação de calendário **`.ics`** e **`.csv`**.
- Importação manual de CSV de métricas para atualizar `analytics/learnings.md` (`scripts/analytics_loop.py`).

## Requisitos reais das APIs oficiais

### 1. YouTube — Data API v3 + Analytics API
- **OAuth:** projeto no Google Cloud Console + `YOUTUBE_CLIENT_SECRETS_FILE` + `YOUTUBE_TOKEN_FILE` (`publish_adapters.py` faz *refresh* automático do token quando `refresh_token` está presente).
- **Cotas oficiais:**
  - `videos.insert` opera em bucket próprio de **100 uploads/dia** (1 unidade por chamada no bucket).
  - Endpoints gerais (`videos.list`, `channels.list` etc.) compartilham **10.000 unidades/dia** (reset à meia-noite PT).
  - `YouTube Analytics API` tem limites próprios de QPS/requisição no console do Google Cloud.
- **Extras implementados:** `category_id` configurável (`YOUTUBE_CATEGORY_ID`, padrão `"27"`), upload automático de thumbnail via `thumbnails.set` quando `thumbnail_path` é fornecido, e normalização obrigatória de `publishAt` com offset (`America/Bahia` ou explícito) quando `privacyStatus="private"`.

### 2. TikTok — Content Posting API
- **Dois modos:**
  1. **Inbox Draft** (`/v2/post/publish/inbox/video/init/`): envia como rascunho para a caixa de entrada do criador; **não** permite definir caption via API.
  2. **Direct Post** (`/v2/post/publish/video/init/`): publica direto no perfil, mas **exige auditoria/app review rigorosa da TikTok**.
- **Fluxo completo implementado:** `init/` com cálculo oficial de chunks (`<= 64 MB` em 1 chunk único; `> 64 MB` em chunks de 10 MB com eventual sobra no último) → `PUT upload_url` com `Content-Range` → polling em `/v2/post/publish/status/fetch/`.
- **Restrições antes da auditoria:** apenas privacidade `SELF_ONLY`, limite de **5 contas/24h** e contas de teste precisam estar privadas.
- **Checklist para auditoria:** consultar `/v2/post/creator_info/query/` antes da tela de postagem, não pré-selecionar privacidade pública nem interações, consentimento explícito do usuário e proibição de marcas d'água de terceiros.

### 3. Instagram — Graph API / Content Publishing API
- **Conta obrigatória:** **Profissional** (Business ou Creator). Contas pessoais não são suportadas.
- **Permissões e revisão:** `instagram_business_basic` + `instagram_business_content_publish` (Advanced Access exige App Review com screencast do fluxo).
- **Hospedagem:** o vídeo **precisa estar em uma URL HTTPS pública** (`INSTAGRAM_PUBLIC_MEDIA_BASE_URL`) para o servidor da Meta baixar.
- **Fluxo completo em 3 passos implementado:** criar container (`POST /{ig-user-id}/media` com `media_type=REELS`) → consultar `status_code` até `FINISHED` → publicar (`POST /{ig-user-id}/media_publish`). Containers não publicados expiram em 24h.
- **Limites:** respeite o endpoint `content_publishing_limit` (historicamente até ~100 posts/24h por conta).

## Segurança
- Guarde todas as chaves em `.env` (ignorado pelo Git; carregado automaticamente por `common.load_project_env()`).
- Rode `python scripts/publish_adapters.py doctor` para conferir o que está ativo sem exibir valores.
- **Portão 6:** o script bloqueia qualquer envio sem `gate_approved_by_user=true`.
