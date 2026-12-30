#!/usr/bin/env python3
"""Orquestrador modular de Minidrama (aditivo, sem alterar os fluxos existentes).

Subcomandos:
- `export`: lê `minidrama_script.json` (+ `character_bible.json` opcional), exporta
  `prompts_clipes.json` / `prompts_clipes.md` (imagem + movimento + atuação + fala)
  e cria o checklist persistente `minidrama_manifest.json`.
- `ingest`: recebe clipes gerados por qualquer provedor (local, grátis ou externo),
  inspeciona codec/duração/proporção, extrai último frame limpo para `chain_last_frame`
  e atualiza o manifesto de forma incremental (via SHA-256).
- `lipsync`: adaptador plugável e opcional (desligado por padrão) para motores locais
  (Wav2Lip, MuseTalk, LatentSync ou comando CLI customizado sem shell=True).
- `assemble`: reconcilia durações (trim / tpad), monta o vídeo `BT.709/tv`, acopla o
  áudio existente em `-14 LUFS` (2 passadas com pad antes/corte depois), opcionalmente
  queima legendas `.ass` em até 2 linhas e executa o Portão 5 (`qa_check.py`).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from ass_captions import build_ass_karaoke, format_ass_time, parse_srt
from common import (
    MIN_LOUDNORM_SEC,
    REPO_ROOT,
    build_ass_filter,
    build_two_pass_loudnorm_filter,
    classify_aspect_ratio,
    configure_utf8,
    find_ffmpeg,
    load_json,
    load_project_env,
    measure_loudnorm_stats,
    probe_media,
    run_cmd,
    save_json,
    validate_against_schema,
)
from qa_check import run_media_qa
from viral_preset import (
    build_ffmpeg_room_tone_filter_graph,
    build_hook_zoom_filter,
    derive_cut_times_from_manifest,
    plan_auto_sfx,
    resolve_viral_preset,
)

SUPPORTED_VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".webm")
SUPPORTED_AUDIO_EXTS = (".wav", ".mp3", ".m4a", ".flac", ".ogg")

DEFAULT_NEGATIVE_PROMPT = (
    "blurry, distorted face, extra fingers, deformed hands, warped text, watermark, "
    "subtitle burned in, sudden costume change, inconsistent lighting, low resolution"
)

LOCAL_LIPSYNC_ENV_VARS = {
    "wav2lip": "WAV2LIP_CMD",
    "musetalk": "MUSETALK_CMD",
    "latentsync": "LATENTSYNC_CMD",
}


def compute_sha256(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def default_dimensions(fmt: str, width: int | None = None, height: int | None = None) -> tuple[int, int]:
    if width and height:
        return int(width), int(height)
    if fmt == "16:9":
        return 1920, 1080
    return 1080, 1920


def resolve_bible_path(
    script_path: Path,
    script_data: dict[str, Any],
    explicit_bible: Path | None = None,
) -> Path | None:
    if explicit_bible is not None:
        return explicit_bible.resolve()
    ref = script_data.get("character_bible_ref")
    if not ref:
        return None
    for candidate in (script_path.parent / str(ref), REPO_ROOT / str(ref)):
        if candidate.is_file():
            return candidate.resolve()
    return None


def _build_scene_prompt_entry(
    script: dict[str, Any],
    scene: dict[str, Any],
    bible: dict[str, Any] | None,
    *,
    width: int,
    height: int,
    prev_scene_id: str | None,
) -> dict[str, Any]:
    char_map: dict[str, dict[str, Any]] = {}
    loc_map: dict[str, dict[str, Any]] = {}
    if bible:
        for ch in bible.get("characters", []):
            char_map[str(ch["id"])] = ch
        for loc in bible.get("locations", []):
            loc_map[str(loc["id"])] = loc

    scene_id = str(scene["scene_id"])
    location_id = str(scene["location_id"])
    continuity = str(scene["continuity_mode"])
    ref_frame = f"frames/{prev_scene_id}_last_clean.png" if (continuity == "chain_last_frame" and prev_scene_id) else None

    dialogue_raw = scene.get("dialogue", []) or []
    present_ids: list[str] = []
    dialogue_entries: list[dict[str, Any]] = []
    for line in dialogue_raw:
        cid = str(line["character_id"])
        if cid not in present_ids:
            present_ids.append(cid)
        ch_info = char_map.get(cid, {})
        dialogue_entries.append(
            {
                "character_id": cid,
                "character_name": ch_info.get("name", cid),
                "line": line["line"],
                "emotion": line["emotion"],
                "subtext": line["subtext"],
                "pause_after_sec": float(line.get("pause_after_sec", 0.0)),
                "voice_profile": ch_info.get("voice_profile"),
            }
        )

    image_parts: list[str] = []
    if bible:
        if bible.get("visual_style"):
            image_parts.append(str(bible["visual_style"]))
        if bible.get("era_and_setting"):
            image_parts.append(f"Setting: {bible['era_and_setting']}")
        if bible.get("camera_and_lens"):
            image_parts.append(f"Camera/Lens: {bible['camera_and_lens']}")
        loc_info = loc_map.get(location_id)
        if loc_info:
            image_parts.append(f"Location ({loc_info['name']}): {loc_info['description']}. Lighting: {loc_info['lighting']}")
        elif bible.get("lighting_baseline"):
            image_parts.append(f"Lighting: {bible['lighting_baseline']}")
        for cid in present_ids:
            ch_info = char_map.get(cid)
            if ch_info:
                extras = f" {ch_info['hair_and_features']}" if ch_info.get("hair_and_features") else ""
                image_parts.append(
                    f"Character {ch_info['name']} ({ch_info['age_range']}): "
                    f"{ch_info['appearance']}{extras}. Wardrobe: {ch_info['wardrobe']}"
                )

    if scene.get("visual_prompt"):
        image_parts.append(str(scene["visual_prompt"]))
    if ref_frame:
        image_parts.append(
            f"Start EXACTLY from reference first frame '{ref_frame}' preserving wardrobe, lighting, face identity and props."
        )

    motion_parts = [
        f"Camera: {scene['camera_direction']}",
        f"Acting & blocking: {scene['acting_notes']}",
    ]
    if dialogue_entries:
        spoken = " | ".join(
            f"{d['character_name']} ({d['emotion']}): \"{d['line']}\"" for d in dialogue_entries
        )
        motion_parts.append(f"Dialogue pacing & lip movement cues: {spoken}")

    return {
        "scene_id": scene_id,
        "location_id": location_id,
        "duration_sec": float(scene["duration_sec"]),
        "continuity_mode": continuity,
        "audio_transition": scene.get("audio_transition", "hard"),
        "reference_frame_path": ref_frame,
        "expected_filename": f"{scene_id}.mp4",
        "recommended_resolution": f"{width}x{height}",
        "has_dialogue": bool(dialogue_entries),
        "characters_in_scene": present_ids,
        "image_prompt": ". ".join(p.strip().rstrip(".") for p in image_parts if p and str(p).strip()) + ".",
        "motion_prompt": ". ".join(p.strip().rstrip(".") for p in motion_parts if p and str(p).strip()) + ".",
        "negative_prompt": DEFAULT_NEGATIVE_PROMPT,
        "dialogue": dialogue_entries,
        "sfx_cues": scene.get("sfx_cues", []),
    }


def export_prompt_pack(
    script_path: Path,
    out_dir: Path,
    *,
    bible_path: Path | None = None,
    width: int | None = None,
    height: int | None = None,
    fps: int = 24,
    target_lufs: float = -14.0,
) -> dict[str, Any]:
    script_path = script_path.resolve()
    script_data = load_json(script_path)
    script_errors = validate_against_schema(script_data, "minidrama_script.schema.json")
    if script_errors:
        raise ValueError(f"Roteiro de minidrama inválido: {script_errors}")

    resolved_bible = resolve_bible_path(script_path, script_data, bible_path)
    bible_data: dict[str, Any] | None = None
    if resolved_bible is not None:
        bible_data = load_json(resolved_bible)
        bible_errors = validate_against_schema(bible_data, "character_bible.schema.json")
        if bible_errors:
            raise ValueError(f"Bíblia de continuidade inválida: {bible_errors}")

    fmt = str(script_data["format"])
    w, h = default_dimensions(fmt, width, height)
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "clips").mkdir(exist_ok=True)
    (out_dir / "frames").mkdir(exist_ok=True)

    prompts: list[dict[str, Any]] = []
    manifest_scenes: list[dict[str, Any]] = []
    prev_scene_id: str | None = None
    for scene in script_data["scenes"]:
        entry = _build_scene_prompt_entry(
            script_data,
            scene,
            bible_data,
            width=w,
            height=h,
            prev_scene_id=prev_scene_id,
        )
        prompts.append(entry)
        manifest_scenes.append(
            {
                "scene_id": entry["scene_id"],
                "location_id": entry["location_id"],
                "expected_filename": entry["expected_filename"],
                "target_duration_sec": entry["duration_sec"],
                "continuity_mode": entry["continuity_mode"],
                "audio_transition": entry["audio_transition"],
                "reference_frame_path": entry["reference_frame_path"],
                "has_dialogue": entry["has_dialogue"],
                "status": "pending",
                "clip_path": None,
                "clip_sha256": None,
                "measured_width": None,
                "measured_height": None,
                "measured_duration_sec": None,
                "last_clean_frame_path": None,
                "frame_extractor": None,
                "scene_audio_path": None,
                "warnings": [],
                "lip_sync": {
                    "status": "pending" if entry["has_dialogue"] else "skipped",
                    "applied": False,
                    "engine": None,
                    "output_path": None,
                    "reason": None if entry["has_dialogue"] else "sem_dialogo",
                },
            }
        )
        prev_scene_id = entry["scene_id"]

    pack = {
        "schema_version": "1.0.0",
        "title": script_data["title"],
        "episode": int(script_data["episode"]),
        "format": fmt,
        "resolution": f"{w}x{h}",
        "fps": int(fps),
        "target_duration_sec": float(script_data["target_duration_sec"]),
        "arc": script_data["arc"],
        "character_bible_path": str(resolved_bible) if resolved_bible else None,
        "scene_count": len(prompts),
        "scenes": prompts,
    }
    prompts_json_path = out_dir / "prompts_clipes.json"
    prompts_md_path = out_dir / "prompts_clipes.md"
    manifest_path = out_dir / "minidrama_manifest.json"

    manifest = {
        "schema_version": "1.0.0",
        "title": script_data["title"],
        "episode": int(script_data["episode"]),
        "format": fmt,
        "width": w,
        "height": h,
        "fps": int(fps),
        "target_lufs": float(target_lufs),
        "script_path": str(script_path),
        "character_bible_path": str(resolved_bible) if resolved_bible else None,
        "prompts_json_path": str(prompts_json_path),
        "scenes": manifest_scenes,
    }
    manifest_errors = validate_against_schema(manifest, "minidrama_manifest.schema.json")
    if manifest_errors:
        raise ValueError(f"Manifesto gerado inválido: {manifest_errors}")

    save_json(prompts_json_path, pack)
    prompts_md_path.write_text(render_prompts_markdown(pack), encoding="utf-8")
    save_json(manifest_path, manifest)
    return {
        "prompts_json": str(prompts_json_path),
        "prompts_md": str(prompts_md_path),
        "manifest": str(manifest_path),
        "scene_count": len(prompts),
    }


def render_prompts_markdown(pack: dict[str, Any]) -> str:
    lines = [
        f"# Pacote de Prompts — {pack['title']} (Ep. {pack['episode']})",
        "",
        f"- **Formato:** `{pack['format']}` ({pack['resolution']} · {pack['fps']} fps) | **Cenas:** {pack['scene_count']}",
        f"- **Duração alvo:** {pack['target_duration_sec']}s",
        "- **Como usar:** gere cada clipe no provedor da sua escolha (local, grátis ou externo) e salve em `clips/<expected_filename>` antes de rodar `ingest`.",
        "",
        "## Cenas",
        "",
    ]
    for sc in pack["scenes"]:
        lines.extend(
            [
                f"### {sc['scene_id']} · `{sc['duration_sec']}s` · `{sc['continuity_mode']}`",
                f"- **Arquivo esperado:** `clips/{sc['expected_filename']}`",
            ]
        )
        if sc.get("reference_frame_path"):
            lines.append(f"- **Frame inicial obrigatório (continuidade):** `{sc['reference_frame_path']}`")
        lines.extend(
            [
                f"- **Prompt de imagem (primeiro frame):** {sc['image_prompt']}",
                f"- **Prompt de movimento e atuação:** {sc['motion_prompt']}",
                f"- **Prompt negativo:** {sc['negative_prompt']}",
            ]
        )
        if sc["dialogue"]:
            lines.append("- **Falas:**")
            for d in sc["dialogue"]:
                lines.append(
                    f"  - **{d['character_name']}** ({d['emotion']} | subtexto: _{d['subtext']}_): \"{d['line']}\""
                )
        lines.append("")
    return "\n".join(lines)


def _find_clip_for_scene(clips_dir: Path, scene: dict[str, Any]) -> Path | None:
    expected = clips_dir / str(scene["expected_filename"])
    if expected.is_file():
        return expected
    scene_id = str(scene["scene_id"])
    for ext in SUPPORTED_VIDEO_EXTS:
        cand = clips_dir / f"{scene_id}{ext}"
        if cand.is_file():
            return cand
    existing = scene.get("clip_path")
    if existing and Path(existing).is_file():
        return Path(existing).resolve()
    return None


def _extract_reference_frame(video_path: Path, output_png: Path) -> tuple[bool, str]:
    """Extrai último frame limpo (rejeita fade-out quando Pillow/NumPy estão disponíveis)."""
    output_png.parent.mkdir(parents=True, exist_ok=True)
    try:
        from extract_last_frame import extract_last_clean_frame

        extract_last_clean_frame(video_path, output_png)
        if output_png.is_file() and output_png.stat().st_size > 0:
            return True, "extract_last_frame"
    except ImportError:
        pass
    except Exception as exc:
        print(f"[AVISO] extract_last_frame falhou em {video_path.name} ({exc}); tentando fallback FFmpeg.", file=sys.stderr)

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return False, "unavailable"
    try:
        run_cmd(
            [
                ffmpeg,
                "-y",
                "-sseof",
                "-0.15",
                "-i",
                str(video_path),
                "-frames:v",
                "1",
                str(output_png),
            ],
            check=True,
        )
        if output_png.is_file() and output_png.stat().st_size > 0:
            return True, "ffmpeg_fallback"
    except Exception as exc:
        print(f"[AVISO] Fallback FFmpeg de frame falhou em {video_path.name}: {exc}", file=sys.stderr)
    return False, "failed"


def ingest_clips(
    manifest_path: Path,
    *,
    clips_dir: Path | None = None,
    duration_tolerance_sec: float = 1.5,
    extract_frames: bool = True,
) -> dict[str, Any]:
    manifest_path = manifest_path.resolve()
    manifest = load_json(manifest_path)
    errors = validate_against_schema(manifest, "minidrama_manifest.schema.json")
    if errors:
        raise ValueError(f"Manifesto inválido: {errors}")

    base_dir = manifest_path.parent
    cdir = clips_dir.resolve() if clips_dir else (base_dir / "clips")
    frames_dir = base_dir / "frames"
    expected_fmt = str(manifest["format"])
    scenes: list[dict[str, Any]] = manifest["scenes"]

    summary = {"ready": 0, "pending": 0, "duration_mismatch": 0, "invalid": 0, "skipped_unchanged": 0}
    for idx, scene in enumerate(scenes):
        found = _find_clip_for_scene(cdir, scene)
        if found is None:
            scene["status"] = "pending"
            scene["clip_path"] = None
            scene["clip_sha256"] = None
            scene["warnings"] = [f"Clipe ausente: esperado {cdir / scene['expected_filename']}"]
            summary["pending"] += 1
            continue

        sha = compute_sha256(found)
        unchanged = (
            scene.get("clip_sha256") == sha
            and scene.get("clip_path") == str(found)
            and scene.get("status") in {"ready", "duration_mismatch"}
        )
        if unchanged:
            summary["skipped_unchanged"] += 1
        else:
            scene["clip_path"] = str(found)
            scene["clip_sha256"] = sha
            warnings: list[str] = []
            try:
                meta = probe_media(found)
            except Exception as exc:
                scene["status"] = "invalid"
                scene["warnings"] = [f"Clipe corrompido ou ilegível: {exc}"]
                summary["invalid"] += 1
                continue

            mw = int(meta.get("width") or 0)
            mh = int(meta.get("height") or 0)
            mdur = float(meta.get("duration_sec") or 0.0)
            if mw <= 0 or mh <= 0 or mdur <= 0:
                scene["status"] = "invalid"
                scene["warnings"] = ["Clipe sem stream de vídeo válido ou duração zerada."]
                summary["invalid"] += 1
                continue

            scene["measured_width"] = mw
            scene["measured_height"] = mh
            scene["measured_duration_sec"] = round(mdur, 3)

            measured_fmt = classify_aspect_ratio(mw, mh)
            if expected_fmt in {"9:16", "16:9"} and measured_fmt != expected_fmt:
                warnings.append(f"Proporção {measured_fmt} ({mw}x{mh}) difere do esperado {expected_fmt}; será aplicado crop central.")

            target_dur = float(scene["target_duration_sec"])
            diff = mdur - target_dur
            if abs(diff) > duration_tolerance_sec:
                scene["status"] = "duration_mismatch"
                kind = "mais longo" if diff > 0 else "mais curto"
                warnings.append(f"Clipe {kind} ({mdur:.2f}s vs alvo {target_dur:.2f}s; tolerância {duration_tolerance_sec:.2f}s).")
            else:
                scene["status"] = "ready"
            scene["warnings"] = warnings
            # Invalida lip-sync anterior quando o clipe foi trocado
            if scene.get("has_dialogue"):
                scene["lip_sync"] = {
                    "status": "pending",
                    "applied": False,
                    "engine": None,
                    "output_path": None,
                    "reason": None,
                }

        next_needs_chain = idx + 1 < len(scenes) and scenes[idx + 1].get("continuity_mode") == "chain_last_frame"
        if extract_frames and next_needs_chain and scene.get("status") in {"ready", "duration_mismatch"}:
            out_frame = frames_dir / f"{scene['scene_id']}_last_clean.png"
            if not unchanged or not out_frame.is_file():
                ok, method = _extract_reference_frame(found, out_frame)
                if ok:
                    scene["last_clean_frame_path"] = str(out_frame)
                    scene["frame_extractor"] = method
                    scenes[idx + 1]["reference_frame_path"] = str(out_frame)
                else:
                    scene["warnings"].append("Falha ao extrair último frame limpo para scene chaining.")
                    scene["frame_extractor"] = method

        summary[scene["status"]] = summary.get(scene["status"], 0) + 1

    save_json(manifest_path, manifest)
    return {"manifest": str(manifest_path), "summary": summary}


def build_lipsync_command(template: str, video_path: Path, audio_path: Path, out_path: Path) -> list[str]:
    """Monta lista argv segura (sem shell=True) substituindo {video}, {audio} e {out}."""
    tokens = shlex.split(template)
    if not tokens:
        raise ValueError("Template de comando de lip-sync vazio.")
    mapping = {
        "{video}": str(video_path),
        "{audio}": str(audio_path),
        "{out}": str(out_path),
    }
    argv: list[str] = []
    for tok in tokens:
        replaced = tok
        for key, val in mapping.items():
            replaced = replaced.replace(key, val)
        argv.append(replaced)
    return argv


def _resolve_lipsync_template(engine: str, custom_cmd: str | None) -> tuple[str | None, str | None]:
    if engine == "off":
        return None, None
    if engine == "custom":
        if not custom_cmd:
            return None, "custom_cmd_ausente"
        return "custom", custom_cmd
    if engine in LOCAL_LIPSYNC_ENV_VARS:
        cmd = os.environ.get(LOCAL_LIPSYNC_ENV_VARS[engine])
        if cmd:
            return engine, cmd
        return None, f"env_{LOCAL_LIPSYNC_ENV_VARS[engine]}_nao_configurada"
    # auto: procura qualquer motor local configurado no ambiente
    for name, env_key in LOCAL_LIPSYNC_ENV_VARS.items():
        cmd = os.environ.get(env_key)
        if cmd:
            return name, cmd
    return None, "nenhum_motor_local_configurado"


def _find_scene_audio(audio_dir: Path | None, scene_id: str) -> Path | None:
    if not audio_dir:
        return None
    for ext in SUPPORTED_AUDIO_EXTS:
        cand = audio_dir / f"{scene_id}{ext}"
        if cand.is_file():
            return cand.resolve()
    return None


def _slice_master_audio(master_audio: Path, start_sec: float, dur_sec: float, out_wav: Path) -> None:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg não encontrado.")
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    run_cmd(
        [
            ffmpeg,
            "-y",
            "-ss",
            f"{max(0.0, start_sec):.3f}",
            "-t",
            f"{max(0.1, dur_sec):.3f}",
            "-i",
            str(master_audio),
            "-ar",
            "48000",
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(out_wav),
        ],
        check=True,
    )


def apply_lipsync_batch(
    manifest_path: Path,
    *,
    engine: str = "off",
    custom_cmd: str | None = None,
    scene_audio_dir: Path | None = None,
    master_audio: Path | None = None,
) -> dict[str, Any]:
    manifest_path = manifest_path.resolve()
    manifest = load_json(manifest_path)
    base_dir = manifest_path.parent
    ls_dir = base_dir / "clips_lipsync"
    ls_audio_dir = base_dir / "lipsync_audio"

    resolved_engine, template = _resolve_lipsync_template(engine, custom_cmd)
    counts = {"applied": 0, "skipped": 0, "failed_fallback": 0}
    cursor_sec = 0.0
    for scene in manifest["scenes"]:
        dur = float(scene["target_duration_sec"])
        clip_raw = scene.get("clip_path")
        if not scene.get("has_dialogue"):
            scene["lip_sync"] = {"status": "skipped", "applied": False, "engine": engine, "output_path": None, "reason": "sem_dialogo"}
            counts["skipped"] += 1
            cursor_sec += dur
            continue
        if not clip_raw or not Path(clip_raw).is_file():
            scene["lip_sync"] = {"status": "skipped", "applied": False, "engine": engine, "output_path": None, "reason": "clipe_ausente"}
            counts["skipped"] += 1
            cursor_sec += dur
            continue
        if engine == "off" or not template or not resolved_engine:
            reason = "desligado_por_padrao" if engine == "off" else (template or "motor_indisponivel")
            scene["lip_sync"] = {"status": "skipped", "applied": False, "engine": resolved_engine or engine, "output_path": None, "reason": reason}
            counts["skipped"] += 1
            cursor_sec += dur
            continue

        sc_audio = _find_scene_audio(scene_audio_dir.resolve() if scene_audio_dir else None, str(scene["scene_id"]))
        if sc_audio is None and scene.get("scene_audio_path") and Path(scene["scene_audio_path"]).is_file():
            sc_audio = Path(scene["scene_audio_path"]).resolve()
        if sc_audio is None and master_audio and master_audio.is_file():
            sc_audio = ls_audio_dir / f"{scene['scene_id']}.wav"
            _slice_master_audio(master_audio.resolve(), cursor_sec, dur, sc_audio)
        if sc_audio is None:
            scene["lip_sync"] = {"status": "skipped", "applied": False, "engine": resolved_engine, "output_path": None, "reason": "audio_cena_ausente"}
            counts["skipped"] += 1
            cursor_sec += dur
            continue

        ls_dir.mkdir(parents=True, exist_ok=True)
        out_clip = ls_dir / f"{scene['scene_id']}_lipsync.mp4"
        try:
            argv = build_lipsync_command(template, Path(clip_raw).resolve(), sc_audio, out_clip)
            proc = subprocess.run(argv, capture_output=True, text=True, check=False)
            if proc.returncode != 0 or not out_clip.is_file() or out_clip.stat().st_size == 0:
                out_clip.unlink(missing_ok=True)
                err_txt = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
                raise RuntimeError(err_txt[:240])
            scene["scene_audio_path"] = str(sc_audio)
            scene["lip_sync"] = {
                "status": "applied",
                "applied": True,
                "engine": resolved_engine,
                "output_path": str(out_clip),
                "reason": None,
            }
            counts["applied"] += 1
        except Exception as exc:
            scene["lip_sync"] = {
                "status": "failed_fallback",
                "applied": False,
                "engine": resolved_engine,
                "output_path": None,
                "reason": str(exc),
            }
            counts["failed_fallback"] += 1
        cursor_sec += dur

    save_json(manifest_path, manifest)
    return {"manifest": str(manifest_path), "engine": resolved_engine or engine, "summary": counts}


def _load_scene_dialogue_token_counts(manifest: dict[str, Any]) -> dict[str, int]:
    """Lê contagem de tokens de fala por cena a partir do roteiro ou pacote de prompts."""
    counts: dict[str, int] = {}
    for key in ("script_path", "prompts_json_path"):
        raw_path = manifest.get(key)
        if not raw_path or not Path(raw_path).is_file():
            continue
        try:
            data = load_json(Path(raw_path))
        except Exception:
            continue
        for sc in data.get("scenes", []):
            sid = str(sc.get("scene_id") or "")
            if not sid:
                continue
            dialogue = sc.get("dialogue", []) or []
            tokens = sum(len(str(d.get("line", "")).split()) for d in dialogue)
            counts[sid] = tokens
        if counts:
            return counts
    return counts


def _align_scene_durations_from_words(
    scenes: list[dict[str, Any]],
    token_counts: dict[str, int],
    words: list[dict[str, Any]],
    total_dur: float,
) -> list[float] | None:
    """Alinha a duração das cenas aos timestamps reais das falas (palavras.json / .srt)."""
    if not scenes or not words or total_dur <= 0:
        return None
    dialogue_indices = [i for i, sc in enumerate(scenes) if token_counts.get(str(sc["scene_id"]), 0) > 0]
    if not dialogue_indices:
        return None

    # Distribui palavras entre as cenas com fala proporcionalmente aos tokens do roteiro
    d_counts = [max(1, token_counts[str(scenes[i]["scene_id"])]) for i in dialogue_indices]
    total_tokens = sum(d_counts)
    total_words = len(words)
    if total_words < len(dialogue_indices):
        return None

    spans: dict[int, tuple[float, float]] = {}
    cursor = 0
    for pos, (sc_idx, cnt) in enumerate(zip(dialogue_indices, d_counts)):
        if pos == len(dialogue_indices) - 1:
            chunk = words[cursor:]
        else:
            take = max(1, int(round(total_words * cnt / total_tokens)))
            rem_scenes = len(dialogue_indices) - pos - 1
            take = min(take, max(1, total_words - cursor - rem_scenes))
            chunk = words[cursor : cursor + take]
        cursor += len(chunk)
        w_start = max(0.0, float(chunk[0].get("start", 0.0)))
        w_end = max(w_start + 0.1, float(chunk[-1].get("end", w_start + 0.2)))
        spans[sc_idx] = (w_start, min(total_dur, w_end))

    # Reserva duração base para cenas sem diálogo (respeitando o mínimo de 0.5s)
    silent_indices = [i for i in range(len(scenes)) if i not in spans]
    raw_durs: dict[int, float] = {}
    if not silent_indices:
        # Todas as cenas têm diálogo: corta nos pontos médios entre falas consecutivas
        for pos, sc_idx in enumerate(dialogue_indices):
            s_prev = 0.0 if pos == 0 else (spans[dialogue_indices[pos - 1]][1] + spans[sc_idx][0]) / 2.0
            s_next = (
                total_dur
                if pos == len(dialogue_indices) - 1
                else (spans[sc_idx][1] + spans[dialogue_indices[pos + 1]][0]) / 2.0
            )
            raw_durs[sc_idx] = max(0.5, s_next - s_prev)
    else:
        for pos, sc_idx in enumerate(dialogue_indices):
            w_start, w_end = spans[sc_idx]
            pad_l = 0.15 if pos == 0 else 0.12
            pad_r = 0.25 if pos == len(dialogue_indices) - 1 else 0.18
            raw_durs[sc_idx] = max(0.5, (w_end - w_start) + pad_l + pad_r)
        remaining = max(0.5 * len(silent_indices), total_dur - sum(raw_durs.values()))
        silent_weights = [max(0.5, float(scenes[i]["target_duration_sec"])) for i in silent_indices]
        w_sum = sum(silent_weights) or 1.0
        for i, w in zip(silent_indices, silent_weights):
            raw_durs[i] = max(0.5, remaining * (w / w_sum))

    # Normaliza exatamente para total_dur sem deixar nenhuma cena < 0.5s
    ordered = [raw_durs[i] for i in range(len(scenes))]
    scale = total_dur / (sum(ordered) or 1.0)
    targets = [round(max(0.5, d * scale), 3) for d in ordered]
    drift = round(total_dur - sum(targets), 3)
    targets[-1] = round(max(0.5, targets[-1] + drift), 3)
    return targets


def _plan_scene_reconciliation(
    scenes: list[dict[str, Any]],
    *,
    master_audio_dur: float | None,
    scene_audio_dir: Path | None,
    max_hold_sec: float,
    words: list[dict[str, Any]] | None = None,
    dialogue_token_counts: dict[str, int] | None = None,
) -> tuple[list[dict[str, Any]], str]:
    raw_targets: list[float] = []
    sc_audio_paths: list[Path | None] = []
    for sc in scenes:
        aud = _find_scene_audio(scene_audio_dir, str(sc["scene_id"]))
        if aud is None and sc.get("scene_audio_path") and Path(sc["scene_audio_path"]).is_file():
            aud = Path(sc["scene_audio_path"]).resolve()
        sc_audio_paths.append(aud)
        if aud is not None:
            raw_targets.append(max(0.5, float(probe_media(aud).get("duration_sec") or sc["target_duration_sec"])))
        else:
            raw_targets.append(max(0.5, float(sc["target_duration_sec"])))

    timing_mode = "scene_audio" if any(a is not None for a in sc_audio_paths) else "script_duration"
    if master_audio_dur and master_audio_dur > 0 and all(a is None for a in sc_audio_paths):
        aligned: list[float] | None = None
        if words and dialogue_token_counts:
            aligned = _align_scene_durations_from_words(scenes, dialogue_token_counts, words, master_audio_dur)
        if aligned is not None:
            targets = aligned
            timing_mode = "word_timestamps"
        else:
            total_raw = sum(raw_targets) or 1.0
            scale = master_audio_dur / total_raw
            targets = [round(t * scale, 3) for t in raw_targets]
            drift = round(master_audio_dur - sum(targets), 3)
            targets[-1] = round(max(0.5, targets[-1] + drift), 3)
            timing_mode = "proportional_script"
    else:
        targets = [round(t, 3) for t in raw_targets]

    plan: list[dict[str, Any]] = []
    for sc, target_dur, aud in zip(scenes, targets, sc_audio_paths):
        ls_info = sc.get("lip_sync") or {}
        selected_clip = (
            ls_info["output_path"]
            if (ls_info.get("applied") and ls_info.get("output_path") and Path(ls_info["output_path"]).is_file())
            else sc.get("clip_path")
        )
        measured = float(sc.get("measured_duration_sec") or 0.0)
        if selected_clip and Path(selected_clip).is_file() and measured <= 0:
            measured = float(probe_media(Path(selected_clip)).get("duration_sec") or 0.0)
        delta = round(target_dur - measured, 3)
        if delta < -0.04:
            action = "trim"
        elif delta > 0.04 and delta <= max_hold_sec:
            action = "hold_last_frame"
        elif delta > max_hold_sec:
            action = "hold_last_frame_warn"
        else:
            action = "exact"
        plan.append(
            {
                "scene_id": sc["scene_id"],
                "clip_path": selected_clip,
                "scene_audio_path": str(aud) if aud else None,
                "measured_duration_sec": round(measured, 3),
                "target_duration_sec": target_dur,
                "delta_sec": delta,
                "action": action,
                "lip_sync_applied": bool(ls_info.get("applied")),
                "audio_transition": sc.get("audio_transition", "hard"),
                "continuity_mode": sc["continuity_mode"],
            }
        )
    return plan, timing_mode


def _load_words_input(words_path: Path | None, srt_path: Path | None) -> list[dict[str, Any]]:
    if words_path:
        wdata = load_json(words_path.resolve())
        return list(wdata.get("words", wdata if isinstance(wdata, list) else []))
    if srt_path:
        return parse_srt(srt_path.resolve().read_text(encoding="utf-8"))
    return []


_ASS_TIME_RE = re.compile(r"^(\d+):(\d{1,2}):(\d{1,2})[.,](\d{1,3})$")


def _parse_ass_time(stamp: str) -> float:
    m = _ASS_TIME_RE.match(stamp.strip())
    if not m:
        raise ValueError(f"Timestamp ASS inválido: {stamp!r}")
    h, mm, ss, frac = m.groups()
    frac_sec = int(frac) / (10 ** len(frac))
    return int(h) * 3600 + int(mm) * 60 + int(ss) + frac_sec


def _slice_ass_for_scene(full_ass: str, scene_start: float, scene_dur: float) -> str | None:
    """Recorta e desloca linhas `Dialogue:` de um ASS completo para `[0, scene_dur]` da cena."""
    if not full_ass or scene_dur <= 0:
        return None
    scene_end = scene_start + scene_dur
    header_lines: list[str] = []
    sliced_dialogues: list[str] = []
    for raw_line in full_ass.splitlines():
        if raw_line.startswith("Dialogue:"):
            prefix, rest = raw_line.split(":", 1)
            fields = rest.lstrip().split(",", 9)
            if len(fields) < 10:
                continue
            try:
                ev_start = _parse_ass_time(fields[1])
                ev_end = _parse_ass_time(fields[2])
            except ValueError:
                continue
            if ev_end <= scene_start + 0.005 or ev_start >= scene_end - 0.005:
                continue
            new_start = max(0.0, ev_start - scene_start)
            new_end = min(scene_dur, ev_end - scene_start)
            if new_end - new_start < 0.01:
                continue
            fields[1] = format_ass_time(new_start)
            fields[2] = format_ass_time(new_end)
            sliced_dialogues.append(f"{prefix}: {','.join(fields)}")
        elif not sliced_dialogues:
            header_lines.append(raw_line)
    if not sliced_dialogues:
        return None
    return "\n".join(header_lines + sliced_dialogues) + "\n"


def _evaluate_loudnorm_skip(
    stats: dict[str, Any] | None,
    target_lufs: float,
    *,
    tolerance_lufs: float = 0.5,
    max_tp_db: float = -0.9,
) -> tuple[bool, float | None, float | None]:
    if not stats:
        return False, None, None
    try:
        raw_i = stats["input_i"]
        raw_tp = stats["input_tp"]
        if any(str(v).strip().lower() in {"nan", "inf", "-inf", "none", ""} for v in (raw_i, raw_tp)):
            return False, None, None
        m_i = float(raw_i)
        m_tp = float(raw_tp)
    except (KeyError, ValueError, TypeError):
        return False, None, None
    should_skip = abs(m_i - target_lufs) <= tolerance_lufs and m_tp <= max_tp_db
    return should_skip, m_i, m_tp


def _should_skip_loudnorm(
    mix_source: Path,
    target_lufs: float,
    *,
    tolerance_lufs: float = 0.5,
    max_tp_db: float = -0.9,
    pad_to_sec: float | None = None,
) -> tuple[bool, dict[str, Any] | None]:
    """Mede `mix_source` uma única vez e indica se `loudnorm` pode ser pulado."""
    stats = measure_loudnorm_stats(
        mix_source,
        target_lufs=target_lufs,
        true_peak=-1.0,
        lra=9.0,
        pad_to_sec=pad_to_sec,
    )
    skip, _, _ = _evaluate_loudnorm_skip(
        stats,
        target_lufs,
        tolerance_lufs=tolerance_lufs,
        max_tp_db=max_tp_db,
    )
    return skip, stats


def _validate_even_dim(value: int, label: str) -> int:
    dim = int(value)
    if dim < 360 or dim % 2 != 0:
        raise ValueError(f"{label} inválido ({dim}): use um inteiro par >= 360.")
    return dim


def assemble_episode(
    manifest_path: Path,
    out_mp4: Path,
    *,
    audio_path: Path | None = None,
    scene_audio_dir: Path | None = None,
    words_path: Path | None = None,
    srt_path: Path | None = None,
    max_hold_sec: float = 1.5,
    preset: str = "veryfast",
    width: int | None = None,
    height: int | None = None,
    workers: int | None = None,
    viral_preset: str = "off",
    no_bed: bool = False,
    use_cache: bool = True,
    dry_run: bool = False,
    allow_partial: bool = False,
    skip_qa: bool = False,
) -> dict[str, Any]:
    preset_cfg = resolve_viral_preset(viral_preset, flow="minidrama")
    is_viral = preset_cfg["name"] != "off"

    manifest_path = manifest_path.resolve()
    manifest = load_json(manifest_path)
    errors = validate_against_schema(manifest, "minidrama_manifest.schema.json")
    if errors:
        raise ValueError(f"Manifesto inválido: {errors}")

    scenes = manifest["scenes"]
    missing = [s["scene_id"] for s in scenes if not s.get("clip_path") or not Path(s["clip_path"]).is_file()]
    if missing and not allow_partial:
        raise RuntimeError(f"Clipes ausentes para cena(s): {', '.join(missing)}. Rode `ingest` ou passe --allow-partial.")
    active_scenes = [s for s in scenes if s.get("clip_path") and Path(s["clip_path"]).is_file()]
    if not active_scenes:
        raise RuntimeError("Nenhum clipe válido disponível para montagem.")

    master_audio_dur: float | None = None
    if audio_path is not None:
        audio_path = audio_path.resolve()
        if not audio_path.is_file():
            raise FileNotFoundError(f"Áudio mestre não encontrado: {audio_path}")
        master_audio_dur = float(probe_media(audio_path).get("duration_sec") or 0.0)

    words = _load_words_input(words_path, srt_path)
    dialogue_counts = _load_scene_dialogue_token_counts(manifest) if words else {}

    recon_plan, timing_mode = _plan_scene_reconciliation(
        active_scenes,
        master_audio_dur=master_audio_dur,
        scene_audio_dir=scene_audio_dir.resolve() if scene_audio_dir else None,
        max_hold_sec=max_hold_sec,
        words=words,
        dialogue_token_counts=dialogue_counts,
    )
    total_dur = round(sum(p["target_duration_sec"] for p in recon_plan), 3)
    eff_width = _validate_even_dim(width, "--width") if width is not None else int(manifest["width"])
    eff_height = _validate_even_dim(height, "--height") if height is not None else int(manifest["height"])
    eff_format = (
        classify_aspect_ratio(eff_width, eff_height)
        if (width is not None or height is not None)
        else str(manifest["format"])
    )
    fps = int(manifest["fps"])
    target_lufs = float(manifest["target_lufs"])
    has_captions = bool(words)
    # Com ou sem legendas, cada cena é normalizada uma única vez e o mux final usa `-c:v copy`.
    video_encode_mode = "single_pass_per_scene_copy_mux" if has_captions else "copy_no_captions"
    max_workers = max(1, min(4, int(workers) if workers is not None else (os.cpu_count() or 1)))
    scene_workers = max(1, min(max_workers, len(recon_plan)))
    scene_crf = "20"

    # SFX no Minidrama: somente em troca de ambiente/location_id + gancho inicial, nunca entre falas na mesma cena.
    sfx_plan: list[dict[str, Any]] = []
    if is_viral and preset_cfg["auto_sfx"]:
        loc_cuts = derive_cut_times_from_manifest(
            [
                {
                    "location_id": sc.get("location_id", ""),
                    "target_duration_sec": plan_item["target_duration_sec"],
                }
                for sc, plan_item in zip(active_scenes, recon_plan)
            ],
            only_location_change=True,
        )
        sfx_plan = plan_auto_sfx(
            cut_times=loc_cuts,
            manual_events=[],
            duration_sec=total_dur,
            include_hook=True,
            suppress_radius_sec=0.3,
        )

    result: dict[str, Any] = {
        "title": manifest["title"],
        "episode": manifest["episode"],
        "output": str(out_mp4.resolve()),
        "format": eff_format,
        "width": eff_width,
        "height": eff_height,
        "fps": fps,
        "target_lufs": target_lufs,
        "total_duration_sec": total_dur,
        "timing_mode": timing_mode,
        "video_encode_mode": video_encode_mode,
        "video_preset": preset,
        "viral_preset": preset_cfg["name"],
        "hook_fx": bool(is_viral and preset_cfg["hook_punch"]),
        "room_tone_applied": False,
        "auto_sfx_plan": sfx_plan,
        "workers_used": scene_workers,
        "loudnorm_skipped": False,
        "cache_hits": 0,
        "missing_scenes": missing,
        "scenes": recon_plan,
        "dry_run": dry_run,
    }
    if dry_run:
        return result

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg não encontrado.")

    base_dir = manifest_path.parent
    cache_dir = base_dir / "cache_clips"
    if use_cache:
        cache_dir.mkdir(parents=True, exist_ok=True)
    out_mp4 = out_mp4.resolve()
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    full_ass_text = ""
    if words:
        margin_v = int(round(eff_height * (0.19 if eff_height > eff_width else 0.10)))
        font_size = max(24, int(round(min(eff_width, eff_height) * 0.054)))
        full_ass_text = build_ass_karaoke(
            words,
            width=eff_width,
            height=eff_height,
            font_size=font_size,
            primary_hex=preset_cfg["primary_hex"] if is_viral else "#F4F0E8",
            highlight_hex=preset_cfg["highlight_hex"] if is_viral else "#E5D64B",
            outline_hex=preset_cfg["outline_hex"] if is_viral else "#16181C",
            margin_v=margin_v,
            kinetic=bool(preset_cfg["kinetic_captions"]),
            power_word_hex=preset_cfg["power_word_hex"],
        )

    hook_zoom_vf = (
        build_hook_zoom_filter(
            eff_width,
            eff_height,
            fps=fps,
            zoom_max=float(preset_cfg["hook_zoom_max"]),
            duration_sec=float(preset_cfg["hook_duration_sec"]),
        )
        if (is_viral and preset_cfg["hook_punch"])
        else ""
    )

    with tempfile.TemporaryDirectory(prefix="vf_minidrama_") as tmpdir:
        tmp = Path(tmpdir)
        jobs: list[dict[str, Any]] = []
        cursor = 0.0
        for idx, (sc_raw, item) in enumerate(zip(active_scenes, recon_plan)):
            src = Path(str(item["clip_path"]))
            target_dur = float(item["target_duration_sec"])
            scene_ass_text = _slice_ass_for_scene(full_ass_text, cursor, target_dur) if full_ass_text else None
            cursor += target_dur
            ass_hash = hashlib.sha256(scene_ass_text.encode("utf-8")).hexdigest()[:12] if scene_ass_text else ""
            src_hash = sc_raw.get("clip_sha256") or compute_sha256(src)
            scene_hook_vf = hook_zoom_vf if idx == 0 else ""
            hook_tag = f"|{hashlib.sha256(scene_hook_vf.encode('utf-8')).hexdigest()[:8]}" if scene_hook_vf else ""
            cache_key = hashlib.sha256(
                f"{src_hash}|{eff_width}|{eff_height}|{fps}|{target_dur:.3f}|{item['delta_sec']:.3f}|{preset}|{scene_crf}|{ass_hash}{hook_tag}".encode(
                    "utf-8"
                )
            ).hexdigest()[:16]
            dst = (cache_dir / f"{item['scene_id']}_{cache_key}.mp4") if use_cache else (tmp / f"clip_{idx:03d}.mp4")
            scene_ass_path: Path | None = None
            if scene_ass_text:
                scene_ass_path = tmp / f"scene_{idx:03d}.ass"
                scene_ass_path.write_text(scene_ass_text, encoding="utf-8")
            jobs.append(
                {
                    "idx": idx,
                    "src": src,
                    "dst": dst,
                    "target_dur": target_dur,
                    "delta_sec": float(item["delta_sec"]),
                    "scene_ass_path": scene_ass_path,
                    "hook_vf": scene_hook_vf,
                    "item": item,
                }
            )

        def _normalize_one(job: dict[str, Any]) -> tuple[int, Path, bool]:
            dst: Path = job["dst"]
            if use_cache and dst.is_file() and dst.stat().st_size > 0:
                return job["idx"], dst, True
            vf_parts = [
                f"scale={eff_width}:{eff_height}:force_original_aspect_ratio=increase",
                f"crop={eff_width}:{eff_height}",
                "setsar=1",
                f"fps={fps}",
            ]
            if job["hook_vf"]:
                vf_parts.append(job["hook_vf"])
            if job["delta_sec"] > 0.04:
                vf_parts.append(f"tpad=stop_mode=clone:stop_duration={job['delta_sec'] + 0.15:.3f}")
            if job["scene_ass_path"] is not None:
                vf_parts.append(build_ass_filter(job["scene_ass_path"]))
            vf_parts.append("format=yuv420p")
            run_cmd(
                [
                    ffmpeg,
                    "-y",
                    "-i",
                    str(job["src"]),
                    "-an",
                    "-vf",
                    ",".join(vf_parts),
                    "-t",
                    f"{job['target_dur']:.3f}",
                    "-c:v",
                    "libx264",
                    "-profile:v",
                    "high",
                    "-preset",
                    preset,
                    "-crf",
                    scene_crf,
                    "-color_range",
                    "tv",
                    "-color_primaries",
                    "bt709",
                    "-color_trc",
                    "bt709",
                    "-colorspace",
                    "bt709",
                    str(dst),
                ],
                check=True,
            )
            return job["idx"], dst, False

        ordered_results: dict[int, tuple[Path, bool]] = {}
        if scene_workers == 1:
            for job in jobs:
                j_idx, j_dst, j_hit = _normalize_one(job)
                ordered_results[j_idx] = (j_dst, j_hit)
        else:
            with concurrent.futures.ThreadPoolExecutor(max_workers=scene_workers) as pool:
                futures = [pool.submit(_normalize_one, job) for job in jobs]
                for fut in concurrent.futures.as_completed(futures):
                    j_idx, j_dst, j_hit = fut.result()
                    ordered_results[j_idx] = (j_dst, j_hit)

        norm_clips: list[Path] = []
        scene_plan_clips: list[dict[str, Any]] = []
        cache_hits = 0
        for job in jobs:
            j_dst, j_hit = ordered_results[job["idx"]]
            if j_hit:
                cache_hits += 1
            norm_clips.append(j_dst)
            item = job["item"]
            scene_plan_clips.append(
                {
                    "id": item["scene_id"],
                    "path": str(job["src"]),
                    "chapter_title": None,
                    "duration_sec": job["target_dur"],
                    "continuity_mode": item["continuity_mode"],
                    "first_frame_source": None,
                }
            )
        result["cache_hits"] = cache_hits

        concat_list = tmp / "concat.txt"
        concat_lines = [f"file '{p.as_posix().replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'" for p in norm_clips]
        concat_list.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")
        video_only = tmp / "video_concat.mp4"
        run_cmd(
            [
                ffmpeg,
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list),
                "-c",
                "copy",
                str(video_only),
            ],
            check=True,
        )

        # Prepara áudio (mestre único, concat por cena ou trilha silenciosa de fallback)
        mix_source: Path | None = None
        dry_audio_only = False
        if audio_path is not None:
            mix_source = audio_path
            dry_audio_only = bool(no_bed)
        elif any(item["scene_audio_path"] for item in recon_plan):
            dry_audio_only = True
            aud_parts: list[Path] = []
            for idx, item in enumerate(recon_plan):
                a_dst = tmp / f"aud_{idx:03d}.wav"
                td = float(item["target_duration_sec"])
                if item["scene_audio_path"] and Path(item["scene_audio_path"]).is_file():
                    run_cmd(
                        [
                            ffmpeg,
                            "-y",
                            "-i",
                            str(item["scene_audio_path"]),
                            "-af",
                            f"apad=whole_dur={td:.3f},atrim=0:{td:.3f},asetpts=PTS-STARTPTS",
                            "-ar",
                            "48000",
                            "-ac",
                            "2",
                            "-c:a",
                            "pcm_s16le",
                            str(a_dst),
                        ],
                        check=True,
                    )
                else:
                    run_cmd(
                        [
                            ffmpeg,
                            "-y",
                            "-f",
                            "lavfi",
                            "-i",
                            "anullsrc=channel_layout=stereo:sample_rate=48000",
                            "-t",
                            f"{td:.3f}",
                            "-c:a",
                            "pcm_s16le",
                            str(a_dst),
                        ],
                        check=True,
                    )
                aud_parts.append(a_dst)
            aud_list = tmp / "aud_concat.txt"
            aud_list.write_text("\n".join(f"file '{p.as_posix()}'" for p in aud_parts) + "\n", encoding="utf-8")
            mix_source = tmp / "audio_concat.wav"
            run_cmd(
                [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(aud_list), "-c", "copy", str(mix_source)],
                check=True,
            )

        # Em áudio seco (sem cama musical), aplica room tone -50 dBFS (e SFX nas trocas de location_id se NumPy existir)
        if mix_source is not None and is_viral and dry_audio_only and preset_cfg["room_tone"]:
            rt_source = tmp / "audio_room_tone.wav"
            fc = build_ffmpeg_room_tone_filter_graph(
                "0:a",
                duration_sec=total_dur,
                target_dbfs=float(preset_cfg["room_tone_dbfs"]),
                fade_sec=float(preset_cfg["room_tone_fade_sec"]),
                out_label="a_rt",
            )
            run_cmd(
                [
                    ffmpeg,
                    "-y",
                    "-i",
                    str(mix_source),
                    "-filter_complex",
                    fc,
                    "-map",
                    "[a_rt]",
                    "-ar",
                    "48000",
                    "-ac",
                    "2",
                    "-c:a",
                    "pcm_s16le",
                    str(rt_source),
                ],
                check=True,
            )
            mix_source = rt_source
            result["room_tone_applied"] = True

            if sfx_plan:
                try:
                    import build_audio as ba  # type: ignore
                    import numpy as np  # type: ignore

                    sr = ba.SAMPLE_RATE
                    n_total = int(round(total_dur * sr))
                    bus = np.zeros(n_total, dtype=np.float32)
                    for idx_ev, ev in enumerate(sfx_plan):
                        clip = ba.synthesize_sfx(str(ev["type"]), seed=700 + idx_ev) * (
                            10.0 ** (float(ev.get("gain_db", -24.0)) / 20.0)
                        )
                        i0 = max(0, int(round(float(ev["time"]) * sr)))
                        i1 = min(n_total, i0 + len(clip))
                        if i1 > i0:
                            bus[i0:i1] += clip[: i1 - i0]
                    sfx_wav = tmp / "auto_sfx.wav"
                    ba._write_wav_stereo(sfx_wav, bus)
                    mix_sfx = tmp / "audio_rt_sfx.wav"
                    run_cmd(
                        [
                            ffmpeg,
                            "-y",
                            "-i",
                            str(mix_source),
                            "-i",
                            str(sfx_wav),
                            "-filter_complex",
                            "[0:a][1:a]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a_out]",
                            "-map",
                            "[a_out]",
                            "-ar",
                            "48000",
                            "-ac",
                            "2",
                            "-c:a",
                            "pcm_s16le",
                            str(mix_sfx),
                        ],
                        check=True,
                    )
                    mix_source = mix_sfx
                except ImportError:
                    pass

        # Mux final sempre com `-c:v copy` (legendas já foram queimadas por cena)
        final_cmd = [ffmpeg, "-y", "-i", str(video_only)]
        if mix_source is not None:
            final_cmd.extend(["-i", str(mix_source)])
            src_audio_dur = float(probe_media(mix_source).get("duration_sec") or 0.0)
            needs_pad = src_audio_dur < MIN_LOUDNORM_SEC or total_dur > src_audio_dur
            eff_pad = max(MIN_LOUDNORM_SEC, total_dur, src_audio_dur) if needs_pad else None
            skip_ln, ln_stats = _should_skip_loudnorm(
                mix_source,
                target_lufs,
                pad_to_sec=eff_pad,
            )
            _, measured_i, measured_tp = _evaluate_loudnorm_skip(ln_stats, target_lufs)
            result["loudnorm_skipped"] = skip_ln
            if measured_i is not None:
                result["measured_input_i"] = round(measured_i, 2)
            if measured_tp is not None:
                result["measured_input_tp"] = round(measured_tp, 2)
            if skip_ln:
                af_filter = f"apad=whole_dur={total_dur:.3f},atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS"
            else:
                af_filter = build_two_pass_loudnorm_filter(
                    mix_source,
                    target_lufs=target_lufs,
                    true_peak=-1.0,
                    lra=9.0,
                    pad_to_sec=eff_pad,
                    trim_to_sec=total_dur,
                    fallback_stats=ln_stats,
                )
        else:
            final_cmd.extend(["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"])
            af_filter = f"atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS"
            result["loudnorm_skipped"] = True

        final_cmd.extend(
            [
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:v",
                "copy",
                "-af",
                af_filter,
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-ar",
                "48000",
                "-ac",
                "2",
                "-t",
                f"{total_dur:.3f}",
                "-movflags",
                "+faststart",
                str(out_mp4),
            ]
        )
        run_cmd(final_cmd, check=True)

    # Salva scene_plan.json compatível com assemble_video.py
    scene_plan = {
        "schema_version": "1.0.0",
        "project_id": f"{Path(manifest['script_path']).stem}_ep{manifest['episode']}",
        "format": eff_format,
        "fps": fps,
        "width": eff_width,
        "height": eff_height,
        "target_lufs": target_lufs,
        "audio_sample_rate": 48000,
        "clips": scene_plan_clips,
    }
    scene_plan_path = base_dir / "scene_plan.json"
    if not validate_against_schema(scene_plan, "scene_plan.schema.json"):
        save_json(scene_plan_path, scene_plan)
        result["scene_plan_json"] = str(scene_plan_path)

    captions_burned = bool(full_ass_text)
    from common import write_render_manifest

    manifest_out = write_render_manifest(
        out_mp4,
        viral_preset=preset_cfg["name"],
        captions_burned=captions_burned,
        caption_style=("kinetic_karaoke" if preset_cfg["kinetic_captions"] else "karaoke") if captions_burned else None,
        words=str(words_path) if words_path else None,
        source="minidrama_pipeline",
    )
    result["captions_burned"] = captions_burned
    result["render_manifest"] = str(manifest_out)

    if not skip_qa:
        qa_report = run_media_qa(
            out_mp4,
            expected_format=eff_format,
            target_lufs=target_lufs,
            report_out=base_dir / "qa_report.json",
            render_manifest_path=manifest_out,
        )
        result["qa"] = qa_report

    save_json(base_dir / "assembly_report.json", result)
    return result


def main() -> int:
    configure_utf8()
    load_project_env()
    parser = argparse.ArgumentParser(description="Pipeline modular de Minidrama (prompts -> ingestão -> lip-sync opcional -> montagem).")
    sub = parser.add_subparsers(dest="command", required=True)

    p_exp = sub.add_parser("export", help="Exporta pacote de prompts (JSON + Markdown) e manifesto inicial.")
    p_exp.add_argument("--script", required=True, help="Caminho para minidrama_script.json.")
    p_exp.add_argument("--bible", default=None, help="Caminho opcional para character_bible.json.")
    p_exp.add_argument("--out-dir", required=True, help="Pasta de trabalho do episódio.")
    p_exp.add_argument("--width", type=int, default=None)
    p_exp.add_argument("--height", type=int, default=None)
    p_exp.add_argument("--fps", type=int, default=24, choices=[24, 25, 30, 60])
    p_exp.add_argument("--target-lufs", type=float, default=-14.0)

    p_ing = sub.add_parser("ingest", help="Ingere clipes externos e extrai último frame limpo para chain_last_frame.")
    p_ing.add_argument("--manifest", required=True)
    p_ing.add_argument("--clips-dir", default=None)
    p_ing.add_argument("--tolerance", type=float, default=1.5)
    p_ing.add_argument("--no-frames", action="store_true")

    p_ls = sub.add_parser("lipsync", help="Aplica adaptador local opcional de lip-sync nos clipes com diálogo.")
    p_ls.add_argument("--manifest", required=True)
    p_ls.add_argument("--engine", choices=["off", "auto", "wav2lip", "musetalk", "latentsync", "custom"], default="off")
    p_ls.add_argument("--custom-cmd", default=None, help="Comando local com placeholders {video}, {audio}, {out} (sem shell=True).")
    p_ls.add_argument("--scene-audio-dir", default=None)
    p_ls.add_argument("--audio", default=None, help="Áudio mestre opcional para fatiar por cena.")

    p_asm = sub.add_parser("assemble", help="Reconcilia durações, monta o episódio BT.709/tv com áudio existente e roda QA.")
    p_asm.add_argument("--manifest", required=True)
    p_asm.add_argument("--out", required=True)
    p_asm.add_argument("--audio", default=None, help="Faixa de áudio mestre existente (ex.: mix_final.wav ou voz.wav).")
    p_asm.add_argument("--scene-audio-dir", default=None, help="Pasta opcional com áudios individuais (<scene_id>.wav).")
    p_asm.add_argument("--words", default=None, help="palavras.json opcional para legendas karaokê.")
    p_asm.add_argument("--srt", default=None, help="Arquivo .srt opcional para legendas karaokê.")
    p_asm.add_argument("--max-hold", type=float, default=1.5)
    p_asm.add_argument(
        "--preset",
        choices=["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow"],
        default="veryfast",
        help="Preset x264 por cena (padrão: veryfast; use medium/slow para máxima qualidade).",
    )
    p_asm.add_argument("--width", type=int, default=None, help="Sobrescreve largura de saída (inteiro par >= 360, ex.: 720).")
    p_asm.add_argument("--height", type=int, default=None, help="Sobrescreve altura de saída (inteiro par >= 360, ex.: 1280).")
    p_asm.add_argument(
        "--workers",
        type=int,
        default=None,
        help="Número de encodes de cena em paralelo (1–4; padrão automático limitado a 4).",
    )
    p_asm.add_argument(
        "--viral-preset",
        choices=["off", "retencao_dinamica"],
        default="off",
        help="Preset opcional de retenção dinâmica (padrão: off).",
    )
    p_asm.add_argument(
        "--no-bed",
        action="store_true",
        help="Indica áudio mestre seco sem cama musical (permite room tone -50 dBFS com --viral-preset).",
    )
    p_asm.add_argument("--no-cache", action="store_true", help="Desativa reuso de clipes normalizados em cache_clips/.")
    p_asm.add_argument("--allow-partial", action="store_true")
    p_asm.add_argument("--dry-run", action="store_true")
    p_asm.add_argument("--skip-qa", action="store_true")
    p_asm.add_argument("--force", action="store_true", help="Permite exit code 0 mesmo se o Portão 5 (QA) reprovar.")

    args = parser.parse_args()
    if args.command == "export":
        res = export_prompt_pack(
            Path(args.script),
            Path(args.out_dir),
            bible_path=Path(args.bible) if args.bible else None,
            width=args.width,
            height=args.height,
            fps=args.fps,
            target_lufs=args.target_lufs,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.command == "ingest":
        res = ingest_clips(
            Path(args.manifest),
            clips_dir=Path(args.clips_dir) if args.clips_dir else None,
            duration_tolerance_sec=args.tolerance,
            extract_frames=not args.no_frames,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.command == "lipsync":
        res = apply_lipsync_batch(
            Path(args.manifest),
            engine=args.engine,
            custom_cmd=args.custom_cmd,
            scene_audio_dir=Path(args.scene_audio_dir) if args.scene_audio_dir else None,
            master_audio=Path(args.audio) if args.audio else None,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    res = assemble_episode(
        Path(args.manifest),
        Path(args.out),
        audio_path=Path(args.audio) if args.audio else None,
        scene_audio_dir=Path(args.scene_audio_dir) if args.scene_audio_dir else None,
        words_path=Path(args.words) if args.words else None,
        srt_path=Path(args.srt) if args.srt else None,
        max_hold_sec=args.max_hold,
        preset=args.preset,
        width=args.width,
        height=args.height,
        workers=args.workers,
        viral_preset=args.viral_preset,
        no_bed=args.no_bed,
        use_cache=not args.no_cache,
        dry_run=args.dry_run,
        allow_partial=args.allow_partial,
        skip_qa=args.skip_qa,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    qa = res.get("qa")
    if isinstance(qa, dict) and not qa.get("passed", True) and not args.force:
        print("[QA] Bloqueado (Portão 5): corrija as falhas acima ou use --force para rascunho.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
