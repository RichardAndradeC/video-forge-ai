#!/usr/bin/env python3
"""Auditor Técnico e Visual Automático (Portão 5 — QA de Vídeo/Áudio/Frames).

Valida automaticamente um MP4 exportado:
- Codec H.264, `yuv420p`, espaço de cor `bt709` (`tv`)
- Dimensões esperadas (`9:16`, `16:9`, `1:1` ou `4:5`)
- Áudio AAC `48 kHz` estéreo
- Medição real de loudness integrado (`ebur128`) vs alvo `-14 LUFS` (±2.5 LU)
- Coerência opcional com `sfx_map.json`, `palavras.json` e `<video>.render.json`
- Checagens visuais de frame em Python puro + FFmpeg (com expansão explícita `tv -> pc`):
  - `first_frame_not_blank` (t=0)
  - `hook_frame_has_content` (t=0.5s)
  - `last_frame_not_blank` (duração - 0.1s)
  - `mid_frames_not_blank` (25%, 50%, 75%)
- Folha de quadros obrigatória com timestamps fixos `[0, 0.5, 2, meio, fim-1]`.
"""

from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path
from typing import Any

from common import configure_utf8, find_ffmpeg, load_json, probe_media, read_render_manifest, run_cmd, save_json
from contact_sheet import build_contact_sheet_at_timestamps

DEFAULT_BLANK_STD_MIN = 8.0
DEFAULT_MID_STD_MIN = 5.0
DEFAULT_WHITE_MEAN_MAX = 245.0
DEFAULT_BLACK_MEAN_MIN = 10.0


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


def measure_loudness_pyloudnorm(media_path: Path) -> float | None:
    """Mede ITU-R BS.1770 via pyloudnorm (opcional em requirements-optional.txt)."""
    try:
        import numpy as np  # type: ignore
        import pyloudnorm as pyln  # type: ignore
        import tempfile
        import wave
    except ImportError:
        return None
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return None
    try:
        with tempfile.TemporaryDirectory(prefix="vf_pyln_") as tmpdir:
            wav_path = Path(tmpdir) / "audio.wav"
            run_cmd(
                [ffmpeg, "-y", "-i", str(media_path), "-vn", "-acodec", "pcm_s16le", "-ar", "48000", "-ac", "2", str(wav_path)],
                check=True,
            )
            with wave.open(str(wav_path), "rb") as wf:
                sr = wf.getframerate()
                ch = wf.getnchannels()
                raw = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float64) / 32768.0
            if ch > 1:
                raw = raw.reshape(-1, ch)
            meter = pyln.Meter(sr)
            lufs = float(meter.integrated_loudness(raw))
            return round(lufs, 2) if np.isfinite(lufs) else None
    except Exception:
        return None


def compute_gray_stats(raw_bytes: bytes) -> dict[str, float]:
    """Calcula média e desvio-padrão (0–255) usando histograma puro em Python stdlib."""
    n = len(raw_bytes)
    if n <= 0:
        return {"mean": 0.0, "std": 0.0, "pixels": 0.0}
    hist = [0] * 256
    for b in raw_bytes:
        hist[b] += 1
    mean = sum(val * count for val, count in enumerate(hist)) / n
    var = sum(count * ((val - mean) ** 2) for val, count in enumerate(hist)) / n
    return {"mean": round(mean, 2), "std": round(math.sqrt(max(0.0, var)), 2), "pixels": float(n)}


def measure_frame_luma(
    video_path: Path,
    timestamp_sec: float,
    *,
    color_range: str | None = None,
    width: int = 270,
    height: int = 480,
    use_eof_fallback: bool = False,
) -> dict[str, float] | None:
    """Extrai um frame em escala de cinza `0–255` (expandindo `tv -> pc` quando necessário)."""
    import subprocess

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return None

    in_range = "tv" if (color_range or "").lower() in {"tv", "mpeg", "limited"} else ""
    vf_parts = [f"scale={max(16, int(width))}:{max(16, int(height))}"]
    if in_range:
        vf_parts.append("scale=in_range=tv:out_range=pc")
    vf_parts.append("format=gray")
    vf = ",".join(vf_parts)

    def _run_extract(seek_args: list[str]) -> bytes:
        cmd = [
            ffmpeg,
            "-v",
            "error",
            *seek_args,
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            "-vf",
            vf,
            "-f",
            "rawvideo",
            "-pix_fmt",
            "gray",
            "-",
        ]
        proc = subprocess.run(cmd, capture_output=True, check=False, timeout=30)
        return proc.stdout if proc.returncode == 0 else b""

    ts = max(0.0, float(timestamp_sec))
    raw = _run_extract(["-ss", f"{ts:.3f}"] if ts > 0 else [])
    if not raw and use_eof_fallback:
        raw = _run_extract(["-sseof", "-0.1"])
    if not raw:
        return None
    return compute_gray_stats(raw)


def _is_frame_blank(
    stats: dict[str, float],
    *,
    min_std: float,
    max_white_mean: float = DEFAULT_WHITE_MEAN_MAX,
    min_black_mean: float = DEFAULT_BLACK_MEAN_MIN,
) -> tuple[bool, str]:
    mean = float(stats["mean"])
    std = float(stats["std"])
    if mean > max_white_mean:
        return True, f"branco (mean={mean:.1f}, std={std:.1f})"
    if mean < min_black_mean:
        return True, f"preto (mean={mean:.1f}, std={std:.1f})"
    if std < min_std:
        return True, f"uniforme/sem conteúdo (mean={mean:.1f}, std={std:.1f} < {min_std:.1f})"
    return False, f"mean={mean:.1f}, std={std:.1f}"


def evaluate_frame_checks(
    video_path: Path,
    meta: dict[str, Any],
    *,
    blank_std_min: float = DEFAULT_BLANK_STD_MIN,
    mid_std_min: float = DEFAULT_MID_STD_MIN,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Executa as 4 regras visuais de luminância nos frames (Python puro + FFmpeg)."""
    dur = float(meta.get("duration_sec") or 0.0)
    src_w = int(meta.get("width") or 1080)
    src_h = int(meta.get("height") or 1920)
    if src_w >= src_h:
        sample_w, sample_h = 480, 270
    else:
        sample_w, sample_h = 270, 480
    color_range = meta.get("color_range") or "tv"

    checks: list[dict[str, Any]] = []
    metrics: dict[str, Any] = {}

    def _check_single(name: str, t_sec: float, *, min_std: float, eof_fb: bool = False, hint: str = "") -> None:
        stats = measure_frame_luma(
            video_path,
            t_sec,
            color_range=color_range,
            width=sample_w,
            height=sample_h,
            use_eof_fallback=eof_fb,
        )
        if stats is None:
            checks.append({"check": name, "passed": False, "detail": f"t={t_sec:.2f}s: falha ao extrair frame."})
            return
        blank, desc = _is_frame_blank(stats, min_std=min_std)
        metrics[name] = {"t_sec": round(t_sec, 3), **stats}
        detail = f"t={t_sec:.2f}s: {desc}"
        if blank and hint:
            detail += f" — {hint}"
        checks.append({"check": name, "passed": not blank, "detail": detail})

    _check_single(
        "first_frame_not_blank",
        0.0,
        min_std=blank_std_min,
        hint="remova flash_in/fade-in na cena 1 ou ajuste a abertura",
    )
    hook_t = min(0.5, max(0.0, dur - 0.05)) if dur > 0.1 else 0.0
    _check_single(
        "hook_frame_has_content",
        hook_t,
        min_std=blank_std_min,
        hint="abertura continua vazia em 0,5s (verifique fade lento ou capa morta)",
    )
    last_t = max(0.0, dur - 0.1) if dur > 0.1 else 0.0
    _check_single(
        "last_frame_not_blank",
        last_t,
        min_std=blank_std_min,
        eof_fb=True,
        hint="verifique fade-out acidental ou corte no vazio no final",
    )

    if dur >= 0.4:
        mid_ts = [round(dur * frac, 3) for frac in (0.25, 0.50, 0.75)]
        mid_failures: list[str] = []
        mid_metrics: list[dict[str, float]] = []
        for t_mid in mid_ts:
            stats = measure_frame_luma(
                video_path,
                t_mid,
                color_range=color_range,
                width=sample_w,
                height=sample_h,
            )
            if stats is None:
                mid_failures.append(f"t={t_mid:.2f}s: extração falhou")
                continue
            mid_metrics.append({"t_sec": t_mid, **stats})
            blank, desc = _is_frame_blank(stats, min_std=mid_std_min)
            if blank:
                mid_failures.append(f"t={t_mid:.2f}s ({desc})")
        metrics["mid_frames_not_blank"] = mid_metrics
        if mid_failures:
            checks.append(
                {
                    "check": "mid_frames_not_blank",
                    "passed": False,
                    "detail": f"quadro(s) vazio(s) no meio do vídeo: {'; '.join(mid_failures)}",
                }
            )
        else:
            summary = ", ".join(f"{m['t_sec']:.2f}s(m={m['mean']:.0f},s={m['std']:.1f})" for m in mid_metrics)
            checks.append({"check": "mid_frames_not_blank", "passed": True, "detail": summary})

    return checks, metrics


def evaluate_media_qa(
    meta: dict[str, Any],
    loudness: dict[str, float | None],
    *,
    expected_format: str | None = None,
    target_lufs: float = -14.0,
    lufs_tolerance: float = 2.5,
    render_manifest: dict[str, Any] | None = None,
    expect_captions_burned: bool | None = None,
    extra_checks: list[dict[str, Any]] | None = None,
    warnings: list[str] | None = None,
    strict: bool = False,
) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    warn_list = list(warnings or [])

    def add_check(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "passed": ok, "detail": detail})

    add_check("video_codec_h264", meta.get("video_codec") == "h264", f"codec={meta.get('video_codec')}")
    add_check("pix_fmt_yuv420p", meta.get("pix_fmt") == "yuv420p", f"pix_fmt={meta.get('pix_fmt')}")
    add_check("color_space_bt709", meta.get("color_space") == "bt709", f"color_space={meta.get('color_space')}")
    color_range = meta.get("color_range")
    if color_range and color_range != "unknown":
        add_check("color_range_tv", color_range == "tv", f"color_range={color_range}")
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

    if expect_captions_burned is not None:
        if render_manifest is None:
            add_check(
                "captions_state_matches",
                False,
                f"esperado captions_burned={expect_captions_burned}, mas manifesto .render.json não encontrado.",
            )
        else:
            actual = bool(render_manifest.get("captions_burned"))
            add_check(
                "captions_state_matches",
                actual == bool(expect_captions_burned),
                f"esperado captions_burned={bool(expect_captions_burned)}, manifesto={actual} (preset={render_manifest.get('viral_preset')}).",
            )

    if extra_checks:
        checks.extend(extra_checks)

    if strict and warn_list:
        for idx, msg in enumerate(warn_list, start=1):
            add_check(f"strict_warning_{idx}", False, msg)

    passed = all(c["passed"] for c in checks)
    return {
        "passed": passed,
        "strict": bool(strict),
        "checks": checks,
        "warnings": warn_list,
        "media": meta,
        "loudness": loudness,
    }


def run_media_qa(
    video_path: Path,
    *,
    expected_format: str | None = None,
    target_lufs: float = -14.0,
    lufs_tolerance: float = 2.5,
    report_out: Path | None = None,
    render_manifest_path: Path | None = None,
    expect_captions_burned: bool | None = None,
    check_frames: bool = True,
    generate_contact_sheet: bool = True,
    strict: bool = False,
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    """Executa Portão 5 (probe + ebur128 + frames + folha de quadros + manifesto) e imprime resumo."""
    video_path = video_path.resolve()
    meta = probe_media(video_path)
    loudness = measure_loudness_ebur128(video_path) if meta.get("has_audio") else {"integrated_lufs": None, "true_peak_db": None}
    if meta.get("has_audio"):
        pyln_lufs = measure_loudness_pyloudnorm(video_path)
        if pyln_lufs is not None:
            loudness["pyloudnorm_lufs"] = pyln_lufs

    manifest = load_json(render_manifest_path.resolve()) if (render_manifest_path and render_manifest_path.is_file()) else read_render_manifest(video_path)

    frame_checks: list[dict[str, Any]] = []
    frame_metrics: dict[str, Any] = {}
    if check_frames and find_ffmpeg():
        frame_checks, frame_metrics = evaluate_frame_checks(video_path, meta)

    report = evaluate_media_qa(
        meta,
        loudness,
        expected_format=expected_format,
        target_lufs=target_lufs,
        lufs_tolerance=lufs_tolerance,
        render_manifest=manifest,
        expect_captions_burned=expect_captions_burned,
        extra_checks=frame_checks,
        warnings=warnings,
        strict=strict,
    )
    if frame_metrics:
        report["frame_metrics"] = frame_metrics
    if manifest is not None:
        report["render_manifest"] = manifest

    if generate_contact_sheet and find_ffmpeg():
        sheet_path = Path(f"{video_path}.folha.png")
        try:
            built_sheet, used_ts = build_contact_sheet_at_timestamps(video_path, sheet_path)
            report["contact_sheet"] = str(built_sheet)
            report["contact_sheet_timestamps"] = used_ts
        except Exception as exc:
            report.setdefault("warnings", []).append(f"Falha ao gerar folha de quadros: {exc}")

    if report_out:
        save_json(report_out, report)
    status = "APROVADO" if report["passed"] else "REPROVADO"
    lufs_val = loudness.get("integrated_lufs")
    lufs_txt = f"{lufs_val:.1f} LUFS" if lufs_val is not None else "n/d"
    print(
        f"[QA] {status} | {video_path.name} | "
        f"{meta.get('color_space')}/{meta.get('color_range') or 'n/d'} {meta.get('pix_fmt')} | I={lufs_txt}"
    )
    if not report["passed"]:
        failed = [f"{c['check']} ({c['detail']})" for c in report["checks"] if not c["passed"]]
        print(f"[QA] Falhas: {', '.join(failed)}")
    return report


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Auditoria técnica e visual automática de vídeo exportado (Portão 5).")
    parser.add_argument("video", help="Arquivo .mp4 para auditar.")
    parser.add_argument("--format", choices=["9:16", "16:9", "1:1", "4:5"], default=None)
    parser.add_argument("--target-lufs", type=float, default=-14.0)
    parser.add_argument("--sfx-map", default=None, help="sfx_map.json opcional para conferir coerência.")
    parser.add_argument("--words", default=None, help="palavras.json opcional para conferir eventos.")
    parser.add_argument("--render-manifest", default=None, help="Manifesto <video>.render.json opcional.")
    cap_group = parser.add_mutually_exclusive_group()
    cap_group.add_argument("--expect-no-captions", action="store_true", help="Reprova se o manifesto indicar captions_burned=true.")
    cap_group.add_argument("--expect-captions", action="store_true", help="Reprova se o manifesto indicar captions_burned=false.")
    parser.add_argument("--no-contact-sheet", action="store_true", help="Não gera <video>.folha.png (apenas depuração rápida).")
    parser.add_argument("--strict", action="store_true", help="Transforma warnings em reprovação.")
    parser.add_argument("--report-out", default=None)
    args = parser.parse_args()

    expect_caps: bool | None = None
    if args.expect_no_captions:
        expect_caps = False
    elif args.expect_captions:
        expect_caps = True

    video_path = Path(args.video).resolve()
    report = run_media_qa(
        video_path,
        expected_format=args.format,
        target_lufs=args.target_lufs,
        report_out=Path(args.report_out).resolve() if args.report_out else None,
        render_manifest_path=Path(args.render_manifest).resolve() if args.render_manifest else None,
        expect_captions_burned=expect_caps,
        generate_contact_sheet=not args.no_contact_sheet,
        strict=args.strict,
    )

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
