# REGRAS.md — Regras Inegociáveis do `video-forge-ai`

Qualquer agente, script ou colaborador operando neste repositório **deve** obedecer às regras abaixo sem exceção.

---

## 1. Regra Antiplágio Estrita (Módulo A)
- **Permitido:** extrair *linguagem audiovisual*, proporção, ritmo de cortes, duração média de plano, tipo de gancho, cadência de legendas, estrutura narrativa e estética abstrata em um Blueprint de Estilo.
- **Proibido:** copiar falas, roteiro literal, identidade visual proprietária (logotipos/marcas d'água), voz, música protegida ou clipes da referência para republicação.
- Todo vídeo final gerado a partir de referência deve ser **100% original** em tema, texto, locução, trilha e mídia visual.

## 2. Custos e Confirmação Explícita
- O **núcleo é 100% gratuito e local**. Nenhuma assinatura paga é obrigatória.
- Antes de acionar qualquer gerador pago externo (Higgsfield, OpenArt ou similares) ou API com cobrança, o agente **deve**:
  1. Listar exatamente quais assets/cenas serão gerados.
  2. Exibir a **prévia de custo estimado** (créditos/valor).
  3. **Aguardar confirmação explícita ("pode" / "aprovado")** do usuário.

## 3. Portões Humanos de Aprovação
Nenhuma etapa irreversível ou custosa avança sem passar pelo portão correspondente:
1. **Portão 1 — Briefing e Escopo:** tema, formato (`9:16` / `16:9`), estilo, duração-alvo e modo (com referência, original ou minidrama).
2. **Portão 2 — Blueprint e Roteiro:** estrutura narrativa, dados factuais verificados e diálogos/narração aprovados antes de gerar voz/mídia.
3. **Portão 3 — Assets e Custos:** lista de fontes licenciadas/atribuições e prévia de custo de qualquer asset opcional de IA.
4. **Portão 4 — Preview Visual e Áudio:** revisão de quadros-chave (`--preview`) e mixagem (`mix_final.wav`) antes do render final completo.
5. **Portão 5 — QA Técnico Final:** checklist visual/sonoro (`qa-reviewer`), cores `bt709 yuv420p`, loudness `-14 LUFS` e zero erros de legenda.
6. **Portão 6 — Agendamento / Publicação:** modo explícito (`local_only`, `draft` ou `scheduled`), plataforma, metadados, dia/hora (`America/Bahia`) e confirmação antes de enviar a qualquer API externa.

### Modo Autônomo (`--auto`, opcional)
Quando o usuário pedir explicitamente para rodar em **modo autônomo** (`scripts/run_pipeline.py --auto`):
- Os portões **1, 2, 4 e 5** podem avançar automaticamente usando fontes gratuitas/licenciadas (`fetch_media.py`), síntese local (`edge-tts` / `build_audio.py`), render `BT.709` em passada única e auditoria técnica (`qa_check.py`).
- Os portões **3 (custos pagos)** e **6 (publicação externa em redes sociais)** permanecem **sempre obrigatórios** e nunca podem ser pulados em modo autônomo.

## 4. Segurança de Credenciais, Tokens e Cookies
- **Nunca** commitar `.env`, tokens OAuth, `client_secret*.json`, `cookies*.txt` ou qualquer credencial.
- **Política de cookies (opt-in):** `fetch_reference.py` tenta **sempre sem cookies primeiro** para links públicos. Cookies locais só podem ser passados por opção explícita do usuário (`--cookies-from-browser` ou `--cookies-file`) para conteúdo próprio ou legitimamente acessível.
- **Nunca** exibir valores de cookies, tokens ou chaves em logs, relatórios ou saídas de erro.
- **Proibido** scraping abusivo, bypass ilegal de DRM ou serviços de terceiros duvidosos. Se uma plataforma bloquear ou exigir login sem autorização, acione o **fallback de upload local**.

## 5. Qualidade Audiovisual e Conformidade Técnica
- **Áudio primeiro:** gere/aprove a narração ou diálogos *antes* de travar tempos de câmera, cortes e legendas.
- **Legendas literais:** devem corresponder 100% à fala, respeitando zonas seguras (`9:16`: margens laterais ≥ `96px`, nada crítico abaixo de `y=1660px`; legendas de até 2 linhas).
- **Cores e compatibilidade social:** exportação em `H.264 High`, `yuv420p` (`tv`, `bt709`), `SAR 1:1`, `AAC-LC 48 kHz` estéreo, `+faststart`.
- **Loudness padrão:** alvo `-14 LUFS` integrado, `True Peak ≤ -1.0 dBFS` (ajustável via configuração). SFX devem pontuar a ação **sem** encobrir a voz.
- **Sem barras pretas ou distorção:** ao adaptar `16:9` para `9:16`, use `crop`/`scale` parametrizado por `--focus-x`, nunca estique a imagem nem preencha com faixas pretas preguiçosas.
- **Atribuição obrigatória:** toda imagem/mídia Creative Commons (ex.: CC BY 2.0) deve ter crédito registrado em `ATRIBUICOES.md` e na descrição/crédito do vídeo quando aplicável.

## 6. Compatibilidade Multiplataforma e Licenças
- **Python 3.11–3.13** suportado (suporte ao Python 3.10 encerrado no `yt-dlp`).
- **Proibido caminhos absolutos pessoais** nos scripts (use sempre `pathlib.Path`).
- **UTF-8 forçado no Windows:** defina `PYTHONUTF8=1` e `encoding="utf-8"` em leitura/escrita de arquivos.
- **Não** use `os.kill(pid, 0)` no Windows para verificar se um processo está vivo (isso encerra o processo no Windows).
- **Licenças:** só incorpore dependências ou referências verificadas em `docs/REFERENCIAS.md`. Não copie código/mídia de repositórios sem arquivo `LICENSE` explícito (como `paullabs/edit-labs-ai`).

## 7. Transparência sobre APIs Externas
- Nunca finja que uma publicação, auditoria do TikTok, App Review da Meta ou download protegido foi concluído se o ambiente não possuir credenciais, aprovação ou acesso real. Declare explicitamente o que foi executado e o que depende de ação externa.
