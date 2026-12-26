---
name: minidrama-director
description: Planeja e escreve minidramas realistas ("novelinhas") com arco dramático condensado, diálogos naturais, bíblia de continuidade e direção corporal/cinematográfica.
license: MIT
---

# Skill: `minidrama-director` (Módulo C)

## Objetivo
Criar episódios curtos ou séries com realismo dramático, coerência visual/vocal e continuidade explícita entre planos.

## Fluxo Obrigatório
1. **Bíblia de Continuidade:** crie um JSON válido contra `schemas/character_bible.schema.json` (veja `templates/character_bible_exemplo.json`) fixando aparência, idade, figurino, voz, personalidade, cenários, iluminação, lente e `room_tone`.
2. **Roteiro Dramático:** crie um JSON válido contra `schemas/minidrama_script.schema.json` (veja `templates/minidrama_exemplo.json`) com:
   - Gancho imediato (0–3 s)
   - Conflito claro
   - Escalada emocional
   - Reviravolta/clímax
   - Gancho final (cliffhanger)
3. **Diálogos Naturais:** falas coloquiais em português natural com pausas, interrupções e subtexto. Evite soar literal/traduzido ou robótico.
4. **Direção Corporal e Câmera:** em cada cena descreva postura, gestos, microexpressões, deslocamento (*blocking*), contato visual e movimento de câmera compatíveis com a emoção.
5. **Continuidade Explícita:** declare `continuity_mode` em toda cena (`opening`, `chain_last_frame`, `intentional_cut_angle` ou `intentional_cut_time`).
6. **Portão 2 e 3:** aprove bíblia e roteiro antes de gerar vozes/imagens; exiba **prévia de custo** se usar qualquer gerador pago de vídeo/imagem.
