# Guia de Categorias Sonoras e SFX

Todos os efeitos abaixo são sintetizados localmente por `scripts/build_audio.py` (livres de royalties e livres de restrição de licença).

| Categoria | Duração típica | Faixa de ganho pré-loudnorm | Uso recomendado |
| --- | --- | --- | --- |
| `paper_land` | `0.24 s` | `-22.0` a `-24.0 dB` | Entrada de recorte de foto, card ou mapa |
| `marker` | `0.28 s` | `-22.5` a `-25.0 dB` | Marca-texto riscando palavra-chave na tela |
| `whoosh` | `0.55 s` | `-23.5` a `-26.0 dB` | Transição rápida de cena ou zoom curto |
| `whoosh_long` | `1.15 s` | `-23.0` a `-25.0 dB` | Afastamento de câmera/mapa ou virada de capítulo |
| `sub_hit` | `0.65 s` | `-20.0` a `-22.0 dB` | Revelação de número grande, clímax ou impacto dramático |
| `horn_distant` | `1.60 s` | `-24.0` a `-26.5 dB` | Atmosfera marítima/industrial de tensão |
| `chalk` | `0.22 s` | `-25.0` a `-27.0 dB` | Traço à mão, swap flash sutil de imagem |
| `click` | `0.045 s` | `-25.0` a `-27.5 dB` | Tick de relógio, entrada de número ou etiqueta |

**Referência de mixagem:**
- Voz: RMS pré-loudnorm em torno de `-19 dBFS` (passa-banda `75 Hz – 11.5 kHz`).
- Cama sonora (`bed`): RMS ~`-37.5 dBFS` com *ducking* automático de `-6.5 dB` durante a fala.
- Master final: `loudnorm=I=-14:TP=-1.0:LRA=9` em `48 kHz` estéreo.
