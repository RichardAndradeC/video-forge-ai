#!/usr/bin/env python3
"""Extrai Blueprint de Estilo Abstrato (JSON + Markdown) — Antiplágio.

Mede apenas propriedades estruturais e de ritmo (proporção, FPS, cortes, duração
média de planos e recomendações genéricas), sem copiar roteiro, voz, música ou clipes.
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
from pathlib import Path
from typing import Any

from common import configure_utf8, find_ffmpeg, load_json, probe_media, run_cmd, save_json, validate_against_schema


def detect_cuts_ffmpeg(video_path: Path, threshold: float = 0.35, max_seconds: float = 180.0) -> list[float]:
    """Detecta mudanças bruscas de plano via filtro select='gt(scene,...)' do FFmpeg."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return []
    proc = run_cmd(
        [
            ffmpeg,
            "-t",
            str(max_seconds),
            "-i",
            str(video_path),
            "-filter:v",
            f"select='gt(scene,{threshold})',showinfo",
            "-f",
            "null",
            "-",
        ],
        check=False,
        timeout=120,
    )
    cuts: list[float] = []
    for match in re.finditer(r"pts_time:([0-9]+\.?[0-9]*)", proc.stderr or ""):
        ts = round(float(match.group(1)), 2)
        if not cuts or ts - cuts[-1] >= 0.3:
            cuts.append(ts)
    return cuts


def classify_pacing(avg_shot: float) -> str:
    if avg_shot <= 1.8:
        return "rapid"
    if avg_shot <= 3.2:
        return "fast"
    if avg_shot <= 6.0:
        return "moderate"
    return "slow"


def build_blueprint(meta: dict[str, Any], cuts: list[float]) -> dict[str, Any]:
    media = meta["media"]
    duration = float(media.get("duration_sec") or 0.0)
    boundaries = [0.0, *cuts, duration] if duration > 0 else [0.0]
    shot_lengths = [round(b - a, 2) for a, b in zip(boundaries, boundaries[1:]) if b - a > 0.1]
    if not shot_lengths:
        shot_lengths = [round(duration, 2) if duration > 0 else 1.0]
    avg_shot = round(sum(shot_lengths) / len(shot_lengths), 2)
    word_budget = int(round(min(duration, 60.0) * 2.35)) if duration > 0 else 90

    blueprint: dict[str, Any] = {
        "schema_version": "1.0.0",
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "source": {
            "platform": meta.get("platform", "local_file"),
            "source_type": meta.get("source_type", "local_file"),
            "original_url": meta.get("original_url"),
            "width": int(media.get("width", 1080)),
            "height": int(media.get("height", 1920)),
            "duration_sec": duration,
            "fps": max(1.0, float(media.get("fps") or 30.0)),
            "has_audio": bool(media.get("has_audio", True)),
        },
        "aspect_ratio": media.get("aspect_ratio", "9:16"),
        "structure": {
            "hook_window_sec": min(3.0, duration) if duration > 0 else 3.0,
            "hook_pattern": "Contradição visual ou pergunta direta nos primeiros 3 segundos",
            "narrative_arc": [
                "Gancho / contradição (0–3 s)",
                "Pergunta central ou tensão (3–9 s)",
                "Desenvolvimento factual ou escalada em blocos curtos",
                "Reviravolta / clímax visual",
                "Fechamento com pergunta aberta ou loop",
            ],
            "estimated_word_budget": word_budget,
            "cta_style": "Pergunta natural ligada ao tema (sem propaganda forçada)",
        },
        "editing_rhythm": {
            "estimated_cuts": len(cuts),
            "avg_shot_duration_sec": avg_shot,
            "min_shot_duration_sec": min(shot_lengths),
            "max_shot_duration_sec": max(shot_lengths),
            "pacing_label": classify_pacing(avg_shot),
            "scene_change_timestamps": cuts,
        },
        "visual_language": {
            "framing_notes": "Respeitar zonas seguras da proporção detectada; manter 1 foco visual forte por plano.",
            "uses_motion_graphics": True,
            "uses_collage_or_archival": False,
            "uses_broll": len(cuts) >= 4,
            "subtitle_cadence": "Blocos de até 2 linhas, corte seco, sincronia exata por palavra.",
            "easing_curve": "cubic-bezier(0.82, 0, 0.3, 1)",
        },
        "sound_design": {
            "voice_first": bool(media.get("has_audio", True)),
            "target_lufs": -14.0,
            "sfx_categories": ["whoosh", "paper_land", "marker", "sub_hit", "click"],
            "music_ducking": True,
        },
        "anti_plagiarism_attestation": {
            "no_verbatim_script": True,
            "no_copied_media": True,
            "no_copied_voice_or_music": True,
            "notes": "Replicar apenas ritmo, proporção e estrutura narrativa com conteúdo 100% original.",
        },
    }
    return blueprint


def render_markdown(bp: dict[str, Any]) -> str:
    src = bp["source"]
    rhy = bp["editing_rhythm"]
    lines = [
        "# Blueprint de Estilo Abstrato (Antiplágio)",
        "",
        f"- **Origem:** `{src['platform']}` ({src['source_type']})",
        f"- **Proporção detectada:** `{bp['aspect_ratio']}` (`{src['width']}×{src['height']}`, `{src['fps']} fps`, `{src['duration_sec']} s`)",
        f"- **Ritmo:** `{rhy['pacing_label']}` — `{rhy['estimated_cuts']}` cortes, plano médio de `{rhy['avg_shot_duration_sec']} s`",
        f"- **Orçamento sugerido de narração:** `~{bp['structure']['estimated_word_budget']}` palavras (se Short ≤ 60 s)",
        f"- **Curva de movimento sugerida:** `{bp['visual_language']['easing_curve']}`",
        f"- **Loudness alvo:** `{bp['sound_design']['target_lufs']} LUFS` (áudio primeiro)",
        "",
        "## Arco Narrativo Sugerido (100% original)",
        *[f"- {step}" for step in bp["structure"]["narrative_arc"]],
        "",
        "## Atestado Antiplágio",
        "- Zero falas ou roteiro literal copiados.",
        "- Zero clipes, imagens, voz ou música protegida reaproveitados.",
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Gera Blueprint de Estilo Abstrato (JSON/MD).")
    parser.add_argument("input", help="Caminho para metadata.json gerado por fetch_reference.py ou vídeo local.")
    parser.add_argument("--out", default="work/blueprint", help="Diretório de saída.")
    parser.add_argument("--threshold", type=float, default=0.35, help="Sensibilidade de detecção de cena (0.1–0.9).")
    args = parser.parse_args()

    inp = Path(args.input).resolve()
    if inp.suffix.lower() == ".json":
        meta = load_json(inp)
        video_path = Path(meta["video_path"])
    else:
        video_path = inp
        meta = {
            "platform": "local_file",
            "source_type": "local_file",
            "original_url": None,
            "video_path": str(video_path),
            "media": probe_media(video_path),
        }

    cuts = detect_cuts_ffmpeg(video_path, threshold=args.threshold)
    bp = build_blueprint(meta, cuts)
    errors = validate_against_schema(bp, "style_blueprint.schema.json")
    if errors:
        print(f"[ERRO] Blueprint inválido: {errors}")
        return 1

    out_dir = Path(args.out).resolve()
    save_json(out_dir / "style_blueprint.json", bp)
    (out_dir / "style_blueprint.md").write_text(render_markdown(bp), encoding="utf-8")
    print(f"[OK] Blueprint salvo em {out_dir}/style_blueprint.json e .md ({len(cuts)} cortes detectados).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
