#!/usr/bin/env python3
"""Renderizador determinístico de Construção 3D acumulativa (Three.js -> FFmpeg BT.709).

Reaproveita integralmente os módulos existentes do `video-forge-ai` sem modificá-los:
- `common.py`: `build_ass_filter`, `build_two_pass_loudnorm_filter`, `write_render_manifest`.
- `viral_preset.py`: `resolve_viral_preset(..., flow="build3d")`.
- `ass_captions.py`: `build_ass_karaoke` (queima direta na mesma passada; sem dupla queima).
- `build3d_guard.py`: validação pré-render (custo zero).
- `qa_check.py`: auditoria técnica/visual + `<video>.folha.png`.

Destaques de engenharia:
- Bundle 100% offline servido via interceptação de rota do Playwright (`page.route`) com
  MIME explícito para `.js`/`.mjs` (`application/javascript`) e `.ttf` (`font/ttf`),
  dispensando servidor HTTP local e funcionando tanto com Chromium da plataforma quanto
  com Playwright padrão.
- Suporte a `--chromium-path` ou variáveis de ambiente (`VF_CHROMIUM_PATH`,
  `CHROMIUM_PATH`, `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH`) para apontar o executável.
- Staging 100% offline em `.render_stage/` copiando `assets/vendor/three/` e `assets/fonts/`.
- Lookup normalizado de `trigger_word` em `palavras.json` para alinhar peça + SFX à palavra falada.
- Modo `--emit-project` para gerar `project.json` pronto para `build_audio.py --no-bed`.
- Modo `--dry-run` 100% offline (não exige Playwright nem FFmpeg).
"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from ass_captions import build_ass_karaoke
from build3d_guard import (
    VALID_SFX_CUES,
    check_build3d_storyboard,
    collect_storyboard_assets,
    compute_rhythm_report,
)
from common import (
    FONTS_DIR,
    REPO_ROOT,
    build_ass_filter,
    build_two_pass_loudnorm_filter,
    configure_utf8,
    find_ffmpeg,
    load_json,
    save_json,
    write_render_manifest,
)
from contact_sheet import build_grid_from_images, write_preview_markdown
from qa_check import run_media_qa
from viral_preset import resolve_viral_preset

CONFIG_MARKER = "<!-- VF_BUILD3D_CONFIG -->"
DEFAULT_TEMPLATE_PATH = REPO_ROOT / "templates" / "scene_build3d_base.html"
DEFAULT_VENDOR_THREE_DIR = REPO_ROOT / "assets" / "vendor" / "three"
STAGE_ORIGIN = "https://build3d.local"
CHROMIUM_ENV_VARS: tuple[str, ...] = (
    "VF_CHROMIUM_PATH",
    "CHROMIUM_PATH",
    "PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH",
)
MIME_TYPES: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".ttf": "font/ttf",
    ".woff2": "font/woff2",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


def resolve_preview_timestamp(beat: dict[str, Any], tl: dict[str, Any]) -> float:
    """Calcula instante de preview assentado após entrada + delay + animação das peças do beat."""
    start_s = float(tl.get("start_sec", 0.0))
    end_s = float(tl.get("end_sec", start_s + 1.0))
    trig_s = float(tl.get("trigger_time_sec", start_s))
    max_settle = 0.65
    for p in (beat.get("parts_add") or []):
        if not isinstance(p, dict):
            continue
        delay = max(0.0, float(p.get("anim_delay_sec") or 0.0))
        anim_dur = max(0.15, float(p.get("anim_duration_sec") or 0.55))
        if str(p.get("anim") or "none") == "none":
            settle = delay + 0.1
        else:
            settle = delay + anim_dur + 0.1
        max_settle = max(max_settle, settle)
    ts = trig_s + max_settle
    return round(max(start_s, min(ts, end_s - 0.1)), 2)


def resolve_preview_timestamps(
    beat: dict[str, Any],
    tl: dict[str, Any],
    frames_per_beat: int = 1,
) -> list[tuple[str, float]]:
    """Retorna `[(slot, t_sec), ...]` para 1 frame (settled) ou 3 frames (start/mid/end)."""
    if int(frames_per_beat) <= 1:
        return [("settled", resolve_preview_timestamp(beat, tl))]
    start_s = float(tl.get("start_sec", 0.0))
    end_s = float(tl.get("end_sec", start_s + 1.0))
    hi = max(start_s, end_s - 0.1)
    dur = max(0.0, hi - start_s)
    t_start = round(min(hi, start_s + min(0.15, dur * 0.1)), 2)
    t_mid = round(min(hi, start_s + dur * 0.5), 2)
    t_end = round(hi, 2)
    return [("start", t_start), ("mid", t_mid), ("end", t_end)]


def _build_part_visible_map(beats: list[dict[str, Any]], timeline: list[dict[str, Any]]) -> dict[str, float]:
    """Mapeia `part_id -> t_visivel_sec` (`birthSec + anim_delay_sec`, beat 0 em 0.0)."""
    vis: dict[str, float] = {}
    for idx, (b, tl) in enumerate(zip(beats, timeline)):
        base_birth = 0.0 if idx == 0 else float(tl.get("trigger_time_sec", tl.get("start_sec", 0.0)))
        for p in b.get("parts_add") or []:
            if not isinstance(p, dict):
                continue
            pid = str(p.get("id") or "").strip()
            if not pid or pid in vis:
                continue
            delay = max(0.0, float(p.get("anim_delay_sec") or 0.0))
            vis[pid] = 0.0 if idx == 0 else round(base_birth + delay, 3)
    return vis


def normalize_token(text: str) -> str:
    """Normaliza token PT-BR removendo acentos, pontuação externa e caixa alta."""
    nfkd = unicodedata.normalize("NFKD", text or "")
    ascii_str = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"^[^\w]+|[^\w]+$", "", ascii_str).lower()


def resolve_beat_timeline(
    beats: list[dict[str, Any]],
    words: list[dict[str, Any]] | None = None,
    *,
    tail_pad_sec: float = 0.45,
) -> list[dict[str, Any]]:
    """Calcula `start_sec`, `end_sec`, `duration_sec` e `trigger_time_sec` de cada beat.

    Quando `words` está disponível, fatia os tokens proporcionalmente ao número de palavras
    em `beats[i].narration` (mesma lógica do pipeline comic) e busca `trigger_word` normalizado
    dentro da janela do beat para cravar o instante exato de entrada da peça 3D e do SFX.
    """
    if not beats:
        return []

    word_list = [w for w in (words or []) if isinstance(w, dict) and str(w.get("text", "")).strip()]
    if not word_list:
        timeline: list[dict[str, Any]] = []
        cursor = 0.0
        for b in beats:
            dur = max(0.5, float(b.get("duration_sec") or 5.0))
            offset = b.get("trigger_offset_sec")
            trig = cursor + (float(offset) if offset is not None else min(dur * 0.25, 1.0))
            trig = max(cursor, min(cursor + dur - 0.1, trig))
            timeline.append(
                {
                    "id": str(b.get("id", "")),
                    "kind": str(b.get("kind", "")),
                    "start_sec": round(cursor, 3),
                    "end_sec": round(cursor + dur, 3),
                    "duration_sec": round(dur, 3),
                    "trigger_time_sec": round(trig, 3),
                    "trigger_source": "offset_fallback",
                }
            )
            cursor += dur
        return timeline

    counts = [max(1, len(str(b.get("narration", "")).split())) for b in beats]
    total_tokens = sum(counts)
    total_words = len(word_list)

    timeline = []
    w_cursor = 0
    prev_end = 0.0
    for idx, (b, cnt) in enumerate(zip(beats, counts)):
        if idx == len(beats) - 1:
            chunk = word_list[w_cursor:]
        else:
            take = max(1, int(round(total_words * cnt / total_tokens)))
            remaining_beats = len(beats) - idx - 1
            take = min(take, max(0, total_words - w_cursor - remaining_beats))
            chunk = word_list[w_cursor : w_cursor + take]
        w_cursor += len(chunk)

        if chunk:
            last_end = float(chunk[-1].get("end", chunk[-1].get("start", prev_end)))
            pad = tail_pad_sec if idx == len(beats) - 1 else 0.20
            dur = max(0.6, (last_end + pad) - prev_end)
        else:
            dur = max(0.6, float(b.get("duration_sec") or 5.0))

        start_s = prev_end
        end_s = prev_end + dur
        prev_end = end_s

        # Lookup normalizado de trigger_word dentro do chunk do beat
        trig_s: float | None = None
        trig_source = "beat_start"
        tw_raw = str(b.get("trigger_word") or "").strip()
        if tw_raw and chunk:
            tw_norm = normalize_token(tw_raw)
            if tw_norm:
                for w in chunk:
                    if normalize_token(str(w.get("text", ""))) == tw_norm:
                        trig_s = float(w.get("start", start_s))
                        trig_source = "trigger_word"
                        break
        if trig_s is None and b.get("trigger_offset_sec") is not None:
            trig_s = start_s + float(b["trigger_offset_sec"])
            trig_source = "trigger_offset_sec"
        if trig_s is None:
            trig_s = start_s if idx == 0 else start_s + min(0.35, dur * 0.2)
            trig_source = "beat_start"

        trig_s = max(start_s, min(end_s - 0.05, trig_s))
        timeline.append(
            {
                "id": str(b.get("id", "")),
                "kind": str(b.get("kind", "")),
                "start_sec": round(start_s, 3),
                "end_sec": round(end_s, 3),
                "duration_sec": round(dur, 3),
                "trigger_time_sec": round(trig_s, 3),
                "trigger_source": trig_source,
            }
        )
    return timeline


def derive_build3d_sfx_events(
    beats: list[dict[str, Any]],
    timeline: list[dict[str, Any]],
    *,
    default_gain_db: float = -18.0,
) -> list[dict[str, Any]]:
    """Gera `sfx_events` unificados (`sfx_events[]` com `part:<id>` + legado `sfx_cue`)."""
    part_vis = _build_part_visible_map(beats, timeline)
    events: list[dict[str, Any]] = []
    for b, tl in zip(beats, timeline):
        bid = str(b.get("id", ""))
        raw_list = b.get("sfx_events")
        if isinstance(raw_list, list) and len(raw_list) > 0:
            for ev_idx, ev in enumerate(raw_list):
                if not isinstance(ev, dict):
                    continue
                cue = str(ev.get("cue") or "none").strip()
                if cue == "none":
                    continue
                if cue not in VALID_SFX_CUES:
                    raise ValueError(f"sfx_events[{ev_idx}].cue inválido em {bid}: {cue!r}")
                at_spec = str(ev.get("at") or "trigger").strip()
                if at_spec == "beat_start":
                    base_t = float(tl.get("start_sec", 0.0))
                elif at_spec == "trigger":
                    base_t = float(tl.get("trigger_time_sec", tl.get("start_sec", 0.0)))
                elif at_spec.startswith("part:"):
                    pid = at_spec.split(":", 1)[1].strip()
                    if pid not in part_vis:
                        raise ValueError(f"sfx_events[{ev_idx}].at referencia peça desconhecida em {bid}: {at_spec!r}")
                    base_t = part_vis[pid]
                else:
                    raise ValueError(f"sfx_events[{ev_idx}].at inválido em {bid}: {at_spec!r}")
                offset = float(ev.get("offset_sec") or 0.0)
                t_final = max(0.0, base_t + offset)
                gain_db = float(ev["gain_db"]) if ev.get("gain_db") is not None else default_gain_db
                events.append(
                    {
                        "type": cue,
                        "time": round(t_final, 3),
                        "gain_db": round(gain_db, 2),
                        "note": f"build3d:{bid}:{at_spec}",
                    }
                )
            continue

        cue = str(b.get("sfx_cue") or "none").strip()
        if cue == "none":
            continue
        if cue not in VALID_SFX_CUES:
            raise ValueError(f"sfx_cue inválido em {bid}: {cue!r}")
        gain_db = float(b["sfx_gain_db"]) if b.get("sfx_gain_db") is not None else default_gain_db
        events.append(
            {
                "type": cue,
                "time": round(float(tl["trigger_time_sec"]), 3),
                "gain_db": round(gain_db, 2),
                "note": f"build3d:{bid}:{tl.get('trigger_source', '')}",
            }
        )
    events.sort(key=lambda e: (e["time"], e["type"]))
    return events


def inject_build3d_config_html(scene_html: str, config: dict[str, Any]) -> str:
    """Injeta `window.__BUILD3D_CONFIG__` de forma segura (escapa `</`)."""
    config_js = json.dumps(config, ensure_ascii=False).replace("</", "<\\/")
    snippet = f"<script>window.__BUILD3D_CONFIG__ = {config_js};</script>"
    if CONFIG_MARKER in scene_html:
        return scene_html.replace(CONFIG_MARKER, snippet, 1)
    lower = scene_html.lower()
    head_close = lower.find("</head>")
    if head_close != -1:
        return f"{scene_html[:head_close]}  {snippet}\n{scene_html[head_close:]}"
    raise ValueError("Template HTML não possui marcador <!-- VF_BUILD3D_CONFIG --> nem tag </head>.")


def resolve_chromium_path(cli_path: str | None = None) -> str | None:
    """Resolve `executable_path` via `--chromium-path` ou variáveis de ambiente conhecidas."""
    if cli_path and cli_path.strip():
        return cli_path.strip()
    for env_key in CHROMIUM_ENV_VARS:
        val = (os.environ.get(env_key) or "").strip()
        if val:
            return val
    return None


def resolve_stage_route_response(
    stage_dir: Path,
    request_url: str,
    *,
    origin: str = STAGE_ORIGIN,
) -> tuple[int, str, bytes] | None:
    """Resolve uma URL da origem virtual do stage em `(status, content_type, body)`.

    Retorna `None` para qualquer URL fora de `origin` (permite `route.abort()` estrito,
    garantindo execução 100% offline sem servidor HTTP local).
    """
    origin_clean = origin.rstrip("/")
    if not (request_url == origin_clean or request_url.startswith(origin_clean + "/")):
        return None
    parsed = urlsplit(request_url)
    rel = unquote(parsed.path).lstrip("/") or "index.html"
    stage_root = stage_dir.resolve()
    target = (stage_root / rel).resolve()
    try:
        target.relative_to(stage_root)
    except ValueError:
        return (403, "text/plain; charset=utf-8", b"Forbidden")
    if not target.is_file():
        return (404, "text/plain; charset=utf-8", b"Not Found")
    ctype = MIME_TYPES.get(target.suffix.lower(), "application/octet-stream")
    return (200, ctype, target.read_bytes())


def make_mime_handler(directory: Path):
    """Cria handler HTTP local com MIME explícito (mantido para compatibilidade/inspeção manual)."""

    class Build3DHTTPRequestHandler(http.server.SimpleHTTPRequestHandler):
        extensions_map = {
            **http.server.SimpleHTTPRequestHandler.extensions_map,
            ".js": "application/javascript",
            ".mjs": "application/javascript",
            ".css": "text/css",
            ".json": "application/json",
            ".ttf": "font/ttf",
            ".woff2": "font/woff2",
            ".svg": "image/svg+xml",
        }

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return  # silencia logs ruidosos por frame/request

    return functools.partial(Build3DHTTPRequestHandler, directory=str(directory))


def stage_build3d_bundle(
    stage_dir: Path,
    injected_html: str,
    *,
    vendor_three_dir: Path = DEFAULT_VENDOR_THREE_DIR,
    fonts_dir: Path = FONTS_DIR,
    assets: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Monta `.render_stage/` 100% local e offline (`index.html`, `./vendor/three`, `./fonts`, `./assets`)."""
    stage_dir.mkdir(parents=True, exist_ok=True)
    index_path = stage_dir / "index.html"
    index_path.write_text(injected_html, encoding="utf-8")

    if not (vendor_three_dir / "three.module.js").is_file():
        raise FileNotFoundError(
            f"Three.js vendorizado não encontrado em {vendor_three_dir}. "
            "Esperado three.module.js (+ three.core.js e LICENSE)."
        )
    dest_vendor = stage_dir / "vendor" / "three"
    if dest_vendor.exists():
        shutil.rmtree(dest_vendor)
    dest_vendor.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(vendor_three_dir, dest_vendor)

    dest_fonts = stage_dir / "fonts"
    if dest_fonts.exists():
        shutil.rmtree(dest_fonts)
    dest_fonts.mkdir(parents=True, exist_ok=True)
    copied_fonts: list[str] = []
    if fonts_dir.is_dir():
        for ttf in sorted(fonts_dir.glob("*.ttf")):
            shutil.copy2(ttf, dest_fonts / ttf.name)
            copied_fonts.append(ttf.name)

    dest_assets = stage_dir / "assets"
    if dest_assets.exists():
        shutil.rmtree(dest_assets)
    copied_assets: list[dict[str, Any]] = []
    if assets:
        stage_root = stage_dir.resolve()
        for item in assets:
            src = Path(item["source"]).resolve()
            stage_rel = str(item["stage_rel"])
            dest = (stage_root / stage_rel).resolve()
            try:
                dest.relative_to(stage_root)
            except ValueError as exc:
                raise ValueError(f"Asset staged fora de .render_stage: {stage_rel!r}") from exc
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            copied_assets.append(
                {
                    "stage_rel": stage_rel,
                    "url": str(item["url"]),
                    "bytes": int(item["bytes"]),
                    "sha256": str(item["sha256"]),
                }
            )

    return {
        "stage_dir": str(stage_dir),
        "index_html": str(index_path),
        "vendor_three_files": sorted(p.name for p in dest_vendor.iterdir() if p.is_file()),
        "fonts": copied_fonts,
        "assets": copied_assets,
    }


def build_ffmpeg_command(
    ffmpeg: str,
    *,
    out_path: Path,
    fps: int,
    duration_sec: float,
    audio_path: Path | None = None,
    ass_path: Path | None = None,
    fonts_dir: Path = FONTS_DIR,
    apply_loudnorm: bool = False,
    target_lufs: float = -14.0,
    png_pipe: bool = True,
    crf: int = 21,
) -> list[str]:
    """Constrói comando FFmpeg BT.709 `yuv420p` (`tv`) com queima ASS opcional e loudnorm opcional."""
    in_codec = "png" if png_pipe else "mjpeg"
    vf_parts = ["scale=out_range=tv,format=yuv420p" if png_pipe else "scale=in_range=pc:out_range=tv,format=yuv420p"]
    if ass_path is not None:
        vf_parts.insert(0, build_ass_filter(ass_path, fonts_dir=fonts_dir))

    cmd = [
        ffmpeg,
        "-y",
        "-f",
        "image2pipe",
        "-vcodec",
        in_codec,
        "-framerate",
        str(int(fps)),
        "-i",
        "-",
    ]
    if audio_path is not None:
        cmd.extend(["-i", str(audio_path)])
    else:
        # Áudio silencioso de fallback somente quando --audio não for informado em spike visual
        cmd.extend(["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"])

    cmd.extend(
        [
            "-vf",
            ",".join(vf_parts),
            "-c:v",
            "libx264",
            "-profile:v",
            "high",
            "-preset",
            "medium",
            "-crf",
            str(int(crf)),
            "-color_range",
            "tv",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-colorspace",
            "bt709",
        ]
    )

    if audio_path is not None and apply_loudnorm:
        af = build_two_pass_loudnorm_filter(
            audio_path,
            target_lufs=target_lufs,
            true_peak=-1.0,
            lra=9.0,
            trim_to_sec=duration_sec,
        )
    else:
        af = "apad"

    cmd.extend(
        [
            "-af",
            af,
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-t",
            f"{duration_sec:.3f}",
            "-movflags",
            "+faststart",
            str(out_path),
        ]
    )
    return cmd


def build_project_export(
    sb: dict[str, Any],
    timeline: list[dict[str, Any]],
    sfx_events: list[dict[str, Any]],
) -> dict[str, Any]:
    """Exporta `project.json` pronto para `scripts/build_audio.py --no-bed`."""
    audio_cfg = sb.get("audio") or {}
    total_dur = round(max((float(tl["end_sec"]) for tl in timeline), default=0.0), 3)
    return {
        "project_id": sb.get("project_id", "build3d_project"),
        "title": sb.get("title", ""),
        "flow": "build3d",
        "duration_sec": total_dur,
        "target_lufs": float(audio_cfg.get("target_lufs", -14.0)),
        "audio_bed": {"enabled": bool(audio_cfg.get("use_bed", False))},
        "sfx_events": sfx_events,
    }


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Renderiza storyboard build3d (Three.js -> MP4 BT.709).")
    parser.add_argument("--storyboard", required=True, help="Caminho para build3d_storyboard.json.")
    parser.add_argument("--scene", default=str(DEFAULT_TEMPLATE_PATH), help="Template HTML Three.js offline.")
    parser.add_argument("--words", default=None, help="palavras.json (ativa lookup trigger_word + legenda ASS).")
    parser.add_argument("--audio", default=None, help="mix_final.wav (ou voz.wav com --apply-loudnorm).")
    parser.add_argument("--out", required=True, help="Saída .mp4 (ou pasta de frames com --preview).")
    parser.add_argument("--viral-preset", choices=["off", "retencao_dinamica", "ritmo_narracao"], default="ritmo_narracao")
    parser.add_argument(
        "--chromium-path",
        default=None,
        help="Caminho opcional do executável Chromium (ou use VF_CHROMIUM_PATH / CHROMIUM_PATH / PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH).",
    )
    parser.add_argument("--apply-loudnorm", action="store_true", help="Roda loudnorm 2-passadas no áudio informado.")
    parser.add_argument("--no-captions", action="store_true", help="Não queima legenda ASS karaokê no vídeo.")
    parser.add_argument("--preview", action="store_true", help="Salva PNGs dos momentos-chave + checa label bounds.")
    parser.add_argument(
        "--preview-frames",
        type=int,
        choices=[1, 3],
        default=1,
        help="Frames por beat no --preview (1=assentado, 3=início/meio/fim em preview_temporal.png).",
    )
    parser.add_argument(
        "--preview-clip",
        action="store_true",
        help="Gera preview_clip.mp4 leve (meia resolução) junto com --preview.",
    )
    parser.add_argument(
        "--preview-clip-fps",
        type=int,
        default=12,
        help="FPS do preview_clip.mp4 (padrão: 12).",
    )
    parser.add_argument("--dry-run", action="store_true", help="Valida guard e grava plano JSON sem Playwright/FFmpeg.")
    parser.add_argument("--emit-project", default=None, help="Grava project.json com sfx_events para build_audio.py.")
    parser.add_argument("--allow-short", action="store_true", help="Permite duração < 60s (spike Fase 0 / testes).")
    parser.add_argument("--strict", action="store_true", help="Transforma avisos do guard e QA em reprovação.")
    parser.add_argument("--force", action="store_true", help="Ignora reprovações do build3d_guard.")
    parser.add_argument("--skip-qa", action="store_true", help="Pula qa_check após render (não recomendado).")
    parser.add_argument("--jpg-pipe", action="store_true", help="Usa JPEG q92 no pipe em vez de PNG lossless.")
    parser.add_argument("--crf", type=int, default=21)
    args = parser.parse_args()

    sb_path = Path(args.storyboard).resolve()
    scene_path = Path(args.scene).resolve()
    out_path = Path(args.out).resolve()
    sb = load_json(sb_path)
    scene_html = scene_path.read_text(encoding="utf-8")

    words_list: list[dict[str, Any]] = []
    words_path_resolved: Path | None = None
    if args.words:
        words_path_resolved = Path(args.words).resolve()
        wdata = load_json(words_path_resolved)
        words_list = list(wdata.get("words", wdata if isinstance(wdata, list) else []))

    checks, warnings = check_build3d_storyboard(
        sb,
        template_html=scene_html,
        storyboard_dir=sb_path.parent,
        words=words_list or None,
        allow_short=args.allow_short,
        strict=args.strict,
    )
    for msg in warnings:
        print(f"[AVISO] {msg}", file=sys.stderr)
    guard_passed = all(c["passed"] for c in checks)

    beats = sb.get("beats") or []
    timeline = resolve_beat_timeline(beats, words=words_list or None)
    sfx_events = derive_build3d_sfx_events(beats, timeline)
    rhythm = compute_rhythm_report(sb)
    total_dur = round(max((float(tl["end_sec"]) for tl in timeline), default=0.0), 3)
    fps = int(sb.get("fps", 30))
    width = int(sb.get("width", 1080))
    height = int(sb.get("height", 1920))
    total_frames = max(1, int(round(total_dur * fps)))

    preset_cfg = resolve_viral_preset(args.viral_preset, flow="build3d")
    will_burn_captions = bool(words_list) and not args.no_captions

    if args.emit_project:
        proj_path = Path(args.emit_project).resolve()
        save_json(proj_path, build_project_export(sb, timeline, sfx_events))
        print(f"[OK] project.json exportado para build_audio.py: {proj_path} ({len(sfx_events)} SFX).")

    if args.dry_run:
        plan_path = out_path.with_suffix(".plan.json") if out_path.suffix else out_path / "build3d.plan.json"
        plan = {
            "storyboard": str(sb_path),
            "scene_template": str(scene_path),
            "guard_passed": guard_passed,
            "guard_checks": checks,
            "warnings": warnings,
            "viral_preset": preset_cfg["name"],
            "flow": preset_cfg["flow"],
            "captions_burned": will_burn_captions,
            "fps": fps,
            "width": width,
            "height": height,
            "duration_sec": total_dur,
            "total_frames": total_frames,
            "timeline": timeline,
            "sfx_events": sfx_events,
            "rhythm": rhythm,
        }
        save_json(plan_path, plan)
        print(f"[DRY-RUN] Plano salvo em {plan_path} (guard_passed={guard_passed}, {total_frames} frames).")
        if not guard_passed and not args.force:
            return 1
        return 0

    if not guard_passed and not args.force:
        failed = [c["check"] for c in checks if not c["passed"]]
        print(f"[ERRO] build3d_guard reprovou antes do render: {', '.join(failed)}", file=sys.stderr)
        return 1

    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except ImportError:
        print(
            "[ERRO] Playwright não está instalado neste ambiente. "
            "Instale com: pip install playwright && python -m playwright install chromium",
            file=sys.stderr,
        )
        return 1

    staged_assets, asset_url_map, asset_errors, _ = collect_storyboard_assets(sb, storyboard_dir=sb_path.parent)
    if asset_errors and not args.force:
        print(f"[ERRO] Assets image_plane inválidos: {'; '.join(asset_errors[:4])}", file=sys.stderr)
        return 1

    stage_dir = (out_path.parent if out_path.suffix else out_path) / ".render_stage"
    injected_html = inject_build3d_config_html(
        scene_html,
        {
            "storyboard": sb,
            "timeline": timeline,
            "viralPreset": preset_cfg["name"],
            "assetUrlMap": asset_url_map,
        },
    )
    chromium_path = resolve_chromium_path(args.chromium_path)
    if chromium_path and not Path(chromium_path).is_file():
        print(f"[ERRO] Executável Chromium não encontrado em: {chromium_path}", file=sys.stderr)
        return 1

    stage_info = stage_build3d_bundle(stage_dir, injected_html, assets=staged_assets)
    asset_manifest = stage_info.get("assets", [])
    url = f"{STAGE_ORIGIN}/index.html"

    with sync_playwright() as p:
        launch_kwargs: dict[str, Any] = {
            "headless": True,
            "args": [
                "--use-gl=angle",
                "--use-angle=swiftshader-webgl",
                "--enable-webgl",
                "--ignore-gpu-blocklist",
                "--enable-unsafe-swiftshader",
            ],
        }
        if chromium_path:
            launch_kwargs["executable_path"] = chromium_path
        browser = p.chromium.launch(**launch_kwargs)
        page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
        console_errors: list[str] = []
        page.on("pageerror", lambda err: console_errors.append(str(err)))

        def _handle_stage_route(route: Any) -> None:
            resp = resolve_stage_route_response(stage_dir, route.request.url)
            if resp is None:
                route.abort()
                return
            status, ctype, body = resp
            route.fulfill(status=status, content_type=ctype, body=body)

        page.route("**/*", _handle_stage_route)
        page.goto(url, wait_until="networkidle")
        page.evaluate("() => window.prewarm()")

        if args.preview:
            preview_dir = out_path if out_path.suffix == "" else out_path.parent / "preview_frames"
            preview_dir.mkdir(parents=True, exist_ok=True)
            part_vis_map = _build_part_visible_map(beats, timeline)

            # Sempre captura frame_00_initial.png (t=0.0) para auditar hook inicial
            page.evaluate("(t) => window.renderAt(t)", 0.0)
            init_frame_path = preview_dir / "frame_00_initial.png"
            page.screenshot(path=str(init_frame_path), type="png")

            bounds_report: list[dict[str, Any]] = []
            frame_paths: list[Path] = []
            captions: list[str] = []
            temporal_paths: list[Path] = []
            temporal_captions: list[str] = []
            for idx, (beat, tl) in enumerate(zip(beats, timeline)):
                lbl = beat.get("label") if isinstance(beat.get("label"), dict) else {}
                lbl_text = str(lbl.get("text") or "").strip()
                lbl_metric = str(lbl.get("metric") or "").strip()
                label_full = f"{lbl_text} ({lbl_metric})" if (lbl_text and lbl_metric) else lbl_text
                parts_added = [str(p.get("id") or "") for p in (beat.get("parts_add") or []) if isinstance(p, dict)]
                narr = str(beat.get("narration") or "").strip()
                anchor_part = str(lbl.get("anchor_part") or "").strip()
                anchor_vis_t = part_vis_map.get(anchor_part, 0.0) if anchor_part else 0.0

                ts = resolve_preview_timestamp(beat, tl)
                page.evaluate("(t) => window.renderAt(t)", ts)
                frame_file = preview_dir / f"beat_{idx:02d}_{tl['id']}_{ts:.2f}s.png"
                page.screenshot(path=str(frame_file), type="png")
                frame_paths.append(frame_file)
                bounds = page.evaluate("() => window.getLabelBounds()")
                if anchor_part and ts < anchor_vis_t:
                    bounds["anchorInFrame"] = None
                    bounds["anchorDeferred"] = True
                bounds_report.append(
                    {
                        "beat": tl["id"],
                        "kind": tl.get("kind", ""),
                        "t_sec": ts,
                        "label": label_full,
                        "parts_added": parts_added,
                        "narration": narr,
                        **bounds,
                    }
                )
                cap_lines = [f"#{idx + 1} {tl['id']} [{tl.get('kind', '')}] {ts:.2f}s"]
                if label_full:
                    cap_lines.append(f"Rótulo: {label_full}")
                if parts_added:
                    cap_lines.append(f"Peças: {', '.join(parts_added)}")
                if narr:
                    cap_lines.append(narr)
                captions.append("\n".join(cap_lines))

                if args.preview_frames == 3:
                    for slot, t_slot in resolve_preview_timestamps(beat, tl, frames_per_beat=3):
                        page.evaluate("(t) => window.renderAt(t)", t_slot)
                        t_file = preview_dir / f"beat_{idx:02d}_{tl['id']}_{slot}_{t_slot:.2f}s.png"
                        page.screenshot(path=str(t_file), type="png")
                        temporal_paths.append(t_file)
                        temporal_captions.append(f"#{idx + 1} {tl['id']} [{slot}] {t_slot:.2f}s")

            clip_name: str | None = None
            if args.preview_clip:
                ffmpeg_clip = find_ffmpeg()
                if not ffmpeg_clip:
                    print("[AVISO] FFmpeg ausente; preview_clip.mp4 não gerado.", file=sys.stderr)
                else:
                    clip_fps = max(1, min(30, int(args.preview_clip_fps or 12)))
                    clip_scale = 0.5
                    clip_w = max(2, int(round(width * clip_scale)) & ~1)
                    clip_h = max(2, int(round(height * clip_scale)) & ~1)
                    clip_path = preview_dir / "preview_clip.mp4"
                    clip_frames = max(1, int(round(total_dur * clip_fps)))
                    # Renderiza já em meia resolução (4x menos pixels no SwiftShader + JPEG encode)
                    page.set_viewport_size({"width": clip_w, "height": clip_h})
                    page.evaluate("(s) => window.setRenderScale(s)", clip_w / max(1, width))
                    clip_cmd = [
                        ffmpeg_clip,
                        "-y",
                        "-f",
                        "image2pipe",
                        "-vcodec",
                        "mjpeg",
                        "-framerate",
                        str(clip_fps),
                        "-i",
                        "-",
                        "-vf",
                        f"scale={clip_w}:{clip_h},scale=in_range=pc:out_range=tv,format=yuv420p",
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
                        str(clip_path),
                    ]
                    cproc = subprocess.Popen(clip_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
                    assert cproc.stdin is not None
                    try:
                        for cf in range(clip_frames):
                            page.evaluate("(t) => window.renderAt(t)", cf / clip_fps)
                            cproc.stdin.write(page.screenshot(type="jpeg", quality=80))
                    finally:
                        try:
                            cproc.stdin.close()
                        except OSError:
                            pass
                        cproc.wait()
                    if cproc.returncode == 0:
                        clip_name = clip_path.name
                    else:
                        print(f"[AVISO] Falha ao codificar preview_clip.mp4 (código {cproc.returncode}).", file=sys.stderr)

            save_json(
                preview_dir / "label_bounds.json",
                {
                    "console_errors": console_errors,
                    "assets": asset_manifest,
                    "initial_frame": init_frame_path.name,
                    "rhythm": rhythm,
                    "beats": bounds_report,
                },
            )
            browser.close()

            montage_name: str | None = None
            try:
                montage_path = preview_dir / "preview_montage.png"
                build_grid_from_images(frame_paths, montage_path, cols=3, tile_width=360, captions=captions)
                montage_name = montage_path.name
            except Exception as exc:  # noqa: BLE001
                print(f"[AVISO] Falha ao gerar preview_montage.png (usando preview.md): {exc}", file=sys.stderr)

            temporal_montage_name: str | None = None
            if temporal_paths:
                try:
                    t_montage_path = preview_dir / "preview_temporal.png"
                    build_grid_from_images(
                        temporal_paths,
                        t_montage_path,
                        cols=3,
                        tile_width=300,
                        captions=temporal_captions,
                    )
                    temporal_montage_name = t_montage_path.name
                except Exception as exc:  # noqa: BLE001
                    print(f"[AVISO] Falha ao gerar preview_temporal.png: {exc}", file=sys.stderr)

            write_preview_markdown(
                bounds_report,
                preview_dir / "preview.md",
                title=f"Preview Semântico — {sb.get('title') or sb.get('project_id', 'build3d')}",
                montage_name=montage_name,
                temporal_montage_name=temporal_montage_name,
                clip_name=clip_name,
                rhythm=rhythm,
            )

            overlaps = [b["beat"] for b in bounds_report if b.get("overlapsCaption")]
            if overlaps:
                print(f"[ERRO] Sobreposição de rótulo na faixa de legenda: {', '.join(overlaps)}", file=sys.stderr)
                return 1
            out_of_frame = [b["beat"] for b in bounds_report if b.get("anchorInFrame") is False]
            if out_of_frame:
                msg = f"Âncora fora do enquadramento em: {', '.join(out_of_frame)}"
                if args.strict:
                    print(f"[ERRO] {msg}", file=sys.stderr)
                    return 1
                print(f"[AVISO] {msg}", file=sys.stderr)
            print(f"[OK] {len(bounds_report)} frames de preview salvos em {preview_dir} (montagem + preview.md).")
            return 0

        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            browser.close()
            raise RuntimeError("FFmpeg não encontrado no PATH.")

        ass_path: Path | None = None
        if will_burn_captions:
            cap_zone = sb.get("caption_zone") or {}
            ass_text = build_ass_karaoke(
                words_list,
                width=width,
                height=height,
                font_size=int(cap_zone.get("font_size", 58)),
                primary_hex=preset_cfg["primary_hex"],
                highlight_hex=preset_cfg["highlight_hex"],
                outline_hex=preset_cfg["outline_hex"],
                margin_v=int(cap_zone.get("margin_v", 380)),
                kinetic=bool(preset_cfg["kinetic_captions"]),
                power_word_hex=preset_cfg["power_word_hex"],
            )
            ass_path = out_path.with_suffix(".ass")
            ass_path.parent.mkdir(parents=True, exist_ok=True)
            ass_path.write_text(ass_text, encoding="utf-8")

        audio_path = Path(args.audio).resolve() if args.audio else None
        target_lufs = float((sb.get("audio") or {}).get("target_lufs", -14.0))
        ff_cmd = build_ffmpeg_command(
            ffmpeg,
            out_path=out_path,
            fps=fps,
            duration_sec=total_dur,
            audio_path=audio_path,
            ass_path=ass_path,
            apply_loudnorm=bool(args.apply_loudnorm),
            target_lufs=target_lufs,
            png_pipe=not args.jpg_pipe,
            crf=args.crf,
        )

        out_path.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.Popen(ff_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        assert proc.stdin is not None
        pipe_error: str | None = None
        try:
            for f in range(total_frames):
                ts = f / fps
                page.evaluate("(t) => window.renderAt(t)", ts)
                frame_bytes = (
                    page.screenshot(type="jpeg", quality=92)
                    if args.jpg_pipe
                    else page.screenshot(type="png")
                )
                try:
                    proc.stdin.write(frame_bytes)
                except (BrokenPipeError, OSError) as exc:
                    pipe_error = f"Pipe do FFmpeg encerrado no frame {f}/{total_frames}: {exc}"
                    break
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass
            stderr_out = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
            proc.wait()
            browser.close()

        if pipe_error or proc.returncode != 0:
            tail = (stderr_out or "")[-800:]
            raise RuntimeError(f"{pipe_error or f'FFmpeg retornou código {proc.returncode}'}\n{tail}")
        if console_errors:
            print(f"[AVISO] Erros JS no console WebGL: {'; '.join(console_errors[:3])}", file=sys.stderr)

        write_render_manifest(
            out_path,
            viral_preset=preset_cfg["name"],
            captions_burned=will_burn_captions,
            caption_style=("kinetic_karaoke" if preset_cfg["kinetic_captions"] else "karaoke") if will_burn_captions else None,
            storyboard=str(sb_path),
            words=str(words_path_resolved) if words_path_resolved else None,
            source="render_build3d",
            extra={
                "flow": "build3d",
                "total_frames": total_frames,
                "duration_sec": total_dur,
                "assets": asset_manifest,
            },
        )
        print(f"[OK] build3d renderizado: {out_path} ({total_frames} frames, captions_burned={will_burn_captions}).")

        if not args.skip_qa:
            expected_fmt = "9:16" if height > width else "16:9"
            qa_report = run_media_qa(
                out_path,
                expected_format=expected_fmt,
                target_lufs=target_lufs,
                expect_captions_burned=will_burn_captions,
                strict=args.strict,
                report_out=out_path.with_suffix(".qa.json"),
            )
            if not qa_report["passed"]:
                return 1
        else:
            print("[AVISO] --skip-qa ativo: auditoria visual automática foi pulada.", file=sys.stderr)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
