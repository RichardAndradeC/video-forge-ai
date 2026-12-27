#!/usr/bin/env python3
"""Síntese local de SFX + cama sonora + ducking + loudnorm (-14 LUFS).

Todos os efeitos sonoros são sintetizados localmente via NumPy/FFT (zero dependência
de packs com licença incerta) e incluem proteção contra NaN (`np.maximum(0.0, ...)`
e `assert np.isfinite(...)`). O `sfx_map.json` é gravado na mesma execução com os
ganhos reais aplicados ao `mix_final.wav`.
"""

from __future__ import annotations

import argparse
import wave
from pathlib import Path
from typing import Any

import numpy as np

from common import build_two_pass_loudnorm_filter, configure_utf8, find_ffmpeg, load_json, run_cmd, save_json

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
) -> dict[str, Any]:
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

    bed = build_music_bed(total_dur, target_samples=total_len, bpm=bpm)
    if len(bed) < total_len:
        bed = np.pad(bed, (0, total_len - len(bed)))
    elif len(bed) > total_len:
        bed = bed[:total_len]
    bed_rms = float(np.sqrt(np.mean(bed**2))) if bed.size else 1.0
    bed_gain = (10.0 ** (bed_dbfs / 20.0)) / max(bed_rms, 1e-6)
    bed_ducked = apply_ducking(bed * bed_gain, voice_buf, depth_db=-6.5)

    sfx_bus = np.zeros(total_len, dtype=np.float32)
    applied_events: list[dict[str, Any]] = []
    for idx, ev in enumerate(sfx_events or []):
        kind = str(ev.get("type", "click"))
        at_sec = float(ev.get("time", ev.get("at_sec", 0.0)))
        gain_db = float(ev.get("gain_db", -23.0))
        clip = synthesize_sfx(kind, seed=500 + idx) * (10.0 ** (gain_db / 20.0))
        i0 = max(0, int(round(at_sec * SAMPLE_RATE)))
        i1 = min(total_len, i0 + len(clip))
        if i1 > i0:
            sfx_bus[i0:i1] += clip[: i1 - i0]
            applied_events.append(
                {
                    "index": idx,
                    "type": kind,
                    "time_sec": round(at_sec, 3),
                    "gain_db": round(gain_db, 2),
                    "note": ev.get("note", ""),
                }
            )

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

    sfx_map = {
        "target_lufs": target_lufs,
        "max_true_peak_db": max_tp,
        "duration_sec": round(total_dur, 3),
        "sample_rate": SAMPLE_RATE,
        "events_count": len(applied_events),
        "events": applied_events,
    }
    save_json(out_dir / "sfx_map.json", sfx_map)
    return sfx_map


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Mixa voz, cama sonora com ducking e SFX (-14 LUFS).")
    parser.add_argument("--voice", required=True, help="Arquivo voz.wav.")
    parser.add_argument("--words", help="palavras.json (opcional).")
    parser.add_argument("--project", help="project.json contendo sfx_events e target_lufs.")
    parser.add_argument("--out", default="work/audio", help="Diretório de saída.")
    parser.add_argument("--target-lufs", type=float, default=None)
    args = parser.parse_args()

    project: dict[str, Any] = load_json(Path(args.project).resolve()) if args.project else {}
    target_lufs = args.target_lufs if args.target_lufs is not None else float(project.get("target_lufs", -14.0))
    bed_cfg = project.get("audio_bed", {})
    sfx_map = mix_project_audio(
        Path(args.voice).resolve(),
        Path(args.out).resolve(),
        duration_sec=project.get("duration_sec"),
        sfx_events=project.get("sfx_events", []),
        target_lufs=target_lufs,
        bpm=float(bed_cfg.get("bpm", 92.0)),
        bed_dbfs=float(bed_cfg.get("rms_dbfs", -37.5)),
    )
    print(f"[OK] mix_final.wav + sfx_map.json ({sfx_map['events_count']} eventos, alvo {target_lufs} LUFS).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
