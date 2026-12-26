#!/usr/bin/env python3
"""Gera Folha de Quadros (Contact Sheet) para inspeção visual rápida no Portão 4.

Funciona 100% com FFmpeg (sem exigir Pillow) ou a partir de uma pasta de imagens
de preview. Ideal para revisão humana e para IAs com visão inspecionarem todo o
vídeo em uma única imagem.
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path

from common import configure_utf8, find_ffmpeg, probe_media, run_cmd


def build_grid_from_video(
    video_path: Path,
    out_png: Path,
    *,
    cols: int = 3,
    rows: int = 3,
    tile_width: int = 360,
) -> Path:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg não encontrado.")
    meta = probe_media(video_path)
    duration = max(0.5, float(meta["duration_sec"]))
    total_tiles = max(1, cols * rows)
    fps_val = total_tiles / duration

    out_png.parent.mkdir(parents=True, exist_ok=True)
    vf = f"fps={fps_val:.5f},scale={tile_width}:-1,tile={cols}x{rows}:margin=8:padding=6:color=0x1E2024"
    run_cmd(
        [
            ffmpeg,
            "-y",
            "-i",
            str(video_path),
            "-vf",
            vf,
            "-frames:v",
            "1",
            str(out_png),
        ],
        check=True,
    )
    return out_png


def build_grid_from_images(image_paths: list[Path], out_png: Path, *, cols: int = 3, tile_width: int = 360) -> Path:
    if not image_paths:
        raise ValueError("Nenhuma imagem fornecida para a folha de quadros.")
    rows = math.ceil(len(image_paths) / cols)
    try:
        from PIL import Image, ImageDraw  # type: ignore

        first = Image.open(image_paths[0]).convert("RGB")
        tile_h = max(1, int(round(first.height * (tile_width / first.width))))
        pad = 10
        canvas = Image.new("RGB", (cols * tile_width + (cols + 1) * pad, rows * tile_h + (rows + 1) * pad), (30, 32, 36))
        draw = ImageDraw.Draw(canvas)
        for idx, img_p in enumerate(image_paths):
            r, c = divmod(idx, cols)
            x = pad + c * (tile_width + pad)
            y = pad + r * (tile_h + pad)
            im = Image.open(img_p).convert("RGB").resize((tile_width, tile_h), Image.Resampling.LANCZOS)
            canvas.paste(im, (x, y))
            draw.rectangle([x, y, x + 220, y + 26], fill=(20, 20, 24))
            draw.text((x + 8, y + 6), f"#{idx + 1} {img_p.name[:24]}", fill=(244, 240, 232))
        out_png.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(out_png, optimize=True)
        return out_png
    except ImportError:
        # Fallback via FFmpeg usando concat + tile
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise RuntimeError("Instale Pillow ou FFmpeg para gerar folha de quadros a partir de imagens.")
        import tempfile

        with tempfile.TemporaryDirectory(prefix="vf_sheet_") as tmpdir:
            list_file = Path(tmpdir) / "imgs.txt"
            lines = []
            for p in image_paths:
                esc = p.resolve().as_posix().replace("'", "'\\''")
                lines.append(f"file '{esc}'")
                lines.append("duration 1")
            list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
            out_png.parent.mkdir(parents=True, exist_ok=True)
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
                    "-vf",
                    f"scale={tile_width}:-1,tile={cols}x{rows}:margin=8:padding=6:color=0x1E2024",
                    "-frames:v",
                    "1",
                    str(out_png),
                ],
                check=True,
            )
            return out_png


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Gera folha de quadros PNG (grade visual).")
    parser.add_argument("input", help="Arquivo de vídeo (.mp4) ou diretório com imagens de preview.")
    parser.add_argument("--out", default="work/folha_quadros.png")
    parser.add_argument("--cols", type=int, default=3)
    parser.add_argument("--rows", type=int, default=3)
    parser.add_argument("--tile-width", type=int, default=360)
    args = parser.parse_args()

    inp = Path(args.input).resolve()
    out_png = Path(args.out).resolve()
    if inp.is_dir():
        imgs = sorted(p for p in inp.iterdir() if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"})
        res = build_grid_from_images(imgs, out_png, cols=args.cols, tile_width=args.tile_width)
    else:
        res = build_grid_from_video(inp, out_png, cols=args.cols, rows=args.rows, tile_width=args.tile_width)
    print(f"[OK] Folha de quadros salva em: {res}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
