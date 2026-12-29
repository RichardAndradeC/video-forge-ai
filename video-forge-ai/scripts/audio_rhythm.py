#!/usr/bin/env python3
"""Ritmo de áudio e prosódia para narração contínua (Fase 2 — 100% stdlib Python).

Recursos:
- Trava obrigatória de `timing_source` (`word_boundary` ou `faster_whisper`);
  `estimated_linear` ou campo ausente retornam o áudio intacto com aviso.
- Alinhamento com texto do roteiro para detectar fins de frase/oração (`.` `?` `!` `;` `:`),
  já que `edge-tts` omite pontuação em `word["text"]`.
- Encurtamento de silêncios mortos (`> 700 ms` → `450 ms`) com margem de segurança (`40–60 ms`),
  checagem de RMS (`< -40 dBFS`) e micro-crossfade (`8–15 ms`) em toda emenda.
- Inserção rara de pausa (`120–240 ms`) apenas quando fim de oração tem gap `< 120 ms`.
- `shift_timeline()` isolado para deslocar `palavras.json`, limites de cena, `sfx_events` e
  `tension_window` com clamp de eventos dentro de gaps encurtados (sem inversão de ordem).
"""

from __future__ import annotations

import argparse
import array
import copy
import json
import math
import re
import unicodedata
import wave
from pathlib import Path
from typing import Any

from common import configure_utf8, load_json, save_json

ALLOWED_TIMING_SOURCES = {"word_boundary", "faster_whisper"}
PROSODY_BLOCKED_FLOWS = {"minidrama", "dialogue", "podcast"}
DEFAULT_MIN_WHISPER_PROB = 0.70
_CLAUSE_PUNCT_RE = re.compile(r"[.!?;:][\"'”’)\]]*$")


def _norm_token(tok: str) -> str:
    nfkd = unicodedata.normalize("NFKD", tok or "")
    ascii_str = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"[^\w]", "", ascii_str).lower()


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(val)))


def detect_sentence_end_indices(
    words: list[dict[str, Any]],
    script_text: str | None = None,
) -> list[bool]:
    """Identifica índices de `words` que encerram frase/oração usando o texto do roteiro."""
    flags = [bool(_CLAUSE_PUNCT_RE.search(str(w.get("text", "")).strip())) for w in words]
    if not script_text or not words:
        return flags

    script_raw = [tok for tok in script_text.split() if tok.strip()]
    script_norm = [_norm_token(tok) for tok in script_raw]
    script_punct = [bool(_CLAUSE_PUNCT_RE.search(tok)) for tok in script_raw]

    s_idx = 0
    s_len = len(script_raw)
    for w_idx, w in enumerate(words):
        wn = _norm_token(str(w.get("text", "")))
        if not wn:
            continue
        matched_pos: int | None = None
        limit = min(s_len, s_idx + 6)
        for cand in range(s_idx, limit):
            sn = script_norm[cand]
            if not sn:
                continue
            if sn == wn or (len(wn) >= 3 and (sn.startswith(wn) or wn.startswith(sn))):
                matched_pos = cand
                break
        if matched_pos is not None:
            if script_punct[matched_pos]:
                flags[w_idx] = True
            s_idx = matched_pos + 1
    return flags


def read_pcm16_wav(wav_path: Path) -> tuple[array.array, int, int]:
    """Lê WAV PCM 16-bit em `array('h')` intercalado por canal."""
    with wave.open(str(wav_path), "rb") as wf:
        sampwidth = wf.getsampwidth()
        channels = wf.getnchannels()
        sr = wf.getframerate()
        n_frames = wf.getnframes()
        if sampwidth != 2:
            raise ValueError(f"Apenas WAV PCM 16-bit é suportado (recebido {sampwidth * 8}-bit): {wav_path}")
        raw = wf.readframes(n_frames)
    samples = array.array("h")
    samples.frombytes(raw)
    return samples, sr, channels


def write_pcm16_wav(wav_path: Path, samples: array.array, sample_rate: int, channels: int) -> None:
    """Grava `array('h')` intercalado em WAV PCM 16-bit."""
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(samples.tobytes())


def _slice_rms_dbfs(
    samples: array.array,
    sample_rate: int,
    channels: int,
    start_sec: float,
    end_sec: float,
) -> float:
    total_frames = len(samples) // channels
    f0 = max(0, min(total_frames, int(round(start_sec * sample_rate))))
    f1 = max(f0, min(total_frames, int(round(end_sec * sample_rate))))
    if f1 <= f0:
        return -120.0
    i0 = f0 * channels
    i1 = f1 * channels
    acc = 0.0
    count = i1 - i0
    for idx in range(i0, i1):
        val = samples[idx] / 32768.0
        acc += val * val
    rms = math.sqrt(acc / max(1, count))
    if rms <= 1e-9:
        return -120.0
    return 20.0 * math.log10(rms)


def measure_word_gaps(
    words: list[dict[str, Any]],
    script_text: str | None = None,
) -> dict[str, Any]:
    """Mede distribuição real de gaps entre palavras e em fins de oração."""
    clause_flags = detect_sentence_end_indices(words, script_text)
    all_gaps_ms: list[float] = []
    clause_gaps_ms: list[float] = []
    dead_silences: list[dict[str, Any]] = []
    tight_clauses: list[dict[str, Any]] = []

    for idx in range(len(words) - 1):
        w_end = float(words[idx].get("end", words[idx].get("start", 0.0)))
        w_next_start = float(words[idx + 1].get("start", w_end))
        gap_ms = round((w_next_start - w_end) * 1000.0, 2)
        all_gaps_ms.append(gap_ms)
        if clause_flags[idx]:
            clause_gaps_ms.append(gap_ms)
            if gap_ms < 120.0:
                tight_clauses.append(
                    {
                        "index": idx,
                        "word": str(words[idx].get("text", "")),
                        "end_sec": round(w_end, 4),
                        "gap_ms": gap_ms,
                    }
                )
        if gap_ms > 700.0:
            dead_silences.append(
                {
                    "index": idx,
                    "word": str(words[idx].get("text", "")),
                    "start_sec": round(w_end, 4),
                    "end_sec": round(w_next_start, 4),
                    "gap_ms": gap_ms,
                }
            )

    return {
        "word_count": len(words),
        "clause_count": sum(1 for f in clause_flags if f),
        "clause_gaps_avg_ms": round(sum(clause_gaps_ms) / len(clause_gaps_ms), 1) if clause_gaps_ms else 0.0,
        "dead_silences_gt_700ms": len(dead_silences),
        "tight_clauses_lt_120ms": len(tight_clauses),
        "dead_silences": dead_silences,
        "tight_clauses": tight_clauses,
    }


def plan_prosody_edits(
    words: list[dict[str, Any]],
    samples: array.array,
    sample_rate: int,
    channels: int,
    *,
    script_text: str | None = None,
    max_gap_ms: float = 700.0,
    target_gap_ms: float = 450.0,
    min_clause_gap_ms: float = 120.0,
    insert_pause_ms: float = 180.0,
    safety_margin_ms: float = 50.0,
    max_silence_dbfs: float = -40.0,
    crossfade_ms: float = 12.0,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Planeja cortes de silêncio morto e inserções raras de pausa em fim de oração.

    Retorna `(edits, skipped_edits)`. Cada edição em `edits` contém timestamps em segundos
    e será refinada com `delta_sec` exato em samples por `apply_wav_edits()`.
    """
    if len(words) < 2:
        return [], []

    margin_sec = _clamp(safety_margin_ms, 40.0, 60.0) / 1000.0
    fade_sec = _clamp(crossfade_ms, 8.0, 15.0) / 1000.0
    target_gap_sec = max(0.15, float(target_gap_ms) / 1000.0)
    insert_sec = _clamp(insert_pause_ms, 120.0, 240.0) / 1000.0
    clause_flags = detect_sentence_end_indices(words, script_text)
    total_dur = (len(samples) // channels) / float(sample_rate)

    edits: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    for idx in range(len(words) - 1):
        w_end = max(0.0, float(words[idx].get("end", words[idx].get("start", 0.0))))
        w_next_start = max(w_end, float(words[idx + 1].get("start", w_end)))
        gap_sec = w_next_start - w_end
        gap_ms = gap_sec * 1000.0

        # 1) Redução de silêncio morto (> max_gap_ms -> target_gap_ms)
        if gap_ms > max_gap_ms:
            safe_start = w_end + margin_sec
            safe_end = min(total_dur, w_next_start - margin_sec)
            avail = safe_end - safe_start
            excess = gap_sec - target_gap_sec
            cut_len = min(excess, avail)
            if avail < fade_sec * 2.0 or cut_len < max(0.04, fade_sec * 1.5):
                skipped.append(
                    {
                        "kind": "cut_silence",
                        "word_index": idx,
                        "reason": "margem_insuficiente",
                        "gap_ms": round(gap_ms, 1),
                    }
                )
                continue
            cut_start = safe_start + (avail - cut_len) / 2.0
            cut_end = cut_start + cut_len
            rms_dbfs = _slice_rms_dbfs(samples, sample_rate, channels, cut_start, cut_end)
            if rms_dbfs >= max_silence_dbfs:
                skipped.append(
                    {
                        "kind": "cut_silence",
                        "word_index": idx,
                        "reason": f"rms_acima_limite ({rms_dbfs:.1f} dBFS >= {max_silence_dbfs:.1f} dBFS)",
                        "gap_ms": round(gap_ms, 1),
                        "rms_dbfs": round(rms_dbfs, 2),
                    }
                )
                continue
            edits.append(
                {
                    "kind": "cut_silence",
                    "word_index": idx,
                    "start_sec": round(cut_start, 6),
                    "end_sec": round(cut_end, 6),
                    "delta_sec": round(-(cut_end - cut_start), 6),
                    "gap_before_ms": round(gap_ms, 1),
                    "gap_after_ms": round((gap_sec - (cut_end - cut_start)) * 1000.0, 1),
                    "rms_dbfs": round(rms_dbfs, 2),
                }
            )
        # 2) Inserção rara de pausa em fim de oração (gap < min_clause_gap_ms)
        elif clause_flags[idx] and gap_ms < min_clause_gap_ms:
            insert_at = max(0.0, min(total_dur, (w_end + w_next_start) / 2.0))
            edits.append(
                {
                    "kind": "insert_pause",
                    "word_index": idx,
                    "start_sec": round(insert_at, 6),
                    "end_sec": round(insert_at, 6),
                    "delta_sec": round(insert_sec, 6),
                    "gap_before_ms": round(gap_ms, 1),
                    "gap_after_ms": round((gap_sec + insert_sec) * 1000.0, 1),
                }
            )

    return edits, skipped


def _to_i16(val: float) -> int:
    if val >= 32767.0:
        return 32767
    if val <= -32768.0:
        return -32768
    return int(round(val))


def apply_wav_edits(
    samples: array.array,
    sample_rate: int,
    channels: int,
    edits: list[dict[str, Any]],
    *,
    crossfade_ms: float = 12.0,
) -> tuple[array.array, list[dict[str, Any]], float]:
    """Aplica cortes e inserções no PCM 16-bit com micro-crossfade (8–15 ms) em toda emenda.

    Retorna `(new_samples, applied_edits_exact, max_splice_jump)` onde `applied_edits_exact`
    contém `start_sec`, `end_sec` e `delta_sec` exatos em múltiplos de sample.
    """
    if not edits:
        return array.array("h", samples), [], 0.0

    fade_frames = max(1, int(round(sample_rate * (_clamp(crossfade_ms, 8.0, 15.0) / 1000.0))))
    total_frames = len(samples) // channels
    ordered = sorted(edits, key=lambda e: (float(e["start_sec"]), float(e["end_sec"])))

    out = array.array("h")
    cursor_frame = 0
    applied: list[dict[str, Any]] = []
    max_jump = 0.0

    for ed in ordered:
        kind = str(ed["kind"])
        if kind == "cut_silence":
            s_frame = max(cursor_frame, min(total_frames, int(round(float(ed["start_sec"]) * sample_rate))))
            e_frame = max(s_frame, min(total_frames, int(round(float(ed["end_sec"]) * sample_rate))))
            if e_frame <= s_frame:
                continue
            # Copia trecho anterior exatamente até s_frame
            out.extend(samples[cursor_frame * channels : s_frame * channels])
            avail_cut = e_frame - s_frame
            rem_frames = total_frames - e_frame
            cf = min(fade_frames, avail_cut, rem_frames)
            if cf >= 2:
                # Emite cf frames de crossfade entre [s_frame, s_frame+cf] (fade-out)
                # e [e_frame, e_frame+cf] (fade-in), removendo EXATAMENTE (e_frame - s_frame) frames.
                base_a = s_frame * channels
                base_b = e_frame * channels
                prev_sample = (out[-channels] / 32768.0) if len(out) >= channels else 0.0
                for k in range(cf):
                    t = (k + 0.5) / cf
                    w_in = 0.5 - 0.5 * math.cos(math.pi * t)
                    w_out = 1.0 - w_in
                    for ch in range(channels):
                        mixed = samples[base_a + k * channels + ch] * w_out + samples[base_b + k * channels + ch] * w_in
                        val = _to_i16(mixed)
                        out.append(val)
                        if ch == 0:
                            cur_s = val / 32768.0
                            max_jump = max(max_jump, abs(cur_s - prev_sample))
                            prev_sample = cur_s
                cursor_frame = e_frame + cf
            else:
                cursor_frame = e_frame

            removed_frames = e_frame - s_frame
            item = dict(ed)
            item["start_sec"] = round(s_frame / sample_rate, 6)
            item["end_sec"] = round(e_frame / sample_rate, 6)
            item["delta_sec"] = round(-removed_frames / sample_rate, 6)
            item["crossfade_ms"] = round((cf / sample_rate) * 1000.0, 2)
            applied.append(item)

        elif kind == "insert_pause":
            ins_frame = max(cursor_frame, min(total_frames, int(round(float(ed["start_sec"]) * sample_rate))))
            pause_frames = max(1, int(round(float(ed["delta_sec"]) * sample_rate)))
            out.extend(samples[cursor_frame * channels : ins_frame * channels])
            out_frames = len(out) // channels
            # Fade-out suave antes do silêncio inserido
            cf_out = min(fade_frames, out_frames)
            if cf_out >= 2:
                base_out = (out_frames - cf_out) * channels
                for k in range(cf_out):
                    t = (k + 0.5) / cf_out
                    gain = 0.5 + 0.5 * math.cos(math.pi * t)
                    for ch in range(channels):
                        out[base_out + k * channels + ch] = _to_i16(out[base_out + k * channels + ch] * gain)
            # Silêncio inserido
            out.extend([0] * (pause_frames * channels))
            # Fade-in suave logo após o silêncio inserido
            rem_frames = total_frames - ins_frame
            cf_in = min(fade_frames, rem_frames)
            if cf_in >= 2:
                for k in range(cf_in):
                    t = (k + 0.5) / cf_in
                    gain = 0.5 - 0.5 * math.cos(math.pi * t)
                    for ch in range(channels):
                        v = _to_i16(samples[(ins_frame + k) * channels + ch] * gain)
                        out.append(v)
                        if ch == 0 and k == 0:
                            max_jump = max(max_jump, abs(v / 32768.0))
                cursor_frame = ins_frame + cf_in
            else:
                cursor_frame = ins_frame

            item = dict(ed)
            item["start_sec"] = round(ins_frame / sample_rate, 6)
            item["end_sec"] = round(ins_frame / sample_rate, 6)
            item["delta_sec"] = round(pause_frames / sample_rate, 6)
            item["crossfade_ms"] = round((cf_in / sample_rate) * 1000.0, 2)
            applied.append(item)

    out.extend(samples[cursor_frame * channels :])
    return out, applied, round(max_jump, 5)


def _map_time_point(t_sec: float, ordered_edits: list[dict[str, Any]], *, is_end: bool = False) -> float:
    """Mapeia um timestamp original através das edições ordenadas.

    - Em corte (`delta < 0`): timestamps dentro de `(start_sec, end_sec)` são clampados em
      `start_sec + acc` (ponto remanescente do gap), evitando inversão com a palavra seguinte.
    - Em inserção (`delta > 0`): `end` exatamente no ponto de inserção permanece antes do
      silêncio (`is_end=True`), enquanto `start` avança após o silêncio (`is_end=False`).
    """
    t = float(t_sec)
    acc = 0.0
    eps = 1e-6
    for ed in ordered_edits:
        s = float(ed["start_sec"])
        e = float(ed["end_sec"])
        delta = float(ed["delta_sec"])
        if delta < 0:
            if t <= s + eps:
                break
            if t < e - eps:
                return round(max(0.0, s + acc), 4)
            acc += delta
        elif delta > 0:
            if is_end:
                if t <= s + eps:
                    break
            else:
                if t < s - eps:
                    break
            acc += delta
    return round(max(0.0, t + acc), 4)


def shift_timeline(
    edits: list[dict[str, Any]],
    *,
    words: list[dict[str, Any]] | None = None,
    scenes: list[dict[str, Any]] | None = None,
    sfx_events: list[dict[str, Any]] | None = None,
    tension_window: list[float] | tuple[float, float] | None = None,
    duration_sec: float | None = None,
) -> dict[str, Any]:
    """Propaga deslocamentos de cortes/inserções sobre toda a linha do tempo.

    Garante ordem monotônica em `words` e `sfx_events`, além de clamp seguro de SFX
    que caía dentro de um silêncio encurtado.
    """
    ordered_edits = sorted(edits or [], key=lambda ed: (float(ed["start_sec"]), float(ed["end_sec"])))
    total_delta = round(sum(float(ed["delta_sec"]) for ed in ordered_edits), 6)

    new_words: list[dict[str, Any]] | None = None
    if words is not None:
        new_words = []
        prev_start = 0.0
        for w in words:
            nw = copy.deepcopy(w)
            raw_s = float(w.get("start", 0.0))
            raw_e = float(w.get("end", raw_s + float(w.get("duration", 0.05))))
            ns = max(prev_start, _map_time_point(raw_s, ordered_edits, is_end=False))
            ne = max(ns + 0.01, _map_time_point(raw_e, ordered_edits, is_end=True))
            nw["start"] = round(ns, 4)
            nw["end"] = round(ne, 4)
            if "duration" in nw:
                nw["duration"] = round(max(0.01, ne - ns), 4)
            new_words.append(nw)
            prev_start = ns

    new_scenes: list[dict[str, Any]] | None = None
    if scenes is not None:
        new_scenes = []
        cursor = 0.0
        for sc in scenes:
            nsc = copy.deepcopy(sc)
            if nsc.get("start") is not None and nsc.get("end") is not None:
                ns = max(cursor, _map_time_point(float(nsc["start"]), ordered_edits, is_end=False))
                ne = max(ns + 0.1, _map_time_point(float(nsc["end"]), ordered_edits, is_end=True))
                nsc["start"] = round(ns, 4)
                nsc["end"] = round(ne, 4)
                cursor = ne
            elif nsc.get("duration_sec") is not None:
                orig_s = cursor
                orig_e = cursor + float(nsc["duration_sec"])
                ns = _map_time_point(orig_s, ordered_edits, is_end=False)
                ne = max(ns + 0.1, _map_time_point(orig_e, ordered_edits, is_end=True))
                nsc["duration_sec"] = round(ne - ns, 4)
                cursor = orig_e
            new_scenes.append(nsc)

    new_sfx: list[dict[str, Any]] | None = None
    if sfx_events is not None:
        mapped_pairs: list[tuple[float, int, dict[str, Any]]] = []
        for idx, ev in enumerate(sfx_events):
            nev = copy.deepcopy(ev)
            key = "time" if "time" in nev else ("at_sec" if "at_sec" in nev else "time")
            raw_t = float(nev.get(key, 0.0))
            nt = _map_time_point(raw_t, ordered_edits, is_end=False)
            nev[key] = round(nt, 4)
            # Marca clamp se o evento caiu dentro de um corte (delta < 0)
            for ed in ordered_edits:
                if float(ed["delta_sec"]) < 0 and float(ed["start_sec"]) < raw_t < float(ed["end_sec"]):
                    nev["clamped_from_sec"] = round(raw_t, 4)
                    break
            mapped_pairs.append((nt, idx, nev))
        mapped_pairs.sort(key=lambda pair: (pair[0], pair[1]))
        new_sfx = [item for _, _, item in mapped_pairs]

    new_tw: list[float] | None = None
    if tension_window and len(tension_window) >= 2:
        t0 = _map_time_point(float(tension_window[0]), ordered_edits, is_end=False)
        t1 = max(t0 + 0.1, _map_time_point(float(tension_window[1]), ordered_edits, is_end=True))
        new_tw = [round(t0, 4), round(t1, 4)]

    new_duration: float | None = None
    if duration_sec is not None:
        new_duration = round(max(0.0, float(duration_sec) + total_delta), 4)

    return {
        "total_delta_sec": total_delta,
        "duration_sec": new_duration,
        "words": new_words,
        "scenes": new_scenes,
        "sfx_events": new_sfx,
        "tension_window": new_tw,
    }


def apply_prosody_to_narration(
    wav_path: Path,
    words_json_path: Path,
    *,
    out_wav: Path | None = None,
    out_words_json: Path | None = None,
    script_text: str | None = None,
    project_json_path: Path | None = None,
    out_project_json: Path | None = None,
    flow: str = "narration",
    min_whisper_prob: float = DEFAULT_MIN_WHISPER_PROB,
    max_gap_ms: float = 700.0,
    target_gap_ms: float = 450.0,
    min_clause_gap_ms: float = 120.0,
    insert_pause_ms: float = 180.0,
    safety_margin_ms: float = 50.0,
    max_silence_dbfs: float = -40.0,
    crossfade_ms: float = 12.0,
) -> dict[str, Any]:
    """Executa o pós-processo de prosódia (3.1) em `voz.wav` + `palavras.json`.

    Travas duras:
    - Fluxos de diálogo (`minidrama`, `dialogue`, `podcast`) preservam pausas dramáticas.
    - `timing_source` deve estar em `ALLOWED_TIMING_SOURCES`.
    - `faster_whisper` exige confiança mínima (`min_whisper_prob`) no payload e nas fronteiras.
    """
    flow_norm = (flow or "narration").strip().lower()
    if flow_norm in PROSODY_BLOCKED_FLOWS:
        return {
            "applied": False,
            "flow": flow_norm,
            "timing_source": None,
            "skipped_reason": f"blocked_flow:{flow_norm}",
            "warning": (
                f"Prosódia ignorada no fluxo {flow_norm!r} para preservar pausas dramáticas "
                "e interpretação de diálogo (permitida apenas em narração contínua)."
            ),
            "edits": [],
            "total_delta_sec": 0.0,
        }

    wav_path = wav_path.resolve()
    words_json_path = words_json_path.resolve()
    payload = load_json(words_json_path)
    if not isinstance(payload, dict):
        return {
            "applied": False,
            "timing_source": None,
            "skipped_reason": "palavras_json_sem_metadado_timing_source",
            "warning": "palavras.json não possui campo timing_source; prosódia ignorada por segurança.",
            "edits": [],
            "total_delta_sec": 0.0,
        }

    timing_source = str(payload.get("timing_source") or "").strip()
    if timing_source not in ALLOWED_TIMING_SOURCES:
        return {
            "applied": False,
            "timing_source": timing_source or None,
            "skipped_reason": f"unsupported_timing_source:{timing_source or 'missing'}",
            "warning": (
                f"Prosódia ignorada: timing_source={timing_source or 'ausente'!r} não é seguro "
                "para corte/inserção por timestamp (permitidos: word_boundary, faster_whisper)."
            ),
            "edits": [],
            "total_delta_sec": 0.0,
        }

    words = list(payload.get("words") or [])
    if timing_source == "faster_whisper":
        word_probs = [
            float(w["probability"])
            for w in words
            if isinstance(w, dict) and isinstance(w.get("probability"), (int, float))
        ]
        avg_meta = payload.get("whisper_avg_probability")
        if word_probs:
            avg_prob = sum(word_probs) / len(word_probs)
        elif isinstance(avg_meta, (int, float)):
            avg_prob = float(avg_meta)
        else:
            return {
                "applied": False,
                "timing_source": timing_source,
                "skipped_reason": "missing_whisper_confidence",
                "warning": (
                    "Prosódia ignorada: timing_source='faster_whisper' sem metadado de confiança "
                    "(probability / whisper_avg_probability). Regenere com generate_voice.py atualizado "
                    "ou use word_boundary."
                ),
                "edits": [],
                "total_delta_sec": 0.0,
            }
        if avg_prob < float(min_whisper_prob):
            return {
                "applied": False,
                "timing_source": timing_source,
                "whisper_avg_probability": round(avg_prob, 4),
                "skipped_reason": f"low_whisper_confidence:{avg_prob:.3f}<{float(min_whisper_prob):.2f}",
                "warning": (
                    f"Prosódia ignorada: confiança média do faster_whisper ({avg_prob:.3f}) "
                    f"abaixo do limite mínimo ({float(min_whisper_prob):.2f})."
                ),
                "edits": [],
                "total_delta_sec": 0.0,
            }

    eff_script = script_text if script_text is not None else payload.get("text")
    metrics_before = measure_word_gaps(words, eff_script)
    samples, sr, ch = read_pcm16_wav(wav_path)
    orig_dur = (len(samples) // ch) / float(sr)

    planned, skipped = plan_prosody_edits(
        words,
        samples,
        sr,
        ch,
        script_text=eff_script,
        max_gap_ms=max_gap_ms,
        target_gap_ms=target_gap_ms,
        min_clause_gap_ms=min_clause_gap_ms,
        insert_pause_ms=insert_pause_ms,
        safety_margin_ms=safety_margin_ms,
        max_silence_dbfs=max_silence_dbfs,
        crossfade_ms=crossfade_ms,
    )

    if timing_source == "faster_whisper" and planned:
        filtered_planned: list[dict[str, Any]] = []
        threshold = float(min_whisper_prob)
        for ed in planned:
            idx = int(ed.get("word_index", -1))
            left_p = words[idx].get("probability") if 0 <= idx < len(words) and isinstance(words[idx], dict) else None
            right_p = words[idx + 1].get("probability") if 0 <= idx + 1 < len(words) and isinstance(words[idx + 1], dict) else None
            low_left = isinstance(left_p, (int, float)) and float(left_p) < threshold
            low_right = isinstance(right_p, (int, float)) and float(right_p) < threshold
            if low_left or low_right:
                skipped.append(
                    {
                        "kind": str(ed.get("kind", "cut_silence")),
                        "word_index": idx,
                        "reason": "low_word_confidence",
                        "left_probability": left_p,
                        "right_probability": right_p,
                    }
                )
            else:
                filtered_planned.append(ed)
        planned = filtered_planned

    if not planned:
        return {
            "applied": False,
            "timing_source": timing_source,
            "skipped_reason": "no_edits_needed",
            "metrics_before": metrics_before,
            "skipped_edits": skipped,
            "edits": [],
            "total_delta_sec": 0.0,
            "duration_before_sec": round(orig_dur, 4),
            "duration_after_sec": round(orig_dur, 4),
            "max_splice_jump": 0.0,
        }

    new_samples, exact_edits, max_jump = apply_wav_edits(samples, sr, ch, planned, crossfade_ms=crossfade_ms)
    new_dur = (len(new_samples) // ch) / float(sr)

    project_data: dict[str, Any] | None = None
    tw_input = None
    if project_json_path and project_json_path.is_file():
        project_data = load_json(project_json_path.resolve())
        bed_cfg = project_data.get("audio_bed") or {}
        if isinstance(bed_cfg, dict) and bed_cfg.get("tension_window") is not None:
            tw_input = bed_cfg.get("tension_window")
        else:
            tw_input = project_data.get("tension_window")

    shifted = shift_timeline(
        exact_edits,
        words=words,
        scenes=(project_data.get("scenes") if project_data else None),
        sfx_events=(project_data.get("sfx_events") if project_data else None),
        tension_window=tw_input,
        duration_sec=orig_dur,
    )

    dst_wav = (out_wav or wav_path).resolve()
    dst_words = (out_words_json or words_json_path).resolve()
    write_pcm16_wav(dst_wav, new_samples, sr, ch)

    new_payload = copy.deepcopy(payload)
    new_payload["words"] = shifted["words"]
    new_payload["rhythm_prosody"] = {
        "applied": True,
        "cuts_count": sum(1 for e in exact_edits if e["kind"] == "cut_silence"),
        "inserts_count": sum(1 for e in exact_edits if e["kind"] == "insert_pause"),
        "total_delta_sec": shifted["total_delta_sec"],
        "duration_before_sec": round(orig_dur, 4),
        "duration_after_sec": round(new_dur, 4),
    }
    save_json(dst_words, new_payload)

    if project_data is not None:
        new_proj = copy.deepcopy(project_data)
        if shifted["scenes"] is not None:
            new_proj["scenes"] = shifted["scenes"]
        if shifted["sfx_events"] is not None:
            new_proj["sfx_events"] = shifted["sfx_events"]
        if shifted["tension_window"] is not None:
            if isinstance(new_proj.get("audio_bed"), dict) and "tension_window" in new_proj["audio_bed"]:
                new_proj["audio_bed"]["tension_window"] = shifted["tension_window"]
            else:
                new_proj["tension_window"] = shifted["tension_window"]
        if new_proj.get("duration_sec") is not None:
            new_proj["duration_sec"] = round(max(0.1, float(new_proj["duration_sec"]) + shifted["total_delta_sec"]), 3)
        dst_proj = (out_project_json or project_json_path).resolve()  # type: ignore[union-attr]
        save_json(dst_proj, new_proj)

    metrics_after = measure_word_gaps(shifted["words"] or [], eff_script)
    return {
        "applied": True,
        "timing_source": timing_source,
        "wav_out": str(dst_wav),
        "words_out": str(dst_words),
        "cuts_count": sum(1 for e in exact_edits if e["kind"] == "cut_silence"),
        "inserts_count": sum(1 for e in exact_edits if e["kind"] == "insert_pause"),
        "skipped_edits": skipped,
        "edits": exact_edits,
        "total_delta_sec": shifted["total_delta_sec"],
        "duration_before_sec": round(orig_dur, 4),
        "duration_after_sec": round(new_dur, 4),
        "max_splice_jump": max_jump,
        "metrics_before": metrics_before,
        "metrics_after": metrics_after,
    }


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Prosódia de narração: reduz silêncios >700ms e desloca timeline.")
    parser.add_argument("--wav", required=True, help="voz.wav PCM 16-bit.")
    parser.add_argument("--words", required=True, help="palavras.json com timing_source.")
    parser.add_argument("--script", default=None, help="Arquivo .txt/.md opcional com pontuação do roteiro.")
    parser.add_argument("--project", default=None, help="project.json pré-existente opcional para propagar shift_timeline.")
    parser.add_argument("--out-wav", default=None, help="WAV de saída (padrão: sobrescreve --wav).")
    parser.add_argument("--out-words", default=None, help="palavras.json de saída (padrão: sobrescreve --words).")
    parser.add_argument("--out-project", default=None, help="project.json de saída (padrão: sobrescreve --project).")
    parser.add_argument("--report", default=None, help="Salva relatório JSON com edições e métricas.")
    parser.add_argument("--flow", choices=["narration", "doc", "comic", "minidrama", "dialogue", "podcast"], default="narration")
    parser.add_argument("--min-whisper-prob", type=float, default=DEFAULT_MIN_WHISPER_PROB)
    parser.add_argument("--max-gap-ms", type=float, default=700.0)
    parser.add_argument("--target-gap-ms", type=float, default=450.0)
    parser.add_argument("--min-clause-gap-ms", type=float, default=120.0)
    parser.add_argument("--insert-pause-ms", type=float, default=180.0)
    parser.add_argument("--safety-margin-ms", type=float, default=50.0)
    parser.add_argument("--max-silence-dbfs", type=float, default=-40.0)
    parser.add_argument("--crossfade-ms", type=float, default=12.0)
    parser.add_argument("--measure-only", action="store_true", help="Apenas mede gaps sem alterar arquivos.")
    args = parser.parse_args()

    script_text: str | None = None
    if args.script:
        script_text = Path(args.script).resolve().read_text(encoding="utf-8")

    if args.measure_only:
        payload = load_json(Path(args.words).resolve())
        words = payload.get("words", payload if isinstance(payload, list) else [])
        eff_script = script_text if script_text is not None else (payload.get("text") if isinstance(payload, dict) else None)
        report = measure_word_gaps(words, eff_script)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    report = apply_prosody_to_narration(
        Path(args.wav),
        Path(args.words),
        out_wav=Path(args.out_wav) if args.out_wav else None,
        out_words_json=Path(args.out_words) if args.out_words else None,
        script_text=script_text,
        project_json_path=Path(args.project) if args.project else None,
        out_project_json=Path(args.out_project) if args.out_project else None,
        flow=args.flow,
        min_whisper_prob=args.min_whisper_prob,
        max_gap_ms=args.max_gap_ms,
        target_gap_ms=args.target_gap_ms,
        min_clause_gap_ms=args.min_clause_gap_ms,
        insert_pause_ms=args.insert_pause_ms,
        safety_margin_ms=args.safety_margin_ms,
        max_silence_dbfs=args.max_silence_dbfs,
        crossfade_ms=args.crossfade_ms,
    )
    if args.report:
        save_json(Path(args.report).resolve(), report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
