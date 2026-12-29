#!/usr/bin/env python3
"""Síntese local de SFX + cama sonora + ducking + loudnorm (-14 LUFS).

Todos os efeitos sonoros são sintetizados localmente via NumPy/FFT (zero dependência
de packs com licença incerta) e incluem proteção contra NaN (`np.maximum(0.0, ...)`
e `assert np.isfinite(...)`). O `sfx_map.json` é gravado na mesma execução com os
ganhos reais aplicados ao `mix_final.wav`.
"""

from __future__ import annotations

import argparse
import sys
import wave
from pathlib import Path
from typing import Any

import numpy as np

from common import build_two_pass_loudnorm_filter, configure_utf8, find_ffmpeg, load_json, run_cmd, save_json
from viral_preset import (
    check_preset_consistency,
    derive_cut_times_from_manifest,
    derive_cut_times_from_storyboard,
    derive_cut_times_from_word_gaps,
    plan_auto_sfx,
    resolve_tension_window,
    resolve_viral_preset,
)

SAMPLE_RATE = 48_000


def _fft_bandpass(signal: np.ndarray, sr: int, low_hz: float, high_hz: float) -> np.ndarray:
    freqs = np.fft.rfftfreq(len(signal), d=1.0 / sr)
    spec = np.fft.rfft(signal)
    mask = (freqs >= low_hz) & (freqs <= high_hz)
    out = np.fft.irfft(spec * mask, n=len(signal))
    return out.astype(np.float32)


def _normalize_peak(signal: np.ndarray, target_peak: float = 0.95) -> np.ndarray:
    peak = float(np.max(np.abs(signal))) if signal.size else 0.0
    if peak < 1e-8:
        return np.zeros_like(signal, dtype=np.float32)
    return (signal / peak * target_peak).astype(np.float32)


def synthesize_sfx(kind: str, seed: int = 42) -> np.ndarray:
    """Sintetiza SFX livres em 48 kHz mono com envelope livre de NaN."""
    rng = np.random.default_rng(seed)

    if kind in {"whoosh", "whoosh_long"}:
        dur = 0.55 if kind == "whoosh" else 1.15
        n = int(dur * SAMPLE_RATE)
        t = np.linspace(0.0, 1.0, n, dtype=np.float32)
        env = np.power(np.maximum(0.0, np.sin(np.pi * t)), 1.7)
        noise = rng.normal(0.0, 1.0, size=n).astype(np.float32)
        body = _fft_bandpass(noise, SAMPLE_RATE, 140.0, 2400.0 if kind == "whoosh" else 1500.0)
        return _normalize_peak(body * env)

    if kind == "marker":
        dur = 0.28
        n = int(dur * SAMPLE_RATE)
        t = np.linspace(0.0, 1.0, n, dtype=np.float32)
        env = np.maximum(0.0, np.sin(np.pi * t)) ** 0.8
        noise = rng.normal(0.0, 1.0, size=n).astype(np.float32)
        return _normalize_peak(_fft_bandpass(noise, SAMPLE_RATE, 1400.0, 5600.0) * env)

    if kind == "paper_land":
        dur = 0.24
        n = int(dur * SAMPLE_RATE)
        t = np.linspace(0.0, dur, n, dtype=np.float32)
        noise = rng.normal(0.0, 1.0, size=n).astype(np.float32)
        rustle = _fft_bandpass(noise, SAMPLE_RATE, 400.0, 3800.0) * np.exp(-t * 16.0)
        thump = np.sin(2.0 * np.pi * 88.0 * t) * np.exp(-t * 28.0) * 0.45
        return _normalize_peak(rustle + thump)

    if kind == "sub_hit":
        dur = 0.65
        n = int(dur * SAMPLE_RATE)
        t = np.linspace(0.0, dur, n, dtype=np.float32)
        freq = 92.0 - 48.0 * np.minimum(1.0, t / 0.35)
        phase = 2.0 * np.pi * np.cumsum(freq) / SAMPLE_RATE
        hit = np.sin(phase) * np.exp(-t * 5.8)
        return _normalize_peak(hit)

    if kind == "horn_distant":
        dur = 1.6
        n = int(dur * SAMPLE_RATE)
        t = np.linspace(0.0, dur, n, dtype=np.float32)
        env = np.minimum(1.0, t / 0.18) * np.exp(-np.maximum(0.0, t - 0.55) * 2.4)
        tone = 0.6 * np.sin(2.0 * np.pi * 112.0 * t) + 0.4 * np.sin(2.0 * np.pi * 168.0 * t)
        return _normalize_peak(_fft_bandpass(tone * env, SAMPLE_RATE, 80.0, 520.0))

    if kind == "chalk":
        dur = 0.22
        n = int(dur * SAMPLE_RATE)
        t = np.linspace(0.0, 1.0, n, dtype=np.float32)
        env = np.maximum(0.0, np.sin(np.pi * t)) ** 0.7
        noise = rng.normal(0.0, 1.0, size=n).astype(np.float32)
        return _normalize_peak(_fft_bandpass(noise, SAMPLE_RATE, 1800.0, 6200.0) * env)

    # click padrão
    dur = 0.045
    n = int(dur * SAMPLE_RATE)
    t = np.linspace(0.0, dur, n, dtype=np.float32)
    click = np.sin(2.0 * np.pi * 1850.0 * t) * np.exp(-t * 140.0)
    return _normalize_peak(click)


def build_music_bed(
    duration_sec: float,
    *,
    target_samples: int | None = None,
    bpm: float = 92.0,
    tension_window: tuple[float, float] | None = None,
) -> np.ndarray:
    """Gera cama harmônica discreta (pads suaves 40–480 Hz + pulso leve)."""
    n = target_samples if target_samples is not None else int(round(duration_sec * SAMPLE_RATE))
    t = np.arange(n, dtype=np.float32) / SAMPLE_RATE
    bed = np.zeros(n, dtype=np.float32)

    chords = [
        (146.83, 174.61, 220.00),  # Dm
        (116.54, 146.83, 174.61),  # Bbmaj
        (174.61, 220.00, 261.63),  # F
        (130.81, 164.81, 196.00),  # C
    ]
    seg_len = max(2.5, duration_sec / 6.0)
    for idx in range(int(duration_sec / seg_len) + 1):
        start = int(idx * seg_len * SAMPLE_RATE)
        end = min(n, int((idx + 1) * seg_len * SAMPLE_RATE))
        if end <= start:
            continue
        ts = t[start:end]
        chord = (110.0, 130.81, 164.81) if (tension_window and tension_window[0] <= idx * seg_len <= tension_window[1]) else chords[idx % len(chords)]
        seg = sum(np.sin(2.0 * np.pi * f * ts) for f in chord) / len(chord)
        env = np.maximum(0.0, np.sin(np.pi * np.linspace(0.0, 1.0, end - start, dtype=np.float32))) ** 0.45
        bed[start:end] += seg * env * 0.5

    # Pulso grave sutil
    beat_sec = 60.0 / max(40.0, bpm)
    pos = 0.0
    while pos < duration_sec - 0.2:
        i0 = int(pos * SAMPLE_RATE)
        i1 = min(n, i0 + int(0.18 * SAMPLE_RATE))
        tb = np.arange(i1 - i0, dtype=np.float32) / SAMPLE_RATE
        bed[i0:i1] += np.sin(2.0 * np.pi * 62.0 * tb) * np.exp(-tb * 22.0) * 0.22
        pos += beat_sec

    bed = _fft_bandpass(bed, SAMPLE_RATE, 40.0, 480.0)
    return _normalize_peak(bed, target_peak=0.8)


def _read_wav_mono(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        frames = wf.readframes(wf.getnframes())
    if sampwidth != 2:
        raise ValueError(f"Esperado PCM 16-bit em {path}, recebido {sampwidth * 8}-bit.")
    data = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if n_channels > 1:
        data = data.reshape(-1, n_channels).mean(axis=1)
    if sr != SAMPLE_RATE:
        ratio = SAMPLE_RATE / sr
        new_len = int(round(len(data) * ratio))
        x_old = np.linspace(0, 1, len(data))
        x_new = np.linspace(0, 1, new_len)
        data = np.interp(x_new, x_old, data).astype(np.float32)
    return data


def _write_wav_stereo(path: Path, mono: np.ndarray) -> None:
    assert np.isfinite(mono).all(), "Detectado NaN/Inf antes de gravar WAV!"
    clipped = np.clip(mono, -1.0, 1.0)
    pcm = (clipped * 32767.0).astype(np.int16)
    stereo = np.stack([pcm, pcm], axis=-1)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(stereo.tobytes())


def apply_ducking(bed: np.ndarray, voice: np.ndarray, depth_db: float = -7.0) -> np.ndarray:
    """Abaixa automaticamente a cama sonora sempre que houver energia de voz."""
    target_len = len(voice)
    if len(bed) < target_len:
        bed = np.pad(bed, (0, target_len - len(bed)))
    elif len(bed) > target_len:
        bed = bed[:target_len]
    win = int(0.05 * SAMPLE_RATE)
    env = np.convolve(np.abs(voice), np.ones(win, dtype=np.float32) / win, mode="same")
    active = np.clip(env / 0.06, 0.0, 1.0)
    min_gain = 10.0 ** (depth_db / 20.0)
    gain = 1.0 - active * (1.0 - min_gain)
    return (bed * gain).astype(np.float32)


def build_room_tone_pink(
    total_len: int,
    *,
    target_dbfs: float = -50.0,
    fade_sec: float = 0.3,
    seed: int = 99,
) -> np.ndarray:
    """Sintetiza room tone rosa filtrado (80–1200 Hz) contínuo para áudio sem cama musical."""
    if total_len <= 0:
        return np.zeros(0, dtype=np.float32)
    rng = np.random.default_rng(seed)
    white = rng.normal(0.0, 1.0, size=total_len).astype(np.float32)
    freqs = np.fft.rfftfreq(total_len, d=1.0 / SAMPLE_RATE)
    spec = np.fft.rfft(white)
    pink_scale = 1.0 / np.sqrt(np.maximum(freqs, 20.0))
    band = (freqs >= 80.0) & (freqs <= 1200.0)
    room = np.fft.irfft(spec * pink_scale * band, n=total_len).astype(np.float32)
    rms = float(np.sqrt(np.mean(room**2))) if room.size else 0.0
    if rms > 1e-8:
        room = room * ((10.0 ** (target_dbfs / 20.0)) / rms)
    fade_n = min(total_len // 3, int(round(max(0.0, fade_sec) * SAMPLE_RATE)))
    if fade_n > 0:
        ramp = np.linspace(0.0, 1.0, fade_n, dtype=np.float32)
        room[:fade_n] *= ramp
        room[-fade_n:] *= ramp[::-1]
    assert np.isfinite(room).all(), "room tone contém NaN/Inf!"
    return room.astype(np.float32)


def mix_project_audio(
    voice_wav: Path,
    out_dir: Path,
    *,
    duration_sec: float | None = None,
    sfx_events: list[dict[str, Any]] | None = None,
    target_lufs: float = -14.0,
    max_tp: float = -1.0,
    bpm: float = 92.0,
    bed_dbfs: float = -37.5,
    viral_preset: str = "off",
    cut_times: list[float] | None = None,
    tension_window: tuple[float, float] | list[float] | None = None,
    use_bed: bool = True,
    flow: str = "generic",
) -> dict[str, Any]:
    preset_cfg = resolve_viral_preset(viral_preset, flow=flow)
    is_viral = preset_cfg["name"] != "off"

    voice = _read_wav_mono(voice_wav)
    voice = _fft_bandpass(voice, SAMPLE_RATE, 75.0, 11500.0)
    voice_rms = float(np.sqrt(np.mean(voice**2))) if voice.size else 0.0
    target_voice_rms = 10.0 ** (-19.0 / 20.0)
    if voice_rms > 1e-6:
        voice = voice * (target_voice_rms / voice_rms)

    total_dur = max(float(duration_sec or 0.0), len(voice) / SAMPLE_RATE + 0.8)
    total_len = int(round(total_dur * SAMPLE_RATE))
    voice_buf = np.zeros(total_len, dtype=np.float32)
    n_voice = min(len(voice), total_len)
    voice_buf[:n_voice] = voice[:n_voice]

    room_tone_applied = False
    tw_tuple = (
        (float(tension_window[0]), float(tension_window[1]))
        if tension_window and len(tension_window) >= 2
        else None
    )
    if use_bed:
        bed = build_music_bed(total_dur, target_samples=total_len, bpm=bpm, tension_window=tw_tuple)
        if len(bed) < total_len:
            bed = np.pad(bed, (0, total_len - len(bed)))
        elif len(bed) > total_len:
            bed = bed[:total_len]
        bed_rms = float(np.sqrt(np.mean(bed**2))) if bed.size else 1.0
        bed_gain = (10.0 ** (bed_dbfs / 20.0)) / max(bed_rms, 1e-6)
        bed_ducked = apply_ducking(bed * bed_gain, voice_buf, depth_db=-6.5)
    elif is_viral and preset_cfg["room_tone"]:
        bed_ducked = build_room_tone_pink(
            total_len,
            target_dbfs=float(preset_cfg["room_tone_dbfs"]),
            fade_sec=float(preset_cfg["room_tone_fade_sec"]),
        )
        room_tone_applied = True
    else:
        bed_ducked = np.zeros(total_len, dtype=np.float32)

    if is_viral and preset_cfg["auto_sfx"]:
        events_to_mix = plan_auto_sfx(
            cut_times=cut_times,
            manual_events=sfx_events,
            tension_window=tension_window,
            duration_sec=total_dur,
            include_hook=True,
            suppress_radius_sec=0.3,
        )
    else:
        events_to_mix = list(sfx_events or [])

    sfx_bus = np.zeros(total_len, dtype=np.float32)
    applied_events: list[dict[str, Any]] = []
    for idx, ev in enumerate(events_to_mix):
        kind = str(ev.get("type", "click"))
        at_sec = float(ev.get("time", ev.get("at_sec", 0.0)))
        gain_db = float(ev.get("gain_db", -23.0))
        clip = synthesize_sfx(kind, seed=500 + idx) * (10.0 ** (gain_db / 20.0))
        i0 = max(0, int(round(at_sec * SAMPLE_RATE)))
        i1 = min(total_len, i0 + len(clip))
        if i1 > i0:
            sfx_bus[i0:i1] += clip[: i1 - i0]
            ev_out: dict[str, Any] = {
                "index": idx,
                "type": kind,
                "time_sec": round(at_sec, 3),
                "gain_db": round(gain_db, 2),
                "note": ev.get("note", ""),
            }
            if is_viral:
                ev_out["source"] = str(ev.get("source", "manual"))
            applied_events.append(ev_out)

    mix_pre = voice_buf + bed_ducked + sfx_bus
    assert np.isfinite(mix_pre).all(), "mix_pre contém NaN ou Inf!"
    pre_path = out_dir / "mix_pre.wav"
    final_path = out_dir / "mix_final.wav"
    _write_wav_stereo(pre_path, mix_pre)

    ffmpeg = find_ffmpeg()
    if ffmpeg:
        ln_filter = build_two_pass_loudnorm_filter(
            pre_path,
            target_lufs=target_lufs,
            true_peak=max_tp,
            lra=9.0,
            trim_to_sec=total_dur,
        )
        run_cmd(
            [
                ffmpeg,
                "-y",
                "-i",
                str(pre_path),
                "-af",
                ln_filter,
                "-ar",
                str(SAMPLE_RATE),
                "-ac",
                "2",
                str(final_path),
            ],
            check=True,
        )
    else:
        _write_wav_stereo(final_path, mix_pre)

    sfx_map: dict[str, Any] = {
        "target_lufs": target_lufs,
        "max_true_peak_db": max_tp,
        "duration_sec": round(total_dur, 3),
        "sample_rate": SAMPLE_RATE,
        "events_count": len(applied_events),
        "events": applied_events,
    }
    if is_viral:
        sfx_map["viral_preset"] = preset_cfg["name"]
        sfx_map["room_tone_applied"] = room_tone_applied
    save_json(out_dir / "sfx_map.json", sfx_map)
    return sfx_map


def _load_manifest_dialogue_counts(manifest: dict[str, Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for key in ("script_path", "prompts_json_path"):
        raw = manifest.get(key)
        if not raw:
            continue
        p = Path(str(raw))
        if not p.is_file():
            continue
        try:
            data = load_json(p)
        except Exception:
            continue
        for sc in data.get("scenes", []):
            sid = str(sc.get("scene_id") or "")
            if sid:
                dialogue = sc.get("dialogue", []) or []
                counts[sid] = sum(len(str(d.get("line", "")).split()) for d in dialogue)
        if counts:
            return counts
    return counts


def _derive_cli_cut_times(
    *,
    manifest_path: Path | None,
    storyboard_path: Path | None,
    project: dict[str, Any],
    words_path: Path | None,
    j_cut_sec: float = 0.0,
) -> tuple[list[float], str]:
    words: list[dict[str, Any]] = []
    if words_path and words_path.exists():
        wdata = load_json(words_path.resolve())
        words = list(wdata.get("words", wdata if isinstance(wdata, list) else []))

    if manifest_path:
        manifest = load_json(manifest_path.resolve())
        scenes = manifest.get("scenes", [])
        counts = _load_manifest_dialogue_counts(manifest) if words else None
        return (
            derive_cut_times_from_manifest(
                scenes,
                only_location_change=True,
                words=words or None,
                dialogue_token_counts=counts,
            ),
            "minidrama",
        )
    if storyboard_path:
        sb = load_json(storyboard_path.resolve())
        return derive_cut_times_from_storyboard(sb.get("scenes", []), words=words or None, j_cut_sec=j_cut_sec), "comic"
    if isinstance(project.get("scenes"), list) and project["scenes"]:
        # Doc/mapas mantêm j_cut_sec=0.0 até suporte recursivo a cutouts/rings
        return derive_cut_times_from_storyboard(project["scenes"], words=words or None, j_cut_sec=0.0), "doc"
    if words:
        return derive_cut_times_from_word_gaps(words, min_gap_sec=0.55, min_spacing_sec=6.0), "doc"
    return [], "generic"


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Mixa voz, cama sonora com ducking e SFX (-14 LUFS).")
    parser.add_argument("--voice", required=True, help="Arquivo voz.wav.")
    parser.add_argument("--words", help="palavras.json (opcional).")
    parser.add_argument("--project", help="project.json contendo sfx_events e target_lufs.")
    parser.add_argument("--manifest", default=None, help="minidrama_manifest.json opcional para SFX só em troca de ambiente.")
    parser.add_argument("--storyboard", default=None, help="comic_storyboard.json opcional para tempos de corte.")
    parser.add_argument("--viral-preset", choices=["off", "retencao_dinamica", "ritmo_narracao"], default="off")
    parser.add_argument("--j-cut-sec", type=float, default=None, help="J-cut visual comic (0.0–0.40s) para alinhar o whoosh ao corte atrasado.")
    parser.add_argument("--no-bed", action="store_true", help="Desativa cama musical (com preset, aplica room tone -50 dBFS).")
    parser.add_argument("--out", default="work/audio", help="Diretório de saída.")
    parser.add_argument("--target-lufs", type=float, default=None)
    args = parser.parse_args()

    project: dict[str, Any] = load_json(Path(args.project).resolve()) if args.project else {}
    target_lufs = args.target_lufs if args.target_lufs is not None else float(project.get("target_lufs", -14.0))
    bed_cfg = project.get("audio_bed", {})
    use_bed = not args.no_bed and bed_cfg.get("enabled", True) is not False
    tension_window = resolve_tension_window(project)
    preset_cfg = resolve_viral_preset(args.viral_preset, flow="comic" if args.storyboard else "generic")
    eff_j_cut = (
        min(0.40, max(0.0, float(args.j_cut_sec)))
        if args.j_cut_sec is not None
        else float(preset_cfg.get("comic_j_cut_sec", 0.0))
    )
    if args.words:
        wp = Path(args.words).resolve()
        if wp.is_file():
            for msg in check_preset_consistency(load_json(wp), args.viral_preset, stage="build_audio"):
                print(f"[AVISO] {msg}", file=sys.stderr)
    cut_times, flow = _derive_cli_cut_times(
        manifest_path=Path(args.manifest) if args.manifest else None,
        storyboard_path=Path(args.storyboard) if args.storyboard else None,
        project=project,
        words_path=Path(args.words) if args.words else None,
        j_cut_sec=eff_j_cut,
    )
    sfx_map = mix_project_audio(
        Path(args.voice).resolve(),
        Path(args.out).resolve(),
        duration_sec=project.get("duration_sec"),
        sfx_events=project.get("sfx_events", []),
        target_lufs=target_lufs,
        bpm=float(bed_cfg.get("bpm", 92.0)),
        bed_dbfs=float(bed_cfg.get("rms_dbfs", -37.5)),
        viral_preset=args.viral_preset,
        cut_times=cut_times,
        tension_window=tension_window,
        use_bed=use_bed,
        flow=flow,
    )
    print(f"[OK] mix_final.wav + sfx_map.json ({sfx_map['events_count']} eventos, alvo {target_lufs} LUFS).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
