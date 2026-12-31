# Three.js Vendorizado (Build 3D)

- Versão: `three@0.188.0`
- Licença: MIT ([`LICENSE`](LICENSE))
- Uso: renderização offline zero-CDN em `templates/scene_build3d_base.html` via `scripts/render_build3d.py`.
- Arquivos incluídos: `three.module.js` e `three.core.js` (em `three@0.188.0` não há `.min.js` separado; `three.module.js` importa `./three.core.js`).
