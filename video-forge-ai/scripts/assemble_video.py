#!/usr/bin/env python3
"""Módulo D — Montador Dual-Format (9:16 Vertical e 16:9 Widescreen Longo).

Subcomandos:
- concat: valida e padroniza clipes (resolução, SAR 1:1, FPS, H.264 High yuv420p
  bt709, AAC 48 kHz estéreo, loudnorm) antes de concatenar em vídeo contínuo +
  exporta timestamps/capítulos.
- reframe: gera corte vertical 9:16 a partir de master 16:9 com crop estático
  parametrizado por foco horizontal (`--focus-x`), sem barras pretas nem distorção.
"""

from __future__ import annotations

import argparse
import tempfile
from pathlib import Path
from typing import Any

from common import (
    build_two_pass_loudnorm_filter,
    configure_utf8,
    find_ffmpeg,
    load_json,
    probe_media,
    read_render_manifest,
    run_cmd,
    validate_against_schema,
    write_render_manifest,
)
from qa_check import run_media_qa


def format_timestamp(seconds: float) -> str:
    sec = max(0, int(round(seconds)))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"


def build_chapters_text(entries: list[tuple[float, str]]) -> str:
    """Gera lista de capítulos compatível com YouTube (começando em 00:00)."""
    if not entries:
        return ""
    lines = []
    for idx, (ts, title) in enumerate(entries):
        stamp = "00:00" if idx == 0 else format_timestamp(ts)
        lines.append(f"{stamp} {title}")
    return "\n".join(lines) + "\n"


def normalize_clip(
    src: Path,
    dst: Path,
    *,
    width: int,
    height: int,
    fps: int,
    sample_rate: int = 48000,
    target_lufs: float = -14.0,
) -> None:
    """Padroniza vídeo e áudio para concatenação estável sem travamentos/dessincronia."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg não encontrado.")
    meta = probe_media(src)
    vf = (
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},setsar=1,fps={fps},format=yuv420p"
    )
    cmd = [ffmpeg, "-y", "-i", str(src)]
    target_dur = float(meta.get("duration_sec") or 0.0)
    if meta["has_audio"]:
        af_filter = build_two_pass_loudnorm_filter(
            src,
            target_lufs=target_lufs,
            true_peak=-1.0,
            lra=9.0,
            trim_to_sec=target_dur if target_dur > 0 else None,
        )
    else:
        cmd.extend(["-f", "lavfi", "-i", f"anullsrc=channel_layout=stereo:sample_rate={sample_rate}"])
        af_filter = "anull"
    cmd.extend(
        [
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-profile:v",
            "high",
            "-preset",
            "medium",
            "-crf",
            "20",
            "-color_range",
            "tv",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-colorspace",
            "bt709",
            "-af",
            af_filter,
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            str(sample_rate),
            "-ac",
            "2",
            *(["-t", f"{target_dur:.3f}"] if target_dur > 0 else []),
            "-movflags",
            "+faststart",
            str(dst),
        ]
    )
    run_cmd(cmd, check=True)


def concat_from_manifest(manifest_path: Path, out_path: Path, chapters_out: Path | None = None) -> dict[str, Any]:
    plan = load_json(manifest_path)
    errors = validate_against_schema(plan, "scene_plan.schema.json")
    if errors:
        raise ValueError(f"Manifesto scene_plan inválido: {errors}")

    base_dir = manifest_path.parent
    width = int(plan["width"])
    height = int(plan["height"])
    fps = int(plan["fps"])
    target_lufs = float(plan["target_lufs"])
    sample_rate = int(plan.get("audio_sample_rate", 48000))

    raw_items: list[tuple[Path, str | None]] = []
    if plan.get("intro_clip"):
        raw_items.append((Path(plan["intro_clip"]), "Introdução"))
    for clip in plan["clips"]:
        p = Path(clip["path"])
        if not p.is_absolute():
            p = (base_dir / p).resolve() if (base_dir / p).exists() else p.resolve()
        raw_items.append((p, clip.get("chapter_title")))
    if plan.get("outro_clip"):
        raw_items.append((Path(plan["outro_clip"]), "Encerramento"))

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg não encontrado.")

    chapters: list[tuple[float, str]] = []
    elapsed = 0.0
    with tempfile.TemporaryDirectory(prefix="vf_concat_") as tmpdir:
        tmp = Path(tmpdir)
        list_lines: list[str] = []
        for idx, (src, title) in enumerate(raw_items):
            if not src.exists():
                raise FileNotFoundError(f"Clipe não encontrado: {src}")
            norm_path = tmp / f"clip_{idx:03d}.mp4"
            normalize_clip(
                src,
                norm_path,
                width=width,
                height=height,
                fps=fps,
                sample_rate=sample_rate,
                target_lufs=target_lufs,
            )
            norm_meta = probe_media(norm_path)
            if title:
                chapters.append((elapsed, title))
            elapsed += float(norm_meta["duration_sec"])
            escaped = norm_path.as_posix().replace("'", "'\\''")
            list_lines.append(f"file '{escaped}'")

        list_file = tmp / "concat.txt"
        list_file.write_text("\n".join(list_lines) + "\n", encoding="utf-8")
        out_path.parent.mkdir(parents=True, exist_ok=True)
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
                "-movflags",
                "+faststart",
                str(out_path),
            ],
            check=True,
        )

    chapters_text = build_chapters_text(chapters)
    if chapters_out and chapters_text:
        chapters_out.parent.mkdir(parents=True, exist_ok=True)
        chapters_out.write_text(chapters_text, encoding="utf-8")

    input_cap_states = [bool((read_render_manifest(src) or {}).get("captions_burned")) for src, _ in raw_items]
    any_burned = any(input_cap_states)
    mixed_captions = any_burned and not all(input_cap_states)
    if mixed_captions:
        print("[AVISO] concat misturou clipes com e sem legenda queimada nos manifestos .render.json.")
    rm_path = write_render_manifest(
        out_path,
        viral_preset="off",
        captions_burned=any_burned,
        caption_style="propagated" if any_burned else None,
        source="assemble_video",
        extra={"mixed_captions": mixed_captions} if mixed_captions else None,
    )

    return {
        "output": str(out_path),
        "clips_count": len(raw_items),
        "duration_sec": round(elapsed, 3),
        "chapters": chapters,
        "captions_burned": any_burned,
        "render_manifest": str(rm_path),
    }


def compute_reframe_crop(src_w: int, src_h: int, target_w: int, target_h: int, focus_x: float = 0.5) -> tuple[int, int, int, int]:
    """Calcula recorte sem barras pretas e sem distorção para adaptar 16:9 -> 9:16."""
    target_ratio = target_w / target_h
    src_ratio = src_w / src_h
    if src_ratio > target_ratio:
        crop_h = src_h
        crop_w = int(round(src_h * target_ratio))
        max_x = max(0, src_w - crop_w)
        x = int(round(max_x * max(0.0, min(1.0, focus_x))))
        y = 0
    else:
        crop_w = src_w
        crop_h = int(round(src_w / target_ratio))
        x = 0
        y = max(0, (src_h - crop_h) // 2)
    # Garantir dimensões pares para yuv420p
    crop_w -= crop_w % 2
    crop_h -= crop_h % 2
    x -= x % 2
    y -= y % 2
    return crop_w, crop_h, x, y


def reframe_to_vertical(
    src: Path,
    dst: Path,
    *,
    start: float = 0.0,
    duration: float | None = None,
    focus_x: float = 0.5,
    width: int = 1080,
    height: int = 1920,
    target_lufs: float = -14.0,
) -> dict[str, Any]:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg não encontrado.")
    meta = probe_media(src)
    crop_w, crop_h, x, y = compute_reframe_crop(meta["width"], meta["height"], width, height, focus_x=focus_x)
    cmd = [ffmpeg, "-y", "-ss", f"{start:.3f}", "-i", str(src)]
    if duration is not None:
        cmd.extend(["-t", f"{duration:.3f}"])
    cmd.extend(
        [
            "-vf",
            f"crop={crop_w}:{crop_h}:{x}:{y},scale={width}:{height},setsar=1,format=yuv420p",
            "-c:v",
            "libx264",
            "-profile:v",
            "high",
            "-preset",
            "medium",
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
            "-af",
            build_two_pass_loudnorm_filter(
                src,
                target_lufs=target_lufs,
                true_peak=-1.0,
                lra=9.0,
                start_sec=start,
                duration_sec=duration,
            ),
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
            str(dst),
        ]
    )
    dst.parent.mkdir(parents=True, exist_ok=True)
    run_cmd(cmd, check=True)
    return {"output": str(dst), "crop": [crop_w, crop_h, x, y], "target": [width, height]}


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Montagem Dual-Format (concat / reframe).")
    sub = parser.add_subparsers(dest="command", required=True)

    p_concat = sub.add_parser("concat", help="Padroniza e concatena clipes via scene_plan.json.")
    p_concat.add_argument("--manifest", required=True)
    p_concat.add_argument("--format", choices=["9:16", "16:9"], default=None)
    p_concat.add_argument("--out", required=True)
    p_concat.add_argument("--chapters-out", default=None)
    p_concat.add_argument("--skip-qa", action="store_true", help="Pula a auditoria QA automática (Portão 5).")
    p_concat.add_argument("--force", action="store_true", help="Permite exit code 0 mesmo se o QA reprovar (apenas rascunho).")
    p_concat.add_argument("--qa-report", default=None, help="Salva relatório JSON do QA neste caminho.")

    p_ref = sub.add_parser("reframe", help="Corta 16:9 para 9:16 sem barras pretas.")
    p_ref.add_argument("--input", required=True)
    p_ref.add_argument("--out", required=True)
    p_ref.add_argument("--start", type=float, default=0.0)
    p_ref.add_argument("--duration", type=float, default=None)
    p_ref.add_argument("--focus-x", type=float, default=0.5)
    p_ref.add_argument("--skip-qa", action="store_true", help="Pula a auditoria QA automática (Portão 5).")
    p_ref.add_argument("--force", action="store_true", help="Permite exit code 0 mesmo se o QA reprovar (apenas rascunho).")
    p_ref.add_argument("--qa-report", default=None, help="Salva relatório JSON do QA neste caminho.")

    args = parser.parse_args()
    if args.command == "concat":
        res = concat_from_manifest(
            Path(args.manifest).resolve(),
            Path(args.out).resolve(),
            Path(args.chapters_out).resolve() if args.chapters_out else None,
        )
        print(f"[OK] Vídeo montado: {res['output']} ({res['clips_count']} clipes, {res['duration_sec']} s).")
        if not args.skip_qa:
            qa = run_media_qa(
                Path(res["output"]),
                expected_format=args.format,
                target_lufs=-14.0,
                report_out=Path(args.qa_report).resolve() if args.qa_report else None,
            )
            if not qa["passed"] and not args.force:
                print("[QA] Bloqueado (Portão 5): corrija as falhas acima ou use --force para rascunho.")
                return 1
        return 0

    res = reframe_to_vertical(
        Path(args.input).resolve(),
        Path(args.out).resolve(),
        start=args.start,
        duration=args.duration,
        focus_x=args.focus_x,
    )
    print(f"[OK] Reframe 9:16 concluído: {res['output']} (crop={res['crop']}).")
    if not args.skip_qa:
        qa = run_media_qa(
            Path(res["output"]),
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
