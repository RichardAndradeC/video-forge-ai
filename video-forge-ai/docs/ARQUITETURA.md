# Arquitetura do `video-forge-ai`

O repositório é dividido em **6 módulos independentes (A–F)** conectados por JSON Schemas em `schemas/` e governados por portões de aprovação humana em `REGRAS.md`.

```mermaid
flowchart TD
    A["Módulo A: fetch_reference.py + analyze_reference.py"] --> BP["style_blueprint.json / .md"]
    B["Módulo B: viral-factory (templates + learnings.md)"] --> P2["Portão 2: Roteiro / Diálogo"]
    C["Módulo C: minidrama-director + character_bible.json"] --> P2
    BP --> P2
    P2 --> V["Áudio Primeiro: generate_voice.py"]
    V --> AS["build_assets.py + Mídia Licenciada (Portão 3)"]
    AS --> FC["extract_last_frame.py (Scene Chaining)"]
    AS --> AU["build_audio.py (-14 LUFS + sfx_map.json)"]
    FC --> R["render_map_short.py / assemble_video.py (9:16 ou 16:9)"]
    AU --> R
    R --> P4["Portão 4: Preview + Mix"]
    P4 --> QA["Módulo F: qa-reviewer (Portão 5)"]
    QA --> E1["Módulo E: social_queue.py (local_only / ICS / CSV)"]
    E1 --> P6["Portão 6: Confirmação"]
    P6 --> E2["publish_adapters.py (APIs oficiais opt-in)"]
    E2 --> AN["analytics_loop.py -> analytics/learnings.md"]
    AN -.retroalimenta.-> B
```

## Princípios de Engenharia
- **Áudio primeiro:** tempos de cena, cortes e marca-texto nascem dos timestamps reais de fala (`palavras.json`).
- **Contratos via JSON Schema:** nenhum módulo passa estrutura implícita para outro; todos os artefatos centrais têm validação formal (`schemas/*.schema.json`).
- **Single-pass BT.709:** `render_map_short.py` já aplica `scale=in_range=pc:out_range=tv,format=yuv420p` e tags `bt709` na primeira passada do FFmpeg.
- **Zero segredos e zero caminhos pessoais:** todos os scripts usam `pathlib.Path` e variáveis de ambiente (`.env` ignorado pelo Git).
