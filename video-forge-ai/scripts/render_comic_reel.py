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
import sys
import tempfile
from pathlib import Path
from typing import Any

from ass_captions import build_ass_karaoke, format_ass_time, hex_to_ass_bgr
from build_comic_cover import build_comic_cover_ass, escape_ass_text
from common import (
    build_ass_filter,
    build_two_pass_loudnorm_filter,
    configure_utf8,
    find_ffmpeg,
    load_json,
    probe_media,
    run_cmd,
    validate_against_schema,
    write_render_manifest,
)
from qa_check import run_media_qa
from storyboard_guard import check_storyboard
from viral_preset import check_preset_consistency, resolve_viral_preset, sync_scene_durations_from_words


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
    fast_hook: bool = False,
) -> str:
    """Constrói ASS da cena com título de capa (na cena 1), selo comic e onomatopeia."""
    dur = float(scene.get("duration_sec", 3.5))
    primary_hex = palette.get("primary_text_hex", "#FFF4DC")
    accent_hex = palette.get("accent_hex", "#FF8A1E")
    ink_hex = palette.get("ink_hex", "#141416")

    if is_cover_scene and cover_cfg:
        max_cov = 2.2 if fast_hook else float(cover_cfg.get("duration_sec", 2.4))
        return build_comic_cover_ass(
            cover_cfg["line_top"],
            cover_cfg["line_accent"],
            width=width,
            height=height,
            duration_sec=min(dur, max_cov),
            margin_top_px=int(cover_cfg.get("margin_top_px", 230)),
            primary_hex=primary_hex,
            accent_hex=accent_hex,
            ink_hex=ink_hex,
            comic_caption=scene.get("comic_caption", ""),
            onomatopoeia=scene.get("onomatopoeia", ""),
            fast_hook=fast_hook,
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
        f"Style: CaptionBadge,Anton,46,{ink},{ink},{primary},&H00000000,0,0,0,0,100,100,2,0,3,16,0,2,80,80,440,1",
        f"Style: Onomatopoeia,Bangers,104,{accent},{accent},{ink},&H90000000,-1,0,0,0,105,105,2,0,1,11,7,8,60,60,260,1",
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
    fast_hook: bool = False,
    extra_ass_dialogues: list[str] | None = None,
    extra_ass_style: str | None = None,
) -> str:
    """Renderiza uma cena individual em MP4 H.264 yuv420p bt709. Retorna o modo usado."""
    dur = float(scene["duration_sec"])
    frames = max(1, int(round(dur * fps)))
    motion = str(scene.get("camera_motion", "zoom_in"))
    if fast_hook and idx == 0 and motion == "hold_breathe":
        motion = "zoom_in"
    z_expr, x_expr, y_expr = build_zoompan_expr(motion, frames)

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
            fast_hook=bool(fast_hook and idx == 0),
        )
        if extra_ass_style and extra_ass_dialogues:
            if "[Events]" in ass_txt:
                ass_txt = ass_txt.replace("[Events]", f"{extra_ass_style}\n\n[Events]", 1)
            ass_txt = ass_txt.rstrip("\n") + "\n" + "\n".join(extra_ass_dialogues) + "\n"
        ass_path.write_text(ass_txt, encoding="utf-8")
        ass_filter = "," + build_ass_filter(ass_path)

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
        "-color_range",
        "tv",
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


def _slice_dialogues_for_window(full_ass: str, start_sec: float, dur_sec: float, style_name: str = "Karaoke") -> tuple[str | None, list[str]]:
    import re

    style_line: str | None = None
    dialogues: list[str] = []
    time_re = re.compile(r"^(\d+):(\d{2}):(\d{2})\.(\d{2})$")

    def _to_sec(s: str) -> float:
        m = time_re.match(s.strip())
        if not m:
            return 0.0
        h, mm, ss, cs = (int(x) for x in m.groups())
        return h * 3600 + mm * 60 + ss + cs / 100.0

    end_sec = start_sec + dur_sec
    for raw in full_ass.splitlines():
        if raw.startswith("Style: Default,"):
            style_line = raw.replace("Style: Default,", f"Style: {style_name},", 1)
        elif raw.startswith("Dialogue:"):
            _, rest = raw.split(":", 1)
            fields = rest.lstrip().split(",", 9)
            if len(fields) < 10:
                continue
            ev_s = _to_sec(fields[1])
            ev_e = _to_sec(fields[2])
            if ev_e <= start_sec + 0.005 or ev_s >= end_sec - 0.005:
                continue
            ns = max(0.0, ev_s - start_sec)
            ne = min(dur_sec, ev_e - start_sec)
            if ne - ns < 0.01:
                continue
            fields[1] = format_ass_time(ns)
            fields[2] = format_ass_time(ne)
            fields[3] = style_name
            dialogues.append(f"Dialogue: {','.join(fields)}")
    return style_line, dialogues


def render_storyboard(
    storyboard_path: Path,
    out_mp4: Path,
    *,
    audio_path: Path | None = None,
    words_path: Path | None = None,
    cover_out: Path | None = None,
    viral_preset: str = "off",
    j_cut_sec: float | None = None,
    dry_run: bool = False,
    skip_qa: bool = False,
    qa_report_out: Path | None = None,
    force: bool = False,
    strict: bool = False,
) -> dict[str, Any]:
    """Renderiza storyboard comic. Com `dry_run=True`, retorna o plano com `storyboard_passed` sem abortar (CLI sai com código 1)."""
    preset_cfg = resolve_viral_preset(viral_preset, flow="comic")
    is_viral = preset_cfg["name"] != "off"
    eff_j_cut = (
        min(0.40, max(0.0, float(j_cut_sec)))
        if j_cut_sec is not None
        else float(preset_cfg.get("comic_j_cut_sec", 0.0))
    )

    sb = load_json(storyboard_path)
    errors = validate_against_schema(sb, "comic_storyboard.schema.json")
    if errors:
        raise ValueError(f"Storyboard inválido: {errors}")

    width = int(sb.get("width", 1080))
    height = int(sb.get("height", 1920))
    fps = int(sb.get("fps", 30))
    scenes = list(sb["scenes"])
    warnings: list[str] = []
    words: list[dict[str, Any]] = []

    if words_path and words_path.exists():
        wdata = load_json(words_path)
        warnings.extend(check_preset_consistency(wdata, preset_cfg["name"], stage="render_comic_reel"))
        words = wdata.get("words", wdata if isinstance(wdata, list) else [])
        if words:
            scenes = sync_scene_durations_from_words(scenes, words, j_cut_sec=eff_j_cut)
            warnings.append("Durações das cenas sincronizadas via palavras.json (áudio primeiro).")
            if eff_j_cut > 0:
                warnings.append(f"J-cut visual comic ativo ({eff_j_cut:.2f}s; áudio e legenda intactos).")

    guard_checks, guard_warnings = check_storyboard(sb, preset_cfg, has_words=bool(words), strict=strict)
    warnings.extend(guard_warnings)
    guard_failed = [c for c in guard_checks if not c["passed"]]
    if guard_failed and not dry_run and not force:
        details = "; ".join(f"{c['check']}: {c['detail']}" for c in guard_failed)
        raise ValueError(f"Storyboard reprovado no portão pré-render: {details}")

    total_dur = round(sum(float(s["duration_sec"]) for s in scenes), 3)
    base_dir = storyboard_path.parent
    palette = sb["art_direction"]["palette"]

    plan: dict[str, Any] = {
        "project_id": sb["project_id"],
        "width": width,
        "height": height,
        "fps": fps,
        "total_duration_sec": total_dur,
        "viral_preset": preset_cfg["name"],
        "storyboard_passed": len(guard_failed) == 0,
        "storyboard_checks": guard_checks,
        "warnings": warnings,
        **( {"j_cut_sec": round(eff_j_cut, 3)} if eff_j_cut > 0 else {} ),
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

    full_karaoke_ass = ""
    if is_viral and preset_cfg["kinetic_captions"] and words and has_libass:
        mv = int(round(height * (0.19 if height > width else 0.10)))
        fs = max(24, int(round(min(width, height) * 0.054)))
        full_karaoke_ass = build_ass_karaoke(
            words,
            width=width,
            height=height,
            font_size=fs,
            primary_hex=preset_cfg["primary_hex"],
            highlight_hex=preset_cfg["highlight_hex"],
            outline_hex=preset_cfg["outline_hex"],
            margin_v=mv,
            kinetic=True,
            power_word_hex=preset_cfg["power_word_hex"],
        )

    with tempfile.TemporaryDirectory(prefix="vf_comic_") as tmpdir:
        tmp = Path(tmpdir)
        list_lines: list[str] = []
        used_modes: list[str] = []
        cursor_sec = 0.0
        for idx, sc in enumerate(scenes):
            part = tmp / f"scene_{idx:03d}.mp4"
            sc_dur = float(sc["duration_sec"])
            extra_style: str | None = None
            extra_dialogues: list[str] = []
            if full_karaoke_ass:
                extra_style, extra_dialogues = _slice_dialogues_for_window(full_karaoke_ass, cursor_sec, sc_dur)
            cursor_sec += sc_dur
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
                fast_hook=bool(is_viral and preset_cfg["comic_cover_overlay"]),
                extra_ass_style=extra_style,
                extra_ass_dialogues=extra_dialogues,
            )
            used_modes.append(mode)
            esc = part.as_posix().replace("'", "'\\''")
            list_lines.append(f"file '{esc}'")

        list_file = tmp / "concat.txt"
        list_file.write_text("\n".join(list_lines) + "\n", encoding="utf-8")

        if audio_path and audio_path.exists():
            audio_meta = probe_media(audio_path)
            audio_dur = float(audio_meta.get("duration_sec") or 0.0)
            if audio_dur > 0 and abs(audio_dur - total_dur) > 0.15:
                msg = (
                    f"[AVISO] Duração do áudio ({audio_dur:.2f}s) difere do storyboard ({total_dur:.2f}s). "
                    "Use --words palavras.json para sincronia exata; aplicando apad + -t sem cortar o vídeo."
                )
                print(msg)
                warnings.append(msg)
            ln_filter = build_two_pass_loudnorm_filter(
                audio_path,
                target_lufs=-14.0,
                true_peak=-1.0,
                lra=9.0,
                trim_to_sec=total_dur,
            )
            audio_inputs = ["-i", str(audio_path)]
            # Pad antes, mede e normaliza no mesmo stream >= 3.5s, corta depois em total_dur (sem -shortest!)
            audio_filter = ["-af", ln_filter, "-t", f"{total_dur:.3f}"]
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
        if not out_mp4.exists() or out_mp4.stat().st_size == 0:
            raise RuntimeError(f"FFmpeg não gerou o vídeo esperado: {out_mp4}")

        if cover_out:
            cover_out.parent.mkdir(parents=True, exist_ok=True)
            if cover_out.exists():
                cover_out.unlink()
            run_cmd(
                [ffmpeg, "-y", "-ss", "0.35", "-i", str(out_mp4), "-frames:v", "1", "-update", "1", str(cover_out)],
                check=True,
            )
            if not cover_out.exists() or cover_out.stat().st_size == 0:
                raise RuntimeError(f"FFmpeg não gerou a capa esperada: {cover_out}")

    captions_burned = bool(full_karaoke_ass)
    manifest_path = write_render_manifest(
        out_mp4,
        viral_preset=preset_cfg["name"],
        captions_burned=captions_burned,
        caption_style="kinetic_karaoke" if captions_burned else None,
        storyboard=str(storyboard_path),
        words=str(words_path) if (words_path and words_path.exists()) else None,
        source="render_comic_reel",
    )

    plan["has_libass"] = has_libass
    plan["used_modes"] = used_modes
    plan["warnings"] = warnings
    plan["captions_burned"] = captions_burned
    plan["render_manifest"] = str(manifest_path)
    plan["output"] = str(out_mp4)
    if skip_qa:
        print("[AVISO] --skip-qa ativado: auditoria técnica e visual (Portão 5) foi PULADA (apenas rascunho).", file=sys.stderr)
    else:
        plan["qa"] = run_media_qa(
            out_mp4,
            expected_format="9:16" if height > width else "16:9" if width > height else "1:1",
            target_lufs=-14.0,
            report_out=qa_report_out,
            render_manifest_path=manifest_path,
            strict=strict,
            warnings=guard_warnings,
        )
    return plan


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Renderiza Reel Comic / Storytelling 2D em 9:16 (Python + FFmpeg).")
    parser.add_argument("storyboard", help="Caminho para comic_storyboard.json.")
    parser.add_argument("--out", default="out/comic_reel.mp4")
    parser.add_argument("--audio", default=None, help="Áudio mixado opcional (.wav/.mp3).")
    parser.add_argument("--words", default=None, help="palavras.json opcional para derivar durações das cenas (áudio primeiro).")
    parser.add_argument("--cover-out", default=None, help="Exporta PNG da capa extraída do frame inicial.")
    parser.add_argument("--viral-preset", choices=["off", "retencao_dinamica", "ritmo_narracao"], default="off")
    parser.add_argument("--j-cut-sec", type=float, default=None, help="J-cut visual comic (0.0–0.40s; desloca só o corte visual).")
    parser.add_argument("--dry-run", action="store_true", help="Mostra o plano de cenas sem renderizar (sai com código 1 se o guard reprovar).")
    parser.add_argument("--skip-qa", action="store_true", help="Pula a auditoria QA automática (Portão 5).")
    parser.add_argument("--strict", action="store_true", help="Transforma warnings (ex.: capa vazia) em reprovação.")
    parser.add_argument("--force", action="store_true", help="Permite continuar/exit 0 mesmo se o guard ou QA reprovarem (apenas rascunho).")
    parser.add_argument("--qa-report", default=None, help="Salva relatório JSON do QA neste caminho.")
    args = parser.parse_args()

    try:
        result = render_storyboard(
            Path(args.storyboard).resolve(),
            Path(args.out).resolve(),
            audio_path=Path(args.audio).resolve() if args.audio else None,
            words_path=Path(args.words).resolve() if args.words else None,
            cover_out=Path(args.cover_out).resolve() if args.cover_out else None,
            viral_preset=args.viral_preset,
            j_cut_sec=args.j_cut_sec,
            dry_run=args.dry_run,
            skip_qa=args.skip_qa,
            qa_report_out=Path(args.qa_report).resolve() if args.qa_report else None,
            force=args.force,
            strict=args.strict,
        )
    except ValueError as exc:
        print(f"[ERRO] {exc}", file=sys.stderr)
        return 1

    for msg in result.get("warnings", []):
        if str(msg).startswith("Inconsistência de preset:"):
            print(f"[AVISO] {msg}", file=sys.stderr)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.dry_run and not result.get("storyboard_passed", True) and not args.force:
        print("[GUARD] Storyboard reprovado (pré-render): corrija as falhas acima ou use --force para rascunho.", file=sys.stderr)
        return 1
    qa = result.get("qa")
    if qa and not qa.get("passed") and not args.force:
        print("[QA] Bloqueado (Portão 5): corrija as falhas acima ou use --force para rascunho.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
