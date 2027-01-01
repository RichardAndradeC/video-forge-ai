#!/usr/bin/env python3
"""Gera narração + WAV 48 kHz + timestamps por palavra (`palavras.json`).

Motores suportados (`--engine`):
- `edge` (padrão): `edge-tts` online com `WordBoundary` real.
- `muse`: importa narração pré-gerada (`narracao_muse.mp3` + sidecar `.json`),
  valida integridade/roteiro/WPM e alinha via `faster-whisper` (obrigatório).
- `piper`: TTS neural local/offline (requer binário `piper` + modelo `.onnx`).
- `espeak`: contingência offline via `espeak-ng`/`espeak` (voz robótica, útil em sandbox).
- `auto`: `muse` válido (se existir) → `edge` → `piper` ou `espeak`.
  Par Muse incompleto/inválido ou sem `faster-whisper` falha explicitamente.

Também aceita `--audio-in` para importar uma narração externa (.wav/.mp3/.m4a)
e gerar `voz.wav` + `palavras.json` (via `faster-whisper` se instalado ou estimativa linear).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import difflib
import hashlib
import importlib
import inspect
import os
import re
import shutil
import ssl
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import Any, Iterator

from common import configure_utf8, find_ffmpeg, load_json, load_project_env, probe_media, run_cmd, save_json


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


def canonicalize_script_text(text: str) -> str:
    """Normalização canônica do texto de roteiro (colapsa espaços/quebras e remove pontas)."""
    return re.sub(r"\s+", " ", text or "").strip()


def compute_text_sha256(text: str) -> str:
    """Hash SHA-256 hex (UTF-8) do texto canônico de roteiro."""
    canonical = canonicalize_script_text(text)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_file_sha256(path: Path) -> str:
    """Hash SHA-256 hex de um arquivo lido em blocos."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _normalize_sha256_value(raw: str) -> str:
    val = (raw or "").strip().lower()
    if val.startswith("sha256:"):
        val = val[len("sha256:") :].strip()
    return val


def _norm_match_token(tok: str) -> str:
    nfkd = unicodedata.normalize("NFKD", tok or "")
    ascii_str = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"[^\w]", "", ascii_str).lower()


def resolve_muse_paths(
    out_dir: Path,
    muse_audio_arg: str | None = None,
    muse_meta_arg: str | None = None,
) -> tuple[Path, Path]:
    """Resolve caminhos do áudio Muse e seu sidecar JSON."""
    audio_path = Path(muse_audio_arg).resolve() if muse_audio_arg else (out_dir / "narracao_muse.mp3")
    meta_path = Path(muse_meta_arg).resolve() if muse_meta_arg else audio_path.with_suffix(".json")
    return audio_path, meta_path


def resolve_expected_muse_voice(
    cli_voice_id: str | None = None,
    project_config_path: str | None = None,
) -> str | None:
    """Resolve `voice_id` esperado (CLI > config JSON `voice.muse_voice_id` > `VF_MUSE_VOICE_ID`)."""
    if cli_voice_id and cli_voice_id.strip():
        return cli_voice_id.strip()
    if project_config_path:
        cfg_path = Path(project_config_path).resolve()
        if cfg_path.is_file():
            cfg = load_json(cfg_path)
            if isinstance(cfg, dict):
                voice_cfg = cfg.get("voice")
                if isinstance(voice_cfg, dict) and str(voice_cfg.get("muse_voice_id") or "").strip():
                    return str(voice_cfg["muse_voice_id"]).strip()
    env_voice = (os.environ.get("VF_MUSE_VOICE_ID") or "").strip()
    return env_voice or None


def inspect_muse_bundle(audio_path: Path, meta_path: Path) -> str:
    """Retorna 'missing', 'partial' ou 'present' para o par áudio + sidecar Muse."""
    audio_exists = audio_path.exists()
    meta_exists = meta_path.exists()
    if not audio_exists and not meta_exists:
        return "missing"
    if audio_exists != meta_exists:
        return "partial"
    return "present"


def validate_muse_sidecar(
    audio_path: Path,
    meta_path: Path,
    canonical_script: str,
    *,
    expected_voice_id: str | None = None,
    strict_voice: bool = False,
) -> tuple[dict[str, Any], list[str]]:
    """Valida existência, schema, SHA-256 do áudio, hash do roteiro e consistência de voz."""
    if not audio_path.is_file() or not meta_path.is_file():
        missing_parts: list[str] = []
        if not audio_path.is_file():
            missing_parts.append(f"áudio Muse ausente ({audio_path})")
        if not meta_path.is_file():
            missing_parts.append(f"sidecar JSON ausente ({meta_path})")
        raise ValueError(
            f"Par de narração Muse incompleto ou inválido: {'; '.join(missing_parts)}. "
            "Corrija o par ou use --engine edge explicitamente."
        )

    try:
        sidecar = load_json(meta_path)
    except Exception as exc:
        raise ValueError(f"Sidecar Muse inválido em {meta_path}: {exc}") from exc
    if not isinstance(sidecar, dict):
        raise ValueError(f"Sidecar Muse deve ser um objeto JSON: {meta_path}")

    required_fields = ("voice_id", "text_spoken", "text_script_hash", "mp3_sha256")
    missing_fields = [k for k in required_fields if not str(sidecar.get(k) or "").strip()]
    if missing_fields:
        raise ValueError(
            f"Sidecar Muse ({meta_path}) sem campo(s) obrigatório(s): {', '.join(missing_fields)}."
        )

    source_val = sidecar.get("source")
    if source_val is not None and str(source_val).strip().lower() != "muse":
        raise ValueError(
            f"Sidecar Muse ({meta_path}) com source inesperado: {source_val!r} (esperado 'muse')."
        )

    expected_mp3_hash = _normalize_sha256_value(str(sidecar["mp3_sha256"]))
    actual_mp3_hash = compute_file_sha256(audio_path)
    if expected_mp3_hash != actual_mp3_hash:
        raise ValueError(
            f"Hash SHA-256 do áudio Muse não confere com o sidecar ({meta_path}): "
            f"esperado={expected_mp3_hash[:12]}..., atual={actual_mp3_hash[:12]}... ."
        )

    expected_script_hash = _normalize_sha256_value(str(sidecar["text_script_hash"]))
    actual_script_hash = compute_text_sha256(canonical_script)
    if expected_script_hash != actual_script_hash:
        raise ValueError(
            f"Hash do roteiro não confere com text_script_hash no sidecar ({meta_path}): "
            f"esperado={expected_script_hash[:12]}..., atual={actual_script_hash[:12]}... . "
            "O roteiro mudou desde a geração da narração Muse."
        )

    warnings: list[str] = []
    actual_voice_id = str(sidecar["voice_id"]).strip()
    if expected_voice_id and actual_voice_id != expected_voice_id.strip():
        msg = (
            f"Inconsistência de voz Muse: config espera {expected_voice_id!r}, "
            f"mas o sidecar ({meta_path}) registra {actual_voice_id!r}."
        )
        if strict_voice:
            raise ValueError(msg)
        warnings.append(msg)

    return sidecar, warnings


def validate_muse_duration_wpm(
    text_spoken: str,
    duration_sec: float,
    *,
    min_wpm: float = 120.0,
    max_wpm: float = 220.0,
) -> tuple[float, int]:
    """Confere taxa de fala (WPM) da narração Muse sempre contra `text_spoken`."""
    spoken_count = len(str(text_spoken or "").split())
    dur = float(duration_sec)
    if spoken_count <= 0:
        raise ValueError("text_spoken do sidecar Muse está vazio.")
    if dur <= 0.0:
        raise ValueError(f"Duração inválida no áudio Muse: {dur:.3f}s.")
    wpm = spoken_count / (dur / 60.0)
    if wpm < float(min_wpm) or wpm > float(max_wpm):
        raise ValueError(
            f"Duração fora da faixa esperada para text_spoken ({spoken_count} palavras em {dur:.2f}s = "
            f"{wpm:.1f} WPM; faixa permitida: {float(min_wpm):.0f}-{float(max_wpm):.0f} WPM)."
        )
    return round(wpm, 2), spoken_count


def _extract_whisper_words(segments: Any) -> list[dict[str, float | str]]:
    words: list[dict[str, float | str]] = []
    for seg in segments:
        for w in getattr(seg, "words", None) or []:
            tok = str(getattr(w, "word", "")).strip()
            if not tok:
                continue
            start = max(0.0, float(getattr(w, "start", 0.0)))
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
    return words


def try_transcribe_words_whisper(wav_path: Path) -> list[dict[str, float | str]] | None:
    """Tenta alinhar palavras com `faster-whisper` local quando disponível."""
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except ImportError:
        return None
    model = WhisperModel(os.environ.get("WHISPER_MODEL", "base"), device="cpu", compute_type="int8")
    segments, _ = model.transcribe(str(wav_path), language="pt", word_timestamps=True)
    words = _extract_whisper_words(segments)
    return words or None


def transcribe_words_whisper_strict(
    wav_path: Path,
    *,
    model_name: str | None = None,
) -> tuple[list[dict[str, float | str]], str]:
    """Alinha palavras via `faster-whisper` obrigatório (sem fallback linear)."""
    eff_model = (model_name or os.environ.get("WHISPER_MODEL") or "base").strip() or "base"
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "Dependência opcional 'faster-whisper' não está instalada; o caminho Muse exige "
            "alinhamento real (não cai para estimativa linear). Instale com "
            "'pip install faster-whisper' ou rode explicitamente com --engine edge."
        ) from exc
    model = WhisperModel(eff_model, device="cpu", compute_type="int8")
    segments, _ = model.transcribe(str(wav_path), language="pt", word_timestamps=True)
    words = _extract_whisper_words(segments)
    if not words:
        raise RuntimeError(f"faster-whisper ({eff_model}) não reconheceu palavras em {wav_path}.")
    return words, eff_model


def evaluate_whisper_alignment(
    whisper_words: list[dict[str, Any]],
    text_spoken: str,
    audio_duration_sec: float,
    *,
    min_whisper_prob: float = 0.70,
    min_coverage: float = 0.90,
    max_drift_sec: float = 1.5,
) -> dict[str, Any]:
    """Avalia cobertura contra `text_spoken`, confiança média e drift final do Whisper."""
    spoken_norm = [n for n in (_norm_match_token(t) for t in str(text_spoken or "").split()) if n]
    whisper_norm = [n for n in (_norm_match_token(str(w.get("text", ""))) for w in whisper_words) if n]
    if not spoken_norm:
        raise ValueError("text_spoken não possui palavras alfanuméricas válidas para validar cobertura.")
    if not whisper_words:
        raise ValueError("Lista de palavras do faster-whisper está vazia.")

    matcher = difflib.SequenceMatcher(a=spoken_norm, b=whisper_norm, autojunk=False)
    matched = sum(block.size for block in matcher.get_matching_blocks())
    coverage = matched / len(spoken_norm)

    probs = [float(w["probability"]) for w in whisper_words if isinstance(w.get("probability"), (int, float))]
    avg_prob = (sum(probs) / len(probs)) if probs else None
    last_end = max(float(w.get("end", 0.0)) for w in whisper_words)
    end_drift_sec = round(abs(float(audio_duration_sec) - last_end), 4)

    failures: list[str] = []
    if avg_prob is None:
        failures.append("ausência de probability por palavra no faster-whisper")
    elif avg_prob < float(min_whisper_prob):
        failures.append(f"confiança média ({avg_prob:.3f}) < {float(min_whisper_prob):.2f}")
    if coverage < float(min_coverage):
        failures.append(f"cobertura contra text_spoken ({coverage:.1%}) < {float(min_coverage):.0%}")
    if end_drift_sec > float(max_drift_sec):
        failures.append(f"drift final ({end_drift_sec:.2f}s) > {float(max_drift_sec):.2f}s")

    return {
        "passed": len(failures) == 0,
        "spoken_tokens": len(spoken_norm),
        "whisper_tokens": len(whisper_norm),
        "matched_tokens": matched,
        "coverage": round(coverage, 4),
        "avg_probability": round(avg_prob, 4) if avg_prob is not None else None,
        "last_word_end_sec": round(last_end, 4),
        "end_drift_sec": end_drift_sec,
        "failures": failures,
    }


def align_whisper_words_to_script(
    whisper_words: list[dict[str, Any]],
    script_text: str,
) -> tuple[list[dict[str, float | str]], list[dict[str, Any]]]:
    """Alinha saída do Whisper ao roteiro de legenda via `SequenceMatcher` (nunca por posição pura).

    Regras conservadoras:
    - `equal`: usa o token do roteiro com timestamp/probability do Whisper.
    - `replace` 1:1 (mesmo nº de tokens): usa os tokens do roteiro com os respectivos timestamps.
    - `replace` 1:N (ex.: `'2,2'` ← `'dois vírgula dois'`): colapsa o span em 1 token usando
      `start` do primeiro, `end` do último e `min(probability)` do span.
    - Demais divergências (`replace` M:N desigual, `insert`, `delete`): mantém os tokens falados
      reais (sem inventar timestamps nem deslizar o restante) e registra em `unmatched_spans`.
    """
    script_tokens = canonicalize_script_text(script_text).split()
    script_norm = [_norm_match_token(t) for t in script_tokens]
    whisper_norm = [_norm_match_token(str(w.get("text", ""))) for w in whisper_words]

    aligned: list[dict[str, float | str]] = []
    unmatched: list[dict[str, Any]] = []

    matcher = difflib.SequenceMatcher(a=script_norm, b=whisper_norm, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        s_span = script_tokens[i1:i2]
        w_span = whisper_words[j1:j2]

        if tag == "equal":
            for s_tok, w_item in zip(s_span, w_span):
                entry = dict(w_item)
                entry["text"] = s_tok
                aligned.append(entry)
        elif tag == "replace":
            if len(s_span) == len(w_span):
                for s_tok, w_item in zip(s_span, w_span):
                    entry = dict(w_item)
                    entry["text"] = s_tok
                    aligned.append(entry)
            elif len(s_span) == 1 and len(w_span) >= 1:
                start = float(w_span[0]["start"])
                end = max(start + 0.05, float(w_span[-1]["end"]))
                entry_c: dict[str, float | str] = {
                    "text": s_span[0],
                    "start": round(start, 4),
                    "end": round(end, 4),
                    "duration": round(end - start, 4),
                }
                span_probs = [
                    float(w["probability"])
                    for w in w_span
                    if isinstance(w.get("probability"), (int, float))
                ]
                if span_probs:
                    entry_c["probability"] = round(min(span_probs), 4)
                aligned.append(entry_c)
            else:
                for w_item in w_span:
                    aligned.append(dict(w_item))
                unmatched.append(
                    {
                        "kind": "replace",
                        "script_tokens": s_span,
                        "whisper_tokens": [str(w.get("text", "")) for w in w_span],
                    }
                )
        elif tag == "insert":
            for w_item in w_span:
                aligned.append(dict(w_item))
            unmatched.append(
                {
                    "kind": "insert",
                    "script_tokens": [],
                    "whisper_tokens": [str(w.get("text", "")) for w in w_span],
                }
            )
        elif tag == "delete":
            unmatched.append(
                {
                    "kind": "delete",
                    "script_tokens": s_span,
                    "whisper_tokens": [],
                }
            )

    return aligned, unmatched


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
        choices=["auto", "edge", "muse", "piper", "espeak"],
        default="edge",
        help="Motor de síntese: edge (padrão), muse (áudio + sidecar validados + faster-whisper), piper, espeak ou auto (muse válido → edge → piper/espeak).",
    )
    parser.add_argument("--piper-model", default=None, help="Caminho para modelo .onnx do Piper (ou PIPER_MODEL_PATH).")
    parser.add_argument("--espeak-voice", default="pt-br", help="Voz para espeak-ng/espeak (padrão: pt-br).")
    parser.add_argument("--espeak-speed", type=int, default=165, help="Velocidade em palavras/min para espeak-ng/espeak.")
    parser.add_argument("--audio-in", default=None, help="Importa áudio externo (.wav/.mp3/.m4a) em vez de sintetizar.")
    parser.add_argument("--muse-audio", default=None, help="Caminho do áudio Muse (padrão: <out>/narracao_muse.mp3).")
    parser.add_argument("--muse-meta", default=None, help="Caminho do sidecar JSON Muse (padrão: mesmo nome .json).")
    parser.add_argument("--muse-voice-id", default=None, help="voice_id esperado para guarda de consistência (ou VF_MUSE_VOICE_ID).")
    parser.add_argument("--project-config", default=None, help="JSON de projeto/storyboard opcional com voice.muse_voice_id.")
    parser.add_argument("--strict-voice", action="store_true", help="Transforma divergência de voice_id Muse em erro em vez de aviso.")
    parser.add_argument("--whisper-model", default=None, help="Modelo faster-whisper (sobrescreve WHISPER_MODEL; padrão: base).")
    parser.add_argument("--min-whisper-prob", type=float, default=0.70, help="Confiança média mínima do faster-whisper (padrão: 0.70).")
    parser.add_argument("--min-coverage", type=float, default=0.90, help="Cobertura mínima contra text_spoken no engine muse (padrão: 0.90).")
    parser.add_argument("--muse-min-wpm", type=float, default=120.0, help="Taxa mínima aceita (WPM contra text_spoken) no engine muse.")
    parser.add_argument("--muse-max-wpm", type=float, default=220.0, help="Taxa máxima aceita (WPM contra text_spoken) no engine muse.")
    parser.add_argument("--muse-max-drift", type=float, default=1.5, help="Drift máximo entre fim da última palavra e duração do áudio (s).")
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

    if args.audio_in and args.engine == "muse":
        print(
            "[ERRO] Conflito de uso: --audio-in não pode ser combinado com --engine muse. "
            "Use --engine muse com --muse-audio/--muse-meta ou remova --engine muse para importar áudio genérico.",
            file=sys.stderr,
        )
        return 2

    script_path = Path(args.script).resolve()
    raw = script_path.read_text(encoding="utf-8")
    text = canonicalize_script_text(extract_narration_text(raw))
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
    muse_extra_payload: dict[str, Any] = {}

    muse_audio_path, muse_meta_path = resolve_muse_paths(out_dir, args.muse_audio, args.muse_meta)
    muse_state = inspect_muse_bundle(muse_audio_path, muse_meta_path) if args.engine in {"muse", "auto"} else "missing"
    use_muse_branch = (not args.audio_in) and (
        args.engine == "muse" or (args.engine == "auto" and muse_state in {"partial", "present"})
    )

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
    elif use_muse_branch:
        try:
            expected_voice_id = resolve_expected_muse_voice(args.muse_voice_id, args.project_config)
            sidecar, muse_warnings = validate_muse_sidecar(
                muse_audio_path,
                muse_meta_path,
                text,
                expected_voice_id=expected_voice_id,
                strict_voice=args.strict_voice,
            )
            for warn in muse_warnings:
                print(f"[AVISO] {warn}", file=sys.stderr)

            convert_to_wav48k(muse_audio_path, wav_path)
            dur = float(probe_media(wav_path)["duration_sec"] or 0.0)
            wpm, spoken_count = validate_muse_duration_wpm(
                str(sidecar["text_spoken"]),
                dur,
                min_wpm=args.muse_min_wpm,
                max_wpm=args.muse_max_wpm,
            )
            raw_whisper_words, whisper_model_used = transcribe_words_whisper_strict(
                wav_path,
                model_name=args.whisper_model,
            )
            align_check = evaluate_whisper_alignment(
                raw_whisper_words,
                str(sidecar["text_spoken"]),
                dur,
                min_whisper_prob=args.min_whisper_prob,
                min_coverage=args.min_coverage,
                max_drift_sec=args.muse_max_drift,
            )
            if not align_check["passed"]:
                raise ValueError(
                    "Alinhamento faster-whisper reprovado para narração Muse: "
                    + "; ".join(align_check["failures"])
                    + "."
                )

            words, unmatched_spans = align_whisper_words_to_script(raw_whisper_words, text)
            if not words:
                raise ValueError("Alinhamento de sequência não produziu palavras válidas.")

            script_vs_words_delta = len(words) - token_count
            if unmatched_spans or script_vs_words_delta != 0:
                print(
                    f"[AVISO] Alinhamento Muse manteve {len(unmatched_spans)} span(s) falado(s) sem colapso "
                    f"(words={len(words)} vs script_tokens={token_count}, delta={script_vs_words_delta:+d}). "
                    "Confira trigger_source ao renderizar build3d.",
                    file=sys.stderr,
                )

            used_engine = "muse"
            timing_source = "faster_whisper"
            muse_extra_payload = {
                "voice": str(sidecar["voice_id"]).strip(),
                "whisper_model": whisper_model_used,
                "alignment_report": {
                    **align_check,
                    "duration_sec": round(dur, 4),
                    "wpm": wpm,
                    "spoken_word_count": spoken_count,
                    "script_tokens": token_count,
                    "aligned_tokens": len(words),
                    "script_vs_words_delta": script_vs_words_delta,
                    "unmatched_spans": unmatched_spans,
                },
                "muse_meta": {
                    "audio_path": str(muse_audio_path),
                    "meta_path": str(muse_meta_path),
                    "mp3_sha256": _normalize_sha256_value(str(sidecar["mp3_sha256"])),
                    "text_script_hash": _normalize_sha256_value(str(sidecar["text_script_hash"])),
                    "source": str(sidecar.get("source") or "muse"),
                    "generated_at": sidecar.get("generated_at"),
                },
            }
            if str(sidecar.get("voice_label") or "").strip():
                muse_extra_payload["voice_label"] = str(sidecar["voice_label"]).strip()
            if muse_warnings:
                muse_extra_payload["voice_warnings"] = muse_warnings
        except Exception as exc:
            print(f"[ERRO] {exc}", file=sys.stderr)
            return 1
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

    voice_value = (
        str(muse_extra_payload["voice"])
        if used_engine == "muse"
        else args.voice
        if used_engine == "edge"
        else (args.espeak_voice if "espeak" in used_engine else used_engine)
    )
    payload: dict[str, Any] = {
        "engine": used_engine,
        "fallback": is_fallback,
        "fallback_reason": fallback_reason,
        "timing_source": timing_source,
        "voice": voice_value,
        "rate": None if used_engine == "muse" else args.rate,
        "pitch": None if used_engine == "muse" else args.pitch,
        "word_tokens": token_count,
        "word_boundary_events": len(words),
        "text": text,
        "words": words,
    }
    if muse_extra_payload:
        for k, v in muse_extra_payload.items():
            if k != "voice":
                payload[k] = v
    if timing_source == "faster_whisper":
        probs = [float(w["probability"]) for w in words if isinstance(w.get("probability"), (int, float))]
        if probs:
            payload["whisper_avg_probability"] = round(sum(probs) / len(probs), 4)
        elif muse_extra_payload.get("alignment_report", {}).get("avg_probability") is not None:
            payload["whisper_avg_probability"] = muse_extra_payload["alignment_report"]["avg_probability"]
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
