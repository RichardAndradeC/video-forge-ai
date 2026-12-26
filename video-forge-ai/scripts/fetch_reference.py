#!/usr/bin/env python3
"""Módulo A — Ingestor Multiplataforma de Vídeos de Referência (Antiplágio).

Suporta:
- YouTube (vídeos longos, Shorts, youtu.be) com runtime JS/EJS (deno)
- Instagram (Reels e posts públicos com vídeo)
- TikTok (vídeos públicos e links curtos vm.tiktok.com; detecta carrossel /photo/)
- Facebook (Watch, Reels e vídeos públicos)
- Outras plataformas suportadas pelo yt-dlp (Vimeo, Dailymotion, X/Twitter, Twitch...)
- URLs diretas de mídia autorizada (.mp4, .mov, .mkv, .webm)
- Arquivos de vídeo locais (fallback sempre disponível)

Política de segurança:
- Tenta sempre SEM cookies primeiro para links públicos.
- Cookies locais são estritamente opt-in (--cookies-from-browser ou --cookies-file).
- Nunca registra valores de cookies ou tokens em logs/JSON.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from common import configure_utf8, find_ffmpeg, probe_media, run_cmd, save_json

LOCAL_VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}
DIRECT_MEDIA_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}


def detect_platform(source: str) -> dict[str, Any]:
    """Classifica URL ou caminho local quanto à plataforma e tipo de mídia."""
    candidate = source.strip()
    if not candidate:
        return {"source_type": "invalid", "platform": "other", "is_photo_carousel": False, "reason": "Origem vazia."}

    parsed = urllib.parse.urlparse(candidate)
    if parsed.scheme not in {"http", "https"}:
        path = Path(candidate)
        ext = path.suffix.lower()
        return {
            "source_type": "local_file",
            "platform": "local_file",
            "is_photo_carousel": False,
            "valid_extension": ext in LOCAL_VIDEO_EXTS,
            "extension": ext,
        }

    host = (parsed.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    path_lower = parsed.path.lower()

    if host in {"youtube.com", "youtu.be", "youtube-nocookie.com"}:
        return {"source_type": "url", "platform": "youtube", "is_photo_carousel": False}
    if host == "instagram.com":
        return {"source_type": "url", "platform": "instagram", "is_photo_carousel": False}
    if host == "tiktok.com" or host.endswith(".tiktok.com"):
        is_photo = "/photo/" in path_lower
        return {
            "source_type": "url",
            "platform": "tiktok",
            "is_photo_carousel": is_photo,
            "reason": "Link é um carrossel de fotos (/photo/), não é vídeo." if is_photo else None,
        }
    if host in {"facebook.com", "fb.watch"} or host.endswith(".facebook.com"):
        return {"source_type": "url", "platform": "facebook", "is_photo_carousel": False}
    if host in {"vimeo.com", "player.vimeo.com"}:
        return {"source_type": "url", "platform": "vimeo", "is_photo_carousel": False}
    if host in {"x.com", "twitter.com"}:
        return {"source_type": "url", "platform": "x", "is_photo_carousel": False}
    if host in {"twitch.tv", "clips.twitch.tv"}:
        return {"source_type": "url", "platform": "twitch", "is_photo_carousel": False}
    if host in {"dailymotion.com", "dai.ly"}:
        return {"source_type": "url", "platform": "dailymotion", "is_photo_carousel": False}

    ext = Path(parsed.path).suffix.lower()
    if ext in DIRECT_MEDIA_EXTS:
        return {"source_type": "url", "platform": "direct_url", "is_photo_carousel": False}

    return {"source_type": "url", "platform": "other", "is_photo_carousel": False}


def resolve_redirects(url: str, timeout: int = 8) -> str:
    """Segue redirecionamentos de links curtos (ex.: vm.tiktok.com, fb.watch, youtu.be)."""
    req = urllib.request.Request(url, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.geturl()
    except Exception:
        try:
            req_get = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(req_get, timeout=timeout) as resp:
                return resp.geturl()
        except Exception:
            return url


def has_curl_cffi() -> bool:
    return importlib.util.find_spec("curl_cffi") is not None


def classify_ytdlp_error(stderr: str) -> dict[str, str]:
    """Classifica erros comuns do yt-dlp com diagnóstico claro e próximo passo."""
    low = (stderr or "").lower()
    if "private video" in low or "this video is private" in low or "account is private" in low:
        return {
            "category": "private_account",
            "message": "Conteúdo privado ou conta privada.",
            "suggestion": "Use apenas vídeos públicos ou forneça o arquivo local autorizado.",
        }
    if "not available in your country" in low or "geo-restricted" in low or "geo restricted" in low:
        return {
            "category": "geo_blocked",
            "message": "Conteúdo com bloqueio geográfico.",
            "suggestion": "Não tente burlar restrições regionais. Use fallback de arquivo local autorizado.",
        }
    if "/photo/" in low or ("unsupported url" in low and "tiktok" in low):
        return {
            "category": "photo_carousel",
            "message": "O link aponta para um carrossel de fotos, não para um vídeo.",
            "suggestion": "Envie um link de vídeo ou faça upload do material de referência localmente.",
        }
    if "login required" in low or "sign in to confirm" in low or "rate-limit reached or login" in low:
        return {
            "category": "login_required",
            "message": "A plataforma exigiu login (login wall).",
            "suggestion": "Para conteúdo próprio ou autorizado, tente com --cookies-from-browser <navegador> (opt-in) ou envie o arquivo local.",
        }
    if "http error 403" in low or "forbidden" in low or "signature" in low or "nsig" in low or "javascript runtime" in low:
        return {
            "category": "http_403_or_signature",
            "message": "Erro HTTP 403, desafio de assinatura JS ou incompatibilidade de sessão.",
            "suggestion": "Atualize o yt-dlp (--check-update), confirme que o Deno está no PATH e, se usou cookies, tente primeiro SEM cookies.",
        }
    if "unable to extract" in low or "cannot parse data" in low or "extractor" in low:
        return {
            "category": "extractor_outdated",
            "message": "Extrator possivelmente desatualizado após mudança da plataforma.",
            "suggestion": "Execute `python scripts/fetch_reference.py --check-update` ou use upload de arquivo local.",
        }
    return {
        "category": "unknown_error",
        "message": "Falha ao baixar referência com yt-dlp.",
        "suggestion": "Atualize o yt-dlp (--check-update) ou utilize o fallback imediato com arquivo de vídeo local.",
    }


def build_ytdlp_command(
    url: str,
    out_dir: Path,
    *,
    platform: str,
    use_impersonate: bool = True,
    cookies_from_browser: str | None = None,
    cookies_file: Path | None = None,
    ffmpeg_path: str | None = None,
) -> list[str]:
    """Monta comando yt-dlp seguro sem User-Agents fixos antigos."""
    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--no-playlist",
        "--write-info-json",
        "--merge-output-format",
        "mp4",
        "-f",
        "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        "-o",
        str(out_dir / "reference.%(ext)s"),
    ]
    if ffmpeg_path:
        cmd.extend(["--ffmpeg-location", ffmpeg_path])
    if shutil.which("deno"):
        cmd.extend(["--js-runtimes", "deno"])
    if use_impersonate and has_curl_cffi() and platform in {"facebook", "tiktok", "instagram", "other"}:
        cmd.extend(["--impersonate", "chrome"])
    # Política de cookies estritamente opt-in (nunca logar valores)
    if cookies_file:
        cmd.extend(["--cookies", str(cookies_file)])
    elif cookies_from_browser:
        cmd.extend(["--cookies-from-browser", cookies_from_browser])
    cmd.append(url)
    return cmd


def check_or_update_ytdlp(apply_update: bool = False) -> int:
    """Mostra a versão instalada do yt-dlp e opcionalmente atualiza via pip."""
    try:
        proc = run_cmd([sys.executable, "-m", "yt_dlp", "--version"], check=True)
        print(f"yt-dlp instalado: {proc.stdout.strip()}")
    except Exception as exc:
        print(f"[ERRO] yt-dlp não disponível neste Python: {exc}")
        return 1
    print(f"Deno disponível: {'sim' if shutil.which('deno') else 'não (recomendado para YouTube EJS)'}")
    print(f"curl_cffi disponível: {'sim' if has_curl_cffi() else 'não (opcional para --impersonate)'}")
    if apply_update:
        print("Atualizando yt-dlp[default]...")
        upd = run_cmd([sys.executable, "-m", "pip", "install", "-U", "yt-dlp[default]"], check=False)
        print(upd.stdout)
        if upd.returncode != 0:
            print(upd.stderr)
            return upd.returncode
    return 0


def ingest_local_file(local_path: Path, out_dir: Path) -> dict[str, Any]:
    if not local_path.exists():
        raise FileNotFoundError(f"Arquivo local não encontrado: {local_path}")
    if local_path.suffix.lower() not in LOCAL_VIDEO_EXTS:
        raise ValueError(f"Extensão não suportada: {local_path.suffix}. Use: {sorted(LOCAL_VIDEO_EXTS)}")
    out_dir.mkdir(parents=True, exist_ok=True)
    dest = out_dir / f"reference{local_path.suffix.lower()}"
    if local_path.resolve() != dest.resolve():
        shutil.copy2(local_path, dest)
    media = probe_media(dest)
    meta = {
        "source_type": "local_file",
        "platform": "local_file",
        "original_url": None,
        "video_path": str(dest),
        "media": media,
        "cookies_used": False,
        "anti_plagiarism_notice": "Referência apenas para estudo abstrato de ritmo, proporção e estrutura. Não copiar conteúdo protegido.",
    }
    save_json(out_dir / "metadata.json", meta)
    return meta


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Ingestor multiplataforma antiplágio (Módulo A).")
    parser.add_argument("source", nargs="?", help="URL do vídeo (YT/IG/TT/FB/outros) ou caminho de arquivo local.")
    parser.add_argument("--out", default="work/reference", help="Diretório de saída.")
    parser.add_argument("--check-update", action="store_true", help="Verifica versão do yt-dlp, deno e curl_cffi.")
    parser.add_argument("--update", action="store_true", help="Atualiza yt-dlp[default] via pip.")
    parser.add_argument("--no-impersonate", action="store_true", help="Desativa --impersonate mesmo se curl_cffi estiver instalado.")
    parser.add_argument(
        "--cookies-from-browser",
        default=os.environ.get("YTDLP_COOKIES_FROM_BROWSER") or None,
        help="OPT-IN: navegador local para conteúdo próprio/autorizado (ex.: chrome, firefox, edge).",
    )
    parser.add_argument(
        "--cookies-file",
        default=os.environ.get("YTDLP_COOKIES_FILE") or None,
        help="OPT-IN: caminho para arquivo Netscape cookies.txt fora do repositório.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Mostra a classificação e comando sem baixar.")
    args = parser.parse_args()

    if args.check_update or args.update:
        return check_or_update_ytdlp(apply_update=args.update)

    if not args.source:
        parser.error("Informe uma URL ou caminho de arquivo local (ou use --check-update).")

    out_dir = Path(args.out).resolve()
    info = detect_platform(args.source)
    if info["source_type"] == "local_file":
        if args.dry_run:
            print(json.dumps(info, ensure_ascii=False, indent=2))
            return 0
        meta = ingest_local_file(Path(args.source), out_dir)
        print(f"[OK] Arquivo local ingerido: {meta['video_path']} ({meta['media']['aspect_ratio']})")
        return 0

    resolved_url = args.source if args.dry_run else resolve_redirects(args.source)
    info = detect_platform(resolved_url)
    if info.get("is_photo_carousel"):
        print(f"[ERRO] {info['reason']}")
        print("Fallback: envie um link de vídeo ou carregue um arquivo .mp4/.mov localmente.")
        return 2

    out_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg_path = find_ffmpeg()

    # Tentar SEMPRE sem cookies primeiro; só usar cookies se explicitamente configurado
    attempts: list[tuple[bool, str | None, Path | None]] = [(False, None, None)]
    cookies_file = Path(args.cookies_file) if args.cookies_file else None
    if cookies_file or args.cookies_from_browser:
        attempts.append((True, args.cookies_from_browser, cookies_file))

    if args.dry_run:
        cmd = build_ytdlp_command(
            resolved_url,
            out_dir,
            platform=info["platform"],
            use_impersonate=not args.no_impersonate,
            cookies_from_browser=args.cookies_from_browser,
            cookies_file=cookies_file,
            ffmpeg_path=ffmpeg_path,
        )
        # Mascarar caminho de cookies se presente
        safe_cmd = [
            "<OPT_IN_COOKIES>" if i > 0 and cmd[i - 1] in {"--cookies", "--cookies-from-browser"} else token
            for i, token in enumerate(cmd)
        ]
        print(json.dumps({"detected": info, "command": safe_cmd}, ensure_ascii=False, indent=2))
        return 0

    last_err = ""
    for used_cookies, browser, cfile in attempts:
        cmd = build_ytdlp_command(
            resolved_url,
            out_dir,
            platform=info["platform"],
            use_impersonate=not args.no_impersonate,
            cookies_from_browser=browser,
            cookies_file=cfile,
            ffmpeg_path=ffmpeg_path,
        )
        print(f"Ingerindo ({info['platform']}) {'com cookies opt-in' if used_cookies else 'sem cookies (padrão seguro)'}...")
        try:
            proc = run_cmd(cmd, check=False, timeout=300)
        except subprocess.TimeoutExpired:
            last_err = "Timeout ao baixar referência."
            continue
        if proc.returncode == 0:
            video_file = next((p for p in sorted(out_dir.glob("reference.*")) if p.suffix.lower() in LOCAL_VIDEO_EXTS), None)
            if not video_file:
                last_err = "Download terminou, mas nenhum arquivo de vídeo compatível foi encontrado."
                continue
            media = probe_media(video_file)
            meta = {
                "source_type": "url",
                "platform": info["platform"],
                "original_url": re.sub(r"([?&](token|sig|signature|key)=)[^&]+", r"\1<REDACTED>", resolved_url, flags=re.I),
                "video_path": str(video_file),
                "media": media,
                "cookies_used": used_cookies,
                "anti_plagiarism_notice": "Referência apenas para estudo abstrato de ritmo, proporção e estrutura. Não copiar conteúdo protegido.",
            }
            save_json(out_dir / "metadata.json", meta)
            print(f"[OK] Vídeo ingerido: {video_file} ({media['width']}x{media['height']}, {media['aspect_ratio']})")
            return 0
        last_err = proc.stderr

    diag = classify_ytdlp_error(last_err)
    print(f"[ERRO:{diag['category']}] {diag['message']}")
    print(f"Próximo passo: {diag['suggestion']}")
    print(f"Fallback imediato: python scripts/fetch_reference.py ./caminho/do/video.mp4 --out {args.out}")
    save_json(
        out_dir / "ingest_error.json",
        {
            "platform": info["platform"],
            "error_category": diag["category"],
            "message": diag["message"],
            "suggestion": diag["suggestion"],
        },
    )
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
