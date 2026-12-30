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


def resolve_default_qa_timestamps(duration_sec: float) -> list[float]:
    """Retorna timestamps fixos `[0, 0.5, 2, meio, fim-1]` deduplicados para vídeos curtos."""
    dur = max(0.0, float(duration_sec))
    raw = [0.0, 0.5, 2.0, dur / 2.0, max(0.0, dur - 1.0)]
    max_t = max(0.0, dur - 0.05) if dur > 0.1 else 0.0
    result: list[float] = []
    for t in raw:
        clamped = round(max(0.0, min(max_t, float(t))), 3)
        if not any(abs(clamped - existing) < 0.05 for existing in result):
            result.append(clamped)
    result.sort()
    if 0.0 not in result:
        result.insert(0, 0.0)
    return result


def build_contact_sheet_at_timestamps(
    video_path: Path,
    out_png: Path,
    *,
    timestamps: list[float] | None = None,
    cols: int = 5,
    tile_width: int = 360,
) -> tuple[Path, list[float]]:
    """Extrai quadros exatos (frame 0 garantido) e monta uma folha de quadros PNG."""
    import tempfile

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg não encontrado.")
    meta = probe_media(video_path)
    duration = max(0.0, float(meta.get("duration_sec") or 0.0))
    ts_list = (
        [round(max(0.0, min(max(0.0, duration - 0.05), float(t))), 3) for t in timestamps]
        if timestamps
        else resolve_default_qa_timestamps(duration)
    )
    if 0.0 not in ts_list:
        ts_list = [0.0, *ts_list]
    if not ts_list:
        ts_list = [0.0]

    with tempfile.TemporaryDirectory(prefix="vf_qa_sheet_") as tmpdir:
        tmp = Path(tmpdir)
        frame_paths: list[Path] = []
        used_ts: list[float] = []
        for idx, ts in enumerate(ts_list):
            frame_p = tmp / f"t_{idx:02d}_{ts:.2f}s.png"
            # `-ss` antes de `-i` garante seek rápido; para t=0 garante o primeiro frame exato.
            cmd = [ffmpeg, "-y"]
            if ts > 0:
                cmd.extend(["-ss", f"{ts:.3f}"])
            cmd.extend(["-i", str(video_path), "-frames:v", "1", "-update", "1", str(frame_p)])
            proc = run_cmd(cmd, check=False)
            if proc.returncode != 0 or not frame_p.is_file() or frame_p.stat().st_size == 0:
                # Fallback próximo do EOF
                fallback_cmd = [ffmpeg, "-y", "-sseof", "-0.1", "-i", str(video_path), "-frames:v", "1", "-update", "1", str(frame_p)]
                run_cmd(fallback_cmd, check=False)
            if frame_p.is_file() and frame_p.stat().st_size > 0:
                frame_paths.append(frame_p)
                used_ts.append(ts)
        if not frame_paths:
            raise RuntimeError(f"Não foi possível extrair quadros de {video_path} para a folha de quadros.")
        eff_cols = max(1, min(int(cols), len(frame_paths)))
        built = build_grid_from_images(frame_paths, out_png, cols=eff_cols, tile_width=tile_width)
        return built, used_ts


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Gera folha de quadros PNG (grade visual).")
    parser.add_argument("input", help="Arquivo de vídeo (.mp4) ou diretório com imagens de preview.")
    parser.add_argument("--out", default="work/folha_quadros.png")
    parser.add_argument("--cols", type=int, default=3)
    parser.add_argument("--rows", type=int, default=3)
    parser.add_argument("--tile-width", type=int, default=360)
    parser.add_argument("--timestamps", default=None, help="Timestamps separados por vírgula (ex.: 0,0.5,2,5,8) ou 'qa'.")
    args = parser.parse_args()

    inp = Path(args.input).resolve()
    out_png = Path(args.out).resolve()
    if inp.is_dir():
        imgs = sorted(p for p in inp.iterdir() if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"})
        res = build_grid_from_images(imgs, out_png, cols=args.cols, tile_width=args.tile_width)
    elif args.timestamps:
        if args.timestamps.strip().lower() == "qa":
            ts_list = None
        else:
            ts_list = [float(x.strip()) for x in args.timestamps.split(",") if x.strip()]
        res, used = build_contact_sheet_at_timestamps(inp, out_png, timestamps=ts_list, cols=max(args.cols, 5 if args.timestamps.strip().lower() == "qa" else args.cols), tile_width=args.tile_width)
        print(f"[OK] Folha de quadros salva em: {res} (timestamps={used})")
        return 0
    else:
        res = build_grid_from_video(inp, out_png, cols=args.cols, rows=args.rows, tile_width=args.tile_width)
    print(f"[OK] Folha de quadros salva em: {res}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

