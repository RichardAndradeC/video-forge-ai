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


def _load_caption_font(size: int) -> Any:
    """Carrega fonte TTF local (Inter) com fallback gracioso para fonte bitmap do Pillow."""
    from PIL import ImageFont  # type: ignore
    from common import FONTS_DIR

    candidates = [
        FONTS_DIR / "Inter[opsz,wght].ttf",
        FONTS_DIR / "Oswald[wght].ttf",
        FONTS_DIR / "Anton-Regular.ttf",
    ]
    for path in candidates:
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _wrap_caption_lines(draw: Any, text: str, font: Any, max_width: int, max_lines: int = 5) -> list[str]:
    """Quebra texto em linhas cabendo em `max_width` pixels, truncando com reticências se exceder `max_lines`."""
    raw_lines = [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]
    out: list[str] = []
    for raw in raw_lines:
        words = raw.split()
        if not words:
            continue
        cur = words[0]
        for w in words[1:]:
            trial = f"{cur} {w}"
            bbox = draw.textbbox((0, 0), trial, font=font)
            if (bbox[2] - bbox[0]) <= max_width:
                cur = trial
            else:
                out.append(cur)
                cur = w
                if len(out) >= max_lines:
                    break
        if len(out) < max_lines:
            out.append(cur)
        if len(out) >= max_lines:
            break
    if len(out) == max_lines and raw_lines:
        joined_orig = " ".join(" ".join(ln.split()) for ln in raw_lines)
        joined_out = " ".join(out)
        if len(joined_out) < len(joined_orig) and not out[-1].endswith("…"):
            last = out[-1]
            while last and draw.textbbox((0, 0), last + "…", font=font)[2] > max_width:
                last = last[:-1].rstrip()
            out[-1] = (last + "…") if last else "…"
    return out


def build_grid_from_images(
    image_paths: list[Path],
    out_png: Path,
    *,
    cols: int = 3,
    tile_width: int = 360,
    captions: list[str] | None = None,
) -> Path:
    if not image_paths:
        raise ValueError("Nenhuma imagem fornecida para a folha de quadros.")
    if captions is not None and len(captions) != len(image_paths):
        raise ValueError(f"captions ({len(captions)}) deve ter o mesmo tamanho de image_paths ({len(image_paths)}).")
    rows = math.ceil(len(image_paths) / cols)
    try:
        from PIL import Image, ImageDraw  # type: ignore

        first = Image.open(image_paths[0]).convert("RGB")
        tile_h = max(1, int(round(first.height * (tile_width / first.width))))
        pad = 10
        footer_h = 0
        font_hdr = None
        font_body = None
        wrapped_per_tile: list[list[str]] = []
        line_h = 18

        if captions is not None:
            font_hdr = _load_caption_font(15)
            font_body = _load_caption_font(13)
            probe = ImageDraw.Draw(Image.new("RGB", (tile_width, 32)))
            max_txt_w = max(80, tile_width - 16)
            for idx, cap in enumerate(captions):
                parts = str(cap or "").splitlines()
                hdr = parts[0].strip() if parts else f"#{idx + 1}"
                body = "\n".join(parts[1:]).strip()
                hdr_lines = _wrap_caption_lines(probe, hdr, font_hdr, max_txt_w, max_lines=1)
                body_lines = _wrap_caption_lines(probe, body, font_body, max_txt_w, max_lines=4) if body else []
                wrapped_per_tile.append(hdr_lines + body_lines)
            max_lines = max((len(lines) for lines in wrapped_per_tile), default=1)
            footer_h = max(56, 16 + max_lines * line_h)

        cell_h = tile_h + footer_h
        canvas = Image.new(
            "RGB",
            (cols * tile_width + (cols + 1) * pad, rows * cell_h + (rows + 1) * pad),
            (30, 32, 36),
        )
        draw = ImageDraw.Draw(canvas)
        for idx, img_p in enumerate(image_paths):
            r, c = divmod(idx, cols)
            x = pad + c * (tile_width + pad)
            y = pad + r * (cell_h + pad)
            im = Image.open(img_p).convert("RGB").resize((tile_width, tile_h), Image.Resampling.LANCZOS)
            canvas.paste(im, (x, y))
            if captions is not None:
                fy = y + tile_h
                draw.rectangle([x, fy, x + tile_width, fy + footer_h], fill=(20, 22, 26))
                draw.line([x, fy, x + tile_width, fy], fill=(64, 72, 84), width=1)
                for l_idx, line_txt in enumerate(wrapped_per_tile[idx]):
                    use_font = font_hdr if l_idx == 0 else font_body
                    fill = (245, 184, 46) if l_idx == 0 else (244, 240, 232)
                    draw.text((x + 8, fy + 8 + l_idx * line_h), line_txt, font=use_font, fill=fill)
            else:
                draw.rectangle([x, y, x + 220, y + 26], fill=(20, 20, 24))
                draw.text((x + 8, y + 6), f"#{idx + 1} {img_p.name[:24]}", fill=(244, 240, 232))
        out_png.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(out_png, optimize=True)
        return out_png
    except ImportError:
        # Fallback via FFmpeg usando concat + tile (sem legenda gráfica; use preview.md ao lado)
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


def encode_preview_clip(
    image_paths: list[Path],
    out_mp4: Path,
    *,
    fps: int = 12,
    width: int = 540,
    height: int = 960,
    frame_duration_sec: float | None = None,
) -> Path:
    """Codifica uma lista de imagens em `preview_clip.mp4` leve (BT.709, yuv420p)."""
    if not image_paths:
        raise ValueError("image_paths vazio para encode_preview_clip.")
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg não encontrado no PATH para gerar preview_clip.mp4.")
    import tempfile

    fps_val = max(1, int(fps))
    dur_per_img = float(frame_duration_sec) if frame_duration_sec is not None else (1.0 / fps_val)
    dur_per_img = max(1.0 / 60.0, dur_per_img)

    with tempfile.TemporaryDirectory(prefix="vf_prevclip_") as tmpdir:
        list_file = Path(tmpdir) / "frames.txt"
        lines: list[str] = []
        for p in image_paths:
            esc = p.resolve().as_posix().replace("'", "'\\''")
            lines.append(f"file '{esc}'")
            lines.append(f"duration {dur_per_img:.6f}")
        last_esc = image_paths[-1].resolve().as_posix().replace("'", "'\\''")
        lines.append(f"file '{last_esc}'")
        list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

        out_mp4.parent.mkdir(parents=True, exist_ok=True)
        vf = (
            f"scale={int(width)}:{int(height)}:force_original_aspect_ratio=decrease,"
            f"pad={int(width)}:{int(height)}:(ow-iw)/2:(oh-ih)/2:color=0x10141A,"
            "scale=out_range=tv,format=yuv420p"
        )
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
                vf,
                "-r",
                str(fps_val),
                "-vsync",
                "cfr",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "26",
                "-color_range",
                "tv",
                "-color_primaries",
                "bt709",
                "-color_trc",
                "bt709",
                "-colorspace",
                "bt709",
                "-movflags",
                "+faststart",
                str(out_mp4),
            ],
            check=True,
        )
        return out_mp4


def write_preview_markdown(
    entries: list[dict[str, Any]],
    out_md: Path,
    *,
    title: str = "Preview Semântico — build3d",
    montage_name: str | None = "preview_montage.png",
    temporal_montage_name: str | None = None,
    clip_name: str | None = None,
    rhythm: dict[str, Any] | None = None,
) -> Path:
    """Grava `preview.md` tabular (stdlib pura) como acompanhamento/fallback sem Pillow."""
    lines = [f"# {title}", ""]
    artifacts: list[str] = []
    if montage_name:
        artifacts.append(f"Montagem: `{montage_name}`")
    if temporal_montage_name:
        artifacts.append(f"Temporal: `{temporal_montage_name}`")
    if clip_name:
        artifacts.append(f"Clipe: `{clip_name}`")
    if artifacts:
        lines.extend([" | ".join(artifacts), ""])
    lines.extend(
        [
            "| # | Beat | Tipo | t (s) | Rótulo | Peças novas | Âncora | Legenda | Narração |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
    )
    for idx, e in enumerate(entries, start=1):
        beat_id = str(e.get("beat") or f"beat_{idx}")
        kind = str(e.get("kind") or "")
        t_sec = f"{float(e.get('t_sec') or 0.0):.2f}"
        label = str(e.get("label") or "—").replace("|", "\\|")
        parts = ", ".join(str(p) for p in (e.get("parts_added") or [])) or "—"
        in_frame = e.get("anchorInFrame")
        anchor_str = "—" if in_frame is None else ("ok" if in_frame else "FORA")
        overlap = "COLIDE" if e.get("overlapsCaption") else "ok"
        narr = str(e.get("narration") or "").replace("\n", " ").replace("|", "\\|")
        if len(narr) > 120:
            narr = narr[:117] + "…"
        lines.append(
            f"| {idx} | `{beat_id}` | {kind} | {t_sec} | {label} | {parts} | {anchor_str} | {overlap} | {narr} |"
        )
    if rhythm and isinstance(rhythm, dict):
        pct = float(rhythm.get("pct_time_with_event") or 0.0)
        static_b = ", ".join(rhythm.get("static_beats") or []) or "nenhum"
        static_c = ", ".join(rhythm.get("static_cameras") or []) or "nenhuma"
        hook_ok = "sim" if rhythm.get("hook_has_motion") else "NÃO"
        lines.extend(
            [
                "",
                "## Ritmo Visual",
                "",
                f"- **Tempo com evento visual:** {pct:.1f}%",
                f"- **Hook com movimento:** {hook_ok}",
                f"- **Beats estáticos (>6s sem evento):** {static_b}",
                f"- **Câmeras paradas (>6s sem deslocamento/FOV):** {static_c}",
                "",
                "| Beat | Dur (s) | Gesto | Câmera (Δ / FOV) | Motions | Fluxo | Partículas | Eventos | Maior pausa (s) |",
                "|---|---|---|---|---|---|---|---|---|",
            ]
        )
        for row in rhythm.get("beats") or []:
            cam_flag = "move" if row.get("camera_move") else "cut"
            cam_str = f"{cam_flag} ({float(row.get('camera_disp') or 0):.2f} / {float(row.get('fov_delta') or 0):.1f}°)"
            lines.append(
                f"| `{row.get('beat', '')}` | {float(row.get('duration_sec') or 0):.2f} | "
                f"{row.get('gesture', '—')} | {cam_str} | {int(row.get('motions') or 0)} | "
                f"{'sim' if row.get('flow_active') else '—'} | {'sim' if row.get('particles_active') else '—'} | "
                f"{int(row.get('event_count') or 0)} | {float(row.get('max_gap_sec') or 0):.2f} |"
            )
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_md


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

