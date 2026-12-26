#!/usr/bin/env python3
"""Pipeline de Cortes de Podcast e Decupagem (100% Python + FFmpeg).

Recursos:
- Detecção automática de silêncios/respiros via `silencedetect` do FFmpeg.
- Cálculo dos segmentos úteis (`keep_segments`) com margem (`padding`) natural.
- Transcrição opcional por palavra via `faster-whisper` (MIT) quando instalado.
- Geração de EDL validada contra `schemas/podcast_edl.schema.json`.
- Renderização de corte vertical `9:16` sem barras pretas e com remoção de silêncios.
"""

from __future__ import annotations

import argparse
import importlib.util
import re
import tempfile
from pathlib import Path
from typing import Any

from assemble_video import compute_reframe_crop
from common import configure_utf8, find_ffmpeg, probe_media, run_cmd, save_json, validate_against_schema


def has_faster_whisper() -> bool:
    return importlib.util.find_spec("faster_whisper") is not None


def parse_silencedetect(stderr: str, total_duration: float) -> list[dict[str, float]]:
    """Extrai intervalos {start, end, duration} do log `silencedetect` do FFmpeg."""
    silences: list[dict[str, float]] = []
    current_start: float | None = None
    for line in (stderr or "").splitlines():
        m_start = re.search(r"silence_start:\s*([0-9]+\.?[0-9]*)", line)
        if m_start:
            current_start = float(m_start.group(1))
            continue
        m_end = re.search(r"silence_end:\s*([0-9]+\.?[0-9]*)\s*\|\s*silence_duration:\s*([0-9]+\.?[0-9]*)", line)
        if m_end and current_start is not None:
            end = float(m_end.group(1))
            dur = float(m_end.group(2))
            silences.append({"start": round(current_start, 3), "end": round(end, 3), "duration": round(dur, 3)})
            current_start = None
    if current_start is not None and total_duration > current_start:
        silences.append(
            {
                "start": round(current_start, 3),
                "end": round(total_duration, 3),
                "duration": round(total_duration - current_start, 3),
            }
        )
    return silences


def compute_keep_segments(
    silences: list[dict[str, float]],
    total_duration: float,
    *,
    pad_sec: float = 0.08,
    min_keep_sec: float = 0.25,
) -> list[dict[str, float]]:
    """Inverte intervalos de silêncio preservando respiro natural (`pad_sec`)."""
    if total_duration <= 0:
        return []
    keeps: list[dict[str, float]] = []
    cursor = 0.0
    for sil in sorted(silences, key=lambda x: x["start"]):
        seg_end = min(total_duration, sil["start"] + pad_sec)
        if seg_end - cursor >= min_keep_sec:
            keeps.append({"start": round(cursor, 3), "end": round(seg_end, 3)})
        cursor = max(cursor, sil["end"] - pad_sec)
    if total_duration - cursor >= min_keep_sec:
        keeps.append({"start": round(cursor, 3), "end": round(total_duration, 3)})
    return keeps


def detect_silences(video_path: Path, *, threshold_db: float = -35.0, min_silence_sec: float = 0.55) -> tuple[float, list[dict[str, float]]]:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg não encontrado.")
    meta = probe_media(video_path)
    duration = float(meta["duration_sec"])
    proc = run_cmd(
        [
            ffmpeg,
            "-i",
            str(video_path),
            "-af",
            f"silencedetect=noise={threshold_db}dB:d={min_silence_sec}",
            "-f",
            "null",
            "-",
        ],
        check=False,
        timeout=300,
    )
    return duration, parse_silencedetect(proc.stderr or "", duration)


def score_viral_candidate(hook: float, clarity: float, tension: float, payoff: float) -> float:
    return round(min(100.0, max(0.0, hook + clarity + tension + payoff)), 1)


def transcribe_optional(video_path: Path, *, model_size: str = "small", language: str = "pt") -> list[dict[str, Any]]:
    if not has_faster_whisper():
        raise RuntimeError("faster-whisper não instalado. Instale via `requirements-optional.txt` ou forneça SRT.")
    from faster_whisper import WhisperModel  # type: ignore

    model = WhisperModel(model_size, device="auto", compute_type="int8")
    segments, _ = model.transcribe(str(video_path), language=language, word_timestamps=True)
    words: list[dict[str, Any]] = []
    for seg in segments:
        for w in seg.words or []:
            words.append({"text": w.word.strip(), "start": round(float(w.start), 3), "end": round(float(w.end), 3)})
    return words


def render_tight_vertical_cut(
    video_path: Path,
    keep_segments: list[dict[str, float]],
    out_mp4: Path,
    *,
    focus_x: float = 0.5,
    width: int = 1080,
    height: int = 1920,
    target_lufs: float = -14.0,
) -> Path:
    """Concatena apenas os segmentos com fala útil e converte para 9:16 BT.709."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg não encontrado.")
    if not keep_segments:
        raise ValueError("Nenhum segmento útil para cortar.")

    meta = probe_media(video_path)
    cw, ch, x, y = compute_reframe_crop(meta["width"], meta["height"], width, height, focus_x=focus_x)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="vf_pod_") as tmpdir:
        tmp = Path(tmpdir)
        list_lines: list[str] = []
        for idx, seg in enumerate(keep_segments):
            part = tmp / f"seg_{idx:03d}.mp4"
            dur = max(0.05, seg["end"] - seg["start"])
            run_cmd(
                [
                    ffmpeg,
                    "-y",
                    "-ss",
                    f"{seg['start']:.3f}",
                    "-i",
                    str(video_path),
                    "-t",
                    f"{dur:.3f}",
                    "-vf",
                    f"crop={cw}:{ch}:{x}:{y},scale={width}:{height},setsar=1,format=yuv420p",
                    "-c:v",
                    "libx264",
                    "-profile:v",
                    "high",
                    "-crf",
                    "21",
                    "-color_primaries",
                    "bt709",
                    "-color_trc",
                    "bt709",
                    "-colorspace",
                    "bt709",
                    "-c:a",
                    "aac",
                    "-ar",
                    "48000",
                    "-ac",
                    "2",
                    str(part),
                ],
                check=True,
            )
            esc = part.as_posix().replace("'", "'\\''")
            list_lines.append(f"file '{esc}'")

        list_file = tmp / "list.txt"
        list_file.write_text("\n".join(list_lines) + "\n", encoding="utf-8")
        run_cmd(
            [
                ffmpeg,
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(list_file),
                "-af",
                f"loudnorm=I={target_lufs}:TP=-1.0:LRA=9",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-ar",
                "48000",
                "-ac",
                "2",
                "-movflags",
                "+faststart",
                str(out_mp4),
            ],
            check=True,
        )
    return out_mp4


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Cortes de podcast, remoção de silêncios e EDL.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_an = sub.add_parser("analyze", help="Detecta silêncios e gera podcast_edl.json.")
    p_an.add_argument("video")
    p_an.add_argument("--out-edl", default="work/podcast_edl.json")
    p_an.add_argument("--threshold-db", type=float, default=-35.0)
    p_an.add_argument("--min-silence", type=float, default=0.55)
    p_an.add_argument("--transcribe", action="store_true", help="Tenta transcrever com faster-whisper (opcional).")
    p_an.add_argument("--words-out", default="work/podcast_words.json")

    p_cut = sub.add_parser("cut", help="Renderiza vídeo vertical 9:16 removendo silêncios da EDL.")
    p_cut.add_argument("video")
    p_cut.add_argument("--edl", required=True)
    p_cut.add_argument("--out", required=True)
    p_cut.add_argument("--focus-x", type=float, default=0.5)

    args = parser.parse_args()
    if args.command == "analyze":
        vp = Path(args.video).resolve()
        duration, silences = detect_silences(vp, threshold_db=args.threshold_db, min_silence_sec=args.min_silence)
        keeps = compute_keep_segments(silences, duration)
        edl: dict[str, Any] = {
            "schema_version": "1.0.0",
            "source_video": str(vp),
            "source_duration_sec": round(duration, 3),
            "silence_threshold_db": args.threshold_db,
            "min_silence_sec": args.min_silence,
            "silences_detected": silences,
            "keep_segments": keeps,
            "clips": [
                {
                    "id": "clip_01",
                    "title": "Corte Principal (ajustar após transcrição)",
                    "start": 0.0,
                    "end": round(min(duration, 60.0), 3),
                    "viral_score": score_viral_candidate(18, 20, 16, 16),
                    "focus_x": 0.5,
                    "rubric": {
                        "hook_strength": 18,
                        "clarity_standalone": 20,
                        "emotional_tension": 16,
                        "payoff_or_twist": 16,
                    },
                }
            ],
        }
        errs = validate_against_schema(edl, "podcast_edl.schema.json")
        if errs:
            raise SystemExit(f"[ERRO] EDL inválida: {errs}")
        save_json(Path(args.out_edl).resolve(), edl)
        print(f"[OK] EDL salva em {args.out_edl} ({len(silences)} silêncios, {len(keeps)} trechos úteis).")
        if args.transcribe:
            if has_faster_whisper():
                words = transcribe_optional(vp)
                save_json(Path(args.words_out).resolve(), {"words": words, "word_tokens": len(words)})
                print(f"[OK] Transcrição salva em {args.words_out} ({len(words)} palavras).")
            else:
                print("[INFO] faster-whisper não instalado; importe um SRT ou instale `requirements-optional.txt`.")
        return 0

    from common import load_json

    edl_data = load_json(Path(args.edl).resolve())
    out_file = render_tight_vertical_cut(
        Path(args.video).resolve(),
        edl_data.get("keep_segments", []),
        Path(args.out).resolve(),
        focus_x=args.focus_x,
    )
    print(f"[OK] Corte vertical sem silêncios salvo em: {out_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
