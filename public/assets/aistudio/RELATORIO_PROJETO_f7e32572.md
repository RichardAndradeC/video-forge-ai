# Relatório Técnico do Projeto — Short Documental "O Atalho de 193 km (Canal de Suez)"

Documento completo de engenharia, decisões de design, fontes, dependências, bugs corrigidos e inventário de arquivos para futura publicação no GitHub.

---

## 1. Resumo Executivo

- **Objetivo:** analisar o tutorial do YouTube **[Como Recriar QUALQUER Short Viral com IA (100% Grátis)](https://www.youtube.com/watch?v=Ei2Lf3fP_6I)** (canal LABS) e produzir um Short vertical completo seguindo exatamente o método ensinado — **sem usar DeepSeek nem OpenCode** (toda a pesquisa, roteiro, síntese de voz, preparo de mídia, design, mixagem e renderização foram executados diretamente neste ambiente).
- **Tema escolhido (original, sem copiar o exemplo do vídeo):** **Canal de Suez** — *"O Atalho de 193 Quilômetros"* (o tutorial usa o Canal do Panamá como exemplo; foi escolhida uma história real distinta com a mesma estrutura narrativa e o mesmo formato de *mapa de caminho*).
- **Produto final:** [`suez-short/canal_de_suez_short.mp4`](suez-short/canal_de_suez_short.mp4)
  - Resolução: `1080×1920` (9:16), `SAR 1:1`, `DAR 9:16`
  - Taxa de quadros: `30 fps` (recortes, etiquetas, fita crepe e grão quantizados em **`14 fps`** para estética *stop-motion*)
  - Duração: `37,80 s` (`1.134 frames`)
  - Tamanho final: `28.064.693 bytes` (`28,06 MB`)
  - Vídeo: `H.264 (High)`, `yuv420p` (`tv`, `bt709`), `5.741 kb/s`, `+faststart`
  - Áudio: `AAC (LC)`, `48.000 Hz`, estéreo, `193 kb/s`, `I ≈ -14,2 LUFS`, `TP = -1,0 dBFS`

---

## 2. Análise do Vídeo de Referência

| Campo | Valor observado |
| --- | --- |
| Título | *Como Recriar QUALQUER Short Viral com IA (100% Grátis)* |
| Canal | LABS (`@canal-labs`) |
| URL | `https://www.youtube.com/watch?v=Ei2Lf3fP_6I` |
| Duração | `11:39` |
| Data de publicação | `25/12/2026` |
| Skill citada | `https://github.com/paullabs/edit-labs-ai` |
| Curva de movimento citada | `https://cubic-bezier.com/#.82,0,.3,1` (`cubic-bezier(0.82, 0, 0.3, 1)`) |
| Ferramentas citadas | OpenCode, DeepSeek V4.1 Flash (free), `yt-dlp`, `edge-tts`, Voicebox, NASA Earth Observatory, Internet Archive (`archive.org`), MapLibre GL JS |

### Princípios extraídos e aplicados
1. **Estrutura viral do roteiro (até ~90 palavras):** contradição inicial → questionamento no meio → desenvolvimento breve com fatos reais → pergunta final.
2. **Áudio primeiro:** gerar a narração *antes* da edição para alinhar movimentos de câmera, cortes, marca-texto e SFX exatamente às palavras faladas.
3. **Mídia real em vez de gerador de imagem de IA:** satélite da NASA Earth Observatory / ISS + fotos e mapas históricos de domínio público ou Creative Commons (via Wikimedia Commons / Internet Archive).
4. **Os 5 detalhes de documentário:**
   1. Estilo colagem com textura de **papel amassado**
   2. Fotos reais em **P&B/sépia com borda branca recortada irregularmente** (estilo tesoura)
   3. **Marca-texto** riscando palavras-chave em tempo real
   4. Cadência **~14 fps** nos elementos de papel/colagem dentro de um vídeo fluido de 24–30 fps
   5. **Efeitos sonoros (SFX)** pontuando ações sem cobrir a voz
5. **Suavização de movimento:** curva `cubic-bezier(0.82, 0, 0.3, 1)`.

### Documentos de referência consultados da skill `edit-labs-ai`
Baixados apenas para leitura de design/estética (nenhum script da skill foi executado) em `_refs/`:
- `explicador-vox__SKILL.md`
- `motion-vox__referencias__identidade.md` (paleta, sombras por material, zonas seguras `96px` lateral / `260px` inferior, mínimo de 1s legível)
- `motion-vox__referencias__legenda.md` (legenda centrada, corte seco, acento raro)
- `motion-vox__referencias__boil.md` (tremor/re-desenho sutil por passo, fundo fixo)
- `motion-vox__referencias__fotos-reais.md` (foto de época = sépia; atual = dessaturação leve; atribuições obrigatórias)
- `motion-vox__referencias__som-local.md` (SFX 15–19 dB abaixo da voz, `amix` sem reduzir fala, registrar `SFX_MAP.json`)
- `motion-vox__referencias__transicoes.md` (`flash` suave de desfoco/luz em trocas internas)

---

## 3. Arquitetura do Pipeline

```mermaid
flowchart TD
    A["1. Análise do vídeo de referência + docs edit-labs-ai"] --> B["2. Roteiro factual (88 palavras) + verificação de dados"]
    B --> C["3. Narração edge-tts (pt-BR-AntonioNeural) + WordBoundary"]
    C --> D["audio/voz.wav + audio/palavras.json"]
    A --> E["4. Download de fotos reais (NASA / ISS / Wikimedia 1869)"]
    E --> F["5. Assets procedurais (papel, grão, fita, cutouts P&B/sépia)"]
    D --> G["6. Síntese de SFX + cama sonora + loudnorm (-14 LUFS)"]
    G --> H["audio/mix_final.wav"]
    F --> I["7. scene.html (MapLibre GL JS + SVG + HTML/CSS 14/30 fps)"]
    D --> I
    I --> J["render_short.py --preview (9 keyframes -> revisão visual)"]
    J --> K["render_short.py --full (1.134 frames via pipe MJPEG -> FFmpeg)"]
    H --> K
    K --> L["8. Re-encode BT.709 yuv420p + extração de 6 frames de auditoria"]
    L --> M["canal_de_suez_short.mp4 (28,06 MB)"]
```

---

## 4. Ambiente e Dependências

- **SO / Shell:** Windows 10/11, PowerShell 5.1
- **Runtimes instalados na máquina:**
  - `Python 3.15.0` (`C:\Python315\python.exe`)
  - `Node.js v24.22.0` (`C:\Program Files\nodejs\node.exe`) — não utilizado diretamente no render final, apenas verificado
  - `Microsoft Edge` (`C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe`) — usado como browser headless pelo Playwright com WebGL via SwiftShader (`--use-gl=angle --use-angle=swiftshader-webgl --enable-webgl --ignore-gpu-blocklist --enable-unsafe-swiftshader`)
- **Pacotes Python instalados (`pip`):**
  - `edge-tts==7.4.2`
  - `pillow==13.0.0`
  - `numpy==2.5.5`
  - `imageio-ffmpeg==0.8.2` (embute `ffmpeg 9.0.2-essentials_build-www.gyan.dev`)
  - `playwright==1.66.1`
- **Bibliotecas e fontes carregadas via CDN no `scene.html`:**
  - `MapLibre GL JS v4.7.1` (`unpkg.com`)
  - Google Fonts: `Oswald` (500/600/700), `Playfair Display` (700/800, italic 700), `Inter` (500/700/800/900), `IBM Plex Mono` (500/700)
  - Tiles de satélite: **Esri World Imagery** (`server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}`)
  - Tiles vetoriais de fronteiras terrestres: **OpenFreeMap** (`https://tiles.openfreemap.org/planet`)

> **Nota para reprodutibilidade no GitHub:** os scripts de geração de `assets/` e `audio/` foram executados inline via PowerShell (`@' ... '@ | python -`) e **não** estão salvos como `.py` separados na pasta ainda. Veja a seção **11** para a lista recomendada de arquivos a extrair.

---

## 5. Roteiro, Dados Verificados e Narração

### Dados factuais verificados
- **Comprimento do Canal de Suez:** ~193 km (120 milhas)
- **Participação no comércio marítimo global:** ~12% (e ~30% do tráfego de contêineres)
- **Encurtamento típico Europa–Ásia vs. Cabo da Boa Esperança:** ~7.000 km (ex.: Londres–Mumbai cai de ~22.800 km para ~13.300 km)
- **Inauguração:** 17 de novembro de 1869, Egito
- **Bloqueio do *Ever Given*:** 23–29 de março de 2021 (**6 dias**), quase **400 embarcações** aguardando, cerca de US$ 9,6 bilhões/dia retidos

### Texto narrado (`suez-short/roteiro.md`)
> África e Ásia são coladas por terra, mas navios cruzam o deserto entre elas.
> Como um corte de 193 quilômetros virou o gargalo mais perigoso do planeta?
> Em 1869, abriram o Canal de Suez, no Egito. Ele encurtou em cerca de 7.000 quilômetros a rota da Europa até a Ásia, evitando contornar toda a África.
> Por ali passa 12% do comércio marítimo mundial.
> Em 2021, um único navio encalhou e bloqueou quase 400 embarcações por seis dias.
> Se um erro trava o mundo, por que ainda dependemos dele?

- **Contagem real no `palavras.json`:** `88` palavras separadas por espaço; **`83` eventos `WordBoundary`** (o `edge-tts` agrupa expressões numéricas como `"193 quilômetros"`, `"Em 1869"`, `"7.000 quilômetros"`, `"Em 2021"` e `"400 embarcações"`). *(Nota: o cabeçalho de `roteiro.md` menciona "87 palavras", mas a contagem exata de tokens separados por espaço é 88.)*
- **Configuração TTS:**
  - Voz: `pt-BR-AntonioNeural` (única masculina `pt-BR` listada pelo `edge-tts`, junto à feminina `pt-BR-FranciscaNeural`)
  - Parâmetros: `rate="+6%"`, `pitch="-2Hz"`, `boundary="WordBoundary"`
  - Duração da fala: `0,10 s → 35,83 s` (`voz.mp3` / `voz.wav`: `36,65 s` a `48 kHz` mono `pcm_s16le`)
  - Cauda silenciosa/musical: `~1,15 s` até `37,80 s`

---

## 6. Mídia Real Baixada e Licenças

| Arquivo em `suez-short/fotos/` | Origem | Licença | Tamanho | Uso no vídeo |
| --- | --- | --- | --- | --- |
| `suez_traffic_landsat.jpg` | NASA Earth Observatory (Lauren Dauphin & Joshua Stevens, Landsat 8 / USGS, 27/03/2021) | Domínio Público | `4.069.128 B` | **Usada** (`cut_landsat.png`, Cena 6) |
| `ever_given_iss.jpg` | NASA JSC ISS Image Library (27/03/2021) | Domínio Público | `580.178 B` | **Usada** (`cut_ever_given.png`, Cena 6) |
| `suez_1869_portsaid.jpg` | Inauguração em Port Said (17/11/1869, autor desconhecido) | Domínio Público | `243.685 B` | **Usada** (`cut_1869_bw.png`, Cena 3) |
| `suez_carte_1869.jpg` | *Compagnie universelle du Canal maritime de Suez — Carte de l'isthme* (1869, Voisin / Schièble / Andriveau-Goujon) | Domínio Público | `1.558.408 B` | **Usada** (`cut_carte_1869.png`, Cena 3) |
| `suez_ship_desert.jpg` | *Aah-Yeah* (11/11/2009, Wikimedia Commons) | **CC BY 2.0** | `799.407 B` | **Usada** (`cut_ship_bw.png`, Cena 1) |
| `suez_1869_engraving.jpg` | Pintura/gravura da inauguração (1869) | Domínio Público | `128.905 B` | Reserva (`cut_engraving.png` gerada, não colocada na timeline) |
| `suez_1869_inaug_photo.jpg` | Medalha comemorativa de 1869 | CC0 | `5.441.371 B` | Reserva (não usada) |
| `ever_given_stuck.jpg` | Ever Given (24/03/2021) | CC BY 2.0 | `2.472.808 B` | Descartada (menos nítida que `ever_given_iss.jpg`) |
| `suez_nasa_2016.jpg` | NASA Earth Observatory (expansão 2014–2016) | Domínio Público | `116.389 B` | Reserva (tem texto em inglês embutido) |
| `suez_viirs_night.jpg` | NASA VIIRS (luzes noturnas 2021) | Domínio Público | `82.054 B` | Reserva (tem texto em inglês embutido) |

> **Atenção para o GitHub:** a imagem `suez_ship_desert.jpg` é **CC BY 2.0** — mantenha o crédito ao autor (*Aah-Yeah*) e a indicação das modificações (recorte + conversão para P&B) em `ATRIBUICOES.md` e no `README.md`.

---

## 7. Design Visual, Coreografia e `scene.html`

### Paleta editorial
- Papel claro: `#F4F0E8` / `#EAE5D8`
- Tinta / carvão: `#29292B`
- Amarelo marca-texto (acento primário): `#E5D64B`
- Vermelho alerta/crise (acento de tensão): `#C94850`
- Zona segura aplicada: margens laterais `96px`, progresso em `y=96px`, legendas centradas em `y=1345px`, créditos em `y=1618px` (tudo acima de `y=1660px`).

### Assets procedurais gerados em `suez-short/assets/`
- `paper_texture.png` (`1080×1920`, `3,16 MB`): ruído multi-oitava fBM + 5 dobras principais de mapa dobrado + 38 vincos curtos suaves + 1.800 fibras finas de algodão + micro-grão (`mix-blend-mode: multiply`).
- `grain_0.jpg`, `grain_1.jpg`, `grain_2.jpg` (`~451 KB` cada): 3 sementes de grão de filme alternadas a **`14 fps`** (`mix-blend-mode: soft-light`, opacidade `0.16`).
- `tape.png`, `tape2.png`: tiras semitransparentes de fita crepe bege com pontas rasgadas.
- 6 recortes em `PNG` com borda branca irregular tipo tesoura (`#F4F0E8`, `border=16–20px`, `jag=5.0–5.5px`, ruído de papel na borda e fio de tinta interno): `cut_ship_bw.png` (`bw`), `cut_1869_bw.png` (`sepia`), `cut_carte_1869.png` (`vintage_map`), `cut_ever_given.png` (`sat`), `cut_landsat.png` (`sat`), `cut_engraving.png` (`sepia`).

### Timeline de cenas e câmera (`cubic-bezier(0.82, 0, 0.3, 1)`)

| Cena | Janela (s) | Câmera (`lng, lat, zoom, pitch, bearing`) | Elementos principais | Palavra(s) com marca-texto |
| --- | --- | --- | --- | --- |
| 1. Contradição | `0.00 – 4.70` | `[32.35, 30.82, z5.50→6.18]` | Título de abertura, rótulos `ÁFRICA` / `ÁSIA`, risco amarelo no canal, recorte P&B `cut_ship_bw.png` | `deserto` (amarelo) |
| 2. Questionamento | `4.70 – 10.10` | `[32.42, 30.58, z8.10→8.42, p18]` | Traço amarelo completo de Port Said a Suez, card `193 KM`, anel vermelho desenhado à mão no gargalo | `193 km` (amarelo), `gargalo` (vermelho) |
| 3. História (1869) | `10.10 – 15.10` | `[32.34, 30.92, z7.30→7.55]` | Grading sépia + papel reforçado (`0.50`), card `1869`, `cut_carte_1869.png` + `cut_1869_bw.png` | `1869,` (amarelo) |
| 4. Comparação de rotas | `15.10 – 21.85` | `[27.50, 6.00, z2.28→2.34]` | Londres→Mumbai via **Suez** (amarelo sólido, `~13.300 km`) vs **Cabo da Boa Esperança** (vermelho tracejado, `~22.800 km`), card `−7.000+ KM`, ícones de navio animados | `7.000 km` (amarelo) |
| 5. Escala global | `21.85 – 25.95` | `[32.44, 30.56, z7.55→7.82, p14]` | Comboio contínuo de 14 navios atravessando o canal, card `12%` | `12%` (amarelo) |
| 6. Crise de 2021 | `25.95 – 32.30` | `[32.56, 30.12, z9.15→9.35, p18]` | Grading escuro/carvão, anel vermelho no ponto do encalhe, 12 navios vermelhos retidos, `cut_ever_given.png` (ISS) → *swap flash* → `cut_landsat.png` (Landsat 8), card `6 DIAS TRAVADO` | `2021,` (vermelho), `400 embarcações` (amarelo) |
| 7. Pergunta final | `32.30 – 37.80` | `[30.50, 28.80, z4.25→4.55]` | Arcos tracejados Leste–Oeste, pulso vermelho em Suez, título `POR QUE AINDA DEPENDEMOS DELE?`, hold final | `trava` (vermelho) |

### Detalhes técnicos de renderização (`render_short.py`)
- Servidor HTTP estático local (`ThreadingHTTPServer` em `127.0.0.1:0`) para evitar bloqueio CORS/`file://`.
- **Pré-aquecimento (`window.prewarm()`):** percorre todos os keyframes de câmera e aguarda `map.areTilesLoaded()` + `document.fonts.ready` antes do frame 0, evitando tiles faltando durante o render.
- **Modo `--preview`:** renderizou 9 quadros-chave em ~36–40s.
- **Modo `--full`:** renderizou `1.134` frames determinísticos (`window.renderAt(t)`), capturando JPEG qualidade `92` e enviando por `stdin` (`image2pipe -vcodec mjpeg`) para o FFmpeg. Velocidade média medida: **`~2,02 fps`**, tempo total de render: **`578,4 s` (~9 min 38 s)** (incluindo pré-aquecimento: `10m11s`).
- **Otimização final:** re-encode rápido (~1 min 04 s) convertendo `yuvj420p` (full-range JPEG) para **`yuv420p` (`tv`, `bt709`)** com `-crf 22`, mantendo o áudio copiado (`-c:a copy`), reduzindo o arquivo de **`74,51 MB` → `28,06 MB`**.

---

## 8. Engenharia de Áudio e Mixagem

- **Voz:** `voz.wav` (48 kHz mono) filtrada com passa-banda FFT `75 Hz – 11,5 kHz` e normalizada para RMS ativo `-17 dBFS` antes da soma (RMS global pré-loudnorm: `-19,17 dBFS`).
- **Cama sonora procedural (`bed`):**
  - Pads harmônicos suaves (`40–480 Hz`): `Dm → Bbmaj7 → F → Cmaj7 → Dm` (curiosidade, `0–26 s`), `Am` (tensão, `26–32,6 s`), `D5` aberto (pergunta final, `32,3–37,8 s`).
  - Pulso grave sutil (`~92 BPM`, intervalo `0,652 s`) e *ticks* suaves de relógio (`click2.wav`) durante o bloqueio de 2021 (`26,32–32,0 s`).
  - RMS da cama sonora pré-loudnorm: `-37,50 dBFS` (~18–20 dB abaixo da voz).
- **SFX utilizados:**
  - Reais da skill aberta `edit-labs-ai`: `chalk1.wav`, `chalk2.wav`, `click1.wav`, `click2.wav`, `click3.wav` (em `suez-short/sfx/`).
  - Sintetizados localmente via `numpy` + filtro FFT: `whoosh` (curto/longo), `marker` (feltro riscando papel), `paper_land` (pouso de papel + leve corpo), `sub_hit` (`92 Hz → 44 Hz`), `horn_distant` (buzina de cargueiro grave filtrada em `27,45 s`).
- **25 eventos sincronizados** (ex.: `2.35s` navio pousando, `3.25s` marca-texto `deserto`, `4.88s` zoom, `6.08s` sub-hit `193 km`, `10.65s` mapa `1869`, `15.10s` afastamento Europa–África–Ásia, `23.00s` `12%`, `26.28s` impacto `2021`, `27.45s` buzina distante, `27.95s` foto ISS, `29.55s` foto Landsat, `31.05s` `seis dias`, `33.22s` `trava`).
- **Masterização:** FFmpeg `loudnorm=I=-14:TP=-1.0:LRA=9`, `48 kHz` estéreo (`mix_final.wav`).
  - Pico pré-loudnorm: `-1,59 dBFS`
  - Loudness Range final: `3,2 LU` (`LRA low: -16,6 LUFS`, `LRA high: -13,3 LUFS`)
  - True Peak final: `-1,0 dBFS`
  - Verificação auditiva realizada do início ao fim (`00:00 → 00:38`).

> **Nota técnica importante (inconsistência menor para corrigir no GitHub):** o arquivo `suez-short/audio/sfx_map.json` salvo no disco ainda contém os campos `gain_db` da primeira rodada (`-26.5` a `-32.5 dB`, antes do ajuste que eliminou o `NaN` no `whoosh`), enquanto o `mix_final.wav` efetivamente usado no vídeo aplicou os ganhos revisados (`-20.0` a `-26.5 dBFS` sobre clipes normalizados pelo pico). Ao extrair `build_audio.py` para o GitHub, regenere `sfx_map.json` na mesma execução.

---

## 9. Problemas Encontrados e Correções Aplicadas

| # | Problema | Causa | Correção |
| --- | --- | --- | --- |
| 1 | `run_command` falhou com `no such directory` | Workspace `c:\Users\richa\Desktop\Nova pasta` ainda não existia no disco | Criado `README.md` via `write_file` (que gera diretórios pais automaticamente) |
| 2 | Bug silencioso `NaN` em `mix_pre.wav` | `np.sin(np.pi * t) ** 1.7` com `sin(π) ≈ -8.7e-8` negativo em `float32` | Adicionado `np.maximum(0.0, np.sin(np.pi * t))` e `assert np.isfinite(...)` antes de gravar o WAV |
| 3 | Textura de papel parecia azulejo/pedra | Células Voronoi muito geométricas | Substituída por fBM multi-oitava + dobras de mapa dobrado + vincos suaves + fibras de algodão |
| 4 | Rótulos árabes invertidos e inglês no mapa base | Estilo padrão `openfreemap positron` inclui labels nativos RTL sem plugin | Removidos todos os labels nativos; adicionados rótulos editoriais próprios em português ancorados por `map.project([lng, lat])` |
| 5 | Tracejados poluídos no Mediterrâneo e Egeu | Filtro `['==', 'admin_level', 2]` incluía fronteiras marítimas | Atualizado para `['all', ['==', 'admin_level', 2], ['!=', 'maritime', 1]]` |
| 6 | Tile escuro/serrilhado no Golfo de Suez (Cena 6) | Limite de resolução do Esri World Imagery em água rasa no zoom `10.5` | Zoom reduzido para `9.15–9.35` centrado em `[32.56, 30.12]` |
| 7 | Sobreposição de tags (`CARTA ORIGINAL` e `~400 NAVIOS`) | Posição de `cut-portsaid` e `#card-6dias` cobrindo os rótulos | Reposicionados recortes, encurtado para `CARTA · 1869` à esquerda, `cut-landsat` reduzido para `585px` e `#card-6dias` descido para `top: 1150px` |
| 8 | Acento `Ô` apertado no título de abertura | `line-height: 0.98` em `Oswald` uppercase | Aumentado para `1.12` (abertura) e `1.14` (fecho) |
| 9 | Letra `O` de `EGITO` vazando na borda esquerda (Cena 3) e `EUROPA` perto do título final (Cena 7) | Projeção nas extremidades do quadro | Rótulos redundantes removidos das cenas 3 e 7 |
| 10 | Legendas de 3 linhas tocando `#credits` + omissão literal de `"marítimo"`/`"embarcações"` | Blocos longos demais e texto resumido | Divididos em blocos de até 2 linhas, texto 100% literal à narração, `#caption-box` em `top: 1345px` (`58px`) e `#credits` em `top: 1618px` |
| 11 | Erro 404 no console do Playwright | Requisição automática de `/favicon.ico` | Adicionado `<link rel="icon" href="data:,"/>` |
| 12 | `yuvj420p` (full-range JPEG) e arquivo de `74,51 MB` | Saída direta do `image2pipe -vcodec mjpeg` com `CRF 18` e grão animado | Re-encode final para `yuv420p` (`tv`, `bt709`, `-crf 22`, `+faststart`), resultando em `28,06 MB` |

---

## 10. Inventário Completo de Arquivos no Workspace

```text
c:\Users\richa\Desktop\Nova pasta\
├── README.md                                  (27 B) — placeholder inicial
├── RELATORIO_PROJETO.md                       (este arquivo)
├── _refs\                                     (7 arquivos de referência da skill edit-labs-ai)
│   ├── explicador-vox__SKILL.md               (12.539 B)
│   ├── motion-vox__referencias__boil.md       (3.317 B)
│   ├── motion-vox__referencias__fotos-reais.md (4.290 B)
│   ├── motion-vox__referencias__identidade.md (7.411 B)
│   ├── motion-vox__referencias__legenda.md    (4.792 B)
│   ├── motion-vox__referencias__som-local.md  (5.961 B)
│   └── motion-vox__referencias__transicoes.md (7.455 B)
└── suez-short\
    ├── canal_de_suez_short.mp4                (28.064.693 B) — VÍDEO FINAL
    ├── scene.html                             (42.307 B) — composição MapLibre + SVG + legendas
    ├── render_short.py                        (4.745 B) — renderizador Playwright -> FFmpeg
    ├── roteiro.md                             (790 B) — roteiro narrado
    ├── ATRIBUICOES.md                         (2.024 B) — licenças e créditos
    ├── assets\                                (12 arquivos: papel, grão, fitas e 6 cutouts)
    │   ├── paper_texture.png                  (3.165.230 B)
    │   ├── grain_0.jpg / grain_1.jpg / grain_2.jpg (~451 KB cada)
    │   ├── tape.png (12.614 B), tape2.png (9.119 B)
    │   ├── cut_1869_bw.png                    (788.619 B)
    │   ├── cut_carte_1869.png                 (1.112.573 B)
    │   ├── cut_engraving.png                  (561.358 B)
    │   ├── cut_ever_given.png                 (918.926 B)
    │   ├── cut_landsat.png                    (923.639 B)
    │   └── cut_ship_bw.png                    (308.745 B)
    ├── audio\                                 (6 arquivos: voz, timestamps, mix e sfx_map)
    │   ├── voz.mp3 (219.888 B), voz.wav (3.518.286 B)
    │   ├── palavras.json                      (9.425 B)
    │   ├── mix_pre.wav (7.257.640 B), mix_final.wav (7.257.674 B)
    │   └── sfx_map.json                       (2.758 B)
    ├── fotos\                                 (10 fotos/mapas reais baixados)
    ├── sfx\                                   (chalk1-3.wav, click1-4.wav)
    └── frames\                                (2 testes, 9 prévias e 6 frames finais do MP4)
```

---

## 11. Checklist para Publicar no GitHub

Quando for transformar este experimento em um repositório reutilizável:

1. **Extrair os scripts inline em arquivos versionados:**
   - `scripts/generate_voice.py` (gera `voz.mp3`, `voz.wav` e `palavras.json` via `edge-tts`)
   - `scripts/build_assets.py` (gera `paper_texture.png`, `grain_*.jpg`, `tape*.png` e recortes `cut_*.png`)
   - `scripts/build_audio.py` (sintetiza SFX, cama sonora, mixa com `voz.wav`, gera `mix_final.wav` e `sfx_map.json` atualizado)
   - `scripts/optimize_mp4.py` (re-encode final BT.709 `yuv420p` + extração de frames de QA)
2. **Criar arquivos padrão do repositório:**
   - `requirements.txt` com:
     ```text
     edge-tts==7.4.2
     pillow==13.0.0
     numpy==2.5.5
     imageio-ffmpeg==0.8.2
     playwright==1.66.1
     ```
   - `.gitignore` ignorando arquivos pesados/intermediários (`*.mp4`, `audio/mix_pre.wav`, `audio/voz.wav`, `frames/`, `_refs/`, `__pycache__/`, `.env`).
   - `LICENSE` (ex.: MIT para o seu código, deixando claro que imagens de terceiros seguem `ATRIBUICOES.md`, especialmente **CC BY 2.0** em `suez_ship_desert.jpg`, e os SFX `chalk`/`click` vêm de `paullabs/edit-labs-ai`).
   - **Substituir caminhos absolutos (`c:\Users\richa\...`) por `pathlib.Path(__file__).resolve().parent`** em `render_short.py` e nos demais scripts para rodar em qualquer máquina/SO.
   - **Parametrizar `scene.html` via `project.json`** (coordenadas, keyframes de câmera, legendas, fotos, labels e cores) para criar novos Shorts só trocando o JSON + roteiro.
3. **Opcional (melhoria de qualidade/velocidade):**
   - Corrigir a contagem de palavras em `roteiro.md` (`87` → `88`).
   - Trocar `image2pipe -vcodec mjpeg` por captura PNG ou aplicar `-vf scale=in_range=pc:out_range=tv,format=yuv420p` + tags BT.709 **diretamente** na primeira passada do FFmpeg para eliminar o re-encode separado.
   - Testar GPU real (sem SwiftShader) ou `deviceScaleFactor` + paralelização por segmentos para reduzir o render de ~9,5 min para ~1–2 min.
