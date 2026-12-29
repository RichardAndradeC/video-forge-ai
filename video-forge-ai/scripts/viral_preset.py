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


def derive_cut_times_from_manifest(
    scenes: list[dict[str, Any]],
    *,
    only_location_change: bool = False,
) -> list[float]:
    """Calcula tempos acumulados de troca de cena no manifesto de minidrama.

    Quando `only_location_change=True`, só marca cortes em mudança real de `location_id`,
    nunca entre falas consecutivas no mesmo ambiente.
    """
    cuts: list[float] = []
    cursor = 0.0
    prev_loc: str | None = None
    for idx, sc in enumerate(scenes):
        dur = max(0.1, float(sc.get("target_duration_sec", sc.get("duration_sec", 0.0)) or 0.0))
        loc = str(sc.get("location_id") or "")
        if idx > 0:
            if not only_location_change or (loc and prev_loc and loc != prev_loc):
                cuts.append(round(cursor, 3))
        cursor += dur
        prev_loc = loc or prev_loc
    return cuts


def derive_cut_times_from_storyboard(scenes: list[dict[str, Any]]) -> list[float]:
    """Calcula fronteiras de corte acumuladas a partir das durações das cenas."""
    cuts: list[float] = []
    cursor = 0.0
    for idx, sc in enumerate(scenes):
        if idx > 0:
            cuts.append(round(cursor, 3))
        cursor += max(0.1, float(sc.get("duration_sec", 0.0) or 0.0))
    return cuts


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
