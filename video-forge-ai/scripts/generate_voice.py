#!/usr/bin/env python3
"""Gera narração (edge-tts) + WAV 48 kHz + timestamps por palavra (palavras.json)."""

from __future__ import annotations

import argparse
import asyncio
import re
from pathlib import Path

from common import configure_utf8, find_ffmpeg, run_cmd, save_json


def extract_narration_text(raw: str) -> str:
    """Extrai o texto narrado de um .txt ou .md (seção '## Narração' quando existir)."""
    match = re.search(r"##\s+Narração\s*\n(.*?)(\n##\s+|\Z)", raw, flags=re.S | re.I)
    text = match.group(1) if match else raw
    lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith(("#", ">", "-", "*", "|"))
    ]
    return " ".join(lines).strip()


async def synthesize_edge_tts(
    text: str,
    mp3_path: Path,
    *,
    voice: str,
    rate: str,
    pitch: str,
) -> list[dict[str, float | str]]:
    import edge_tts  # type: ignore

    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch, boundary="WordBoundary")
    words: list[dict[str, float | str]] = []
    mp3_path.parent.mkdir(parents=True, exist_ok=True)
    with mp3_path.open("wb") as audio_file:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio_file.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                start_sec = chunk["offset"] / 10_000_000.0
                dur_sec = chunk["duration"] / 10_000_000.0
                words.append(
                    {
                        "text": chunk["text"],
                        "start": round(start_sec, 4),
                        "end": round(start_sec + dur_sec, 4),
                        "duration": round(dur_sec, 4),
                    }
                )
    return words


def convert_to_wav48k(mp3_path: Path, wav_path: Path) -> None:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg não encontrado. Instale FFmpeg ou imageio-ffmpeg.")
    run_cmd(
        [
            ffmpeg,
            "-y",
            "-i",
            str(mp3_path),
            "-ar",
            "48000",
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(wav_path),
        ],
        check=True,
    )


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Gera voz edge-tts + palavras.json (Áudio primeiro).")
    parser.add_argument("--script", required=True, help="Arquivo .md ou .txt com o roteiro.")
    parser.add_argument("--out", default="work/audio", help="Diretório de saída.")
    parser.add_argument("--voice", default="pt-BR-AntonioNeural", help="Voz edge-tts (ex.: pt-BR-AntonioNeural, pt-BR-FranciscaNeural).")
    parser.add_argument("--rate", default="+6%", help="Velocidade da fala (ex.: +6%%).")
    parser.add_argument("--pitch", default="-2Hz", help="Tom da voz (ex.: -2Hz).")
    args = parser.parse_args()

    script_path = Path(args.script).resolve()
    raw = script_path.read_text(encoding="utf-8")
    text = extract_narration_text(raw)
    if not text:
        raise ValueError("Nenhum texto narrado encontrado no arquivo de roteiro.")

    token_count = len(text.split())
    out_dir = Path(args.out).resolve()
    mp3_path = out_dir / "voz.mp3"
    wav_path = out_dir / "voz.wav"

    words = asyncio.run(
        synthesize_edge_tts(text, mp3_path, voice=args.voice, rate=args.rate, pitch=args.pitch)
    )
    convert_to_wav48k(mp3_path, wav_path)

    payload = {
        "voice": args.voice,
        "rate": args.rate,
        "pitch": args.pitch,
        "word_tokens": token_count,
        "word_boundary_events": len(words),
        "text": text,
        "words": words,
    }
    save_json(out_dir / "palavras.json", payload)
    print(f"[OK] Narração gerada: {wav_path} ({token_count} tokens, {len(words)} eventos WordBoundary).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
