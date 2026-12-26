#!/usr/bin/env python3
"""Gerador de capa/título comic bold itálico com contorno grosso (100% Python + FFmpeg/ASS).

Não exige Pillow nem APIs pagas: gera `.ass` com contorno espesso, sombra dura,
itálico inclinado e duas cores (creme + acento laranja) e compõe via `ffmpeg libass`.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from ass_captions import format_ass_time, hex_to_ass_bgr
from common import configure_utf8, find_ffmpeg, run_cmd


def escape_ass_text(text: str) -> str:
    return text.replace("{", "").replace("}", "").replace("\\", "").strip()


def build_comic_cover_ass(
    line_top: str,
    line_accent: str,
    *,
    width: int = 1080,
    height: int = 1920,
    duration_sec: float = 2.4,
    margin_top_px: int = 230,
    font_name: str = "DejaVu Sans",
    font_size: int = 122,
    primary_hex: str = "#FFF4DC",
    accent_hex: str = "#FF8A1E",
    ink_hex: str = "#141416",
    comic_caption: str = "",
    onomatopoeia: str = "",
) -> str:
    """Gera script ASS com título comic bold itálico + selo/onomatopeia opcionais."""
    primary = hex_to_ass_bgr(primary_hex)
    accent = hex_to_ass_bgr(accent_hex)
    ink = hex_to_ass_bgr(ink_hex)
    cap_size = max(36, int(font_size * 0.36))
    ono_size = max(56, int(font_size * 0.68))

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
            f"Style: CoverTop,{font_name},{font_size},{primary},{primary},{ink},&H80000000,-1,-1,0,0,100,100,-2,0,1,13,8,8,60,60,{margin_top_px},1",
            f"Style: CoverAccent,{font_name},{int(font_size * 1.06)},{accent},{accent},{ink},&H80000000,-1,-1,0,0,100,100,-2,0,1,14,9,8,60,60,{margin_top_px + int(font_size * 1.02)},1",
            f"Style: CaptionBadge,{font_name},{cap_size},{ink},{ink},{primary},&H00000000,-1,0,0,0,100,100,2,0,3,16,0,2,80,80,440,1",
            f"Style: Onomatopoeia,{font_name},{ono_size},{accent},{accent},{ink},&H90000000,-1,-1,0,0,105,105,1,0,1,10,6,9,70,70,{max(140, margin_top_px - 30)},1",
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ]
    )

    events: list[str] = []
    end_t = format_ass_time(duration_sec)
    top_clean = escape_ass_text(line_top).upper()
    acc_clean = escape_ass_text(line_accent).upper()

    if top_clean:
        events.append(
            f"Dialogue: 2,0:00:00.00,{end_t},CoverTop,,0,0,0,,{{\\fad(80,180)\\fax-0.12\\fscx85\\fscy85\\t(0,180,\\fscx100\\fscy100)}}{top_clean}"
        )
    if acc_clean:
        events.append(
            f"Dialogue: 2,0:00:00.00,{end_t},CoverAccent,,0,0,0,,{{\\fad(120,180)\\fax-0.12\\frz-2\\fscx80\\fscy80\\t(60,240,\\fscx102\\fscy102)}}{acc_clean}"
        )
    if comic_caption:
        cap_clean = escape_ass_text(comic_caption).upper()
        events.append(
            f"Dialogue: 1,0:00:00.00,{end_t},CaptionBadge,,0,0,0,,{{\\fad(120,150)}}{cap_clean}"
        )
    if onomatopoeia:
        ono_clean = escape_ass_text(onomatopoeia).upper()
        events.append(
            f"Dialogue: 3,0:00:00.12,{end_t},Onomatopoeia,,0,0,0,,{{\\frz8\\fscx60\\fscy60\\t(0,140,\\fscx110\\fscy110)\\t(140,260,\\fscx100\\fscy100)\\fad(60,160)}}{ono_clean}"
        )
    return header + "\n" + "\n".join(events) + "\n"


def render_cover_png(
    out_png: Path,
    *,
    line_top: str,
    line_accent: str,
    background: Path | None = None,
    bg_hex: str = "#0B4F7A",
    accent_hex: str = "#FF8A1E",
    primary_hex: str = "#FFF4DC",
    ink_hex: str = "#141416",
    width: int = 1080,
    height: int = 1920,
    margin_top_px: int = 230,
) -> Path:
    """Renderiza PNG 1080x1920 da capa usando FFmpeg + libass (zero Pillow obrigatório)."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg não encontrado.")

    out_png.parent.mkdir(parents=True, exist_ok=True)
    ass_path = out_png.with_suffix(".ass")
    ass_text = build_comic_cover_ass(
        line_top,
        line_accent,
        width=width,
        height=height,
        duration_sec=2.0,
        margin_top_px=margin_top_px,
        primary_hex=primary_hex,
        accent_hex=accent_hex,
        ink_hex=ink_hex,
    )
    ass_path.write_text(ass_text, encoding="utf-8")
    esc = ass_path.resolve().as_posix().replace(":", r"\:")

    if background and background.exists():
        inputs = ["-i", str(background.resolve())]
        vf = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},ass='{esc}'"
    else:
        bg_color = bg_hex.lstrip("#")
        inputs = ["-f", "lavfi", "-i", f"color=c=0x{bg_color}:s={width}x{height}:d=1"]
        vf = f"vignette=PI/4,ass='{esc}'"

    run_cmd(
        [
            ffmpeg,
            "-y",
            *inputs,
            "-vf",
            vf,
            "-frames:v",
            "1",
            "-ss",
            "0.25",
            str(out_png.resolve()),
        ],
        check=True,
    )
    return out_png


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Gera capa estilo quadrinho/comic 2D em PNG + ASS.")
    parser.add_argument("--top", required=True, help="Linha superior do título (ex.: 'NEM PERDEU').")
    parser.add_argument("--accent", required=True, help="Linha destaque em cor quente (ex.: 'O FÔLEGO!').")
    parser.add_argument("--bg", default=None, help="Imagem de fundo opcional.")
    parser.add_argument("--bg-hex", default="#0B4F7A")
    parser.add_argument("--accent-hex", default="#FF8A1E")
    parser.add_argument("--primary-hex", default="#FFF4DC")
    parser.add_argument("--out", default="work/capa_comic.png")
    parser.add_argument("--width", type=int, default=1080)
    parser.add_argument("--height", type=int, default=1920)
    args = parser.parse_args()

    out = render_cover_png(
        Path(args.out).resolve(),
        line_top=args.top,
        line_accent=args.accent,
        background=Path(args.bg).resolve() if args.bg else None,
        bg_hex=args.bg_hex,
        accent_hex=args.accent_hex,
        primary_hex=args.primary_hex,
        width=args.width,
        height=args.height,
    )
    print(f"[OK] Capa comic salva em: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
