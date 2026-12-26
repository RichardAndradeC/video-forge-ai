#!/usr/bin/env python3
"""Renderizador Comic / Storytelling 2D em 2.5D (100% Python + FFmpeg, sem API paga).

Aceita um `comic_storyboard.json` validado contra `schemas/comic_storyboard.schema.json`.
Fontes visuais suportadas por cena (ordem de prioridade):
1. Paralaxe em camadas (`bg_layer` + `fg_layer` PNG com transparência).
2. Quadro ilustrado (`panel_image` — gerado pela própria IA, SVG rasterizado ou ComfyUI local).
3. Card estilizado procedural zero-dependência (gradiente + vinheta + linhas de ação + selo + onomatopeia)
   para que o pipeline sempre gere um MP4 9:16 reproduzível mesmo antes das ilustrações.
"""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any

from ass_captions import format_ass_time, hex_to_ass_bgr
from build_comic_cover import build_comic_cover_ass, escape_ass_text
from common import configure_utf8, find_ffmpeg, load_json, run_cmd, validate_against_schema


def build_zoompan_expr(motion: str, frames: int) -> tuple[str, str, str]:
    """Retorna expressões (z, x, y) seguras para o filtro `zoompan` do FFmpeg."""
    n = max(1, frames - 1)
    if motion == "zoom_in":
        return (f"min(1.18,1.0+0.18*on/{n})", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)")
    if motion == "zoom_out":
        return (f"max(1.0,1.18-0.18*on/{n})", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)")
    if motion == "pan_left":
        return ("1.14", f"(iw-iw/zoom)*(1-on/{n})", "ih/2-(ih/zoom/2)")
    if motion == "pan_right":
        return ("1.14", f"(iw-iw/zoom)*(on/{n})", "ih/2-(ih/zoom/2)")
    if motion == "punch_shake":
        return (
            f"if(lt(on,10),1.0+0.20*on/10,1.14+0.02*sin(on*0.7))",
            "iw/2-(iw/zoom/2)+if(lt(on,16),sin(on*2.3)*14,0)",
            "ih/2-(ih/zoom/2)+if(lt(on,16),cos(on*2.7)*10,0)",
        )
    # hold_breathe (respiração suave)
    return (f"1.04+0.03*sin(2*PI*on/{max(24, frames)})", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)")


def build_scene_overlay_ass(
    scene: dict[str, Any],
    *,
    width: int,
    height: int,
    palette: dict[str, str],
    is_cover_scene: bool = False,
    cover_cfg: dict[str, Any] | None = None,
) -> str:
    """Constrói ASS da cena com título de capa (na cena 1), selo comic e onomatopeia."""
    dur = float(scene.get("duration_sec", 3.5))
    primary_hex = palette.get("primary_text_hex", "#FFF4DC")
    accent_hex = palette.get("accent_hex", "#FF8A1E")
    ink_hex = palette.get("ink_hex", "#141416")

    if is_cover_scene and cover_cfg:
        return build_comic_cover_ass(
            cover_cfg["line_top"],
            cover_cfg["line_accent"],
            width=width,
            height=height,
            duration_sec=min(dur, float(cover_cfg.get("duration_sec", 2.4))),
            margin_top_px=int(cover_cfg.get("margin_top_px", 230)),
            primary_hex=primary_hex,
            accent_hex=accent_hex,
            ink_hex=ink_hex,
            comic_caption=scene.get("comic_caption", ""),
            onomatopoeia=scene.get("onomatopoeia", ""),
        )

    primary = hex_to_ass_bgr(primary_hex)
    accent = hex_to_ass_bgr(accent_hex)
    ink = hex_to_ass_bgr(ink_hex)
    end_t = format_ass_time(dur)
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: CaptionBadge,DejaVu Sans,46,{ink},{ink},{primary},&H00000000,-1,0,0,0,100,100,2,0,3,16,0,2,80,80,440,1",
        f"Style: Onomatopoeia,DejaVu Sans,94,{accent},{accent},{ink},&H90000000,-1,-1,0,0,105,105,1,0,1,11,7,8,60,60,260,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    cap = escape_ass_text(str(scene.get("comic_caption", "")))
    ono = escape_ass_text(str(scene.get("onomatopoeia", "")))
    if cap:
        lines.append(
            f"Dialogue: 1,0:00:00.05,{end_t},CaptionBadge,,0,0,0,,{{\\fad(120,160)}}{cap.upper()}"
        )
    if ono:
        lines.append(
            f"Dialogue: 2,0:00:00.12,{end_t},Onomatopoeia,,0,0,0,,{{\\frz-6\\fscx55\\fscy55\\t(0,140,\\fscx112\\fscy112)\\t(140,260,\\fscx100\\fscy100)\\fad(60,160)}}{ono.upper()}"
        )
    return "\n".join(lines) + "\n"


def _resolve_media(raw: str | None, base_dir: Path) -> Path | None:
    if not raw:
        return None
    p = Path(raw)
    if not p.is_absolute():
        p = base_dir / p
    return p if p.exists() else None


def _scene_bg_color(idx: int, palette: dict[str, str]) -> str:
    primary = palette.get("bg_hex", "#0B4F7A").lstrip("#")
    secondary = palette.get("bg_secondary_hex", "#072D4A").lstrip("#")
    return primary if idx % 2 == 0 else secondary


def render_scene_clip(
    ffmpeg: str,
    scene: dict[str, Any],
    idx: int,
    out_mp4: Path,
    *,
    base_dir: Path,
    palette: dict[str, str],
    width: int,
    height: int,
    fps: int,
    cover_cfg: dict[str, Any] | None = None,
    has_libass: bool = True,
) -> str:
    """Renderiza uma cena individual em MP4 H.264 yuv420p bt709. Retorna o modo usado."""
    dur = float(scene["duration_sec"])
    frames = max(1, int(round(dur * fps)))
    z_expr, x_expr, y_expr = build_zoompan_expr(scene.get("camera_motion", "zoom_in"), frames)

    bg_path = _resolve_media(scene.get("bg_layer"), base_dir)
    fg_path = _resolve_media(scene.get("fg_layer"), base_dir)
    panel_path = _resolve_media(scene.get("panel_image"), base_dir)

    ass_filter = ""
    if has_libass:
        ass_path = out_mp4.with_suffix(".ass")
        ass_txt = build_scene_overlay_ass(
            scene,
            width=width,
            height=height,
            palette=palette,
            is_cover_scene=(idx == 0),
            cover_cfg=cover_cfg,
        )
        ass_path.write_text(ass_txt, encoding="utf-8")
        esc = ass_path.resolve().as_posix().replace(":", r"\:")
        ass_filter = f",ass='{esc}'"

    flash_filter = ",fade=t=in:st=0:d=0.14:color=white" if scene.get("flash_in") else ""
    speed_filter = ""
    if scene.get("speed_lines"):
        speed_filter = f",drawgrid=w={max(90, width // 8)}:h={height}:t=3:c=white@0.12"

    common_enc = [
        "-t",
        f"{dur:.3f}",
        "-r",
        str(fps),
        "-c:v",
        "libx264",
        "-profile:v",
        "high",
        "-crf",
        "21",
        "-pix_fmt",
        "yuv420p",
        "-color_primaries",
        "bt709",
        "-color_trc",
        "bt709",
        "-colorspace",
        "bt709",
        "-an",
        str(out_mp4),
    ]

    if bg_path and fg_path:
        # Paralaxe 2.5D: fundo se move suave e personagem recortado avança mais rápido
        mode = "parallax_layers"
        fc = (
            f"[0:v]scale={int(width * 1.18)}:{int(height * 1.18)}:force_original_aspect_ratio=increase,"
            f"crop={int(width * 1.18)}:{int(height * 1.18)},"
            f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={frames}:s={width}x{height}:fps={fps}[bg];"
            f"[1:v]scale={int(width * 0.92)}:-1,format=rgba[fg];"
            f"[bg][fg]overlay=(W-w)/2:H-h+if(lt(t,0.35),(1-t/0.35)*40,sin(t*2.4)*8){speed_filter}{flash_filter}{ass_filter},format=yuv420p[v]"
        )
        run_cmd(
            [ffmpeg, "-y", "-loop", "1", "-i", str(bg_path), "-loop", "1", "-i", str(fg_path), "-filter_complex", fc, "-map", "[v]", *common_enc],
            check=True,
        )
        return mode

    if panel_path:
        mode = "panel_image"
        vf = (
            f"scale={int(width * 1.2)}:{int(height * 1.2)}:force_original_aspect_ratio=increase,"
            f"crop={int(width * 1.2)}:{int(height * 1.2)},"
            f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={frames}:s={width}x{height}:fps={fps}"
            f"{speed_filter}{flash_filter}{ass_filter},format=yuv420p"
        )
        run_cmd([ffmpeg, "-y", "-loop", "1", "-i", str(panel_path), "-vf", vf, *common_enc], check=True)
        return mode

    # Fallback procedural estilizado 100% FFmpeg (sem depender de imagem externa)
    mode = "procedural_card"
    bg_col = _scene_bg_color(idx, palette)
    vf = (
        f"vignette=PI/4"
        f"{speed_filter}"
        f",scale={int(width * 1.15)}:{int(height * 1.15)}"
        f",zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={frames}:s={width}x{height}:fps={fps}"
        f"{flash_filter}{ass_filter},format=yuv420p"
    )
    run_cmd(
        [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c=0x{bg_col}:s={width}x{height}:r={fps}:d={dur:.3f}",
            "-vf",
            vf,
            *common_enc,
        ],
        check=True,
    )
    return mode


def detect_libass(ffmpeg: str) -> bool:
    proc = run_cmd([ffmpeg, "-filters"], check=False)
    return " ass " in (proc.stdout or "")


def render_storyboard(
    storyboard_path: Path,
    out_mp4: Path,
    *,
    audio_path: Path | None = None,
    cover_out: Path | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    sb = load_json(storyboard_path)
    errors = validate_against_schema(sb, "comic_storyboard.schema.json")
    if errors:
        raise ValueError(f"Storyboard inválido: {errors}")

    width = int(sb.get("width", 1080))
    height = int(sb.get("height", 1920))
    fps = int(sb.get("fps", 30))
    scenes = sb["scenes"]
    total_dur = round(sum(float(s["duration_sec"]) for s in scenes), 3)
    base_dir = storyboard_path.parent
    palette = sb["art_direction"]["palette"]

    plan = {
        "project_id": sb["project_id"],
        "width": width,
        "height": height,
        "fps": fps,
        "total_duration_sec": total_dur,
        "scenes": [
            {
                "id": s["id"],
                "duration_sec": s["duration_sec"],
                "camera_motion": s["camera_motion"],
                "mode": (
                    "parallax_layers"
                    if _resolve_media(s.get("bg_layer"), base_dir) and _resolve_media(s.get("fg_layer"), base_dir)
                    else "panel_image"
                    if _resolve_media(s.get("panel_image"), base_dir)
                    else "procedural_card"
                ),
            }
            for s in scenes
        ],
    }
    if dry_run:
        return plan

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg não encontrado.")
    has_libass = detect_libass(ffmpeg)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="vf_comic_") as tmpdir:
        tmp = Path(tmpdir)
        list_lines: list[str] = []
        used_modes: list[str] = []
        for idx, sc in enumerate(scenes):
            part = tmp / f"scene_{idx:03d}.mp4"
            mode = render_scene_clip(
                ffmpeg,
                sc,
                idx,
                part,
                base_dir=base_dir,
                palette=palette,
                width=width,
                height=height,
                fps=fps,
                cover_cfg=sb.get("cover"),
                has_libass=has_libass,
            )
            used_modes.append(mode)
            esc = part.as_posix().replace("'", "'\\''")
            list_lines.append(f"file '{esc}'")

        list_file = tmp / "concat.txt"
        list_file.write_text("\n".join(list_lines) + "\n", encoding="utf-8")

        if audio_path and audio_path.exists():
            audio_inputs = ["-i", str(audio_path)]
            audio_filter = ["-af", "loudnorm=I=-14.0:TP=-1.0:LRA=9", "-shortest"]
        else:
            audio_inputs = ["-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={total_dur:.3f}"]
            audio_filter = ["-t", f"{total_dur:.3f}"]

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
                *audio_inputs,
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-ar",
                "48000",
                "-ac",
                "2",
                *audio_filter,
                "-movflags",
                "+faststart",
                str(out_mp4),
            ],
            check=True,
        )

        if cover_out:
            cover_out.parent.mkdir(parents=True, exist_ok=True)
            run_cmd(
                [ffmpeg, "-y", "-ss", "0.35", "-i", str(out_mp4), "-frames:v", "1", str(cover_out)],
                check=True,
            )

    plan["has_libass"] = has_libass
    plan["used_modes"] = used_modes
    plan["output"] = str(out_mp4)
    return plan


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Renderiza Reel Comic / Storytelling 2D em 9:16 (Python + FFmpeg).")
    parser.add_argument("storyboard", help="Caminho para comic_storyboard.json.")
    parser.add_argument("--out", default="out/comic_reel.mp4")
    parser.add_argument("--audio", default=None, help="Áudio mixado opcional (.wav/.mp3).")
    parser.add_argument("--cover-out", default=None, help="Exporta PNG da capa extraída do frame inicial.")
    parser.add_argument("--dry-run", action="store_true", help="Mostra o plano de cenas sem renderizar.")
    args = parser.parse_args()

    result = render_storyboard(
        Path(args.storyboard).resolve(),
        Path(args.out).resolve(),
        audio_path=Path(args.audio).resolve() if args.audio else None,
        cover_out=Path(args.cover_out).resolve() if args.cover_out else None,
        dry_run=args.dry_run,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
