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
from ass_captions import parse_srt
from common import (
    build_two_pass_loudnorm_filter,
    configure_utf8,
    find_ffmpeg,
    load_json,
    probe_media,
    run_cmd,
    save_json,
    validate_against_schema,
)
from qa_check import run_media_qa
from viral_preset import build_ffmpeg_room_tone_filter_graph, resolve_viral_preset

HOOK_TOKENS = (
    "por que",
    "porque",
    "segredo",
    "erro",
    "nunca",
    "ninguém",
    "ninguem",
    "verdade",
    "como",
    "descobri",
    "cuidado",
    "olha",
    "mas ",
    "secret",
    "mistake",
    "never",
    "why",
    "nobody",
    "truth",
)
TENSION_TOKENS = (
    "problema",
    "crise",
    "choque",
    "perigo",
    "absurdo",
    "medo",
    "impossível",
    "impossivel",
    "guerra",
    "travou",
    "perdeu",
    "dinheiro",
    "milhões",
    "milhoes",
    "bilhões",
    "bilhoes",
    "crash",
    "warning",
)
PAYOFF_TOKENS = (
    "resultado",
    "por isso",
    "no final",
    "a lição",
    "a licao",
    "lição",
    "licao",
    "aconteceu",
    "prova",
    "conclusão",
    "conclusao",
    "aprenda",
    "therefore",
    "result",
    "because",
)
DANGLING_STARTERS = ("então", "entao", "tipo", "assim", "mas aí", "mas ai", "né", "ne", "uh", "ah")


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


def score_transcript_window(text: str, duration_sec: float) -> dict[str, Any]:
    """Pontua um trecho de transcrição usando sinais de gancho, clareza, tensão, payoff e ritmo."""
    clean = " ".join((text or "").split())
    low = clean.lower()
    tokens = clean.split()
    word_count = len(tokens)
    if word_count == 0 or duration_sec <= 0:
        return {
            "viral_score": 0.0,
            "score_source": "default_no_transcript",
            "rubric": {
                "hook_strength": 0.0,
                "clarity_standalone": 0.0,
                "emotional_tension": 0.0,
                "payoff_or_twist": 0.0,
            },
        }

    opening = " ".join(tokens[:12]).lower()
    ending = " ".join(tokens[-18:]).lower()
    hook_hits = sum(1 for kw in HOOK_TOKENS if kw in opening)
    has_num = bool(re.search(r"\d+", opening))
    has_q_open = "?" in " ".join(tokens[:16])
    hook_strength = min(25.0, 7.0 + hook_hits * 5.0 + (4.0 if has_num else 0.0) + (5.0 if has_q_open else 0.0))

    wpm = word_count / (duration_sec / 60.0)
    clarity = 14.0
    if 125.0 <= wpm <= 195.0:
        clarity += 6.0
    elif 95.0 <= wpm <= 220.0:
        clarity += 3.0
    else:
        clarity -= 2.0
    if 35 <= word_count <= 180:
        clarity += 3.0
    if opening.startswith(DANGLING_STARTERS):
        clarity -= 5.0
    clarity_standalone = max(0.0, min(25.0, clarity))

    tension_hits = sum(1 for kw in TENSION_TOKENS if kw in low)
    excl_q_count = clean.count("!") + clean.count("?")
    emotional_tension = min(25.0, 6.0 + tension_hits * 4.5 + min(8.0, excl_q_count * 2.5))

    payoff_hits = sum(1 for kw in PAYOFF_TOKENS if kw in ending or kw in low)
    clean_close = clean.endswith((".", "!", "?"))
    payoff_or_twist = min(25.0, 7.0 + payoff_hits * 5.0 + (5.0 if clean_close else 0.0))

    rubric = {
        "hook_strength": round(hook_strength, 1),
        "clarity_standalone": round(clarity_standalone, 1),
        "emotional_tension": round(emotional_tension, 1),
        "payoff_or_twist": round(payoff_or_twist, 1),
    }
    return {
        "viral_score": score_viral_candidate(
            rubric["hook_strength"],
            rubric["clarity_standalone"],
            rubric["emotional_tension"],
            rubric["payoff_or_twist"],
        ),
        "score_source": "transcript_heuristic",
        "rubric": rubric,
    }


def load_transcript_words(*, words_path: Path | None = None, srt_path: Path | None = None) -> list[dict[str, Any]]:
    if words_path and words_path.exists():
        data = load_json(words_path)
        return data.get("words", data if isinstance(data, list) else [])
    if srt_path and srt_path.exists():
        return parse_srt(srt_path.read_text(encoding="utf-8"))
    return []


def build_candidate_clips(
    duration: float,
    words: list[dict[str, Any]] | None = None,
    *,
    target_window_sec: float = 45.0,
    max_clips: int = 5,
) -> list[dict[str, Any]]:
    """Gera clipes ranqueados via transcrição; sem transcrição, marca honestamente como default."""
    if not words:
        return [
            {
                "id": "clip_01",
                "title": "Corte Principal (sem transcrição — revisar manualmente)",
                "start": 0.0,
                "end": round(min(duration, 60.0), 3),
                "viral_score": score_viral_candidate(12, 13, 12, 13),
                "score_source": "default_no_transcript",
                "focus_x": 0.5,
                "rubric": {
                    "hook_strength": 12,
                    "clarity_standalone": 13,
                    "emotional_tension": 12,
                    "payoff_or_twist": 13,
                },
            }
        ]

    # Divide a transcrição em janelas naturais (~target_window_sec) respeitando pontuação quando possível
    ordered = sorted(words, key=lambda w: float(w.get("start", 0.0)))
    windows: list[list[dict[str, Any]]] = []
    bucket: list[dict[str, Any]] = []
    for w in ordered:
        bucket.append(w)
        win_dur = float(bucket[-1].get("end", 0.0)) - float(bucket[0].get("start", 0.0))
        ends_sentence = str(w.get("text", "")).rstrip().endswith((".", "!", "?"))
        if win_dur >= target_window_sec * 0.7 and ends_sentence:
            windows.append(bucket)
            bucket = []
        elif win_dur >= target_window_sec:
            windows.append(bucket)
            bucket = []
    if bucket:
        windows.append(bucket)

    clips: list[dict[str, Any]] = []
    for idx, win in enumerate(windows, start=1):
        start = max(0.0, float(win[0].get("start", 0.0)))
        end = min(duration, float(win[-1].get("end", start + 1.0))) if duration > 0 else float(win[-1].get("end", start + 1.0))
        text = " ".join(str(w.get("text", "")).strip() for w in win if str(w.get("text", "")).strip())
        scored = score_transcript_window(text, max(0.5, end - start))
        snippet = " ".join(text.split()[:9])
        if len(text.split()) > 9:
            snippet += "…"
        clips.append(
            {
                "id": f"clip_{idx:02d}",
                "title": snippet or f"Corte {idx:02d}",
                "start": round(start, 3),
                "end": round(end, 3),
                "viral_score": scored["viral_score"],
                "score_source": scored["score_source"],
                "focus_x": 0.5,
                "rubric": scored["rubric"],
            }
        )
    clips.sort(key=lambda c: c["viral_score"], reverse=True)
    return clips[:max_clips]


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
    viral_preset: str = "off",
) -> Path:
    """Concatena apenas os segmentos com fala útil e converte para 9:16 BT.709."""
    preset_cfg = resolve_viral_preset(viral_preset, flow="podcast")
    is_viral = preset_cfg["name"] != "off"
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
                    "-color_range",
                    "tv",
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
        raw_concat = tmp / "raw_concat.mp4"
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
                "-c",
                "copy",
                str(raw_concat),
            ],
            check=True,
        )
        audio_source = raw_concat
        if is_viral and preset_cfg["room_tone"]:
            raw_dur = float(probe_media(raw_concat).get("duration_sec") or 0.0)
            if raw_dur >= 0.6:
                rt_concat = tmp / "raw_concat_rt.mp4"
                fc = build_ffmpeg_room_tone_filter_graph(
                    "0:a",
                    duration_sec=raw_dur,
                    target_dbfs=float(preset_cfg["room_tone_dbfs"]),
                    fade_sec=float(preset_cfg["room_tone_fade_sec"]),
                    out_label="a_rt",
                )
                run_cmd(
                    [
                        ffmpeg,
                        "-y",
                        "-i",
                        str(raw_concat),
                        "-filter_complex",
                        fc,
                        "-map",
                        "0:v",
                        "-map",
                        "[a_rt]",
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
                        str(rt_concat),
                    ],
                    check=True,
                )
                audio_source = rt_concat

        ln_filter = build_two_pass_loudnorm_filter(audio_source, target_lufs=target_lufs, true_peak=-1.0, lra=9.0)
        run_cmd(
            [
                ffmpeg,
                "-y",
                "-i",
                str(audio_source),
                "-af",
                ln_filter,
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
    p_an.add_argument("--words", default=None, help="palavras.json opcional para pontuar ganchos com transcrição real.")
    p_an.add_argument("--srt", default=None, help="Arquivo .srt opcional para pontuar ganchos com transcrição real.")
    p_an.add_argument("--transcribe", action="store_true", help="Tenta transcrever com faster-whisper (opcional).")
    p_an.add_argument("--words-out", default="work/podcast_words.json")

    p_cut = sub.add_parser("cut", help="Renderiza vídeo vertical 9:16 removendo silêncios da EDL.")
    p_cut.add_argument("video")
    p_cut.add_argument("--edl", required=True)
    p_cut.add_argument("--out", required=True)
    p_cut.add_argument("--focus-x", type=float, default=0.5)
    p_cut.add_argument("--viral-preset", choices=["off", "retencao_dinamica"], default="off")
    p_cut.add_argument("--skip-qa", action="store_true", help="Pula a auditoria QA automática (Portão 5).")
    p_cut.add_argument("--force", action="store_true", help="Permite exit code 0 mesmo se o QA reprovar (apenas rascunho).")
    p_cut.add_argument("--qa-report", default=None, help="Salva relatório JSON do QA neste caminho.")

    args = parser.parse_args()
    if args.command == "analyze":
        vp = Path(args.video).resolve()
        duration, silences = detect_silences(vp, threshold_db=args.threshold_db, min_silence_sec=args.min_silence)
        keeps = compute_keep_segments(silences, duration)
        words = load_transcript_words(
            words_path=Path(args.words).resolve() if args.words else None,
            srt_path=Path(args.srt).resolve() if args.srt else None,
        )
        if not words and args.transcribe:
            if has_faster_whisper():
                words = transcribe_optional(vp)
                save_json(Path(args.words_out).resolve(), {"words": words, "word_tokens": len(words)})
                print(f"[OK] Transcrição salva em {args.words_out} ({len(words)} palavras).")
            else:
                print("[INFO] faster-whisper não instalado; importe um SRT/--words ou instale `requirements-optional.txt`.")
        clips = build_candidate_clips(duration, words)
        edl: dict[str, Any] = {
            "schema_version": "1.0.0",
            "source_video": str(vp),
            "source_duration_sec": round(duration, 3),
            "silence_threshold_db": args.threshold_db,
            "min_silence_sec": args.min_silence,
            "silences_detected": silences,
            "keep_segments": keeps,
            "clips": clips,
        }
        errs = validate_against_schema(edl, "podcast_edl.schema.json")
        if errs:
            raise SystemExit(f"[ERRO] EDL inválida: {errs}")
        save_json(Path(args.out_edl).resolve(), edl)
        src_mode = clips[0]["score_source"] if clips else "default_no_transcript"
        print(f"[OK] EDL salva em {args.out_edl} ({len(silences)} silêncios, {len(keeps)} trechos úteis, {len(clips)} clipes, score={src_mode}).")
        return 0

    edl_data = load_json(Path(args.edl).resolve())
    out_file = render_tight_vertical_cut(
        Path(args.video).resolve(),
        edl_data.get("keep_segments", []),
        Path(args.out).resolve(),
        focus_x=args.focus_x,
        viral_preset=args.viral_preset,
    )
    print(f"[OK] Corte vertical sem silêncios salvo em: {out_file}")
    if not args.skip_qa:
        qa = run_media_qa(
            out_file,
            expected_format="9:16",
            target_lufs=-14.0,
            report_out=Path(args.qa_report).resolve() if args.qa_report else None,
        )
        if not qa["passed"] and not args.force:
            print("[QA] Bloqueado (Portão 5): corrija as falhas acima ou use --force para rascunho.")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
