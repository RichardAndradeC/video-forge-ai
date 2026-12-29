#!/usr/bin/env python3
"""Presets opt-in de Retenção Dinâmica (Fase 1) para todos os fluxos do video-forge-ai.

Centraliza sem dependências externas:
- Resolução de preset por fluxo (`off` = comportamento atual idêntico; `retencao_dinamica`).
- Lista editável de power words em PT-BR e seletor determinístico (<= 1 por bloco, sem heurística vaga).
- Planejador de SFX automático nos cortes/viradas com prioridade para eventos manuais (raio 0,3 s).
- Expressão segura de hook punch-in (zoom <= 1,07 centrado) e filtro de room tone (-50 dBFS).
"""

from __future__ import annotations

import copy
import re
import unicodedata
from typing import Any

# Lista curta e editável de palavras de alto impacto em português (comparadas sem acento/pontuação).
DEFAULT_POWER_WORDS_PT: tuple[str, ...] = (
    "nunca",
    "jamais",
    "proibido",
    "segredo",
    "sumiu",
    "gratis",
    "morreu",
    "escondido",
    "choque",
    "perigo",
    "absurdo",
    "mentira",
    "verdade",
    "erro",
    "alerta",
    "impossivel",
    "ninguem",
    "vazou",
    "revelado",
    "armadilha",
    "crise",
    "colapso",
    "bilhoes",
    "milhoes",
)

KINETIC_POP_ASS_TAG = r"{\fscx92\fscy92\t(0,90,\fscx103\fscy103)\t(90,160,\fscx100\fscy100)}"

VIRAL_PRESETS: dict[str, dict[str, Any]] = {
    "off": {
        "name": "off",
        "kinetic_captions": False,
        "primary_hex": "#F4F0E8",
        "highlight_hex": "#E5D64B",
        "outline_hex": "#16181C",
        "power_word_hex": "#FF6B6B",
        "power_word_alt_hex": "#7CFC9A",
        "max_power_words_per_block": 0,
        "auto_sfx": False,
        "hook_punch": False,
        "hook_zoom_max": 1.0,
        "hook_duration_sec": 0.0,
        "comic_cover_overlay": False,
        "comic_cover_enter_sec": 0.8,
        "comic_cover_exit_sec": 2.4,
        "room_tone": False,
        "room_tone_dbfs": -50.0,
        "room_tone_fade_sec": 0.3,
        "prosody_rhythm": False,
        "comic_j_cut_sec": 0.0,
    },
    "retencao_dinamica": {
        "name": "retencao_dinamica",
        "kinetic_captions": True,
        "primary_hex": "#FFFFFF",
        "highlight_hex": "#FFE135",
        "outline_hex": "#000000",
        "power_word_hex": "#FF6B6B",
        "power_word_alt_hex": "#7CFC9A",
        "max_power_words_per_block": 1,
        "auto_sfx": True,
        "hook_punch": True,
        "hook_zoom_max": 1.06,
        "hook_duration_sec": 2.2,
        "comic_cover_overlay": True,
        "comic_cover_enter_sec": 0.8,
        "comic_cover_exit_sec": 2.2,
        "room_tone": True,
        "room_tone_dbfs": -50.0,
        "room_tone_fade_sec": 0.3,
        "prosody_rhythm": False,
        "comic_j_cut_sec": 0.0,
    },
    "ritmo_narracao": {
        "name": "ritmo_narracao",
        "kinetic_captions": True,
        "primary_hex": "#FFFFFF",
        "highlight_hex": "#FFE135",
        "outline_hex": "#000000",
        "power_word_hex": "#FF6B6B",
        "power_word_alt_hex": "#7CFC9A",
        "max_power_words_per_block": 1,
        "auto_sfx": True,
        "hook_punch": True,
        "hook_zoom_max": 1.06,
        "hook_duration_sec": 2.2,
        "comic_cover_overlay": True,
        "comic_cover_enter_sec": 0.8,
        "comic_cover_exit_sec": 2.2,
        "room_tone": True,
        "room_tone_dbfs": -50.0,
        "room_tone_fade_sec": 0.3,
        "prosody_rhythm": True,
        "comic_j_cut_sec": 0.30,
    },
}

FLOW_SFX_RULES: dict[str, str] = {
    "generic": "scene_boundaries",
    "doc": "scene_boundaries",
    "comic": "scene_boundaries",
    "minidrama": "location_change_only",
    "podcast": "none",
}


def resolve_viral_preset(preset_name: str | None = "off", *, flow: str = "generic") -> dict[str, Any]:
    """Valida e retorna uma cópia configurada do preset para o fluxo solicitado."""
    key = (preset_name or "off").strip().lower()
    if key not in VIRAL_PRESETS:
        valid = ", ".join(sorted(VIRAL_PRESETS))
        raise ValueError(f"Preset viral inválido: {preset_name!r}. Opções válidas: {valid}.")
    cfg = copy.deepcopy(VIRAL_PRESETS[key])
    cfg["flow"] = flow
    cfg["sfx_rule"] = "none" if key == "off" else FLOW_SFX_RULES.get(flow, "scene_boundaries")
    return cfg


def _strip_accents_and_punct(token: str) -> str:
    nfkd = unicodedata.normalize("NFKD", token or "")
    ascii_str = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"^[^\w]+|[^\w]+$", "", ascii_str).lower()


def select_power_word_index(
    tokens: list[str],
    *,
    power_words: tuple[str, ...] | list[str] | set[str] | None = None,
) -> int | None:
    """Seleciona no máximo 1 índice de power word por bloco sem heurística subjetiva.

    Prioridade determinística:
    1. Palavra em CAIXA ALTA no roteiro (>= 2 letras alfabéticas).
    2. Número explícito (regex `\\d`).
    3. Correspondência exata na lista curta editável (`DEFAULT_POWER_WORDS_PT`).
    """
    if not tokens:
        return None
    normalized_set = {
        _strip_accents_and_punct(str(w))
        for w in (DEFAULT_POWER_WORDS_PT if power_words is None else power_words)
        if str(w).strip()
    }

    # 1) CAIXA ALTA explícita no roteiro
    for idx, raw in enumerate(tokens):
        alpha = "".join(ch for ch in str(raw) if ch.isalpha())
        if len(alpha) >= 2 and alpha.isupper():
            return idx

    # 2) Número (\d)
    for idx, raw in enumerate(tokens):
        if re.search(r"\d", str(raw)):
            return idx

    # 3) Lista explícita editável PT
    if normalized_set:
        for idx, raw in enumerate(tokens):
            norm = _strip_accents_and_punct(str(raw))
            if norm and norm in normalized_set:
                return idx

    return None


def sync_scene_durations_from_words(
    scenes: list[dict[str, Any]],
    words: list[dict[str, Any]],
    *,
    tail_pad_sec: float = 0.45,
    j_cut_sec: float = 0.0,
    min_scene_dur_sec: float = 0.8,
) -> list[dict[str, Any]]:
    """Ajusta `duration_sec` de cada cena a partir dos timestamps reais de `palavras.json`.

    Mesma lógica compartilhada entre `render_comic_reel.py` e `build_audio.py` para manter
    áudio/SFX e cortes visuais 100% alinhados.

    Quando `j_cut_sec > 0` (clamped em `0.0–0.40 s`, apenas fluxo comic/narração contínua):
    atrasa o corte visual da cena `i` para `next_start + j_cut_sec` sem alterar áudio mestre,
    legenda nem duração total do episódio. O limite duro é a duração útil da cena seguinte
    (`>= min_scene_dur_sec`, padrão `0.8 s`) e um teto de extensão da cena atual (`+0.80 s`
    sobre o corte base) para nunca esticar uma cena em pausa não tratada.
    """
    if not scenes or not words:
        return scenes
    counts = [max(1, len(str(sc.get("narration", "")).split())) for sc in scenes]
    total_tokens = sum(counts)
    total_words = len(words)

    chunks: list[list[dict[str, Any]]] = []
    base_ends: list[float] = []
    w_cursor = 0
    prev_end = 0.0
    for idx, (sc, cnt) in enumerate(zip(scenes, counts)):
        if idx == len(scenes) - 1:
            chunk = words[w_cursor:]
        else:
            take = max(1, int(round(total_words * cnt / total_tokens)))
            remaining_scenes = len(scenes) - idx - 1
            take = min(take, max(0, total_words - w_cursor - remaining_scenes))
            chunk = words[w_cursor : w_cursor + take]
        w_cursor += len(chunk)
        chunks.append(chunk)
        if chunk:
            last_end = float(chunk[-1].get("end", chunk[-1].get("start", prev_end)))
            pad = tail_pad_sec if idx == len(scenes) - 1 else 0.18
            dur = max(0.6, (last_end + pad) - prev_end)
            prev_end += dur
        else:
            prev_end += max(0.6, float(sc.get("duration_sec", 0.6)))
        base_ends.append(prev_end)

    final_ends = list(base_ends)
    safe_j = min(0.40, max(0.0, float(j_cut_sec)))
    floor_next = max(0.6, float(min_scene_dur_sec))
    if safe_j > 1e-4 and len(scenes) >= 2:
        for idx in range(len(scenes) - 1):
            next_chunk = chunks[idx + 1]
            if not next_chunk:
                continue
            base_cut = base_ends[idx]
            next_end = base_ends[idx + 1]
            cur_start = 0.0 if idx == 0 else final_ends[idx - 1]
            next_start = float(next_chunk[0].get("start", base_cut))
            desired = max(base_cut, next_start + safe_j)
            max_by_next = next_end - floor_next
            max_by_cur = base_cut + 0.80
            actual = max(base_cut, min(desired, max_by_next, max_by_cur))
            if actual > base_cut + 1e-4 and actual >= cur_start + 0.6:
                final_ends[idx] = actual

    total_dur = round(base_ends[-1], 3)
    synced: list[dict[str, Any]] = []
    cursor = 0.0
    for idx, sc in enumerate(scenes):
        sc_copy = dict(sc)
        if chunks[idx] or safe_j > 1e-4:
            dur = round(max(0.1, final_ends[idx] - cursor), 3)
            sc_copy["duration_sec"] = dur
            cursor += dur
        synced.append(sc_copy)

    if synced and any(chunks):
        drift = round(total_dur - sum(float(s["duration_sec"]) for s in synced), 3)
        if abs(drift) <= 0.05 and float(synced[-1]["duration_sec"]) + drift >= 0.6:
            synced[-1]["duration_sec"] = round(float(synced[-1]["duration_sec"]) + drift, 3)
    return synced


def derive_cut_times_from_manifest(
    scenes: list[dict[str, Any]],
    *,
    only_location_change: bool = False,
    words: list[dict[str, Any]] | None = None,
    dialogue_token_counts: dict[str, int] | None = None,
) -> list[float]:
    """Calcula tempos acumulados de troca de cena no manifesto de minidrama.

    Quando `words` + `dialogue_token_counts` estão disponíveis, alinha as fronteiras aos timestamps
    reais das falas antes de filtrar por troca de `location_id`.
    Quando `only_location_change=True`, só marca cortes em mudança real de `location_id`,
    nunca entre falas consecutivas no mesmo ambiente.
    """
    durations: list[float] | None = None
    if words and dialogue_token_counts:
        d_indices = [i for i, sc in enumerate(scenes) if dialogue_token_counts.get(str(sc.get("scene_id", "")), 0) > 0]
        if d_indices and len(words) >= len(d_indices):
            d_counts = [max(1, dialogue_token_counts[str(scenes[i]["scene_id"])]) for i in d_indices]
            total_tok = sum(d_counts)
            total_w = len(words)
            spans: dict[int, tuple[float, float]] = {}
            cur = 0
            for pos, (sc_idx, cnt) in enumerate(zip(d_indices, d_counts)):
                if pos == len(d_indices) - 1:
                    chunk = words[cur:]
                else:
                    take = max(1, int(round(total_w * cnt / total_tok)))
                    rem = len(d_indices) - pos - 1
                    take = min(take, max(1, total_w - cur - rem))
                    chunk = words[cur : cur + take]
                cur += len(chunk)
                if chunk:
                    ws = max(0.0, float(chunk[0].get("start", 0.0)))
                    we = max(ws + 0.1, float(chunk[-1].get("end", ws + 0.2)))
                    spans[sc_idx] = (ws, we)
            last_word_end = float(words[-1].get("end", words[-1].get("start", 0.0)))
            nom_total = sum(max(0.5, float(sc.get("target_duration_sec", sc.get("duration_sec", 0.0)) or 0.0)) for sc in scenes)
            est_total = max(nom_total, last_word_end + 0.35)
            silent = [i for i in range(len(scenes)) if i not in spans]
            if not silent and len(spans) == len(d_indices):
                durations = []
                for pos, sc_idx in enumerate(d_indices):
                    s_prev = 0.0 if pos == 0 else (spans[d_indices[pos - 1]][1] + spans[sc_idx][0]) / 2.0
                    s_next = est_total if pos == len(d_indices) - 1 else (spans[sc_idx][1] + spans[d_indices[pos + 1]][0]) / 2.0
                    durations.append(round(max(0.5, s_next - s_prev), 3))

    cuts: list[float] = []
    cursor = 0.0
    prev_loc: str | None = None
    for idx, sc in enumerate(scenes):
        if durations is not None and idx < len(durations):
            dur = durations[idx]
        else:
            dur = max(0.1, float(sc.get("target_duration_sec", sc.get("duration_sec", 0.0)) or 0.0))
        loc = str(sc.get("location_id") or "")
        if idx > 0:
            if not only_location_change or (loc and prev_loc and loc != prev_loc):
                cuts.append(round(cursor, 3))
        cursor += dur
        prev_loc = loc or prev_loc
    return cuts


def derive_cut_times_from_storyboard(
    scenes: list[dict[str, Any]],
    *,
    words: list[dict[str, Any]] | None = None,
    tail_pad_sec: float = 0.45,
    j_cut_sec: float = 0.0,
) -> list[float]:
    """Calcula fronteiras reais de corte para storyboards (sincronizados por `words` quando presentes) ou cenas `start`/`end`."""
    effective = list(scenes)
    if words and any(str(sc.get("narration", "")).strip() for sc in effective):
        effective = sync_scene_durations_from_words(
            effective,
            words,
            tail_pad_sec=tail_pad_sec,
            j_cut_sec=j_cut_sec,
        )

    cuts: list[float] = []
    cursor = 0.0
    for idx, sc in enumerate(effective):
        if sc.get("duration_sec") is not None:
            dur = max(0.1, float(sc.get("duration_sec") or 0.0))
            if idx > 0:
                cuts.append(round(cursor, 3))
            cursor += dur
        elif sc.get("start") is not None and sc.get("end") is not None:
            st = float(sc["start"])
            en = float(sc["end"])
            if idx > 0:
                cuts.append(round(st if st > 0 else cursor, 3))
            cursor = max(cursor + 0.1, en)
        else:
            if idx > 0:
                cuts.append(round(cursor, 3))
            cursor += 0.1
    return cuts


def derive_cut_times_from_word_gaps(
    words: list[dict[str, Any]],
    *,
    min_gap_sec: float = 0.55,
    min_spacing_sec: float = 6.0,
) -> list[float]:
    """Fallback sem storyboard/manifesto: seleciona apenas pausas marcantes, limitadas a >=6 s entre si."""
    if not words or len(words) < 2:
        return []
    last_end = float(words[-1].get("end", words[-1].get("start", 0.0)))
    candidates: list[tuple[float, float]] = []
    for idx in range(1, len(words)):
        prev_end = float(words[idx - 1].get("end", 0.0))
        next_start = float(words[idx].get("start", 0.0))
        gap = next_start - prev_end
        if gap >= min_gap_sec:
            mid = round((prev_end + next_start) / 2.0, 3)
            if mid >= 1.0 and (last_end <= 2.0 or mid <= last_end - 0.8):
                candidates.append((gap, mid))
    # Prioriza as maiores pausas garantindo espaçamento mínimo entre whooshes
    candidates.sort(key=lambda item: (-item[0], item[1]))
    chosen: list[float] = []
    for _, t_mid in candidates:
        if all(abs(t_mid - kept) >= min_spacing_sec for kept in chosen):
            chosen.append(t_mid)
    chosen.sort()
    return chosen


def plan_auto_sfx(
    *,
    cut_times: list[float] | None = None,
    manual_events: list[dict[str, Any]] | None = None,
    tension_window: tuple[float, float] | list[float] | None = None,
    duration_sec: float = 0.0,
    include_hook: bool = True,
    suppress_radius_sec: float = 0.3,
    whoosh_gain_db: float = -24.0,
    sub_hit_gain_db: float = -20.0,
) -> list[dict[str, Any]]:
    """Combina eventos manuais (`source='manual'`) e SFX automáticos (`source='auto'`).

    - Eventos manuais têm prioridade absoluta e suprimem qualquer automático dentro de `±suppress_radius_sec`.
    - Injeta `sub_hit` (-20 dB) no gancho (0,05 s) e na entrada de `tension_window`.
    - Injeta `whoosh` (-24 dB) nas trocas de cena que não colidam com `sub_hit` ou eventos manuais.
    """
    manual: list[dict[str, Any]] = []
    for ev in manual_events or []:
        t = float(ev.get("time", ev.get("at_sec", 0.0)))
        item = dict(ev)
        item["time"] = round(t, 3)
        item["source"] = "manual"
        manual.append(item)

    auto_candidates: list[dict[str, Any]] = []
    occupied_auto_hits: list[float] = []

    def _near_any(t_sec: float, refs: list[float], radius: float) -> bool:
        return any(abs(t_sec - r) <= radius for r in refs)

    manual_times = [float(m["time"]) for m in manual]

    if include_hook and (duration_sec <= 0.0 or duration_sec >= 0.5):
        hook_t = 0.05
        if not _near_any(hook_t, manual_times, suppress_radius_sec):
            auto_candidates.append(
                {
                    "type": "sub_hit",
                    "time": hook_t,
                    "gain_db": sub_hit_gain_db,
                    "note": "auto_hook",
                    "source": "auto",
                }
            )
            occupied_auto_hits.append(hook_t)

    if tension_window and len(tension_window) >= 1:
        tw_t = round(max(0.05, float(tension_window[0])), 3)
        if (duration_sec <= 0.0 or tw_t < duration_sec - 0.1) and not _near_any(tw_t, manual_times, suppress_radius_sec):
            if not _near_any(tw_t, occupied_auto_hits, suppress_radius_sec):
                auto_candidates.append(
                    {
                        "type": "sub_hit",
                        "time": tw_t,
                        "gain_db": sub_hit_gain_db,
                        "note": "auto_tension_window",
                        "source": "auto",
                    }
                )
                occupied_auto_hits.append(tw_t)

    for raw_t in cut_times or []:
        t_cut = round(float(raw_t), 3)
        if t_cut < 0.25:
            continue
        if duration_sec > 0.0 and t_cut >= duration_sec - 0.15:
            continue
        if _near_any(t_cut, manual_times, suppress_radius_sec):
            continue
        if _near_any(t_cut, occupied_auto_hits, suppress_radius_sec):
            continue
        auto_candidates.append(
            {
                "type": "whoosh",
                "time": t_cut,
                "gain_db": whoosh_gain_db,
                "note": "auto_scene_cut",
                "source": "auto",
            }
        )
        occupied_auto_hits.append(t_cut)

    combined = manual + auto_candidates
    combined.sort(key=lambda item: (float(item.get("time", item.get("at_sec", 0.0))), 0 if item.get("source") == "manual" else 1))
    return combined


def build_hook_zoom_filter(
    width: int,
    height: int,
    *,
    fps: int = 24,
    zoom_max: float = 1.06,
    duration_sec: float = 2.2,
) -> str:
    """Retorna filtro FFmpeg de punch-in ease-out centrado para vídeo contínuo (teto 1,07x).

    Usa `zoompan` com `d=1` (1 frame de saída por frame de entrada) e timestamp `it` para
    manter FPS e duração nativos sem depender de `crop` com expressão temporal `t`.
    """
    safe_zoom = min(1.07, max(1.0, float(zoom_max)))
    delta = safe_zoom - 1.0
    if delta <= 0.0005 or duration_sec <= 0.05:
        return ""
    dur = max(0.2, float(duration_sec))
    safe_w = max(2, int(width))
    safe_h = max(2, int(height))
    safe_fps = max(1, int(fps))
    # ease-out quadrático: 1 + delta * (1 - max(0, 1 - it/dur)^2)
    z_expr = f"1+{delta:.4f}*(1-pow(max(0\\,1-it/{dur:.3f})\\,2))"
    return (
        f"zoompan=z='{z_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"d=1:s={safe_w}x{safe_h}:fps={safe_fps}"
    )


def resolve_tension_window(project: dict[str, Any]) -> Any:
    """Resolve `tension_window` priorizando `audio_bed.tension_window` com fallback na raiz."""
    bed_cfg = project.get("audio_bed") or {}
    if isinstance(bed_cfg, dict) and bed_cfg.get("tension_window") is not None:
        return bed_cfg.get("tension_window")
    return project.get("tension_window")


def build_ffmpeg_room_tone_filter_graph(
    speech_input_label: str,
    *,
    duration_sec: float,
    target_dbfs: float = -50.0,
    fade_sec: float = 0.3,
    out_label: str = "a_rt",
) -> str:
    """Gera filter_complex FFmpeg para somar ruído rosa filtrado a -50 dBFS em áudio sem cama."""
    dur = max(0.5, float(duration_sec))
    fd = min(float(fade_sec), dur * 0.25)
    fade_out_st = max(0.0, dur - fd)
    return (
        f"anoisesrc=color=pink:sample_rate=48000:duration={dur:.3f},"
        f"highpass=f=80,lowpass=f=1200,"
        f"aformat=channel_layouts=stereo,"
        f"volume={target_dbfs:.1f}dB,"
        f"afade=t=in:st=0:d={fd:.3f},afade=t=out:st={fade_out_st:.3f}:d={fd:.3f}[rt_bed];"
        f"[{speech_input_label}][rt_bed]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[{out_label}]"
    )


def check_preset_consistency(words_payload: Any, active_preset: str, *, stage: str) -> list[str]:
    """Detecta inconsistência entre o preset gravado em `palavras.json` e a etapa atual."""
    if not isinstance(words_payload, dict):
        return []
    warnings: list[str] = []
    active = (active_preset or "off").strip().lower()
    stamped = str(words_payload.get("viral_preset") or "").strip().lower()
    prosody_applied = bool((words_payload.get("rhythm_prosody") or {}).get("applied"))

    if stamped and stamped != active and (stamped != "off" or active != "off"):
        warnings.append(
            f"Inconsistência de preset: palavras.json foi gerado com viral_preset={stamped!r}, "
            f"mas {stage} está rodando com viral_preset={active!r}."
        )
    if active == "ritmo_narracao" and not prosody_applied:
        warnings.append(
            f"Inconsistência de preset: {stage} está usando 'ritmo_narracao', mas palavras.json "
            "não possui prosódia 3.1 aplicada (rhythm_prosody.applied != true)."
        )
    if prosody_applied and active == "off":
        warnings.append(
            f"Inconsistência de preset: palavras.json já tem prosódia 3.1 aplicada, "
            f"mas {stage} está rodando com viral_preset='off'."
        )
    return warnings

