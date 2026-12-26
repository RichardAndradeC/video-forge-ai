#!/usr/bin/env python3
"""Gerador de legendas ASS estilo karaokê (9:16 e 16:9) para queima nativa via FFmpeg.

Aceita `palavras.json` (edge-tts / faster-whisper) ou `.srt`, mantendo blocos
de até 2 linhas dentro das zonas seguras (`9:16`: margem inferior >= 320px).
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Any

from common import configure_utf8, find_ffmpeg, load_json, run_cmd


def format_ass_time(seconds: float) -> str:
    sec = max(0.0, seconds)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    cs = int(round((sec - int(sec)) * 100))
    if cs >= 100:
        cs -= 100
        s += 1
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def hex_to_ass_bgr(hex_color: str, alpha: str = "00") -> str:
    clean = hex_color.strip().lstrip("#")
    if len(clean) != 6:
        clean = "E5D64B"
    r, g, b = clean[0:2], clean[2:4], clean[4:6]
    return f"&H{alpha}{b}{g}{r}".upper()


def parse_srt(raw: str) -> list[dict[str, Any]]:
    """Converte SRT simples em eventos de palavra estimados linearmente."""
    words: list[dict[str, Any]] = []
    blocks = re.split(r"\r?\n\r?\n", raw.strip())
    time_re = re.compile(r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})")

    def _to_sec(h: str, m: str, s: str, ms: str) -> float:
        return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0

    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        t_idx = next((i for i, ln in enumerate(lines) if time_re.search(ln)), None)
        if t_idx is None:
            continue
        m = time_re.search(lines[t_idx])
        assert m is not None
        start = _to_sec(*m.groups()[:4])
        end = _to_sec(*m.groups()[4:])
        text = " ".join(lines[t_idx + 1 :]).strip()
        tokens = text.split()
        if not tokens:
            continue
        step = max(0.05, (end - start) / len(tokens))
        for i, tok in enumerate(tokens):
            w_start = start + i * step
            words.append({"text": tok, "start": round(w_start, 3), "end": round(w_start + step, 3)})
    return words


def build_ass_karaoke(
    words: list[dict[str, Any]],
    *,
    width: int = 1080,
    height: int = 1920,
    font_name: str = "Inter",
    font_size: int = 58,
    primary_hex: str = "#F4F0E8",
    highlight_hex: str = "#E5D64B",
    outline_hex: str = "#16181C",
    max_words_per_line: int = 4,
    margin_v: int = 380,
) -> str:
    primary = hex_to_ass_bgr(primary_hex)
    secondary = hex_to_ass_bgr(highlight_hex)
    outline = hex_to_ass_bgr(outline_hex)
    header = "\n".join(
        [
            "[Script Info]",
            "ScriptType: v4.00+",
            f"PlayResX: {width}",
            f"PlayResY: {height}",
            "ScaledBorderAndShadow: yes",
            "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
            f"Style: Default,{font_name},{font_size},{primary},{secondary},{outline},&H80000000,-1,0,0,0,100,100,0,0,1,4,2,2,96,96,{margin_v},1",
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ]
    )
    events: list[str] = []
    for i in range(0, len(words), max_words_per_line):
        chunk = words[i : i + max_words_per_line]
        if not chunk:
            continue
        start = float(chunk[0]["start"])
        end = float(chunk[-1]["end"]) + 0.12
        karaoke_parts = []
        for w in chunk:
            dur_cs = max(8, int(round((float(w["end"]) - float(w["start"])) * 100)))
            safe_txt = str(w["text"]).replace("{", "").replace("}", "")
            karaoke_parts.append(f"{{\\kf{dur_cs}}}{safe_txt}")
        line_text = " ".join(karaoke_parts)
        events.append(f"Dialogue: 0,{format_ass_time(start)},{format_ass_time(end)},Default,,0,0,0,,{line_text}")
    return header + "\n" + "\n".join(events) + "\n"


def burn_ass_into_video(video_path: Path, ass_path: Path, out_mp4: Path) -> None:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg não encontrado.")
    esc = ass_path.resolve().as_posix().replace(":", r"\:")
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    run_cmd(
        [
            ffmpeg,
            "-y",
            "-i",
            str(video_path),
            "-vf",
            f"ass='{esc}'",
            "-c:v",
            "libx264",
            "-profile:v",
            "high",
            "-pix_fmt",
            "yuv420p",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-colorspace",
            "bt709",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(out_mp4),
        ],
        check=True,
    )


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Gera legendas ASS karaokê e opcionalmente queima no MP4.")
    parser.add_argument("input", help="palavras.json ou arquivo .srt.")
    parser.add_argument("--out-ass", required=True, help="Caminho do arquivo .ass de saída.")
    parser.add_argument("--format", choices=["9:16", "16:9"], default="9:16")
    parser.add_argument("--highlight", default="#E5D64B")
    parser.add_argument("--burn-video", default=None, help="MP4 opcional para queimar a legenda.")
    parser.add_argument("--out-video", default=None, help="MP4 de saída com legenda queimada.")
    args = parser.parse_args()

    inp = Path(args.input).resolve()
    if inp.suffix.lower() == ".json":
        data = load_json(inp)
        words = data.get("words", data if isinstance(data, list) else [])
    else:
        words = parse_srt(inp.read_text(encoding="utf-8"))

    w, h, mv = (1080, 1920, 380) if args.format == "9:16" else (1920, 1080, 110)
    ass_text = build_ass_karaoke(words, width=w, height=h, highlight_hex=args.highlight, margin_v=mv)
    ass_path = Path(args.out_ass).resolve()
    ass_path.parent.mkdir(parents=True, exist_ok=True)
    ass_path.write_text(ass_text, encoding="utf-8")
    print(f"[OK] Legenda ASS salva: {ass_path} ({len(words)} palavras).")

    if args.burn_video and args.out_video:
        burn_ass_into_video(Path(args.burn_video).resolve(), ass_path, Path(args.out_video).resolve())
        print(f"[OK] Legenda queimada em: {args.out_video}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
