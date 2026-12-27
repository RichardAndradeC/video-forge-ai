# Fontes Empacotadas (`assets/fonts/`)

Todas as fontes abaixo estão sob licença **SIL Open Font License 1.1 (OFL)** e permitem redistribuição livre em projetos comerciais e não comerciais (incluindo este repositório MIT).

| Arquivo | Família | Uso principal | Licença |
| --- | --- | --- | --- |
| `Bangers-Regular.ttf` | `Bangers` | Capas e onomatopeias do modo `comic_story_2d` | [`licenses/OFL-Bangers.txt`](licenses/OFL-Bangers.txt) |
| `Anton-Regular.ttf` | `Anton` | Selos/badges de destaque no modo `comic_story_2d` | [`licenses/OFL-Anton.txt`](licenses/OFL-Anton.txt) |
| `Inter[opsz,wght].ttf` | `Inter` | Legendas karaokê `.ass` e corpo editorial | [`licenses/OFL-Inter.txt`](licenses/OFL-Inter.txt) |
| `Oswald[wght].ttf` | `Oswald` | Títulos documentais e mapas (`scene_map_base.html`) | [`licenses/OFL-Oswald.txt`](licenses/OFL-Oswald.txt) |

Os scripts `ass_captions.py`, `build_comic_cover.py` e `render_comic_reel.py` passam automaticamente `:fontsdir='.../assets/fonts'` para o filtro `ass=` do FFmpeg (`libass`) via `common.build_ass_filter()`, garantindo tipografia idêntica no Windows, macOS e Linux.
