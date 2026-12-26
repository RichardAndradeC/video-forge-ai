# ATRIBUICOES.md — Licenças e Créditos de Terceiros

O código original de `video-forge-ai` é distribuído sob a licença **MIT** ([`LICENSE`](LICENSE)).  
Recursos externos (fotos, mapas, vídeos, fontes e projetos de referência) seguem suas respectivas licenças:

## 1. Projeto de Referência Conceitual
- **`paullabs/edit-labs-ai`** (`https://github.com/paullabs/edit-labs-ai`, inspecionado em `v2.2.0`)
  - **Status de licença verificado:** sem arquivo `LICENSE` explícito no repositório na data da auditoria (`2026-12-26`).
  - **Política adotada:** nenhum trecho de código, documento ou arquivo de áudio/imagem desse repositório foi copiado para `video-forge-ai`. A estrutura de plugin, os estilos e os fluxos aqui presentes são implementações originais (*clean-room*).

## 2. Mídias de Exemplo Citadas no Caso Canal de Suez (não versionadas em binário neste repo)
Caso você baixe e reutilize as imagens originais citadas em `templates/project_suez.json` / `RELATORIO_PROJETO`:

| Arquivo de exemplo | Origem | Licença | Crédito / Modificação obrigatória |
| --- | --- | --- | --- |
| `suez_traffic_landsat.jpg` | NASA Earth Observatory / USGS Landsat 8 (Lauren Dauphin & Joshua Stevens, 27/03/2021) | Domínio Público | Crédito recomendado: NASA Earth Observatory / USGS |
| `ever_given_iss.jpg` | NASA JSC ISS Image Library (27/03/2021) | Domínio Público | Crédito recomendado: NASA / ISS |
| `suez_1869_portsaid.jpg` | Inauguração em Port Said (17/11/1869) | Domínio Público | Acervo histórico público |
| `suez_carte_1869.jpg` | *Carte de l'isthme* (1869, Voisin / Schièble / Andriveau-Goujon) | Domínio Público | Acervo cartográfico histórico |
| `suez_ship_desert.jpg` | **Aah-Yeah** (11/11/2009, Wikimedia Commons) | **CC BY 2.0** | **Obrigatório:** creditar *Aah-Yeah (CC BY 2.0)* e indicar modificações (recorte + conversão para P&B) |

## 3. Mapas e Fontes (quando usado `render_map_short.py`)
- **MapLibre GL JS** (`maplibre/maplibre-gl-js`) — BSD-3-Clause
- **Tiles de satélite (Esri World Imagery)** — respeitar os termos e atribuição Esri / Maxar / Earthstar Geographics no vídeo quando exibidos.
- **OpenFreeMap** — dados OpenStreetMap (`© OpenStreetMap contributors`, ODbL).
- **Google Fonts** (`Oswald`, `Playfair Display`, `Inter`, `IBM Plex Mono`) — SIL Open Font License (OFL).

## 4. Efeitos Sonoros (SFX)
Todos os SFX gerados por `scripts/build_audio.py` são **sintetizados localmente via NumPy/FFT** e livres para uso comercial e não comercial. Se você adicionar pacotes externos de foley/música, registre fonte, autor e licença neste arquivo antes de publicar.
