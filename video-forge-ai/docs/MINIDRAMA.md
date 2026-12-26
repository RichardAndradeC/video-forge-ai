# Guia de Minidramas Realistas ("Novelinhas") — `docs/MINIDRAMA.md`

## 1. Estrutura Narrativa Condensada (35–90 s ou série)
1. **Gancho (0–3 s):** comece no meio de uma tensão concreta (nunca em apresentação lenta).
2. **Conflito claro:** o que o protagonista quer vs. o que impede agora.
3. **Escalada:** cada fala aumenta o risco emocional ou revela informação nova.
4. **Reviravolta / Clímax:** decisão inesperada, descoberta ou inversão de poder.
5. **Gancho final (cliffhanger):** pergunta dramática, telefone tocando, porta abrindo.

## 2. Diálogos Naturais em Português
- Prefira frases curtas com pausas (`pause_after_sec`), interrupções e **subtexto** (o que o personagem *não* diz).
- Defina um `voice_profile` fixo para cada personagem em `character_bible.json` (tom, cadência, sotaque e voz TTS de referência).

## 3. Bíblia de Continuidade
Mantenha imutáveis ao longo de toda a história: aparência física, idade, figurino, acessórios recorrentes, cenário, temperatura de cor/iluminação, lente (ex.: 35mm f/2.0) e `room_tone`.

## 4. Encadeamento por Último Frame (Scene Chaining)
- Use `scripts/extract_last_frame.py` ao fim de cada cena contínua:
  - Extrai amostras dos últimos `1.5 s` via FFmpeg.
  - Calcula nitidez pela variância do Laplaciano (NumPy puro) e detecta frames pretos/fade.
  - Se o último frame estiver borrado ou escuro, escolhe o frame válido mais próximo do fim e registra `fallback_used: true` no JSON.
- Declare explicitamente no `scene_plan.json` e no `minidrama_script.json`:
  - `chain_last_frame` — continuidade direta de plano/ação.
  - `intentional_cut_angle` — mudança deliberada de câmera / contraplano.
  - `intentional_cut_time` — salto temporal.

## 5. Design Sonoro Cinematográfico
- Mantenha `room_tone` contínuo sob todo o diálogo (evita "buracos" digitais).
- Use `silence` (0,5–0,8 s) antes de revelações grandes para multiplicar o impacto do `sub_hit`/`impact`.
- Aplique cortes em **J-cut** (áudio da próxima cena entra antes) e **L-cut** (áudio da cena anterior continua sobre a reação).
- Masterize para `-14 LUFS` (`TP <= -1.0 dBFS`) com ducking automático na trilha.
