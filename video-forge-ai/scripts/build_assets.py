#!/usr/bin/env python3
"""Gera assets procedurais de colagem documental:
- paper_texture.png (fBM multi-oitava + dobras + vincos + fibras de algodão)
- grain_0.jpg, grain_1.jpg, grain_2.jpg (3 sementes para stop-motion 14 fps)
- tape.png, tape2.png (fitas crepe semitransparentes com pontas rasgadas)
- recortes P&B / sépia / vintage_map / sat com borda branca irregular tipo tesoura
"""

from __future__ import annotations

import argparse
import math
import random
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

from common import configure_utf8, load_json


def _fbm_noise(height: int, width: int, seed: int = 42, octaves: int = 5) -> np.ndarray:
    rng = np.random.default_rng(seed)
    acc = np.zeros((height, width), dtype=np.float32)
    amp = 1.0
    norm = 0.0
    for i in range(octaves):
        scale = 2 ** (octaves - i + 2)
        gh = max(4, height // scale)
        gw = max(4, width // scale)
        grid = rng.random((gh, gw), dtype=np.float32)
        img = Image.fromarray((grid * 255).astype(np.uint8), mode="L").resize((width, height), resample=Image.BICUBIC)
        acc += (np.asarray(img, dtype=np.float32) / 255.0) * amp
        norm += amp
        amp *= 0.52
    return acc / max(norm, 1e-6)


def generate_paper_texture(width: int, height: int, out_path: Path, seed: int = 7) -> None:
    """Textura orgânica de mapa/papel dobrado (sem padrão Voronoi artificial)."""
    base = _fbm_noise(height, width, seed=seed, octaves=5)
    fine = _fbm_noise(height, width, seed=seed + 19, octaves=3)
    lum = 0.86 + (base - 0.5) * 0.22 + (fine - 0.5) * 0.09

    # Dobras principais de mapa dobrado
    y_idx = np.linspace(0, 1, height, dtype=np.float32)[:, None]
    x_idx = np.linspace(0, 1, width, dtype=np.float32)[None, :]
    for fold_y in (0.33, 0.67):
        lum -= np.exp(-((y_idx - fold_y) ** 2) / 0.00018) * 0.08
    for fold_x in (0.5,):
        lum -= np.exp(-((x_idx - fold_x) ** 2) / 0.00022) * 0.06

    rgb = np.stack([lum * 246.0, lum * 241.0, lum * 230.0], axis=-1)
    rng = np.random.default_rng(seed + 101)
    rgb += rng.normal(0, 2.8, size=rgb.shape)
    img = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), mode="RGB")

    # Fibras finas de algodão e vincos curtos
    draw = ImageDraw.Draw(img, "RGBA")
    py_rng = random.Random(seed)
    for _ in range(1400):
        x0 = py_rng.randint(0, width - 1)
        y0 = py_rng.randint(0, height - 1)
        ang = py_rng.uniform(0, math.tau)
        length = py_rng.uniform(5, 22)
        x1 = int(x0 + math.cos(ang) * length)
        y1 = int(y0 + math.sin(ang) * length)
        color = (165, 152, 132, py_rng.randint(14, 34)) if py_rng.random() < 0.7 else (255, 250, 240, 22)
        draw.line([(x0, y0), (x1, y1)], fill=color, width=1)

    for _ in range(36):
        x0 = py_rng.randint(0, width)
        y0 = py_rng.randint(0, height)
        ang = py_rng.uniform(0, math.tau)
        length = py_rng.uniform(45, 160)
        x1 = int(x0 + math.cos(ang) * length)
        y1 = int(y0 + math.sin(ang) * length)
        draw.line([(x0, y0), (x1, y1)], fill=(120, 108, 92, 18), width=2)

    img = img.filter(ImageFilter.GaussianBlur(radius=0.35))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, optimize=True)


def generate_film_grains(width: int, height: int, out_dir: Path, count: int = 3) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for idx in range(count):
        rng = np.random.default_rng(1000 + idx * 37)
        noise = rng.normal(128.0, 26.0, size=(height, width))
        noise = np.clip(noise, 0, 255).astype(np.uint8)
        rgb = np.stack([noise, noise, noise], axis=-1)
        Image.fromarray(rgb, mode="RGB").save(out_dir / f"grain_{idx}.jpg", quality=82, optimize=True)


def generate_tape_strip(width: int, height: int, out_path: Path, seed: int = 11) -> None:
    rng = random.Random(seed)
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img, "RGBA")
    pts = []
    for y in range(0, height + 1, 6):
        pts.append((rng.randint(0, 14), y))
    for y in range(height, -1, -6):
        pts.append((width - rng.randint(0, 14), y))
    draw.polygon(pts, fill=(228, 214, 180, 182))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)


def make_scissor_cutout(
    src_path: Path,
    out_path: Path,
    *,
    style: str = "bw",
    border: int = 18,
    jag: float = 5.0,
    max_width: int = 920,
    seed: int = 5,
) -> None:
    """Recorte estilo tesoura com borda branca irregular e grading documental."""
    img = Image.open(src_path).convert("RGB")
    if img.width > max_width:
        new_h = int(img.height * (max_width / img.width))
        img = img.resize((max_width, new_h), Image.Resampling.LANCZOS)

    if style == "bw":
        gray = ImageOps.grayscale(img)
        img = ImageEnhance.Contrast(gray).enhance(1.18).convert("RGB")
    elif style == "sepia":
        gray = np.asarray(ImageOps.grayscale(img), dtype=np.float32)
        sepia = np.stack([gray * 1.07 + 16, gray * 0.96 + 8, gray * 0.78], axis=-1)
        img = Image.fromarray(np.clip(sepia, 0, 255).astype(np.uint8), mode="RGB")
    elif style == "vintage_map":
        img = ImageEnhance.Color(img).enhance(0.65)
        img = ImageEnhance.Contrast(img).enhance(1.12)
    else:  # sat
        img = ImageEnhance.Color(img).enhance(0.84)
        img = ImageEnhance.Contrast(img).enhance(1.08)

    w, h = img.size
    canvas_w = w + border * 2
    canvas_h = h + border * 2
    canvas = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas, "RGBA")
    rng = random.Random(seed)

    # Polígono irregular imitando corte à mão
    step = 26
    poly = []
    for x in range(0, canvas_w, step):
        poly.append((x, int(max(0, 4 + rng.uniform(-jag, jag)))))
    for y in range(0, canvas_h, step):
        poly.append((int(min(canvas_w - 1, canvas_w - 4 + rng.uniform(-jag, jag))), y))
    for x in range(canvas_w, 0, -step):
        poly.append((x, int(min(canvas_h - 1, canvas_h - 4 + rng.uniform(-jag, jag)))))
    for y in range(canvas_h, 0, -step):
        poly.append((int(max(0, 4 + rng.uniform(-jag, jag))), y))

    draw.polygon(poly, fill=(244, 240, 232, 255))
    canvas.paste(img, (border, border))
    # Fio sutil de tinta na borda interna da foto
    draw.rectangle([border - 1, border - 1, border + w, border + h], outline=(41, 41, 43, 130), width=2)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, optimize=True)


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Constrói texturas de papel, grão, fita crepe e recortes.")
    parser.add_argument("--project", help="Caminho para project.json (opcional para cutouts).")
    parser.add_argument("--width", type=int, default=1080)
    parser.add_argument("--height", type=int, default=1920)
    parser.add_argument("--out", default="work/assets", help="Diretório de saída.")
    args = parser.parse_args()

    out_dir = Path(args.out).resolve()
    generate_paper_texture(args.width, args.height, out_dir / "paper_texture.png")
    generate_film_grains(args.width, args.height, out_dir, count=3)
    generate_tape_strip(220, 56, out_dir / "tape.png", seed=11)
    generate_tape_strip(180, 48, out_dir / "tape2.png", seed=29)

    created_cutouts = 0
    if args.project:
        proj_path = Path(args.project).resolve()
        project = load_json(proj_path)
        base_dir = proj_path.parent
        for idx, item in enumerate(project.get("cutouts", [])):
            src = Path(item["source"])
            if not src.is_absolute():
                src = base_dir / src
            if src.exists():
                make_scissor_cutout(
                    src,
                    out_dir / f"{item['id']}.png",
                    style=item.get("style", "bw"),
                    border=int(item.get("border", 18)),
                    jag=float(item.get("jag", 5.0)),
                    seed=10 + idx * 7,
                )
                created_cutouts += 1
            else:
                print(f"[AVISO] Fonte de recorte não encontrada (pulada): {src}")

    print(f"[OK] Assets criados em {out_dir} (papel, 3 grãos, 2 fitas, {created_cutouts} recortes).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
