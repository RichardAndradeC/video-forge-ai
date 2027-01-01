#!/usr/bin/env python3
"""Utilitários multiplataforma (Windows/macOS/Linux) para o video-forge-ai."""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMAS_DIR = REPO_ROOT / "schemas"
FONTS_DIR = REPO_ROOT / "assets" / "fonts"
MIN_LOUDNORM_SEC = 3.5


def load_project_env(env_path: Path | None = None, *, override: bool = False) -> list[Path]:
    """Carrega `.env` (via python-dotenv ou parser stdlib) sem sobrescrever variáveis já definidas."""
    if env_path is not None:
        candidates = [env_path]
    else:
        seen: set[Path] = set()
        candidates = []
        for cand in (REPO_ROOT / ".env", Path.cwd() / ".env"):
            resolved = cand.resolve()
            if resolved not in seen:
                seen.add(resolved)
                candidates.append(resolved)

    loaded: list[Path] = []
    for path in candidates:
        if not path.is_file():
            continue
        try:
            from dotenv import load_dotenv  # type: ignore

            load_dotenv(dotenv_path=path, override=override)
            loaded.append(path)
            continue
        except ImportError:
            pass
        for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            if "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if not key:
                continue
            if len(val) >= 2 and val[0] == val[-1] and val[0] in {"'", '"'}:
                val = val[1:-1]
            if override or key not in os.environ:
                os.environ[key] = val
        loaded.append(path)
    return loaded


def configure_utf8() -> None:
    """Garante saída UTF-8 no Windows e carrega `.env` automaticamente se existir."""
    os.environ.setdefault("PYTHONUTF8", "1")
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    load_project_env()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def detect_os() -> str:
    """Retorna 'windows', 'mac' ou 'linux'."""
    system = platform.system().lower()
    if system.startswith("win"):
        return "windows"
    if system == "darwin":
        return "mac"
    return "linux"


def find_ffmpeg() -> str | None:
    """Localiza ffmpeg no PATH ou via imageio-ffmpeg (fallback grátis)."""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg  # type: ignore

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def find_ffprobe() -> str | None:
    """Localiza ffprobe no PATH."""
    return shutil.which("ffprobe")


def run_cmd(
    args: list[str],
    *,
    check: bool = True,
    capture: bool = True,
    env: dict[str, str] | None = None,
    timeout: int | None = None,
) -> subprocess.CompletedProcess[str]:
    """Executa comando externo com UTF-8 seguro e sem shell=True."""
    merged_env = os.environ.copy()
    merged_env.setdefault("PYTHONUTF8", "1")
    merged_env.setdefault("PYTHONIOENCODING", "utf-8")
    if env:
        merged_env.update(env)
    return subprocess.run(
        args,
        check=check,
        capture_output=capture,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=merged_env,
        timeout=timeout,
    )


def classify_aspect_ratio(width: int, height: int) -> str:
    """Classifica a proporção de quadro em rótulos padrão."""
    if width <= 0 or height <= 0:
        return "custom"
    ratio = width / height
    presets = {
        "9:16": 9 / 16,
        "16:9": 16 / 9,
        "1:1": 1.0,
        "4:5": 4 / 5,
        "4:3": 4 / 3,
    }
    best_label = "custom"
    best_diff = 0.08
    for label, target in presets.items():
        diff = abs(ratio - target)
        if diff < best_diff:
            best_diff = diff
            best_label = label
    return best_label


def probe_media(path: Path) -> dict[str, Any]:
    """Extrai metadados de vídeo/áudio via ffprobe (ou fallback via ffmpeg -i)."""
    ffprobe = find_ffprobe()
    if ffprobe:
        proc = run_cmd(
            [
                ffprobe,
                "-v",
                "error",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(path),
            ],
            check=True,
        )
        data = json.loads(proc.stdout)
        streams = data.get("streams", [])
        fmt = data.get("format", {})
        video = next((s for s in streams if s.get("codec_type") == "video"), None)
        audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
        width = int(video.get("width", 0)) if video else 0
        height = int(video.get("height", 0)) if video else 0
        fps = 0.0
        if video:
            rate = video.get("avg_frame_rate") or video.get("r_frame_rate") or "0/1"
            num, _, den = rate.partition("/")
            try:
                fps = float(num) / float(den or 1)
            except (ValueError, ZeroDivisionError):
                fps = 0.0
        return {
            "path": str(path),
            "duration_sec": round(float(fmt.get("duration") or 0.0), 3),
            "size_bytes": int(fmt.get("size") or path.stat().st_size),
            "width": width,
            "height": height,
            "fps": round(fps, 3),
            "aspect_ratio": classify_aspect_ratio(width, height),
            "video_codec": video.get("codec_name") if video else None,
            "pix_fmt": video.get("pix_fmt") if video else None,
            "color_space": video.get("color_space") if video else None,
            "color_range": video.get("color_range") if video else None,
            "has_audio": audio is not None,
            "audio_codec": audio.get("codec_name") if audio else None,
            "sample_rate": int(audio.get("sample_rate") or 0) if audio else 0,
            "channels": int(audio.get("channels") or 0) if audio else 0,
        }
    raise RuntimeError("ffprobe não encontrado no PATH. Instale FFmpeg completo.")


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def render_manifest_path(video_path: Path) -> Path:
    """Caminho padrão do manifesto sidecar: `<video.mp4>.render.json`."""
    return Path(f"{video_path}.render.json")


def read_render_manifest(video_path: Path) -> dict[str, Any] | None:
    """Lê `<video>.render.json` se existir e for um objeto JSON válido."""
    mp = render_manifest_path(video_path)
    if not mp.is_file():
        return None
    try:
        data = load_json(mp)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _read_voice_provenance(words_path: str | None) -> dict[str, str]:
    """Extrai `voice_engine` e `voice_id` de `palavras.json` se existir e for válido."""
    if not words_path:
        return {}
    wp = Path(words_path)
    if not wp.is_file():
        return {}
    try:
        data = load_json(wp)
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    prov: dict[str, str] = {}
    engine = str(data.get("engine") or "").strip()
    voice_id = str(data.get("voice") or "").strip()
    if engine:
        prov["voice_engine"] = engine
    if voice_id:
        prov["voice_id"] = voice_id
    return prov


def write_render_manifest(
    video_path: Path,
    *,
    viral_preset: str = "off",
    captions_burned: bool,
    caption_style: str | None = None,
    storyboard: str | None = None,
    words: str | None = None,
    source: str | None = None,
    extra: dict[str, Any] | None = None,
) -> Path:
    """Grava `<video>.render.json` com estado explícito de legenda queimada e timestamp UTC."""
    from datetime import datetime, timezone

    payload: dict[str, Any] = {
        "viral_preset": str(viral_preset or "off"),
        "captions_burned": bool(captions_burned),
        "caption_style": caption_style if captions_burned else None,
        "storyboard": storyboard,
        "words": words,
        "rendered_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
    }
    if source:
        payload["source"] = source
    payload.update(_read_voice_provenance(words))
    if extra:
        payload.update(extra)
    mp = render_manifest_path(video_path)
    save_json(mp, payload)
    return mp


def _validate_schema_fallback(value: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    """Validação estrutural recursiva mínima usada quando `jsonschema` não está instalado."""
    errors: list[str] = []
    expected_type = schema.get("type")
    if isinstance(expected_type, str):
        type_ok = (
            (expected_type == "object" and isinstance(value, dict))
            or (expected_type == "array" and isinstance(value, list))
            or (expected_type == "string" and isinstance(value, str))
            or (expected_type == "boolean" and isinstance(value, bool))
            or (expected_type == "integer" and isinstance(value, int) and not isinstance(value, bool))
            or (expected_type == "number" and isinstance(value, (int, float)) and not isinstance(value, bool))
            or (expected_type == "null" and value is None)
        )
        if not type_ok:
            return [f"{path}: esperado tipo '{expected_type}'."]
    elif isinstance(expected_type, list):
        if not any(not _validate_schema_fallback(value, {"type": t}, path) for t in expected_type):
            return [f"{path}: tipo não corresponde a {expected_type}."]

    if "const" in schema and value != schema["const"]:
        errors.append(f"{path}: esperado valor constante {schema['const']!r}.")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: valor {value!r} fora de enum {schema['enum']!r}.")

    if isinstance(value, dict):
        for field in schema.get("required", []):
            if field not in value:
                errors.append(f"{path}: campo obrigatório ausente: {field}")
        props = schema.get("properties", {})
        if isinstance(props, dict):
            for key, sub_schema in props.items():
                if key in value and isinstance(sub_schema, dict):
                    errors.extend(_validate_schema_fallback(value[key], sub_schema, f"{path}.{key}"))

    if isinstance(value, list):
        min_items = schema.get("minItems")
        if isinstance(min_items, int) and len(value) < min_items:
            errors.append(f"{path}: lista possui {len(value)} item(ns), mínimo exigido é {min_items}.")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for idx, item in enumerate(value):
                errors.extend(_validate_schema_fallback(item, item_schema, f"{path}[{idx}]"))

    if isinstance(value, str):
        max_len = schema.get("maxLength")
        if isinstance(max_len, int) and len(value) > max_len:
            errors.append(f"{path}: texto excede maxLength={max_len}.")

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        minimum = schema.get("minimum")
        maximum = schema.get("maximum")
        if isinstance(minimum, (int, float)) and value < minimum:
            errors.append(f"{path}: valor {value} menor que minimum={minimum}.")
        if isinstance(maximum, (int, float)) and value > maximum:
            errors.append(f"{path}: valor {value} maior que maximum={maximum}.")

    return errors


def validate_against_schema(data: Any, schema_filename: str) -> list[str]:
    """Valida dicionário contra um schema em `schemas/`. Retorna lista de erros."""
    schema_path = SCHEMAS_DIR / schema_filename
    schema = load_json(schema_path)
    try:
        import jsonschema  # type: ignore
    except ImportError:
        return _validate_schema_fallback(data, schema)

    validator = jsonschema.Draft202012Validator(schema)
    return [f"{list(e.path)}: {e.message}" for e in sorted(validator.iter_errors(data), key=str)]


def escape_ffmpeg_filter_path(path: Path) -> str:
    """Escapa caminho para uso seguro em filtros FFmpeg (`ass='...'`, `:fontsdir='...'`)."""
    return path.resolve().as_posix().replace(":", r"\:").replace("'", r"\'")


def build_ass_filter(ass_path: Path, *, fonts_dir: Path | None = None) -> str:
    """Constrói filtro `ass=...` apontando automaticamente para `assets/fonts` quando disponível."""
    esc_ass = escape_ffmpeg_filter_path(ass_path)
    fdir = fonts_dir if fonts_dir is not None else FONTS_DIR
    if fdir and fdir.exists():
        esc_fonts = escape_ffmpeg_filter_path(fdir)
        return f"ass='{esc_ass}':fontsdir='{esc_fonts}'"
    return f"ass='{esc_ass}'"


def parse_loudnorm_json(stderr: str) -> dict[str, Any] | None:
    """Extrai o bloco JSON emitido por `loudnorm=...:print_format=json` no stderr do FFmpeg."""
    matches = re.findall(r"\{\s*\"input_i\"\s*:.*?\}", stderr or "", flags=re.S)
    if not matches:
        return None
    try:
        data = json.loads(matches[-1])
        input_i = str(data.get("input_i", ""))
        if input_i in {"", "-inf", "inf", "nan"}:
            return None
        return data
    except Exception:
        return None


def _safe_media_duration(media_path: Path) -> float | None:
    if not media_path.exists():
        return None
    try:
        meta = probe_media(media_path)
        dur = float(meta.get("duration_sec") or 0.0)
        return dur if dur > 0 else None
    except Exception:
        return None


def measure_loudnorm_stats(
    media_path: Path,
    *,
    target_lufs: float = -14.0,
    true_peak: float = -1.0,
    lra: float = 9.0,
    start_sec: float | None = None,
    duration_sec: float | None = None,
    pad_to_sec: float | None = None,
) -> dict[str, Any] | None:
    """Executa a 1ª passada de `loudnorm` (com padding prévio se curto) para medir I, TP, LRA, thresh e offset reais."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return None
    cmd = [ffmpeg]
    if start_sec is not None:
        cmd.extend(["-ss", f"{start_sec:.3f}"])
    cmd.extend(["-i", str(media_path)])
    if duration_sec is not None:
        cmd.extend(["-t", f"{duration_sec:.3f}"])
    ln_measure = f"loudnorm=I={target_lufs}:TP={true_peak}:LRA={lra}:print_format=json"
    af = f"apad=whole_dur={pad_to_sec:.3f},{ln_measure}" if pad_to_sec and pad_to_sec > 0 else ln_measure
    cmd.extend(["-vn", "-af", af, "-f", "null", "-"])
    proc = run_cmd(cmd, check=False, timeout=300)
    return parse_loudnorm_json(proc.stderr or "")


def build_two_pass_loudnorm_filter(
    media_path: Path,
    *,
    target_lufs: float = -14.0,
    true_peak: float = -1.0,
    lra: float = 9.0,
    start_sec: float | None = None,
    duration_sec: float | None = None,
    pad_to_sec: float | None = None,
    trim_to_sec: float | None = None,
    fallback_stats: dict[str, Any] | None = None,
) -> str:
    """Retorna filtro `loudnorm` linear de 2ª passada seguro para clipes < 3s (pad antes, mede, normaliza, corta depois)."""
    effective_dur = duration_sec if duration_sec is not None else _safe_media_duration(media_path)
    cut_dur = trim_to_sec if trim_to_sec is not None else effective_dur

    eff_pad = pad_to_sec
    if eff_pad is None and effective_dur is not None:
        needs_pad = effective_dur < MIN_LOUDNORM_SEC or (cut_dur is not None and cut_dur > effective_dur)
        if needs_pad:
            eff_pad = max(MIN_LOUDNORM_SEC, float(cut_dur or 0.0), float(effective_dur))

    stats = fallback_stats
    if stats is None:
        stats = measure_loudnorm_stats(
            media_path,
            target_lufs=target_lufs,
            true_peak=true_peak,
            lra=lra,
            start_sec=start_sec,
            duration_sec=duration_sec,
            pad_to_sec=eff_pad,
        )

    base_ln = f"loudnorm=I={target_lufs}:TP={true_peak}:LRA={lra}"
    ln_filter = base_ln
    if stats:
        try:
            m_i = float(stats["input_i"])
            m_tp = float(stats["input_tp"])
            m_lra = float(stats["input_lra"])
            m_th = float(stats["input_thresh"])
            offset = float(stats.get("target_offset", 0.0))
            if not any(str(v).lower() in {"nan", "inf", "-inf"} for v in (m_i, m_tp, m_lra, m_th, offset)):
                ln_filter = (
                    f"{base_ln}"
                    f":measured_I={m_i:.2f}:measured_TP={m_tp:.2f}:measured_LRA={m_lra:.2f}"
                    f":measured_thresh={m_th:.2f}:offset={offset:.2f}:linear=true"
                )
        except (KeyError, ValueError, TypeError):
            ln_filter = base_ln

    if eff_pad and eff_pad > 0:
        chain = f"apad=whole_dur={eff_pad:.3f},{ln_filter}"
        if cut_dur is not None and cut_dur > 0:
            chain += f",atrim=0:{cut_dur:.3f},asetpts=PTS-STARTPTS"
        return chain
    return ln_filter

