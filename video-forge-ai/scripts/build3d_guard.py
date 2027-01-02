#!/usr/bin/env python3
"""Portão pré-render para storyboards build3d (100% Python stdlib, custo zero).

Valida um `build3d_storyboard.json` antes de acionar Playwright/WebGL ou FFmpeg:
- `schema_valid`: conformidade com `schemas/build3d_storyboard.schema.json`.
- `duration_in_range`: 60–150 s por padrão (`--allow-short` para spike Fase 0 / testes).
- `beat_chain_alternates`: usa `beats[].kind` (`hook|problem|solution|payoff`) de forma
  determinística — sem heurística textual.
- `valid_sfx_cues`: aceita apenas tipos reais de `build_audio.synthesize_sfx()` ou `"none"`
  (reprova `"pop"` e nomes desconhecidos).
- `valid_part_types`: aceita apenas peças existentes em `BUILDERS` (sem fallback silencioso para `box`).
- `every_part_labeled`: todo beat com `parts_add` não-vazio exige `label.text`.
- `payoff_has_number`: exige número concreto (`\\d`) no `narration` ou `label.metric` do `payoff`.
- `label_outside_caption_zone`: garante que rótulos não invadam a faixa reservada à
  legenda cinética (`height - margin_v - band_height_px`).
- `no_duplicate_part_ids`: impede colisão de IDs em `parts_add[]`.
- `no_empty_first_beat`: exige ao menos 1 peça em `beats[0].parts_add` (evita frame 0 vazio).
- `caption_zone_safe`: para 9:16, exige `margin_v >= 320`.
- `no_external_urls`: barra referências `http://` ou `https://` no storyboard/template.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import struct
import sys
from pathlib import Path, PurePosixPath
from typing import Any

from common import REPO_ROOT, configure_utf8, load_json, validate_against_schema

# Espelho exato dos tipos suportados por scripts/build_audio.py::synthesize_sfx() + "none"
VALID_SFX_CUES: frozenset[str] = frozenset(
    {
        "none",
        "click",
        "paper_land",
        "whoosh",
        "whoosh_long",
        "sub_hit",
        "marker",
        "chalk",
        "horn_distant",
    }
)

# Espelho exato de BUILDERS em templates/scene_build3d_base.html e schemas/build3d_storyboard.schema.json
VALID_PART_TYPES: frozenset[str] = frozenset(
    {
        # Primitivas genéricas compostas (independentes de tema)
        "base",
        "panel",
        "tap",
        "tree",
        "character",
        "house",
        "box",
        "cylinder",
        "pipe",
        "cone",
        "slab",
        "arch",
        # Peças hidráulicas/legadas
        "ground_pad",
        "gutter",
        "downspout",
        "first_flush",
        "filter_box",
        "tank",
        "overflow_pipe",
        "pump",
        "drip_network",
        "rain_cloud",
        "debris_leaves",
        # Extensões genéricas (assets IA, tubulação conectável, partículas)
        "image_plane",
        "pipe_run",
        "particles",
    }
)

VALID_EASES: frozenset[str] = frozenset(
    {"smooth", "linear", "snap", "ease_in", "ease_out", "ease_in_out", "back_out", "bounce_soft"}
)
VALID_GESTURES: frozenset[str] = frozenset(
    {"wave", "point", "think", "worried", "celebrate", "scared", "carry", "push", "inspect", "idle"}
)
VALID_HIGHLIGHT_STYLES: frozenset[str] = frozenset({"pulse", "glow", "ring", "dim_others"})
VALID_TRANSITIONS: frozenset[str] = frozenset({"none", "punch_in", "whip", "dip"})
VALID_MOTION_LOOPS: frozenset[str] = frozenset({"none", "loop", "pingpong"})

ALLOWED_IMAGE_EXTS: frozenset[str] = frozenset({".png", ".jpg", ".jpeg", ".webp"})
MAX_ASSET_BYTES = 4 * 1024 * 1024
WARN_ASSET_BYTES = 2 * 1024 * 1024
MIN_PIPE_SEGMENT_LEN = 1e-4
MAX_REPEAT_COUNT = 64
MAX_MOTIONS_PER_BEAT = 16
MAX_KEYFRAMES_PER_MOTION = 24
MAX_PARTICLE_BUDGET = 800
MAX_SCENE_COORD = 60.0
# Limiares de ritmo (Item 1)
RHYTHM_LONG_BEAT_SEC = 6.0
RHYTHM_MIN_CAM_DISP = 0.5
RHYTHM_MIN_FOV_DELTA = 2.0
RHYTHM_MIN_COVERAGE_PCT = 30.0
RHYTHM_HOOK_WINDOW_SEC = 2.0
# Tipos que gravam handle único global em dynamicHandles (duplicar sobrescreveria o handle)
SINGLETON_DYNAMIC_PART_TYPES: frozenset[str] = frozenset(
    {"tank", "first_flush", "character", "rain_cloud", "debris_leaves", "pump", "drip_network"}
)

URL_RE = re.compile(r"https?://", flags=re.IGNORECASE)
URI_SCHEME_RE = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|//)", flags=re.IGNORECASE)
WIN_DRIVE_RE = re.compile(r"^[a-zA-Z]:[\\/]")
HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def _is_finite_num(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _is_vec3(val: Any) -> bool:
    return isinstance(val, list) and len(val) == 3 and all(_is_finite_num(x) for x in val)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def read_image_dimensions(path: Path) -> tuple[int, int] | None:
    """Lê `(width, height)` de PNG/JPEG/WEBP em Python stdlib puro (sem Pillow)."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if len(data) < 24:
        return None
    # PNG IHDR
    if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        w, h = struct.unpack(">II", data[16:24])
        return (int(w), int(h)) if w > 0 and h > 0 else None
    # WEBP (VP8X / VP8L / VP8 )
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP" and len(data) >= 30:
        chunk = data[12:16]
        if chunk == b"VP8X" and len(data) >= 30:
            w = 1 + int.from_bytes(data[24:27], "little")
            h = 1 + int.from_bytes(data[27:30], "little")
            return (w, h)
        if chunk == b"VP8L" and len(data) >= 25 and data[20] == 0x2F:
            bits = int.from_bytes(data[21:25], "little")
            w = (bits & 0x3FFF) + 1
            h = ((bits >> 14) & 0x3FFF) + 1
            return (w, h)
        if chunk == b"VP8 " and len(data) >= 30 and data[23:26] == b"\x9d\x01\x2a":
            w, h = struct.unpack("<HH", data[26:30])
            return (w & 0x3FFF, h & 0x3FFF)
    # JPEG SOF
    if data[:2] == b"\xff\xd8":
        i = 2
        n = len(data)
        while i + 4 < n:
            if data[i] != 0xFF:
                i += 1
                continue
            while i < n and data[i] == 0xFF:
                i += 1
            if i >= n:
                break
            marker = data[i]
            i += 1
            if marker in (0xD8, 0xD9):
                continue
            if i + 2 > n:
                break
            seg_len = struct.unpack(">H", data[i : i + 2])[0]
            if marker in (0xC0, 0xC1, 0xC2) and i + 7 <= n:
                h, w = struct.unpack(">HH", data[i + 3 : i + 7])
                return (int(w), int(h)) if w > 0 and h > 0 else None
            if seg_len < 2:
                break
            i += seg_len
    return None


def _find_unknown_fields(data: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    """Percorre `data` contra `properties` do JSON Schema listando chaves desconhecidas (stdlib)."""
    unknown: list[str] = []
    if isinstance(data, dict):
        props = schema.get("properties")
        if isinstance(props, dict) and props:
            for k, v in data.items():
                if k not in props:
                    unknown.append(f"{path}.{k}")
                else:
                    sub = props[k]
                    if isinstance(sub, dict):
                        unknown.extend(_find_unknown_fields(v, sub, f"{path}.{k}"))
    elif isinstance(data, list):
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for idx, item in enumerate(data):
                unknown.extend(_find_unknown_fields(item, item_schema, f"{path}[{idx}]"))
    return unknown


def _vec_dist(a: list[Any], b: list[Any]) -> float:
    return math.sqrt(sum((float(a[i]) - float(b[i])) ** 2 for i in range(3)))


def compute_rhythm_report(sb: dict[str, Any]) -> dict[str, Any]:
    """Calcula métricas objetivas de ritmo visual por beat e do episódio inteiro."""
    beats = sb.get("beats") if isinstance(sb.get("beats"), list) else []

    # Mapear quais fluxos pipe_run estão ativos a partir de qual beat index
    beat_idx_by_id = {str(b.get("id") or ""): i for i, b in enumerate(beats) if isinstance(b, dict)}
    flow_starts: list[int] = []
    for i, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        for p in b.get("parts_add") or []:
            if not isinstance(p, dict):
                continue
            params = p.get("params") if isinstance(p.get("params"), dict) else {}
            if str(p.get("type") or "") == "pipe_run" and isinstance(params.get("flow"), dict):
                en_id = str(params["flow"].get("enabled_from_beat") or "").strip()
                start_i = beat_idx_by_id.get(en_id, i) if en_id else i
                flow_starts.append(start_i)

    active_particles_count = 0
    total_dur = 0.0
    covered_dur = 0.0
    prev_gesture: str | None = None
    beat_rows: list[dict[str, Any]] = []
    static_beats: list[str] = []
    static_cameras: list[str] = []

    for i, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        bid = str(b.get("id") or f"beat_{i + 1}")
        dur = max(0.0, float(b.get("duration_sec") or 0.0))
        total_dur += dur

        parts_add = [p for p in (b.get("parts_add") or []) if isinstance(p, dict)]
        animated_parts = [p for p in parts_add if str(p.get("anim") or "none") != "none"]
        for p in parts_add:
            if str(p.get("type") or "") == "particles":
                active_particles_count += 1
        motions = [m for m in (b.get("motions") or []) if isinstance(m, dict)]
        flow_active = any(s <= i for s in flow_starts)
        cam = b.get("camera") if isinstance(b.get("camera"), dict) else {}
        cam_move = cam.get("move") if isinstance(cam.get("move"), dict) else None
        prev_cam = beats[i - 1].get("camera") if (i > 0 and isinstance(beats[i - 1], dict) and isinstance(beats[i - 1].get("camera"), dict)) else cam

        cam_disp = 0.0
        fov_delta = 0.0
        if _is_vec3(cam.get("pos")) and _is_vec3(prev_cam.get("pos")):
            cam_disp += _vec_dist(cam["pos"], prev_cam["pos"])
        fov_delta = max(fov_delta, abs(float(cam.get("fov") or 42) - float(prev_cam.get("fov") or 42)))
        if cam_move:
            src_pos = cam.get("pos") if _is_vec3(cam.get("pos")) else [0, 0, 0]
            if _is_vec3(cam_move.get("to_pos")):
                cam_disp += _vec_dist(src_pos, cam_move["to_pos"])
            if _is_finite_num(cam_move.get("to_fov")):
                fov_delta = max(fov_delta, abs(float(cam_move["to_fov"]) - float(cam.get("fov") or 42)))

        b_char = b.get("character") if isinstance(b.get("character"), dict) else None
        explicit_gesture = str(b_char["gesture"]).strip() if (b_char and b_char.get("gesture")) else None
        has_char_move = bool(b_char is not None and b_char.get("pos"))
        gesture_changed = bool(
            (explicit_gesture is not None and explicit_gesture != prev_gesture)
            or has_char_move
        )
        if explicit_gesture is not None:
            prev_gesture = explicit_gesture
        gesture = explicit_gesture if explicit_gesture is not None else f"{b.get('kind') or 'hook'} (auto)"

        sfx_events = [e for e in (b.get("sfx_events") or []) if isinstance(e, dict) and str(e.get("cue") or "none") != "none"]
        has_single_sfx = str(b.get("sfx_cue") or "none") != "none"
        event_count = (
            len(animated_parts)
            + len(motions)
            + (1 if cam_move else 0)
            + (1 if flow_active else 0)
            + (1 if active_particles_count > 0 else 0)
            + (1 if gesture_changed else 0)
            + (1 if (b.get("effects") or {}).get("highlight_part") else 0)
            + (1 if (b.get("transition") or {}).get("type", "none") != "none" else 0)
            + len(sfx_events)
            + (1 if (has_single_sfx and not sfx_events) else 0)
        )

        # Estima cobertura temporal com movimento visual neste beat
        cov = 0.0
        for p in animated_parts:
            cov += max(0.15, float(p.get("anim_duration_sec") or 0.55))
        if cam_move:
            cov += float(cam_move.get("duration_sec") or 0.0)
        elif cam_disp >= RHYTHM_MIN_CAM_DISP:
            cov += min(1.15, max(0.35, dur * 0.35))
        for m in motions:
            m_loop = str(m.get("loop") or "none")
            m_dur = float(m.get("duration_sec") or 0.0)
            cov += dur if m_loop in ("loop", "pingpong") else m_dur
        if flow_active or active_particles_count > 0:
            cov = max(cov, dur)
        if b_char and b_char.get("move_duration_sec"):
            cov += float(b_char["move_duration_sec"])
        cov = min(dur, cov)
        covered_dur += cov
        max_gap = round(max(0.0, dur - cov), 2)

        has_visual_event = bool(
            animated_parts
            or motions
            or cam_move
            or flow_active
            or active_particles_count > 0
            or gesture_changed
            or (b.get("effects") or {}).get("highlight_part")
        )
        if dur > RHYTHM_LONG_BEAT_SEC and not has_visual_event:
            static_beats.append(bid)
        if i > 0 and dur > RHYTHM_LONG_BEAT_SEC and cam_disp < RHYTHM_MIN_CAM_DISP and fov_delta < RHYTHM_MIN_FOV_DELTA:
            static_cameras.append(bid)

        beat_rows.append(
            {
                "beat": bid,
                "duration_sec": round(dur, 2),
                "gesture": gesture,
                "camera_move": bool(cam_move),
                "camera_disp": round(cam_disp, 2),
                "fov_delta": round(fov_delta, 2),
                "motions": len(motions),
                "flow_active": flow_active,
                "particles_active": active_particles_count > 0,
                "event_count": event_count,
                "max_gap_sec": max_gap,
            }
        )

    hook_has_motion = False
    if beats and isinstance(beats[0], dict):
        b0 = beats[0]
        b0_parts = [p for p in (b0.get("parts_add") or []) if isinstance(p, dict)]
        b0_cam = b0.get("camera") if isinstance(b0.get("camera"), dict) else {}
        b0_move = b0_cam.get("move") if isinstance(b0_cam.get("move"), dict) else None
        b0_motions = [m for m in (b0.get("motions") or []) if isinstance(m, dict)]
        b0_char = b0.get("character") if isinstance(b0.get("character"), dict) else None
        b0_char_delay = float(b0_char.get("delay_sec") or 0.0) if b0_char else 0.0
        b0_char_active = bool(
            b0_char
            and b0_char_delay < RHYTHM_HOOK_WINDOW_SEC
            and (
                bool(b0_char.get("pos"))
                or (str(b0_char.get("gesture") or "").strip().lower() not in ("", "idle"))
            )
        )
        hook_has_motion = bool(
            (b0_move is not None and float(b0_move.get("delay_sec") or 0.0) < RHYTHM_HOOK_WINDOW_SEC)
            or any(float(m.get("delay_sec") or 0.0) < RHYTHM_HOOK_WINDOW_SEC for m in b0_motions)
            or any(
                str(p.get("anim") or "none") != "none"
                and float(p.get("anim_delay_sec") or 0.0) < RHYTHM_HOOK_WINDOW_SEC
                for p in b0_parts
            )
            or any(
                str(p.get("type") or "") == "particles"
                and float(p.get("anim_delay_sec") or 0.0) < RHYTHM_HOOK_WINDOW_SEC
                for p in b0_parts
            )
            or any(s == 0 for s in flow_starts)
            or b0_char_active
        )

    pct = round((covered_dur / total_dur) * 100.0, 1) if total_dur > 0 else 0.0
    below_min = bool(beats) and total_dur > 0 and pct < RHYTHM_MIN_COVERAGE_PCT
    return {
        "pct_time_with_event": pct,
        "min_coverage_pct": RHYTHM_MIN_COVERAGE_PCT,
        "below_min_coverage": below_min,
        "static_beats": static_beats,
        "static_cameras": static_cameras,
        "hook_has_motion": hook_has_motion,
        "beats": beat_rows,
    }


def collect_storyboard_assets(
    sb: dict[str, Any],
    storyboard_dir: Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, str], list[str], list[str]]:
    """Valida e resolve assets locais referenciados por peças `image_plane`.

    Retorna `(staged_assets, url_map, errors, warnings)`:
    - `staged_assets`: lista deduplicada com `source`, `rel_posix`, `stage_rel`, `url`, `bytes`, `sha256`.
    - `url_map`: mapeia cada string `params.asset` bruta para `./assets/<rel_posix>`.
    - Bloqueia URLs externas, `data:`/`file://`, caminhos absolutos, `..` e symlinks escapando de `storyboard_dir`.
    """
    beats = sb.get("beats") if isinstance(sb.get("beats"), list) else []
    sb_root = storyboard_dir.resolve() if storyboard_dir is not None else None
    staged_by_rel: dict[str, dict[str, Any]] = {}
    url_map: dict[str, str] = {}
    errors: list[str] = []
    warnings: list[str] = []

    for idx, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        bid = str(b.get("id") or f"beat_{idx + 1}")
        for p in b.get("parts_add") or []:
            if not isinstance(p, dict) or str(p.get("type") or "").strip() != "image_plane":
                continue
            pid = str(p.get("id") or "?")
            params = p.get("params") if isinstance(p.get("params"), dict) else {}
            raw_asset = params.get("asset")
            if not isinstance(raw_asset, str) or not raw_asset.strip():
                errors.append(f"{bid}:{pid} exige params.asset relativo (png/jpg/jpeg/webp)")
                continue
            raw_str = raw_asset.strip()
            if URI_SCHEME_RE.match(raw_str):
                errors.append(f"{bid}:{pid} usa URI/URL não permitida em params.asset: {raw_str!r}")
                continue
            norm_posix = raw_str.replace("\\", "/")
            if raw_str.startswith(("/", "\\")) or WIN_DRIVE_RE.match(raw_str) or Path(raw_str).is_absolute():
                errors.append(f"{bid}:{pid} usa caminho absoluto não permitido: {raw_str!r}")
                continue
            if ".." in PurePosixPath(norm_posix).parts:
                errors.append(f"{bid}:{pid} contém traversal '..' não permitido: {raw_str!r}")
                continue
            ext = PurePosixPath(norm_posix).suffix.lower()
            if ext not in ALLOWED_IMAGE_EXTS:
                errors.append(
                    f"{bid}:{pid} extensão não suportada ({ext or 'sem extensão'}); use {', '.join(sorted(ALLOWED_IMAGE_EXTS))}"
                )
                continue

            if sb_root is None:
                clean_rel = PurePosixPath(norm_posix).as_posix().lstrip("./")
                url_map[raw_str] = f"./assets/{clean_rel}"
                continue

            resolved = (sb_root / raw_str).resolve()
            try:
                rel_posix = resolved.relative_to(sb_root).as_posix()
            except ValueError:
                errors.append(f"{bid}:{pid} escapa do diretório do storyboard (symlink ou path): {raw_str!r}")
                continue
            if not resolved.is_file():
                errors.append(f"{bid}:{pid} asset não encontrado: {raw_str!r} (esperado em {resolved})")
                continue
            size_bytes = resolved.stat().st_size
            if size_bytes <= 0:
                errors.append(f"{bid}:{pid} asset vazio (0 bytes): {raw_str!r}")
                continue
            if size_bytes > MAX_ASSET_BYTES:
                mb = size_bytes / (1024 * 1024)
                errors.append(f"{bid}:{pid} asset excede 4 MB ({mb:.2f} MB): {raw_str!r}")
                continue
            if size_bytes > WARN_ASSET_BYTES:
                mb = size_bytes / (1024 * 1024)
                warnings.append(f"Asset grande em {bid}:{pid} ({mb:.2f} MB > 2 MB): {raw_str!r}")

            # Item 8: validação opcional de grade sprite sheet (`params.frames`)
            frames_cfg = params.get("frames")
            if frames_cfg is not None:
                if not isinstance(frames_cfg, dict):
                    errors.append(f"{bid}:{pid} params.frames deve ser objeto {{cols, rows, count, fps, loop}}")
                    continue
                cols = frames_cfg.get("cols")
                rows = frames_cfg.get("rows")
                count = frames_cfg.get("count")
                fps_s = frames_cfg.get("fps", 12)
                if not isinstance(cols, int) or isinstance(cols, bool) or cols < 1 or cols > 32:
                    errors.append(f"{bid}:{pid} frames.cols inválido (inteiro 1..32)")
                    continue
                if not isinstance(rows, int) or isinstance(rows, bool) or rows < 1 or rows > 32:
                    errors.append(f"{bid}:{pid} frames.rows inválido (inteiro 1..32)")
                    continue
                max_cells = cols * rows
                if count is None:
                    count = max_cells
                if not isinstance(count, int) or isinstance(count, bool) or count < 1 or count > max_cells:
                    errors.append(f"{bid}:{pid} frames.count inválido (1..{max_cells})")
                    continue
                if not _is_finite_num(fps_s) or float(fps_s) <= 0.0 or float(fps_s) > 60.0:
                    errors.append(f"{bid}:{pid} frames.fps inválido (0 < fps <= 60)")
                    continue
                dims = read_image_dimensions(resolved)
                if dims is None:
                    errors.append(f"{bid}:{pid} não foi possível ler dimensões do sprite sheet {raw_str!r}")
                    continue
                iw, ih = dims
                if iw % cols != 0 or ih % rows != 0:
                    errors.append(
                        f"{bid}:{pid} sprite sheet {iw}x{ih} não é divisível pela grade {cols}x{rows}"
                    )
                    continue

            stage_rel = f"assets/{rel_posix}"
            url = f"./{stage_rel}"
            url_map[raw_str] = url
            if rel_posix not in staged_by_rel:
                staged_by_rel[rel_posix] = {
                    "source": str(resolved),
                    "rel_posix": rel_posix,
                    "stage_rel": stage_rel,
                    "url": url,
                    "bytes": size_bytes,
                    "sha256": _sha256_file(resolved),
                }

    return list(staged_by_rel.values()), url_map, errors, warnings


def _walk_strings(obj: Any, path: str = "$") -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    if isinstance(obj, str):
        found.append((path, obj))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            found.extend(_walk_strings(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            found.extend(_walk_strings(item, f"{path}[{idx}]"))
    return found


def check_build3d_storyboard(
    sb: dict[str, Any],
    *,
    template_html: str | None = None,
    storyboard_dir: Path | None = None,
    words: list[dict[str, Any]] | None = None,
    allow_short: bool = False,
    min_duration_sec: float = 60.0,
    max_duration_sec: float = 150.0,
    strict: bool = False,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Retorna `(checks, warnings)` no mesmo formato de `storyboard_guard.py`."""
    checks: list[dict[str, Any]] = []
    warnings: list[str] = []

    def add_check(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "passed": bool(ok), "detail": detail})

    # 1) schema_valid
    schema_errors = validate_against_schema(sb, "build3d_storyboard.schema.json")
    if schema_errors:
        add_check("schema_valid", False, "; ".join(schema_errors[:5]))
    else:
        add_check("schema_valid", True, "storyboard válido perante build3d_storyboard.schema.json.")

    beats = sb.get("beats") if isinstance(sb.get("beats"), list) else []
    width = int(sb.get("width") or 1080)
    height = int(sb.get("height") or 1920)
    cap_zone = sb.get("caption_zone") if isinstance(sb.get("caption_zone"), dict) else {}
    margin_v = int(cap_zone.get("margin_v") or 380)
    band_h = int(cap_zone.get("band_height_px") or 220)
    caption_top_y = height - margin_v - band_h

    # 2) duration_in_range
    total_dur = round(sum(float(b.get("duration_sec") or 0.0) for b in beats if isinstance(b, dict)), 3)
    if allow_short:
        ok_dur = total_dur > 0.0 and total_dur <= max_duration_sec
        detail = (
            f"duração={total_dur:.1f}s (modo --allow-short; teto={max_duration_sec:.0f}s)."
            if ok_dur
            else f"duração={total_dur:.1f}s fora de (0, {max_duration_sec:.0f}s]."
        )
        add_check("duration_in_range", ok_dur, detail)
    else:
        ok_dur = min_duration_sec <= total_dur <= max_duration_sec
        detail = (
            f"duração={total_dur:.1f}s dentro de [{min_duration_sec:.0f}s, {max_duration_sec:.0f}s]."
            if ok_dur
            else (
                f"duração={total_dur:.1f}s fora da faixa [{min_duration_sec:.0f}s, {max_duration_sec:.0f}s]. "
                "Use --allow-short para spikes ou testes curtos."
            )
        )
        add_check("duration_in_range", ok_dur, detail)

    # 3) beat_chain_alternates (determinístico via beats[].kind)
    kinds = [str(b.get("kind") or "").strip().lower() for b in beats if isinstance(b, dict)]
    chain_issues: list[str] = []
    if not kinds:
        chain_issues.append("nenhum beat encontrado")
    else:
        if kinds[0] != "hook":
            chain_issues.append(f"primeiro beat deve ser kind='hook' (recebido {kinds[0]!r})")
        if not allow_short:
            if "problem" not in kinds:
                chain_issues.append("ausência de beat kind='problem'")
            if "solution" not in kinds:
                chain_issues.append("ausência de beat kind='solution'")
            if kinds[-1] not in {"payoff", "solution"}:
                chain_issues.append(f"último beat deve ser 'payoff' ou 'solution' (recebido {kinds[-1]!r})")
        # Nunca permite dois `problem` seguidos; bloqueia 3 beats consecutivos do mesmo tipo
        run_len = 1
        for i in range(1, len(kinds)):
            if kinds[i] == "problem" and kinds[i - 1] == "problem":
                chain_issues.append(f"dois beats 'problem' consecutivos nos índices {i - 1} e {i}")
                break
            if kinds[i] == kinds[i - 1]:
                run_len += 1
                if run_len >= 3:
                    chain_issues.append(f"3 beats consecutivos com kind={kinds[i]!r} no índice {i}")
                    break
            else:
                run_len = 1
    if chain_issues:
        add_check("beat_chain_alternates", False, "; ".join(chain_issues))
    else:
        add_check("beat_chain_alternates", True, f"cadeia válida: {' -> '.join(kinds)}")

    # 4) valid_sfx_cues
    bad_sfx: list[str] = []
    for idx, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        cue = b.get("sfx_cue")
        if cue is None:
            continue
        cue_str = str(cue).strip()
        if cue_str not in VALID_SFX_CUES:
            bid = str(b.get("id") or f"beat_{idx + 1}")
            bad_sfx.append(f"{bid}:{cue_str!r}")
    if bad_sfx:
        add_check(
            "valid_sfx_cues",
            False,
            (
                f"sfx_cue inválido ({', '.join(bad_sfx)}). Tipos reais de build_audio.py: "
                f"{', '.join(sorted(VALID_SFX_CUES))}."
            ),
        )
    else:
        add_check("valid_sfx_cues", True, "todos os sfx_cue existem em build_audio.py.")

    # 5) no_duplicate_part_ids
    seen_parts: set[str] = set()
    dup_parts: list[str] = []
    for b in beats:
        if not isinstance(b, dict):
            continue
        for p in b.get("parts_add") or []:
            if not isinstance(p, dict):
                continue
            pid = str(p.get("id") or "").strip()
            if not pid:
                continue
            if pid in seen_parts:
                dup_parts.append(pid)
            seen_parts.add(pid)
    if dup_parts:
        add_check("no_duplicate_part_ids", False, f"IDs duplicados em parts_add: {', '.join(sorted(set(dup_parts)))}")
    else:
        add_check("no_duplicate_part_ids", True, f"{len(seen_parts)} peça(s) com IDs únicos.")

    # 5b) valid_part_types (impede fallback silencioso para box)
    bad_types: list[str] = []
    for idx, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        bid = str(b.get("id") or f"beat_{idx + 1}")
        for p in b.get("parts_add") or []:
            if not isinstance(p, dict):
                continue
            ptype = str(p.get("type") or "").strip()
            if ptype not in VALID_PART_TYPES:
                bad_types.append(f"{bid}:{p.get('id', '?')}={ptype!r}")
    if bad_types:
        add_check(
            "valid_part_types",
            False,
            f"tipo(s) de peça desconhecido(s) (sem fallback para box): {', '.join(bad_types)}.",
        )
    else:
        add_check("valid_part_types", True, "todos os tipos de peça existem em BUILDERS.")

    # 5c) every_part_labeled (peça nova exige rótulo visível no beat)
    unlabeled_beats: list[str] = []
    for idx, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        if b.get("parts_add"):
            lbl = b.get("label") if isinstance(b.get("label"), dict) else {}
            if not str(lbl.get("text") or "").strip():
                unlabeled_beats.append(str(b.get("id") or f"beat_{idx + 1}"))
    if unlabeled_beats:
        add_check(
            "every_part_labeled",
            False,
            f"beat(s) adicionam peça sem label.text: {', '.join(unlabeled_beats)}.",
        )
    else:
        add_check("every_part_labeled", True, "todo beat com peça nova possui rótulo.")

    # 5d) payoff_has_number (payoff precisa de número concreto na narração ou métrica)
    payoff_beats = [b for b in beats if isinstance(b, dict) and str(b.get("kind") or "").lower() == "payoff"]
    if payoff_beats:
        missing_num: list[str] = []
        for idx, b in enumerate(payoff_beats):
            narr = str(b.get("narration") or "")
            metric = str((b.get("label") or {}).get("metric") or "") if isinstance(b.get("label"), dict) else ""
            if not re.search(r"\d", f"{narr} {metric}"):
                missing_num.append(str(b.get("id") or f"payoff_{idx + 1}"))
        if missing_num:
            add_check(
                "payoff_has_number",
                False,
                f"beat(s) de payoff sem número concreto em narration ou label.metric: {', '.join(missing_num)}.",
            )
        else:
            add_check("payoff_has_number", True, "payoff contém número concreto.")
    elif not allow_short:
        add_check("payoff_has_number", False, "storyboard sem beat kind='payoff' contendo número concreto.")
    else:
        add_check("payoff_has_number", True, "não aplicável em modo --allow-short sem payoff.")

    # 6) no_empty_first_beat (evita frame 0 vazio)
    first_parts = beats[0].get("parts_add") if (beats and isinstance(beats[0], dict)) else []
    if not first_parts:
        add_check("no_empty_first_beat", False, "beats[0].parts_add está vazio; adicione o cenário base no hook.")
    else:
        add_check("no_empty_first_beat", True, f"beats[0] inicializa {len(first_parts)} peça(s).")

    # 7) caption_zone_safe (9:16 exige margin_v >= 320)
    if height > width and margin_v < 320:
        add_check(
            "caption_zone_safe",
            False,
            f"9:16 exige caption_zone.margin_v >= 320 px (atual={margin_v} px).",
        )
    else:
        add_check(
            "caption_zone_safe",
            True,
            f"caption_zone margin_v={margin_v}px, band_height={band_h}px (topo={caption_top_y}px).",
        )

    # 8) label_outside_caption_zone (estimativa conservadora de altura do cartão: 180 px)
    est_label_half_h = 90
    label_collisions: list[str] = []
    for idx, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        lbl = b.get("label")
        if not isinstance(lbl, dict) or not str(lbl.get("text") or "").strip():
            continue
        y_ratio = float(lbl.get("y_ratio") if lbl.get("y_ratio") is not None else 0.25)
        est_bottom = height * y_ratio + est_label_half_h
        if est_bottom > caption_top_y - 16:
            bid = str(b.get("id") or f"beat_{idx + 1}")
            label_collisions.append(f"{bid}(y_ratio={y_ratio:.2f}, bottom≈{est_bottom:.0f}px > {caption_top_y - 16}px)")
    if label_collisions:
        add_check(
            "label_outside_caption_zone",
            False,
            f"rótulo próximo/sobre a faixa da legenda cinética: {', '.join(label_collisions)}.",
        )
    else:
        add_check("label_outside_caption_zone", True, "rótulos configurados acima da faixa de legenda cinética.")

    # 9) no_external_urls (storyboard + template HTML opcional)
    ext_hits = [f"{p}={s[:60]}" for p, s in _walk_strings(sb) if URL_RE.search(s)]
    if template_html and URL_RE.search(template_html):
        ext_hits.append("template_html contém http(s)://")
    if ext_hits:
        add_check("no_external_urls", False, f"referência externa/CDN detectada (zero-CDN obrigatório): {', '.join(ext_hits[:4])}")
    else:
        add_check("no_external_urls", True, "nenhuma URL externa detectada.")

    # 10) assets_valid (image_plane local, sem URL/traversal/symlink fora da pasta, <= 4 MB)
    _, _, asset_errors, asset_warnings = collect_storyboard_assets(sb, storyboard_dir=storyboard_dir)
    if asset_errors:
        add_check("assets_valid", False, "; ".join(asset_errors[:5]))
    elif asset_warnings:
        msg = "; ".join(asset_warnings[:5])
        warnings.extend(asset_warnings)
        if strict:
            add_check("assets_valid", False, f"[STRICT] {msg}")
        else:
            add_check("assets_valid", True, f"[AVISO] {msg}")
    else:
        add_check("assets_valid", True, "todos os assets image_plane são locais e válidos.")

    # 11) pipe_run_valid (>= 2 pontos 3D finitos, distância consecutiva >= 1e-4, radius > 0)
    pipe_errors: list[str] = []
    for idx, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        bid = str(b.get("id") or f"beat_{idx + 1}")
        for p in b.get("parts_add") or []:
            if not isinstance(p, dict) or str(p.get("type") or "").strip() != "pipe_run":
                continue
            pid = str(p.get("id") or "?")
            params = p.get("params") if isinstance(p.get("params"), dict) else {}
            pts = params.get("points")
            if not isinstance(pts, list) or len(pts) < 2:
                pipe_errors.append(f"{bid}:{pid} exige params.points com >= 2 pontos [x,y,z]")
                continue
            bad_pt = next((k for k, pt in enumerate(pts) if not _is_vec3(pt)), None)
            if bad_pt is not None:
                pipe_errors.append(f"{bid}:{pid} ponto #{bad_pt} inválido (esperado [x,y,z] finito)")
                continue
            for k in range(len(pts) - 1):
                dx = float(pts[k + 1][0]) - float(pts[k][0])
                dy = float(pts[k + 1][1]) - float(pts[k][1])
                dz = float(pts[k + 1][2]) - float(pts[k][2])
                if math.sqrt(dx * dx + dy * dy + dz * dz) < MIN_PIPE_SEGMENT_LEN:
                    pipe_errors.append(f"{bid}:{pid} segmento {k}->{k + 1} tem comprimento zero")
                    break
            rad = params.get("radius", 0.12)
            if not _is_finite_num(rad) or float(rad) <= 0.0:
                pipe_errors.append(f"{bid}:{pid} exige params.radius > 0 (recebido {rad!r})")
    if pipe_errors:
        add_check("pipe_run_valid", False, "; ".join(pipe_errors[:5]))
    else:
        add_check("pipe_run_valid", True, "todas as peças pipe_run têm trajetória e raio válidos.")

    # 12) repeat_valid (count 1..64, step [dx,dy,dz], bloqueia singleton dynamicHandles com count > 1)
    repeat_errors: list[str] = []
    for idx, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        bid = str(b.get("id") or f"beat_{idx + 1}")
        for p in b.get("parts_add") or []:
            if not isinstance(p, dict):
                continue
            params = p.get("params") if isinstance(p.get("params"), dict) else {}
            if "repeat" not in params or params["repeat"] is None:
                continue
            pid = str(p.get("id") or "?")
            ptype = str(p.get("type") or "").strip()
            rep = params["repeat"]
            if not isinstance(rep, dict):
                repeat_errors.append(f"{bid}:{pid} params.repeat deve ser objeto {{count, step}}")
                continue
            cnt = rep.get("count")
            if not isinstance(cnt, int) or isinstance(cnt, bool) or cnt < 1 or cnt > MAX_REPEAT_COUNT:
                repeat_errors.append(f"{bid}:{pid} repeat.count deve ser inteiro em [1, {MAX_REPEAT_COUNT}]")
                continue
            if not _is_vec3(rep.get("step")):
                repeat_errors.append(f"{bid}:{pid} repeat.step deve ser [dx, dy, dz] finito")
                continue
            if "stagger_sec" in rep and rep["stagger_sec"] is not None:
                st = rep["stagger_sec"]
                if not _is_finite_num(st) or float(st) < 0.0:
                    repeat_errors.append(f"{bid}:{pid} repeat.stagger_sec deve ser número >= 0")
                    continue
            if cnt > 1 and ptype in SINGLETON_DYNAMIC_PART_TYPES:
                repeat_errors.append(f"{bid}:{pid} tipo singleton {ptype!r} não suporta repeat.count > 1")
    if repeat_errors:
        add_check("repeat_valid", False, "; ".join(repeat_errors[:5]))
    else:
        add_check("repeat_valid", True, "todos os params.repeat estão válidos.")

    # 12b) Item 0: unknown_fields contra o schema (stdlib, não depende de jsonschema)
    schema_path = REPO_ROOT / "schemas" / "build3d_storyboard.schema.json"
    schema_obj = load_json(schema_path) if schema_path.is_file() else {}
    unknown_hits = _find_unknown_fields(sb, schema_obj) if schema_obj else []
    if unknown_hits:
        msg = f"campo(s) desconhecido(s) no storyboard: {', '.join(unknown_hits[:6])}"
        warnings.append(msg)
        if strict:
            add_check("unknown_fields", False, msg)
        else:
            add_check("unknown_fields", True, f"[AVISO] {msg}")
    else:
        add_check("unknown_fields", True, "nenhum campo desconhecido encontrado.")

    # 12c) Item 0: singletons duplicados via dois parts_add distintos + parts_hide fantasma
    singleton_seen: dict[str, str] = {}
    singleton_dups: list[str] = []
    all_part_types: dict[str, str] = {}
    all_part_billboard: set[str] = set()
    scene_char_on = bool(((sb.get("scene") or {}).get("character") or {}).get("enabled"))
    for idx, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        for p in b.get("parts_add") or []:
            if not isinstance(p, dict):
                continue
            pid = str(p.get("id") or "").strip()
            ptype = str(p.get("type") or "").strip()
            if pid:
                all_part_types[pid] = ptype
                if ptype == "image_plane" and (p.get("params") or {}).get("billboard"):
                    all_part_billboard.add(pid)
            if ptype in SINGLETON_DYNAMIC_PART_TYPES:
                if ptype in singleton_seen:
                    singleton_dups.append(f"{ptype}({singleton_seen[ptype]}, {pid})")
                else:
                    singleton_seen[ptype] = pid
    if singleton_dups:
        add_check("no_duplicate_singletons", False, f"tipo(s) singleton duplicado(s): {', '.join(singleton_dups)}")
    else:
        if scene_char_on and "character" in singleton_seen:
            msg = f"scene.character.enabled=true será ignorado porque já existe peça character ({singleton_seen['character']})"
            warnings.append(msg)
        add_check("no_duplicate_singletons", True, "nenhum singleton dinâmico duplicado.")

    ghost_hides: list[str] = []
    seen_for_hide: set[str] = set()
    for idx, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        bid = str(b.get("id") or f"beat_{idx + 1}")
        for p in b.get("parts_add") or []:
            if isinstance(p, dict) and str(p.get("id") or "").strip():
                seen_for_hide.add(str(p["id"]).strip())
        for hid in b.get("parts_hide") or []:
            if isinstance(hid, str) and hid.strip() and hid.strip() not in seen_for_hide:
                ghost_hides.append(f"{bid}:{hid.strip()!r}")
    if ghost_hides:
        add_check("parts_hide_valid", False, f"parts_hide referencia peça inexistente/futura: {', '.join(ghost_hides[:5])}")
    else:
        add_check("parts_hide_valid", True, "todos os parts_hide referenciam peças existentes.")

    # 13) label_anchor_valid (anchor_part existe até o beat e não foi ocultada; hide no mesmo beat também oculta!)
    added_so_far: set[str] = set()
    hidden_so_far: set[str] = set()
    anchor_errors: list[str] = []
    highlight_errors: list[str] = []
    for idx, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        bid = str(b.get("id") or f"beat_{idx + 1}")
        for p in b.get("parts_add") or []:
            if isinstance(p, dict) and str(p.get("id") or "").strip():
                added_so_far.add(str(p["id"]).strip())
        # Template aplica hideAtSec = tl.start_sec mesmo quando parts_hide ocorre no mesmo beat
        for hid in b.get("parts_hide") or []:
            if isinstance(hid, str) and hid.strip():
                hidden_so_far.add(hid.strip())
        lbl = b.get("label")
        if isinstance(lbl, dict):
            anchor_world = lbl.get("anchor_world")
            if anchor_world is not None and not _is_vec3(anchor_world):
                anchor_errors.append(f"{bid}: label.anchor_world inválido (esperado [x,y,z] finito)")
            anchor_part = str(lbl.get("anchor_part") or "").strip()
            if anchor_part:
                if anchor_part not in added_so_far:
                    anchor_errors.append(f"{bid}: anchor_part {anchor_part!r} não existe ou só entra em beat posterior")
                elif anchor_part in hidden_so_far:
                    anchor_errors.append(f"{bid}: anchor_part {anchor_part!r} já está oculta neste beat (ou ocultada no mesmo beat)")
            if lbl.get("count_to") is not None and not _is_finite_num(lbl.get("count_to")):
                anchor_errors.append(f"{bid}: label.count_to deve ser número finito")
            if lbl.get("count_from") is not None and not _is_finite_num(lbl.get("count_from")):
                anchor_errors.append(f"{bid}: label.count_from deve ser número finito")
        eff = b.get("effects")
        if isinstance(eff, dict):
            hl_part = str(eff.get("highlight_part") or "").strip()
            if hl_part:
                if hl_part not in added_so_far:
                    highlight_errors.append(f"{bid}: highlight_part {hl_part!r} não existe ou só entra em beat posterior")
                elif hl_part in hidden_so_far:
                    highlight_errors.append(f"{bid}: highlight_part {hl_part!r} já está oculta neste beat")
            hl_style = eff.get("highlight_style")
            if hl_style is not None and str(hl_style) not in VALID_HIGHLIGHT_STYLES:
                highlight_errors.append(f"{bid}: highlight_style inválido ({hl_style!r})")
    if anchor_errors:
        add_check("label_anchor_valid", False, "; ".join(anchor_errors[:5]))
    else:
        add_check("label_anchor_valid", True, "todas as âncoras de rótulo são válidas e visíveis.")
    if highlight_errors:
        add_check("highlight_valid", False, "; ".join(highlight_errors[:5]))
    else:
        add_check("highlight_valid", True, "todos os effects.highlight_part são válidos.")

    # 13b) Item 2: camera_valid (move, arc_height, drift_amp, shake)
    cam_errors: list[str] = []
    for idx, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        bid = str(b.get("id") or f"beat_{idx + 1}")
        bdur = float(b.get("duration_sec") or 0.0)
        cam = b.get("camera")
        if not isinstance(cam, dict):
            continue
        if cam.get("ease") is not None and str(cam["ease"]) not in VALID_EASES:
            cam_errors.append(f"{bid}: camera.ease inválido ({cam['ease']!r})")
        if cam.get("drift_amp") is not None and (not _is_finite_num(cam["drift_amp"]) or float(cam["drift_amp"]) < 0.0):
            cam_errors.append(f"{bid}: camera.drift_amp deve ser >= 0")
        mv = cam.get("move")
        if mv is not None:
            if not isinstance(mv, dict):
                cam_errors.append(f"{bid}: camera.move deve ser objeto")
            else:
                if mv.get("to_pos") is not None and not _is_vec3(mv["to_pos"]):
                    cam_errors.append(f"{bid}: camera.move.to_pos inválido")
                if mv.get("to_look_at") is not None and not _is_vec3(mv["to_look_at"]):
                    cam_errors.append(f"{bid}: camera.move.to_look_at inválido")
                if mv.get("to_fov") is not None and (not _is_finite_num(mv["to_fov"]) or not (20.0 <= float(mv["to_fov"]) <= 75.0)):
                    cam_errors.append(f"{bid}: camera.move.to_fov fora de [20, 75]")
                if mv.get("arc_height") is not None and (not _is_finite_num(mv["arc_height"]) or float(mv["arc_height"]) < 0.0):
                    cam_errors.append(f"{bid}: camera.move.arc_height deve ser >= 0")
                if mv.get("ease") is not None and str(mv["ease"]) not in VALID_EASES:
                    cam_errors.append(f"{bid}: camera.move.ease inválido ({mv['ease']!r})")
                mdur = mv.get("duration_sec")
                mdel = float(mv.get("delay_sec") or 0.0)
                if mdur is not None and (not _is_finite_num(mdur) or float(mdur) <= 0.0):
                    cam_errors.append(f"{bid}: camera.move.duration_sec deve ser > 0")
                elif mdur is not None and bdur > 0 and mdel + float(mdur) > bdur + 0.05:
                    cam_errors.append(f"{bid}: camera.move (delay+duration={mdel + float(mdur):.2f}s) excede beat ({bdur:.2f}s)")
        sh = cam.get("shake")
        if sh is not None:
            if not isinstance(sh, dict):
                cam_errors.append(f"{bid}: camera.shake deve ser objeto")
            else:
                amp = float(sh.get("amplitude") or 0.0)
                if idx == 0 and amp > 0.0:
                    cam_errors.append(f"{bid}: camera.shake proibido no beat 0")
                if not _is_finite_num(amp) or amp < 0.0 or amp > 0.8:
                    cam_errors.append(f"{bid}: camera.shake.amplitude fora de [0, 0.8]")
    if cam_errors:
        add_check("camera_valid", False, "; ".join(cam_errors[:5]))
    else:
        add_check("camera_valid", True, "câmera e movimentos válidos.")

    # 13c) Item 3: motions_valid (canais, conflitos, billboard, parts_hide no mesmo beat)
    motion_errors: list[str] = []
    motion_warns: list[str] = []
    born_so_far: set[str] = set()
    hidden_m: set[str] = set()
    for idx, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        bid = str(b.get("id") or f"beat_{idx + 1}")
        for p in b.get("parts_add") or []:
            if isinstance(p, dict) and str(p.get("id") or "").strip():
                born_so_far.add(str(p["id"]).strip())
        hide_this_beat = {str(h).strip() for h in (b.get("parts_hide") or []) if isinstance(h, str) and h.strip()}
        motions = b.get("motions") or []
        if len(motions) > MAX_MOTIONS_PER_BEAT:
            motion_errors.append(f"{bid}: excede limite de {MAX_MOTIONS_PER_BEAT} motions por beat")
        channel_spans: dict[tuple[str, str], list[tuple[float, float]]] = {}
        for m_idx, m in enumerate(motions):
            if not isinstance(m, dict):
                motion_errors.append(f"{bid}: motions[{m_idx}] deve ser objeto")
                continue
            pid = str(m.get("part_id") or "").strip()
            if not pid or pid not in born_so_far:
                motion_errors.append(f"{bid}: motions[{m_idx}] part_id {pid!r} não existe até este beat")
                continue
            if pid in hide_this_beat:
                motion_errors.append(f"{bid}: motion em {pid!r} conflita com parts_hide no mesmo beat")
                continue
            if pid in hidden_m:
                motion_warns.append(f"{bid}: motion aplicada a peça já oculta {pid!r}")
            m_dur = m.get("duration_sec")
            if not _is_finite_num(m_dur) or float(m_dur) <= 0.0:
                motion_errors.append(f"{bid}: motions[{m_idx}] exige duration_sec > 0")
                continue
            if m.get("loop") is not None and str(m["loop"]) not in VALID_MOTION_LOOPS:
                motion_errors.append(f"{bid}: motions[{m_idx}] loop inválido ({m['loop']!r})")
            if m.get("ease") is not None and str(m["ease"]) not in VALID_EASES:
                motion_errors.append(f"{bid}: motions[{m_idx}] ease inválido ({m['ease']!r})")
            kfs = m.get("keyframes")
            if not isinstance(kfs, list) or len(kfs) < 2 or len(kfs) > MAX_KEYFRAMES_PER_MOTION:
                motion_errors.append(f"{bid}: motions[{m_idx}] exige 2..{MAX_KEYFRAMES_PER_MOTION} keyframes")
                continue
            prev_at = -1.0
            used_channels: set[str] = set()
            kf_ok = True
            for kf in kfs:
                if not isinstance(kf, dict) or not _is_finite_num(kf.get("at")):
                    motion_errors.append(f"{bid}: motions[{m_idx}] keyframe sem 'at' finito")
                    kf_ok = False
                    break
                at_v = float(kf["at"])
                if at_v < 0.0 or at_v > 1.0 or at_v <= prev_at:
                    motion_errors.append(f"{bid}: motions[{m_idx}] keyframes[].at deve ser estritamente crescente em [0,1]")
                    kf_ok = False
                    break
                prev_at = at_v
                if "pos_offset" in kf and kf["pos_offset"] is not None:
                    if not _is_vec3(kf["pos_offset"]):
                        motion_errors.append(f"{bid}: motions[{m_idx}] pos_offset inválido")
                        kf_ok = False
                        break
                    used_channels.add("pos")
                if "rot_deg" in kf and kf["rot_deg"] is not None:
                    if not _is_vec3(kf["rot_deg"]):
                        motion_errors.append(f"{bid}: motions[{m_idx}] rot_deg inválido")
                        kf_ok = False
                        break
                    used_channels.add("rot")
                if "rot_y_deg" in kf and kf["rot_y_deg"] is not None:
                    if not _is_finite_num(kf["rot_y_deg"]):
                        motion_errors.append(f"{bid}: motions[{m_idx}] rot_y_deg inválido")
                        kf_ok = False
                        break
                    used_channels.add("rot")
                if "scale" in kf and kf["scale"] is not None:
                    sv = kf["scale"]
                    if isinstance(sv, list):
                        if not _is_vec3(sv) or any(float(x) <= 0.0 for x in sv):
                            motion_errors.append(f"{bid}: motions[{m_idx}] scale vec3 deve ser > 0")
                            kf_ok = False
                            break
                    elif not _is_finite_num(sv) or float(sv) <= 0.0:
                        motion_errors.append(f"{bid}: motions[{m_idx}] scale deve ser > 0")
                        kf_ok = False
                        break
                    used_channels.add("scale")
                if "opacity" in kf and kf["opacity"] is not None:
                    ov = kf["opacity"]
                    if not _is_finite_num(ov) or not (0.0 <= float(ov) <= 1.0):
                        motion_errors.append(f"{bid}: motions[{m_idx}] opacity fora de [0, 1]")
                        kf_ok = False
                        break
                    used_channels.add("opacity")
            if not kf_ok:
                continue
            if "rot" in used_channels and pid in all_part_billboard:
                motion_warns.append(f"{bid}: rotação em {pid!r} com billboard será sobrescrita pelo lookAt")
            t0 = float(m.get("delay_sec") or 0.0)
            t1 = t0 + float(m_dur)
            for ch in used_channels:
                spans = channel_spans.setdefault((pid, ch), [])
                for o0, o1 in spans:
                    if t0 < o1 and o0 < t1:
                        motion_errors.append(f"{bid}: conflito de canal {ch!r} em {pid!r} entre motions sobrepostas")
                        break
                spans.append((t0, t1))
        hidden_m.update(hide_this_beat)
    if motion_errors:
        add_check("motions_valid", False, "; ".join(motion_errors[:5]))
    elif motion_warns:
        msg = "; ".join(motion_warns[:5])
        warnings.extend(motion_warns)
        add_check("motions_valid", not strict, msg if strict else f"[AVISO] {msg}")
    else:
        add_check("motions_valid", True, "todas as trilhas de motion são válidas.")

    # 13d) Item 4: character_valid
    char_errors: list[str] = []
    born_c: set[str] = set()
    for idx, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        bid = str(b.get("id") or f"beat_{idx + 1}")
        bdur = float(b.get("duration_sec") or 0.0)
        for p in b.get("parts_add") or []:
            if isinstance(p, dict) and str(p.get("id") or "").strip():
                born_c.add(str(p["id"]).strip())
        bc = b.get("character")
        if bc is None:
            continue
        if not isinstance(bc, dict):
            char_errors.append(f"{bid}: beat.character deve ser objeto")
            continue
        gest = bc.get("gesture")
        if gest is not None and str(gest) not in VALID_GESTURES:
            char_errors.append(f"{bid}: gesture inválido ({gest!r})")
        tgt = bc.get("target_part")
        if tgt is not None and str(tgt).strip() and str(tgt).strip() not in born_c:
            char_errors.append(f"{bid}: character.target_part {tgt!r} não existe até este beat")
        cpos = bc.get("pos")
        if cpos is not None:
            if not _is_vec3(cpos) or any(abs(float(x)) > MAX_SCENE_COORD for x in cpos):
                char_errors.append(f"{bid}: character.pos inválido ou fora de [-{MAX_SCENE_COORD:.0f}, {MAX_SCENE_COORD:.0f}]")
        md = bc.get("move_duration_sec")
        if md is not None and (not _is_finite_num(md) or float(md) <= 0.0 or (bdur > 0 and float(md) > bdur + 0.05)):
            char_errors.append(f"{bid}: character.move_duration_sec fora da janela do beat")
    if char_errors:
        add_check("character_valid", False, "; ".join(char_errors[:5]))
    else:
        add_check("character_valid", True, "ações de personagem válidas.")

    # 13e) Item 5: flow_valid & particles_valid (teto global de partículas)
    beat_idx_map = {str(b.get("id") or ""): i for i, b in enumerate(beats) if isinstance(b, dict)}
    flow_errors: list[str] = []
    part_errors: list[str] = []
    total_particle_budget = 0
    for idx, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        bid = str(b.get("id") or f"beat_{idx + 1}")
        for p in b.get("parts_add") or []:
            if not isinstance(p, dict):
                continue
            pid = str(p.get("id") or "?")
            ptype = str(p.get("type") or "").strip()
            params = p.get("params") if isinstance(p.get("params"), dict) else {}
            if ptype == "pipe_run" and isinstance(params.get("flow"), dict):
                fl = params["flow"]
                spd = fl.get("speed", 1.5)
                psize = fl.get("particle_size", 0.09)
                sp = fl.get("spacing", 0.55)
                direc = fl.get("direction", 1)
                if not _is_finite_num(spd) or float(spd) <= 0.0:
                    flow_errors.append(f"{bid}:{pid} flow.speed deve ser > 0")
                if not _is_finite_num(psize) or float(psize) <= 0.0:
                    flow_errors.append(f"{bid}:{pid} flow.particle_size deve ser > 0")
                if not _is_finite_num(sp) or float(sp) <= 0.0:
                    flow_errors.append(f"{bid}:{pid} flow.spacing deve ser > 0")
                if direc not in (1, -1):
                    flow_errors.append(f"{bid}:{pid} flow.direction deve ser 1 ou -1")
                if fl.get("color") is not None and not HEX_COLOR_RE.match(str(fl["color"])):
                    flow_errors.append(f"{bid}:{pid} flow.color hex inválido ({fl['color']!r})")
                en_b = fl.get("enabled_from_beat")
                if en_b is not None:
                    en_s = str(en_b).strip()
                    if en_s not in beat_idx_map:
                        flow_errors.append(f"{bid}:{pid} flow.enabled_from_beat {en_s!r} inexistente")
                    elif beat_idx_map[en_s] < idx:
                        flow_errors.append(f"{bid}:{pid} flow.enabled_from_beat {en_s!r} anterior ao nascimento da peça")
                pts = params.get("points") if isinstance(params.get("points"), list) else []
                est_len = 0.0
                for k in range(max(0, len(pts) - 1)):
                    if _is_vec3(pts[k]) and _is_vec3(pts[k + 1]):
                        est_len += _vec_dist(pts[k], pts[k + 1])
                if _is_finite_num(sp) and float(sp) > 0:
                    total_particle_budget += max(1, min(128, int(math.ceil(est_len / float(sp)))))
            elif ptype == "particles":
                rate = params.get("rate", 12)
                life = params.get("life_sec", 1.5)
                if not _is_finite_num(rate) or float(rate) <= 0.0 or float(rate) > 120.0:
                    part_errors.append(f"{bid}:{pid} particles.rate fora de (0, 120]")
                if not _is_finite_num(life) or float(life) <= 0.0 or float(life) > 15.0:
                    part_errors.append(f"{bid}:{pid} particles.life_sec fora de (0, 15]")
                if params.get("velocity") is not None and not _is_vec3(params["velocity"]):
                    part_errors.append(f"{bid}:{pid} particles.velocity inválido")
                if params.get("seed") is not None and (not isinstance(params["seed"], int) or isinstance(params["seed"], bool)):
                    part_errors.append(f"{bid}:{pid} particles.seed deve ser inteiro")
                if params.get("color") is not None and not HEX_COLOR_RE.match(str(params["color"])):
                    part_errors.append(f"{bid}:{pid} particles.color hex inválido ({params['color']!r})")
                if _is_finite_num(rate) and _is_finite_num(life):
                    total_particle_budget += max(1, int(math.ceil(float(rate) * float(life))))
    if total_particle_budget > MAX_PARTICLE_BUDGET:
        part_errors.append(f"orçamento total de partículas ({total_particle_budget}) excede teto ({MAX_PARTICLE_BUDGET})")
    add_check("flow_valid", not flow_errors, "; ".join(flow_errors[:5]) if flow_errors else "fluxos pipe_run válidos.")
    add_check("particles_valid", not part_errors, "; ".join(part_errors[:5]) if part_errors else f"partículas válidas (budget={total_particle_budget}/{MAX_PARTICLE_BUDGET}).")

    # 13f) Item 7: transition_valid & sfx_events_valid
    tr_errors: list[str] = []
    sfx_ev_errors: list[str] = []
    born_s: set[str] = set()
    for idx, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        bid = str(b.get("id") or f"beat_{idx + 1}")
        bdur = float(b.get("duration_sec") or 0.0)
        for p in b.get("parts_add") or []:
            if isinstance(p, dict) and str(p.get("id") or "").strip():
                born_s.add(str(p["id"]).strip())
        tr = b.get("transition")
        if tr is not None:
            if not isinstance(tr, dict):
                tr_errors.append(f"{bid}: transition deve ser objeto")
            else:
                ttype = str(tr.get("type") or "none")
                if ttype not in VALID_TRANSITIONS:
                    tr_errors.append(f"{bid}: transition.type inválido ({ttype!r})")
                if idx == 0 and ttype == "dip":
                    tr_errors.append(f"{bid}: transition 'dip' proibida no beat 0")
                tdur = tr.get("duration_sec")
                if tdur is not None and (not _is_finite_num(tdur) or float(tdur) <= 0.0 or (bdur > 0 and float(tdur) > bdur)):
                    tr_errors.append(f"{bid}: transition.duration_sec fora da janela do beat")
        for e_idx, ev in enumerate(b.get("sfx_events") or []):
            if not isinstance(ev, dict):
                sfx_ev_errors.append(f"{bid}: sfx_events[{e_idx}] deve ser objeto")
                continue
            cue = str(ev.get("cue") or "").strip()
            if cue not in VALID_SFX_CUES:
                sfx_ev_errors.append(f"{bid}: sfx_events[{e_idx}] cue inválida ({cue!r})")
            at_val = str(ev.get("at") or "trigger").strip()
            if at_val.startswith("part:"):
                ref_id = at_val[5:].strip()
                if ref_id not in born_s:
                    sfx_ev_errors.append(f"{bid}: sfx_events[{e_idx}] part {ref_id!r} não existe até este beat")
            elif at_val not in ("trigger", "beat_start"):
                sfx_ev_errors.append(f"{bid}: sfx_events[{e_idx}] 'at' inválido ({at_val!r})")
            gdb = ev.get("gain_db")
            if gdb is not None and (not _is_finite_num(gdb) or not (-40.0 <= float(gdb) <= -3.0)):
                sfx_ev_errors.append(f"{bid}: sfx_events[{e_idx}] gain_db fora de [-40, -3]")
    add_check("transition_valid", not tr_errors, "; ".join(tr_errors[:5]) if tr_errors else "transições válidas.")
    add_check("sfx_events_valid", not sfx_ev_errors, "; ".join(sfx_ev_errors[:5]) if sfx_ev_errors else "sfx_events válidos.")

    # 13g) Item 1: métricas de ritmo (beat_sem_evento, camera_parada, hook_sem_movimento)
    rhythm = compute_rhythm_report(sb)
    if rhythm["static_beats"]:
        msg = f"beat(s) > {RHYTHM_LONG_BEAT_SEC:.0f}s sem evento visual: {', '.join(rhythm['static_beats'])}"
        warnings.append(msg)
        add_check("beat_sem_evento", not strict, msg if strict else f"[AVISO] {msg}")
    else:
        add_check("beat_sem_evento", True, f"nenhum beat > {RHYTHM_LONG_BEAT_SEC:.0f}s parado (cobertura≈{rhythm['pct_time_with_event']}%).")
    if rhythm["static_cameras"]:
        msg = f"câmera quase fixa em beat(s) > {RHYTHM_LONG_BEAT_SEC:.0f}s: {', '.join(rhythm['static_cameras'])}"
        warnings.append(msg)
        add_check("camera_parada", not strict, msg if strict else f"[AVISO] {msg}")
    else:
        add_check("camera_parada", True, "deslocamento/variação de câmera adequados.")
    if not rhythm["hook_has_motion"]:
        msg = (
            f"beat 0 (hook) sem movimento real nos {RHYTHM_HOOK_WINDOW_SEC:.0f} primeiros segundos "
            "(exige camera.move, motions, anim, partículas, fluxo ou gesto/locomoção declarada != idle)"
        )
        warnings.append(msg)
        add_check("hook_sem_movimento", not strict, msg if strict else f"[AVISO] {msg}")
    else:
        add_check("hook_sem_movimento", True, f"beat 0 possui movimento nos {RHYTHM_HOOK_WINDOW_SEC:.0f} primeiros segundos.")
    if rhythm.get("below_min_coverage"):
        msg = (
            f"cobertura de eventos visuais baixa: {rhythm['pct_time_with_event']:.1f}% "
            f"(mínimo recomendado: {rhythm['min_coverage_pct']:.0f}%)"
        )
        warnings.append(msg)
        add_check("cobertura_minima", not strict, msg if strict else f"[AVISO] {msg}")
    else:
        add_check(
            "cobertura_minima",
            True,
            f"cobertura={rhythm['pct_time_with_event']:.1f}% (>= {rhythm['min_coverage_pct']:.0f}%).",
        )

    # 14) anim_delay_sec dentro da janela do beat (aviso; erro com --strict)
    delay_warns: list[str] = []
    for idx, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        bid = str(b.get("id") or f"beat_{idx + 1}")
        bdur = float(b.get("duration_sec") or 0.0)
        for p in b.get("parts_add") or []:
            if not isinstance(p, dict):
                continue
            delay = p.get("anim_delay_sec")
            if delay is None:
                continue
            if not _is_finite_num(delay) or float(delay) < 0.0:
                delay_warns.append(f"{bid}:{p.get('id', '?')} anim_delay_sec inválido ({delay!r})")
                continue
            d_val = float(delay)
            a_dur = float(p.get("anim_duration_sec") or 0.55)
            if bdur > 0 and d_val >= bdur:
                delay_warns.append(
                    f"{bid}:{p.get('id', '?')} anim_delay_sec={d_val:.2f}s >= duração do beat ({bdur:.2f}s)"
                )
            elif bdur > 0 and d_val + a_dur > bdur:
                delay_warns.append(
                    f"{bid}:{p.get('id', '?')} anim_delay_sec+anim_duration_sec ({d_val + a_dur:.2f}s) excede beat ({bdur:.2f}s)"
                )
    if delay_warns:
        msg = "; ".join(delay_warns[:5])
        warnings.extend(delay_warns)
        if strict:
            add_check("anim_delay_in_beat", False, msg)
        else:
            add_check("anim_delay_in_beat", True, f"[AVISO] {msg}")

    # 15) aviso opcional: trigger_word não encontrado na narração do próprio beat
    if words is not None:
        from render_build3d import normalize_token  # import tardio evita ciclo

        word_norm_set = {normalize_token(str(w.get("text", ""))) for w in words if isinstance(w, dict)}
        missing_triggers: list[str] = []
        for idx, b in enumerate(beats):
            if not isinstance(b, dict):
                continue
            tw = str(b.get("trigger_word") or "").strip()
            if not tw:
                continue
            tw_norm = normalize_token(tw)
            if tw_norm and tw_norm not in word_norm_set:
                missing_triggers.append(f"{b.get('id', f'beat_{idx + 1}')}:{tw!r}")
        if missing_triggers:
            msg = f"trigger_word não encontrado em palavras.json (usará fallback de início do beat): {', '.join(missing_triggers)}"
            if strict:
                add_check("trigger_words_present", False, msg)
            else:
                warnings.append(msg)
                add_check("trigger_words_present", True, f"[AVISO] {msg}")

    return checks, warnings


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Valida build3d_storyboard.json antes do render (custo zero).")
    parser.add_argument("storyboard", help="Caminho para build3d_storyboard.json.")
    parser.add_argument("--template", default=None, help="Template HTML opcional para validar ausência de CDNs.")
    parser.add_argument("--words", default=None, help="palavras.json opcional para conferir trigger_word.")
    parser.add_argument("--allow-short", action="store_true", help="Permite duração < 60s (spike Fase 0 / testes).")
    parser.add_argument("--min-duration", type=float, default=60.0)
    parser.add_argument("--max-duration", type=float, default=150.0)
    parser.add_argument("--strict", action="store_true", help="Transforma avisos em reprovação.")
    args = parser.parse_args()

    sb_path = Path(args.storyboard).resolve()
    sb = load_json(sb_path)
    tpl_html = Path(args.template).resolve().read_text(encoding="utf-8") if args.template else None
    words_list: list[dict[str, Any]] | None = None
    if args.words:
        wdata = load_json(Path(args.words).resolve())
        words_list = list(wdata.get("words", wdata if isinstance(wdata, list) else []))

    checks, warnings = check_build3d_storyboard(
        sb,
        template_html=tpl_html,
        storyboard_dir=sb_path.parent,
        words=words_list,
        allow_short=args.allow_short,
        min_duration_sec=args.min_duration,
        max_duration_sec=args.max_duration,
        strict=args.strict,
    )
    passed = all(c["passed"] for c in checks)
    print(
        json.dumps(
            {
                "passed": passed,
                "allow_short": bool(args.allow_short),
                "strict": bool(args.strict),
                "checks": checks,
                "warnings": warnings,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if not passed:
        failed = [c["check"] for c in checks if not c["passed"]]
        print(f"[ERRO] build3d_guard reprovou: {', '.join(failed)}", file=sys.stderr)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
