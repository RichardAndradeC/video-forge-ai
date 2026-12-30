#!/usr/bin/env python3
"""Gerador de legendas ASS estilo karaokê (9:16 e 16:9) para queima nativa via FFmpeg.

Aceita `palavras.json` (edge-tts / faster-whisper) ou `.srt`, mantendo blocos
de até 2 linhas dentro das zonas seguras (`9:16`: margem inferior >= 320px).
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

from common import build_ass_filter, configure_utf8, find_ffmpeg, load_json, run_cmd
from viral_preset import KINETIC_POP_ASS_TAG, resolve_viral_preset, select_power_word_index


def format_ass_time(seconds: float) -> str:
    """Formata segundos em H:MM:SS.cc com carry exato de centésimos -> segundos -> minutos -> horas."""
    total_cs = int(round(max(0.0, seconds) * 100))
    h, rem = divmod(total_cs, 360_000)
    m, rem = divmod(rem, 6_000)
    s, cs = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def hex_to_ass_bgr(hex_color: str, alpha: str = "00") -> str:
    clean = hex_color.strip().lstrip("#")
    if len(clean) != 6:
        clean = "E5D64B"
    r, g, b = clean[0:2], clean[2:4], clean[4:6]
    return f"&H{alpha}{b}{g}{r}".upper()


def parse_srt(raw: str) -> list[dict[str, Any]]:
    """Converte SRT simples em eventos de palavra estimados linearmente."""
    words: list[dict[str, Any]] = []
    blocks = re.split(r"\r?\n\r?\n", raw.strip())
    time_re = re.compile(r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})")

    def _to_sec(h: str, m: str, s: str, ms: str) -> float:
        return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0

    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        t_idx = next((i for i, ln in enumerate(lines) if time_re.search(ln)), None)
        if t_idx is None:
            continue
        m = time_re.search(lines[t_idx])
        assert m is not None
        start = _to_sec(*m.groups()[:4])
        end = _to_sec(*m.groups()[4:])
        text = " ".join(lines[t_idx + 1 :]).strip()
        tokens = text.split()
        if not tokens:
            continue
        step = max(0.05, (end - start) / len(tokens))
        for i, tok in enumerate(tokens):
            w_start = start + i * step
            words.append({"text": tok, "start": round(w_start, 3), "end": round(w_start + step, 3)})
    return words


def sanitize_words(words: list[dict[str, Any]], *, min_word_dur: float = 0.05) -> list[dict[str, Any]]:
    """Ordena palavras e elimina timestamps negativos ou sobrepostos (comuns no Whisper)."""
    cleaned: list[dict[str, Any]] = []
    for raw in words:
        text = str(raw.get("text", "")).replace("{", "").replace("}", "").strip()
        if not text:
            continue
        start = max(0.0, float(raw.get("start", 0.0)))
        end = max(start + min_word_dur, float(raw.get("end", start + min_word_dur)))
        cleaned.append({"text": text, "start": round(start, 3), "end": round(end, 3)})
    cleaned.sort(key=lambda w: (w["start"], w["end"]))

    for idx in range(1, len(cleaned)):
        prev = cleaned[idx - 1]
        curr = cleaned[idx]
        if curr["start"] < prev["end"]:
            # Primeiro tenta encurtar a palavra anterior até o início da próxima
            if curr["start"] - prev["start"] >= min_word_dur:
                prev["end"] = round(curr["start"], 3)
            else:
                prev["end"] = round(prev["start"] + min_word_dur, 3)
                curr["start"] = prev["end"]
                curr["end"] = round(max(curr["end"], curr["start"] + min_word_dur), 3)
    return cleaned


def group_words_into_lines(
    words: list[dict[str, Any]],
    *,
    max_words_per_line: int = 4,
    max_duration_sec: float = 2.6,
    gap_break_sec: float = 0.45,
) -> list[list[dict[str, Any]]]:
    """Agrupa palavras respeitando pontuação, pausas internas e duração máxima do bloco."""
    if not words:
        return []
    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for word in words:
        if current:
            prev = current[-1]
            gap = float(word["start"]) - float(prev["end"])
            projected_dur = float(word["end"]) - float(current[0]["start"])
            prev_text = str(prev["text"]).rstrip()
            strong_break = bool(prev_text and prev_text[-1] in ".!?:;")
            soft_break = bool(prev_text and prev_text[-1] in "," and len(current) >= 2)
            if (
                len(current) >= max_words_per_line
                or gap >= gap_break_sec
                or projected_dur > max_duration_sec
                or strong_break
                or soft_break
            ):
                chunks.append(current)
                current = []
        current.append(word)
    if current:
        chunks.append(current)
    return chunks


def split_chunk_two_lines(chunk: list[dict[str, Any]], max_chars_per_line: int = 22) -> list[list[dict[str, Any]]]:
    """Divide um bloco em até 2 linhas equilibradas (via \\N) quando ultrapassa max_chars_per_line."""
    if len(chunk) < 2:
        return [chunk]
    joined = " ".join(str(w["text"]) for w in chunk)
    if len(joined) <= max_chars_per_line:
        return [chunk]
    best_split = 1
    best_diff = float("inf")
    for k in range(1, len(chunk)):
        left_len = len(" ".join(str(w["text"]) for w in chunk[:k]))
        right_len = len(" ".join(str(w["text"]) for w in chunk[k:]))
        diff = abs(left_len - right_len)
        if diff < best_diff:
            best_diff = diff
            best_split = k
    return [chunk[:best_split], chunk[best_split:]]


def build_ass_karaoke(
    words: list[dict[str, Any]],
    *,
    width: int = 1080,
    height: int = 1920,
    font_name: str = "Inter",
    font_size: int = 58,
    primary_hex: str = "#F4F0E8",
    highlight_hex: str = "#E5D64B",
    outline_hex: str = "#16181C",
    max_words_per_line: int = 4,
    max_chars_per_line: int | None = None,
    max_duration_sec: float = 2.6,
    gap_break_sec: float = 0.45,
    margin_v: int = 380,
    kinetic: bool = False,
    power_word_hex: str = "#FF6B6B",
    power_words: tuple[str, ...] | list[str] | set[str] | None = None,
) -> str:
    primary = hex_to_ass_bgr(primary_hex)
    secondary = hex_to_ass_bgr(highlight_hex)
    outline = hex_to_ass_bgr(outline_hex)
    power_bgr = hex_to_ass_bgr(power_word_hex)
    chars_limit = max_chars_per_line if max_chars_per_line is not None else (22 if height > width else 38)
    header = "\n".join(
        [
            "[Script Info]",
            "ScriptType: v4.00+",
            f"PlayResX: {width}",
            f"PlayResY: {height}",
            "ScaledBorderAndShadow: yes",
            "WrapStyle: 2",
            "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
            f"Style: Default,{font_name},{font_size},{primary},{secondary},{outline},&H80000000,-1,0,0,0,100,100,0,0,1,4,2,2,96,96,{margin_v},1",
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ]
    )
    sanitized = sanitize_words(words)
    chunks = group_words_into_lines(
        sanitized,
        max_words_per_line=max_words_per_line,
        max_duration_sec=max_duration_sec,
        gap_break_sec=gap_break_sec,
    )
    events: list[str] = []
    for idx, chunk in enumerate(chunks):
        start = float(chunk[0]["start"])
        raw_end = float(chunk[-1]["end"]) + 0.12
        if idx + 1 < len(chunks):
            next_start = float(chunks[idx + 1][0]["start"])
            end = max(start + 0.05, min(raw_end, next_start - 0.01))
        else:
            end = max(start + 0.05, raw_end)

        wrapped_lines = split_chunk_two_lines(chunk, max_chars_per_line=chars_limit)
        pwr_idx = select_power_word_index([str(w["text"]) for w in chunk], power_words=power_words) if kinetic else None
        rendered_lines: list[str] = []
        prev_end = start
        global_idx = 0
        for line_words in wrapped_lines:
            karaoke_parts: list[str] = []
            for w in line_words:
                w_start = float(w["start"])
                w_end = float(w["end"])
                if global_idx > 0:
                    gap_cs = int(round(max(0.0, w_start - prev_end) * 100))
                    if gap_cs >= 5:
                        karaoke_parts.append(f"{{\\k{gap_cs}}}")
                dur_cs = max(5, int(round((w_end - w_start) * 100)))
                safe_txt = str(w["text"]).replace("{", "").replace("}", "")
                if kinetic and pwr_idx is not None and global_idx == pwr_idx:
                    karaoke_parts.append(
                        f"{{\\1c{power_bgr}&\\2c{power_bgr}&}}{{\\kf{dur_cs}}}{safe_txt}{{\\1c{primary}&\\2c{secondary}&}}"
                    )
                else:
                    karaoke_parts.append(f"{{\\kf{dur_cs}}}{safe_txt}")
                prev_end = w_end
                global_idx += 1
            rendered_lines.append(" ".join(karaoke_parts))
        line_text = r"\N".join(rendered_lines)
        if kinetic:
            line_text = f"{KINETIC_POP_ASS_TAG}{line_text}"
        events.append(f"Dialogue: 0,{format_ass_time(start)},{format_ass_time(end)},Default,,0,0,0,,{line_text}")
    return header + "\n" + "\n".join(events) + "\n"


def assert_can_burn_captions(video_path: Path, *, force: bool = False) -> None:
    """Aborta se `<video>.render.json` já marca `captions_burned: true` (salvo `force=True`)."""
    from common import read_render_manifest

    manifest = read_render_manifest(video_path)
    if manifest and manifest.get("captions_burned") is True and not force:
        preset_name = manifest.get("viral_preset", "desconhecido")
        raise RuntimeError(
            f"Este vídeo já tem legenda queimada pelo render (preset {preset_name}); "
            "queimar de novo duplica a legenda — use --force para ignorar."
        )


def burn_ass_into_video(
    video_path: Path,
    ass_path: Path,
    out_mp4: Path,
    *,
    fonts_dir: Path | None = None,
    force: bool = False,
    viral_preset: str = "off",
    caption_style: str = "karaoke",
    words: str | None = None,
) -> None:
    from common import write_render_manifest

    assert_can_burn_captions(video_path, force=force)

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg não encontrado.")
    vf = build_ass_filter(ass_path, fonts_dir=fonts_dir)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    run_cmd(
        [
            ffmpeg,
            "-y",
            "-i",
            str(video_path),
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-profile:v",
            "high",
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
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(out_mp4),
        ],
        check=True,
    )
    write_render_manifest(
        out_mp4,
        viral_preset=viral_preset,
        captions_burned=True,
        caption_style=caption_style,
        words=words,
        source="ass_captions",
    )


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Gera legendas ASS karaokê e opcionalmente queima no MP4.")
    parser.add_argument("input", help="palavras.json ou arquivo .srt.")
    parser.add_argument("--out-ass", required=True, help="Caminho do arquivo .ass de saída.")
    parser.add_argument("--format", choices=["9:16", "16:9"], default="9:16")
    parser.add_argument("--highlight", default=None)
    parser.add_argument("--viral-preset", choices=["off", "retencao_dinamica", "ritmo_narracao"], default="off")
    parser.add_argument("--flow", choices=["generic", "doc", "comic", "minidrama", "podcast"], default="generic")
    parser.add_argument("--kinetic", action="store_true", help="Ativa pop de bloco e destaque pontual de power word.")
    parser.add_argument("--power-hex", default=None, help="Cor hex da power word (ex.: #FF6B6B ou #7CFC9A).")
    parser.add_argument("--burn-video", default=None, help="MP4 opcional para queimar a legenda.")
    parser.add_argument("--out-video", default=None, help="MP4 de saída com legenda queimada.")
    parser.add_argument("--force", action="store_true", help="Ignora trava de legenda já queimada no manifesto .render.json.")
    args = parser.parse_args()

    if args.burn_video and args.out_video:
        try:
            assert_can_burn_captions(Path(args.burn_video).resolve(), force=args.force)
        except RuntimeError as exc:
            print(f"[ERRO] {exc}", file=sys.stderr)
            return 1

    inp = Path(args.input).resolve()
    if inp.suffix.lower() == ".json":
        data = load_json(inp)
        words = data.get("words", data if isinstance(data, list) else [])
    else:
        words = parse_srt(inp.read_text(encoding="utf-8"))

    preset_cfg = resolve_viral_preset(args.viral_preset, flow=args.flow)
    is_kinetic = bool(args.kinetic or preset_cfg["kinetic_captions"])
    primary_hex = preset_cfg["primary_hex"] if args.viral_preset != "off" else "#F4F0E8"
    highlight_hex = args.highlight or preset_cfg["highlight_hex"]
    outline_hex = preset_cfg["outline_hex"] if args.viral_preset != "off" else "#16181C"
    power_hex = args.power_hex or preset_cfg["power_word_hex"]

    w, h, mv = (1080, 1920, 380) if args.format == "9:16" else (1920, 1080, 110)
    ass_text = build_ass_karaoke(
        words,
        width=w,
        height=h,
        primary_hex=primary_hex,
        highlight_hex=highlight_hex,
        outline_hex=outline_hex,
        margin_v=mv,
        kinetic=is_kinetic,
        power_word_hex=power_hex,
    )
    ass_path = Path(args.out_ass).resolve()
    ass_path.parent.mkdir(parents=True, exist_ok=True)
    ass_path.write_text(ass_text, encoding="utf-8")
    print(f"[OK] Legenda ASS salva: {ass_path} ({len(words)} palavras, kinetic={is_kinetic}).")

    if args.burn_video and args.out_video:
        burn_ass_into_video(
            Path(args.burn_video).resolve(),
            ass_path,
            Path(args.out_video).resolve(),
            force=args.force,
            viral_preset=args.viral_preset,
            caption_style="kinetic_karaoke" if is_kinetic else "karaoke",
            words=str(inp) if inp.suffix.lower() == ".json" else None,
        )
        print(f"[OK] Legenda queimada em: {args.out_video}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

