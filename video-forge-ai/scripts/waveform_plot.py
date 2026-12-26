#!/usr/bin/env python3
"""Gera gráfico visual da forma de onda (waveform) + marcadores de SFX em PNG.

Usa o filtro nativo `showwavespic` do FFmpeg (funciona sem Matplotlib/NumPy!) e,
quando `sfx_map.json` + Pillow estiverem disponíveis, desenha marcadores coloridos
exatamente nos timestamps de cada efeito sonoro.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from common import configure_utf8, find_ffmpeg, load_json, probe_media, run_cmd


def render_waveform_png(
    audio_path: Path,
    out_png: Path,
    *,
    width: int = 1600,
    height: int = 360,
    sfx_map_path: Path | None = None,
) -> Path:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg não encontrado.")

    out_png.parent.mkdir(parents=True, exist_ok=True)
    run_cmd(
        [
            ffmpeg,
            "-y",
            "-i",
            str(audio_path),
            "-filter_complex",
            f"color=c=0x1C1E22:s={width}x{height}[bg];showwavespic=s={width}x{height}:colors=0xE5D64B[fg];[bg][fg]overlay=format=auto",
            "-frames:v",
            "1",
            str(out_png),
        ],
        check=True,
    )

    if sfx_map_path and sfx_map_path.exists():
        try:
            from PIL import Image, ImageDraw  # type: ignore

            smap: dict[str, Any] = load_json(sfx_map_path)
            duration = float(smap.get("duration_sec") or 0.0)
            if duration <= 0:
                duration = float(probe_media(audio_path)["duration_sec"])
            if duration > 0:
                img = Image.open(out_png).convert("RGBA")
                draw = ImageDraw.Draw(img, "RGBA")
                for ev in smap.get("events", []):
                    t = float(ev.get("time_sec", ev.get("time", 0.0)))
                    x = int(max(0, min(width - 1, (t / duration) * width)))
                    draw.line([(x, 0), (x, height)], fill=(201, 72, 80, 210), width=2)
                    draw.text((min(width - 90, x + 4), 8), str(ev.get("type", "sfx"))[:10], fill=(244, 240, 232, 235))
                img.convert("RGB").save(out_png, optimize=True)
        except ImportError:
            pass
    return out_png


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Gera waveform PNG com marcadores de SFX.")
    parser.add_argument("audio", help="Arquivo .wav, .mp3 ou .mp4 com áudio.")
    parser.add_argument("--sfx-map", default=None, help="sfx_map.json opcional.")
    parser.add_argument("--out", default="work/waveform.png")
    parser.add_argument("--width", type=int, default=1600)
    parser.add_argument("--height", type=int, default=360)
    args = parser.parse_args()

    res = render_waveform_png(
        Path(args.audio).resolve(),
        Path(args.out).resolve(),
        width=args.width,
        height=args.height,
        sfx_map_path=Path(args.sfx_map).resolve() if args.sfx_map else None,
    )
    print(f"[OK] Gráfico de áudio salvo em: {res}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
