#!/usr/bin/env python3
"""Gera narração + WAV 48 kHz + timestamps por palavra (`palavras.json`).

Motores suportados (`--engine`):
- `edge` (padrão): `edge-tts` online com `WordBoundary` real.
- `piper`: TTS neural local/offline (requer binário `piper` + modelo `.onnx`).
- `espeak`: contingência offline via `espeak-ng`/`espeak` (voz robótica, útil em sandbox).
- `auto`: tenta `edge` e, se falhar por SSL/rede/ausência, cai para `piper` ou `espeak`.

Também aceita `--audio-in` para importar uma narração externa (.wav/.mp3/.m4a)
e gerar `voz.wav` + `palavras.json` (via `faster-whisper` se instalado ou estimativa linear).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import importlib
import inspect
import os
import re
import shutil
import ssl
import subprocess
import sys
from pathlib import Path
from typing import Any, Iterator

from common import configure_utf8, find_ffmpeg, load_project_env, probe_media, run_cmd, save_json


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


def resolve_custom_ca_bundle() -> str | None:
    """Retorna bundle CA explícito do ambiente (`SSL_CERT_FILE` / `REQUESTS_CA_BUNDLE`)."""
    for env_key in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE"):
        val = os.environ.get(env_key)
        if val and Path(val).is_file():
            return val
    return None


def resolve_ca_bundle() -> str | None:
    """Localiza bundle CA confiável via ambiente ou `certifi` (sem desabilitar TLS)."""
    custom = resolve_custom_ca_bundle()
    if custom:
        return custom
    try:
        import certifi  # type: ignore

        where = certifi.where()
        if where and Path(where).is_file():
            return where
    except Exception:
        pass
    return None


def resolve_https_proxy() -> str | None:
    """Lê proxy HTTP(S) do ambiente (`HTTPS_PROXY`/`https_proxy`/`ALL_PROXY`/`all_proxy`)."""
    for env_key in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
        val = (os.environ.get(env_key) or "").strip()
        if val:
            return val
    return None


@contextlib.contextmanager
def _scoped_edge_ssl_ctx(edge_tts_mod: Any, ssl_ctx: ssl.SSLContext | None) -> Iterator[bool]:
    """Aplica `ssl_ctx` em `edge_tts.communicate.SSL_CTX` de forma escopada e restaura ao sair."""
    if ssl_ctx is None:
        yield False
        return
    comm_mod = getattr(edge_tts_mod, "communicate", None)
    if comm_mod is None:
        try:
            comm_mod = importlib.import_module("edge_tts.communicate")
        except Exception:
            comm_mod = None
    if comm_mod is None or not hasattr(comm_mod, "SSL_CTX"):
        yield False
        return
    orig_ctx = comm_mod.SSL_CTX
    comm_mod.SSL_CTX = ssl_ctx
    try:
        yield True
    finally:
        comm_mod.SSL_CTX = orig_ctx


def build_ssl_context(*, insecure_ssl: bool = False) -> ssl.SSLContext:
    """Cria contexto SSL seguro (padrão) ou não-verificado (somente com flag explícita)."""
    if insecure_ssl:
        print(
            "[AVISO] --insecure-ssl ativado: verificação de certificado TLS DESABILITADA "
            "para esta execução. Use apenas em depuração/sandbox.",
            file=sys.stderr,
        )
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx
    ca_bundle = resolve_ca_bundle()
    if ca_bundle:
        return ssl.create_default_context(cafile=ca_bundle)
    return ssl.create_default_context()


def classify_tts_error(exc: Exception) -> str:
    """Classifica erro do edge-tts em ssl, network, missing_dependency ou other."""
    if isinstance(exc, ImportError):
        return "missing_dependency"
    msg = f"{type(exc).__name__}: {exc}".lower()
    if "certificate" in msg or "ssl" in msg or "cert_verify_failed" in msg:
        return "ssl"
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError, ConnectionError)) or any(
        tok in msg
        for tok in (
            "timeout",
            "timed out",
            "dns",
            "nodename",
            "name or service",
            "connection",
            "network",
            "unreachable",
            "refused",
            "reset",
            "broken pipe",
            "eof",
            "proxy",
            "403",
            "429",
            "502",
            "503",
            "504",
        )
    ):
        return "network"
    return "other"


def estimate_word_timestamps(text: str, total_duration_sec: float) -> list[dict[str, float | str]]:
    """Distribui timestamps proporcionais ao tamanho das palavras quando não há WordBoundary."""
    tokens = text.split()
    if not tokens:
        return []
    dur = max(0.2, float(total_duration_sec))
    weights = [max(2, len(re.sub(r"[^\w]", "", tok)) or len(tok)) for tok in tokens]
    weight_sum = sum(weights) or len(tokens)
    cursor = 0.0
    words: list[dict[str, float | str]] = []
    for tok, w in zip(tokens, weights):
        w_dur = max(0.05, dur * (w / weight_sum))
        words.append(
            {
                "text": tok,
                "start": round(cursor, 4),
                "end": round(min(dur, cursor + w_dur), 4),
                "duration": round(w_dur, 4),
            }
        )
        cursor += w_dur
    if words:
        words[-1]["end"] = round(dur, 4)
        words[-1]["duration"] = round(max(0.05, dur - float(words[-1]["start"])), 4)
    return words


def try_transcribe_words_whisper(wav_path: Path) -> list[dict[str, float | str]] | None:
    """Tenta alinhar palavras com `faster-whisper` local quando disponível."""
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except ImportError:
        return None
    model = WhisperModel(os.environ.get("WHISPER_MODEL", "base"), device="cpu", compute_type="int8")
    segments, _ = model.transcribe(str(wav_path), language="pt", word_timestamps=True)
    words: list[dict[str, float | str]] = []
    for seg in segments:
        for w in getattr(seg, "words", None) or []:
            tok = str(getattr(w, "word", "")).strip()
            if not tok:
                continue
            start = float(getattr(w, "start", 0.0))
            end = max(start + 0.05, float(getattr(w, "end", start + 0.05)))
            entry: dict[str, float | str] = {
                "text": tok,
                "start": round(start, 4),
                "end": round(end, 4),
                "duration": round(end - start, 4),
            }
            prob = getattr(w, "probability", None)
            if isinstance(prob, (int, float)):
                entry["probability"] = round(max(0.0, min(1.0, float(prob))), 4)
            words.append(entry)
    return words or None


async def synthesize_edge_tts(
    text: str,
    mp3_path: Path,
    *,
    voice: str,
    rate: str,
    pitch: str,
    insecure_ssl: bool = False,
) -> list[dict[str, float | str]]:
    import edge_tts  # type: ignore

    custom_ca = resolve_custom_ca_bundle()
    if custom_ca and not insecure_ssl:
        os.environ.setdefault("SSL_CERT_FILE", custom_ca)

    init_kwargs: dict[str, Any] = {
        "text": text,
        "voice": voice,
        "rate": rate,
        "pitch": pitch,
        "boundary": "WordBoundary",
    }
    sig_params = inspect.signature(edge_tts.Communicate.__init__).parameters
    proxy_url = resolve_https_proxy()
    if proxy_url and "proxy" in sig_params:
        init_kwargs["proxy"] = proxy_url

    # Somente cria/aplica SSLContext customizado quando há CA explícita no ambiente ou --insecure-ssl
    override_ssl_ctx: ssl.SSLContext | None = None
    if insecure_ssl or custom_ca:
        override_ssl_ctx = build_ssl_context(insecure_ssl=insecure_ssl)

    with _scoped_edge_ssl_ctx(edge_tts, override_ssl_ctx) as patched_ctx:
        if patched_ctx or not insecure_ssl:
            return await _run_edge_stream(edge_tts, init_kwargs, mp3_path)

        # Fallback apenas para versões antigas do edge-tts sem SSL_CTX + --insecure-ssl explícito
        assert override_ssl_ctx is not None
        connector = None
        if "connector" in sig_params:
            try:
                import aiohttp  # type: ignore

                connector = aiohttp.TCPConnector(ssl=override_ssl_ctx)
                init_kwargs["connector"] = connector
            except ImportError:
                pass
            try:
                return await _run_edge_stream(edge_tts, init_kwargs, mp3_path)
            finally:
                if connector is not None:
                    await connector.close()

        import aiohttp  # type: ignore

        orig_session = aiohttp.ClientSession

        def _insecure_session(*args: Any, **kwargs: Any) -> Any:
            kwargs.setdefault("connector", aiohttp.TCPConnector(ssl=override_ssl_ctx))
            return orig_session(*args, **kwargs)

        aiohttp.ClientSession = _insecure_session  # type: ignore[assignment]
        try:
            return await _run_edge_stream(edge_tts, init_kwargs, mp3_path)
        finally:
            aiohttp.ClientSession = orig_session  # type: ignore[assignment]


async def synthesize_edge_tts_with_retry(
    text: str,
    mp3_path: Path,
    *,
    voice: str,
    rate: str,
    pitch: str,
    insecure_ssl: bool = False,
    retries: int = 3,
    retry_delay_sec: float = 2.0,
) -> list[dict[str, float | str]]:
    """Executa `synthesize_edge_tts` com retry exponencial apenas para falhas transitórias de rede/timeout."""
    max_attempts = max(1, int(retries))
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return await synthesize_edge_tts(
                text,
                mp3_path,
                voice=voice,
                rate=rate,
                pitch=pitch,
                insecure_ssl=insecure_ssl,
            )
        except Exception as exc:
            last_exc = exc
            mp3_path.unlink(missing_ok=True)
            if classify_tts_error(exc) != "network" or attempt >= max_attempts:
                raise
            wait_sec = max(0.0, float(retry_delay_sec)) * (2 ** (attempt - 1))
            print(
                f"[AVISO] Falha transitória no edge-tts (tentativa {attempt}/{max_attempts}): {exc}. "
                f"Tentando novamente em {wait_sec:.1f}s...",
                file=sys.stderr,
            )
            if wait_sec > 0:
                await asyncio.sleep(wait_sec)
    assert last_exc is not None
    raise last_exc


async def _run_edge_stream(
    edge_tts: Any,
    init_kwargs: dict[str, Any],
    mp3_path: Path,
) -> list[dict[str, float | str]]:
    communicate = edge_tts.Communicate(**init_kwargs)
    words: list[dict[str, float | str]] = []
    mp3_path.parent.mkdir(parents=True, exist_ok=True)
    wrote_audio = False
    try:
        with mp3_path.open("wb") as audio_file:
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    data = chunk["data"]
                    if data:
                        audio_file.write(data)
                        wrote_audio = True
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
    except Exception:
        mp3_path.unlink(missing_ok=True)
        raise
    if not wrote_audio or not mp3_path.exists() or mp3_path.stat().st_size == 0:
        mp3_path.unlink(missing_ok=True)
    return words


def synthesize_piper(text: str, wav_raw_path: Path, *, model_path: str | None = None) -> None:
    """Síntese neural local offline via Piper TTS (exige binário `piper` e modelo `.onnx`)."""
    piper_bin = shutil.which("piper")
    if not piper_bin:
        raise RuntimeError("Binário 'piper' não encontrado no PATH.")
    model = model_path or os.environ.get("PIPER_MODEL_PATH")
    if not model or not Path(model).is_file():
        raise RuntimeError("Modelo Piper (.onnx) não informado ou inexistente (--piper-model ou PIPER_MODEL_PATH).")
    wav_raw_path.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [piper_bin, "--model", str(model), "--output_file", str(wav_raw_path)],
        input=text,
        text=True,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    if proc.returncode != 0 or not wav_raw_path.exists():
        raise RuntimeError(f"Piper falhou (exit {proc.returncode}): {(proc.stderr or proc.stdout).strip()}")


def synthesize_espeak(text: str, wav_raw_path: Path, *, voice: str = "pt-br", speed_wpm: int = 165) -> str:
    """Síntese local de contingência via `espeak-ng` ou `espeak` (sem internet/SSL)."""
    espeak_bin = shutil.which("espeak-ng") or shutil.which("espeak")
    if not espeak_bin:
        raise RuntimeError("Nenhum binário offline ('espeak-ng' ou 'espeak') encontrado no PATH.")
    wav_raw_path.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [espeak_bin, "-v", voice, "-s", str(speed_wpm), "-w", str(wav_raw_path), "--stdin"],
        input=text,
        text=True,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    if proc.returncode != 0 or not wav_raw_path.exists():
        raise RuntimeError(f"{Path(espeak_bin).name} falhou (exit {proc.returncode}): {(proc.stderr or proc.stdout).strip()}")
    return Path(espeak_bin).name


def convert_to_wav48k(input_audio: Path, wav_path: Path) -> None:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg não encontrado. Instale FFmpeg ou imageio-ffmpeg.")
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    run_cmd(
        [
            ffmpeg,
            "-y",
            "-i",
            str(input_audio),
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


def _format_edge_failure_hint(exc: Exception) -> str:
    kind = classify_tts_error(exc)
    if kind == "ssl":
        return (
            f"Erro SSL/TLS no edge-tts ({exc}). "
            "Configure SSL_CERT_FILE/REQUESTS_CA_BUNDLE com o certificado do proxy/CA, "
            "use --engine auto|piper|espeak, importe áudio externo via --audio-in, "
            "ou (apenas em depuração/sandbox) passe --insecure-ssl."
        )
    if kind == "network":
        return (
            f"Erro de rede/bloqueio ao acessar edge-tts ({exc}). "
            "Use --engine auto|piper|espeak ou importe áudio externo via --audio-in."
        )
    if kind == "missing_dependency":
        return (
            f"Pacote edge-tts não instalado ({exc}). "
            "Instale com 'pip install edge-tts', use --engine piper|espeak ou passe --audio-in."
        )
    return f"Falha no edge-tts: {exc}"


def main() -> int:
    configure_utf8()
    load_project_env()
    parser = argparse.ArgumentParser(description="Gera voz + palavras.json (Áudio primeiro).")
    parser.add_argument("--script", required=True, help="Arquivo .md ou .txt com o roteiro.")
    parser.add_argument("--out", default="work/audio", help="Diretório de saída.")
    parser.add_argument("--voice", default="pt-BR-AntonioNeural", help="Voz edge-tts (ex.: pt-BR-AntonioNeural, pt-BR-FranciscaNeural).")
    parser.add_argument("--rate", default="+6%", help="Velocidade da fala edge-tts (ex.: +6%%).")
    parser.add_argument("--pitch", default="-2Hz", help="Tom da voz edge-tts (ex.: -2Hz).")
    parser.add_argument(
        "--engine",
        choices=["auto", "edge", "piper", "espeak"],
        default="edge",
        help="Motor de síntese: edge (padrão), piper (local neural), espeak (contingência offline) ou auto (edge com fallback).",
    )
    parser.add_argument("--piper-model", default=None, help="Caminho para modelo .onnx do Piper (ou PIPER_MODEL_PATH).")
    parser.add_argument("--espeak-voice", default="pt-br", help="Voz para espeak-ng/espeak (padrão: pt-br).")
    parser.add_argument("--espeak-speed", type=int, default=165, help="Velocidade em palavras/min para espeak-ng/espeak.")
    parser.add_argument("--audio-in", default=None, help="Importa áudio externo (.wav/.mp3/.m4a) em vez de sintetizar.")
    parser.add_argument(
        "--retries",
        type=int,
        default=3,
        help="Número máximo de tentativas no edge-tts para falhas transitórias de rede/timeout (padrão: 3).",
    )
    parser.add_argument(
        "--retry-delay",
        type=float,
        default=2.0,
        help="Espera inicial em segundos antes do retry exponencial (padrão: 2.0).",
    )
    parser.add_argument(
        "--viral-preset",
        choices=["off", "retencao_dinamica", "ritmo_narracao"],
        default="off",
        help="Com ritmo_narracao, aplica prosódia 3.1 (reduz silêncios >700ms) após gerar voz.wav.",
    )
    parser.add_argument(
        "--flow",
        choices=["narration", "doc", "comic", "minidrama", "dialogue", "podcast"],
        default="narration",
        help="Fluxo de origem (padrão: narration). Prosódia 3.1 é bloqueada em minidrama/dialogue/podcast para preservar pausas dramáticas.",
    )
    parser.add_argument(
        "--tighten-pauses",
        action="store_true",
        help="Executa pós-processo de prosódia (audio_rhythm.py) sobre voz.wav + palavras.json (respeita trava timing_source e --flow).",
    )
    parser.add_argument(
        "--insecure-ssl",
        action="store_true",
        help="OPT-IN de depuração: desabilita verificação TLS no edge-tts (não use em produção).",
    )
    args = parser.parse_args()

    script_path = Path(args.script).resolve()
    raw = script_path.read_text(encoding="utf-8")
    text = extract_narration_text(raw)
    if not text:
        raise ValueError("Nenhum texto narrado encontrado no arquivo de roteiro.")

    token_count = len(text.split())
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    wav_path = out_dir / "voz.wav"

    used_engine = args.engine
    is_fallback = False
    fallback_reason: str | None = None
    timing_source = "word_boundary"
    words: list[dict[str, float | str]] = []

    if args.audio_in:
        external_audio = Path(args.audio_in).resolve()
        if not external_audio.is_file():
            raise FileNotFoundError(f"Áudio externo não encontrado: {external_audio}")
        convert_to_wav48k(external_audio, wav_path)
        used_engine = "external_audio"
        whisper_words = try_transcribe_words_whisper(wav_path)
        if whisper_words:
            words = whisper_words
            timing_source = "faster_whisper"
        else:
            dur = float(probe_media(wav_path)["duration_sec"] or 1.0)
            words = estimate_word_timestamps(text, dur)
            timing_source = "estimated_linear"
    elif args.engine in {"edge", "auto"}:
        mp3_path = out_dir / "voz.mp3"
        try:
            words = asyncio.run(
                synthesize_edge_tts_with_retry(
                    text,
                    mp3_path,
                    voice=args.voice,
                    rate=args.rate,
                    pitch=args.pitch,
                    insecure_ssl=args.insecure_ssl,
                    retries=args.retries,
                    retry_delay_sec=args.retry_delay,
                )
            )
            convert_to_wav48k(mp3_path, wav_path)
            used_engine = "edge"
            timing_source = "word_boundary"
        except Exception as exc:
            hint = _format_edge_failure_hint(exc)
            if args.engine == "edge":
                print(f"[ERRO] {hint}", file=sys.stderr)
                return 1
            print(f"[AVISO] {hint}", file=sys.stderr)
            print("[AVISO] Tentando fallback offline local...", file=sys.stderr)
            is_fallback = True
            fallback_reason = f"{classify_tts_error(exc)}: {exc}"
            raw_fallback = out_dir / "voz_fallback_raw.wav"
            try:
                synthesize_piper(text, raw_fallback, model_path=args.piper_model)
                used_engine = "piper"
            except Exception as piper_exc:
                try:
                    used_engine = synthesize_espeak(
                        text,
                        raw_fallback,
                        voice=args.espeak_voice,
                        speed_wpm=args.espeak_speed,
                    )
                except Exception as espeak_exc:
                    print(
                        f"[ERRO] Nenhum motor de voz disponível. edge: {exc} | piper: {piper_exc} | espeak: {espeak_exc}",
                        file=sys.stderr,
                    )
                    return 1
            convert_to_wav48k(raw_fallback, wav_path)
            raw_fallback.unlink(missing_ok=True)
            whisper_words = try_transcribe_words_whisper(wav_path)
            if whisper_words:
                words = whisper_words
                timing_source = "faster_whisper"
            else:
                dur = float(probe_media(wav_path)["duration_sec"] or 1.0)
                words = estimate_word_timestamps(text, dur)
                timing_source = "estimated_linear"
    elif args.engine == "piper":
        raw_piper = out_dir / "voz_piper_raw.wav"
        synthesize_piper(text, raw_piper, model_path=args.piper_model)
        convert_to_wav48k(raw_piper, wav_path)
        raw_piper.unlink(missing_ok=True)
        used_engine = "piper"
        whisper_words = try_transcribe_words_whisper(wav_path)
        if whisper_words:
            words = whisper_words
            timing_source = "faster_whisper"
        else:
            dur = float(probe_media(wav_path)["duration_sec"] or 1.0)
            words = estimate_word_timestamps(text, dur)
            timing_source = "estimated_linear"
    else:
        raw_espeak = out_dir / "voz_espeak_raw.wav"
        used_engine = synthesize_espeak(
            text,
            raw_espeak,
            voice=args.espeak_voice,
            speed_wpm=args.espeak_speed,
        )
        convert_to_wav48k(raw_espeak, wav_path)
        raw_espeak.unlink(missing_ok=True)
        is_fallback = True
        whisper_words = try_transcribe_words_whisper(wav_path)
        if whisper_words:
            words = whisper_words
            timing_source = "faster_whisper"
        else:
            dur = float(probe_media(wav_path)["duration_sec"] or 1.0)
            words = estimate_word_timestamps(text, dur)
            timing_source = "estimated_linear"

    payload: dict[str, Any] = {
        "engine": used_engine,
        "fallback": is_fallback,
        "fallback_reason": fallback_reason,
        "timing_source": timing_source,
        "voice": args.voice if used_engine == "edge" else (args.espeak_voice if "espeak" in used_engine else used_engine),
        "rate": args.rate,
        "pitch": args.pitch,
        "word_tokens": token_count,
        "word_boundary_events": len(words),
        "text": text,
        "words": words,
    }
    if timing_source == "faster_whisper":
        probs = [float(w["probability"]) for w in words if isinstance(w.get("probability"), (int, float))]
        if probs:
            payload["whisper_avg_probability"] = round(sum(probs) / len(probs), 4)
    if args.viral_preset != "off" or args.tighten_pauses:
        payload["viral_preset"] = args.viral_preset
    words_json_path = out_dir / "palavras.json"
    save_json(words_json_path, payload)
    if args.tighten_pauses or args.viral_preset == "ritmo_narracao":
        from audio_rhythm import apply_prosody_to_narration

        rhythm_report = apply_prosody_to_narration(wav_path, words_json_path, script_text=text, flow=args.flow)
        save_json(out_dir / "rhythm_report.json", rhythm_report)
        if rhythm_report.get("applied"):
            print(
                f"[OK] Prosódia aplicada: {rhythm_report['cuts_count']} corte(s), "
                f"{rhythm_report['inserts_count']} pausa(s) (delta {rhythm_report['total_delta_sec']:+.3f}s)."
            )
        elif rhythm_report.get("warning"):
            print(f"[AVISO] {rhythm_report['warning']}", file=sys.stderr)
    print(
        f"[OK] Narração gerada ({used_engine}, timing={timing_source}): {wav_path} "
        f"({token_count} tokens, {len(words)} eventos)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
