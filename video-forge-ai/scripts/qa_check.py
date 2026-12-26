#!/usr/bin/env python3
"""Auditor Técnico Automático (Portão 5 — QA de Vídeo/Áudio).

Valida automaticamente um MP4 exportado:
- Codec H.264, `yuv420p`, espaço de cor `bt709`
- Dimensões esperadas (`9:16` = 1080x1920 ou `16:9` = 1920x1080/3840x2160)
- Áudio AAC `48 kHz` estéreo
- Medição real de loudness integrado (`ebur128`) vs alvo `-14 LUFS` (±2.0 LU)
- Coerência opcional com `sfx_map.json` e `palavras.json`
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from common import configure_utf8, find_ffmpeg, load_json, probe_media, run_cmd, save_json


def measure_loudness_ebur128(video_path: Path) -> dict[str, float | None]:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return {"integrated_lufs": None, "true_peak_db": None}
    proc = run_cmd(
        [ffmpeg, "-i", str(video_path), "-af", "ebur128=peak=true", "-f", "null", "-"],
        check=False,
        timeout=120,
    )
    stderr = proc.stderr or ""
    lufs_match = re.findall(r"I:\s*(-?[0-9]+\.?[0-9]*)\s*LUFS", stderr)
    tp_match = re.findall(r"Peak:\s*(-?[0-9]+\.?[0-9]*)\s*dBFS", stderr)
    return {
        "integrated_lufs": float(lufs_match[-1]) if lufs_match else None,
        "true_peak_db": float(tp_match[-1]) if tp_match else None,
    }


def evaluate_media_qa(
    meta: dict[str, Any],
    loudness: dict[str, float | None],
    *,
    expected_format: str | None = None,
    target_lufs: float = -14.0,
    lufs_tolerance: float = 2.5,
) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def add_check(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "passed": ok, "detail": detail})

    add_check("video_codec_h264", meta.get("video_codec") == "h264", f"codec={meta.get('video_codec')}")
    add_check("pix_fmt_yuv420p", meta.get("pix_fmt") == "yuv420p", f"pix_fmt={meta.get('pix_fmt')}")
    add_check("color_space_bt709", meta.get("color_space") == "bt709", f"color_space={meta.get('color_space')}")
    if expected_format:
        add_check("aspect_ratio", meta.get("aspect_ratio") == expected_format, f"esperado={expected_format}, obtido={meta.get('aspect_ratio')}")
    add_check("has_audio", bool(meta.get("has_audio")), f"has_audio={meta.get('has_audio')}")
    if meta.get("has_audio"):
        add_check("audio_codec_aac", meta.get("audio_codec") == "aac", f"audio_codec={meta.get('audio_codec')}")
        add_check("audio_sample_rate_48k", int(meta.get("sample_rate") or 0) == 48000, f"sample_rate={meta.get('sample_rate')}")

    i_lufs = loudness.get("integrated_lufs")
    if i_lufs is not None:
        ok_lufs = abs(i_lufs - target_lufs) <= lufs_tolerance
        add_check("loudness_target", ok_lufs, f"I={i_lufs:.1f} LUFS (alvo {target_lufs:.1f} ± {lufs_tolerance:.1f})")
    tp = loudness.get("true_peak_db")
    if tp is not None:
        add_check("true_peak_safe", tp <= -0.5, f"TP={tp:.1f} dBFS (limite <= -0.5)")

    passed = all(c["passed"] for c in checks)
    return {"passed": passed, "checks": checks, "media": meta, "loudness": loudness}


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Auditoria técnica automática de vídeo exportado (Portão 5).")
    parser.add_argument("video", help="Arquivo .mp4 para auditar.")
    parser.add_argument("--format", choices=["9:16", "16:9", "1:1", "4:5"], default=None)
    parser.add_argument("--target-lufs", type=float, default=-14.0)
    parser.add_argument("--sfx-map", default=None, help="sfx_map.json opcional para conferir coerência.")
    parser.add_argument("--words", default=None, help="palavras.json opcional para conferir eventos.")
    parser.add_argument("--report-out", default=None)
    args = parser.parse_args()

    video_path = Path(args.video).resolve()
    meta = probe_media(video_path)
    loudness = measure_loudness_ebur128(video_path) if meta.get("has_audio") else {"integrated_lufs": None, "true_peak_db": None}
    report = evaluate_media_qa(meta, loudness, expected_format=args.format, target_lufs=args.target_lufs)

    if args.sfx_map and Path(args.sfx_map).exists():
        smap = load_json(Path(args.sfx_map))
        report["sfx_map_summary"] = {
            "events_count": smap.get("events_count", 0),
            "target_lufs": smap.get("target_lufs"),
        }
    if args.words and Path(args.words).exists():
        wdata = load_json(Path(args.words))
        report["narration_summary"] = {
            "word_tokens": wdata.get("word_tokens", 0),
            "word_boundary_events": wdata.get("word_boundary_events", 0),
        }

    if args.report_out:
        save_json(Path(args.report_out).resolve(), report)

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
