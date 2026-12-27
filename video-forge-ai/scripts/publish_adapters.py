#!/usr/bin/env python3
"""Módulo E — Adaptadores Oficiais (OPT-IN) para YouTube, TikTok e Instagram.

Regras obrigatórias:
- Todas as credenciais vêm exclusivamente de variáveis de ambiente (`.env` fora do Git).
- Nunca envia nada sem `gate_approved_by_user=True` (Portão 6).
- Fluxos completos implementados e auditáveis (ainda assim, publicação real depende
  de credenciais OAuth/App Review/URL HTTPS pública conforme `docs/SOCIAL_APIS.md`).
"""

from __future__ import annotations

import argparse
import math
import os
import time
from pathlib import Path
from typing import Any

from common import configure_utf8, load_json, load_project_env
from social_queue import parse_scheduled_datetime

TIKTOK_MIN_CHUNK_BYTES = 5 * 1024 * 1024
TIKTOK_DEFAULT_CHUNK_BYTES = 10 * 1024 * 1024
TIKTOK_MAX_SINGLE_CHUNK_BYTES = 64 * 1024 * 1024


def compute_tiktok_chunk_plan(file_size: int) -> tuple[int, int]:
    """Calcula (chunk_size, total_chunk_count) conforme regra oficial de 5–64 MB da TikTok API.

    - Arquivos <= 64 MB: 1 chunk único igual a `file_size`.
    - Arquivos > 64 MB: chunks de 10 MB; eventual sobra final é mesclada no último chunk
      (total_chunk_count = floor(file_size / chunk_size)).
    """
    if file_size <= 0:
        raise ValueError("Tamanho de arquivo inválido para upload no TikTok.")
    if file_size <= TIKTOK_MAX_SINGLE_CHUNK_BYTES:
        return file_size, 1
    chunk_size = max(TIKTOK_MIN_CHUNK_BYTES, min(TIKTOK_DEFAULT_CHUNK_BYTES, TIKTOK_MAX_SINGLE_CHUNK_BYTES))
    total_chunks = max(1, math.floor(file_size / chunk_size))
    return chunk_size, total_chunks


def check_credentials() -> dict[str, dict[str, Any]]:
    """Diagnostica quais integrações oficiais têm variáveis configuradas (sem exibir valores)."""
    load_project_env()
    return {
        "youtube": {
            "configured": bool(os.environ.get("YOUTUBE_CLIENT_SECRETS_FILE") and os.environ.get("YOUTUBE_TOKEN_FILE")),
            "api": "YouTube Data API v3 + YouTube Analytics API",
            "notes": "videos.insert possui bucket próprio de 100 chamadas/dia; demais endpoints dividem 10.000 unidades/dia.",
        },
        "tiktok": {
            "configured": bool(os.environ.get("TIKTOK_ACCESS_TOKEN")),
            "mode": os.environ.get("TIKTOK_POST_MODE", "inbox_draft"),
            "api": "TikTok Content Posting API",
            "notes": "Direct Post exige auditoria/app review (sandbox só SELF_ONLY e até 5 contas/24h). Inbox Draft não define caption via API.",
        },
        "instagram": {
            "configured": bool(
                os.environ.get("INSTAGRAM_ACCESS_TOKEN")
                and os.environ.get("INSTAGRAM_IG_USER_ID")
                and os.environ.get("INSTAGRAM_PUBLIC_MEDIA_BASE_URL")
            ),
            "api": "Instagram Graph / Content Publishing API",
            "notes": "Exige conta Profissional (Business/Creator), App Review (instagram_business_content_publish) e vídeo em HTTPS público.",
        },
    }


def _require_gate(item: dict[str, Any]) -> None:
    if not item.get("gate_approved_by_user"):
        raise PermissionError(
            f"Portão 6 pendente para '{item.get('title')}'. Aprove explicitamente antes de publicar via API."
        )


def _normalize_publish_at(raw: str | None, timezone_name: str = "America/Bahia") -> str | None:
    if not raw:
        return None
    dt_obj = parse_scheduled_datetime(raw, tz_name=timezone_name)
    return dt_obj.isoformat()


def publish_youtube(item: dict[str, Any], *, dry_run: bool = True, timezone_name: str = "America/Bahia") -> dict[str, Any]:
    _require_gate(item)
    category_id = str(item.get("category_id") or os.environ.get("YOUTUBE_CATEGORY_ID", "27"))
    publish_at = _normalize_publish_at(item.get("scheduled_for"), timezone_name) if item.get("mode") == "scheduled" else None
    thumb_path = item.get("thumbnail_path")
    if dry_run:
        return {
            "platform": "youtube",
            "dry_run": True,
            "endpoint": "videos.insert",
            "categoryId": category_id,
            "privacyStatus": "private" if publish_at else os.environ.get("YOUTUBE_DEFAULT_PRIVACY", "private"),
            "publishAt": publish_at,
            "thumbnail_path": thumb_path,
        }
    token_file = os.environ.get("YOUTUBE_TOKEN_FILE")
    if not token_file or not Path(token_file).exists():
        raise RuntimeError("YOUTUBE_TOKEN_FILE não configurado ou inexistente. Configure OAuth conforme docs/SOCIAL_APIS.md.")

    from google.auth.transport.requests import Request  # type: ignore
    from google.oauth2.credentials import Credentials  # type: ignore
    from googleapiclient.discovery import build  # type: ignore
    from googleapiclient.http import MediaFileUpload  # type: ignore

    scopes = [
        "https://www.googleapis.com/auth/youtube.upload",
        "https://www.googleapis.com/auth/youtube",
    ]
    creds = Credentials.from_authorized_user_file(token_file, scopes)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        Path(token_file).write_text(creds.to_json(), encoding="utf-8")
    elif creds.expired:
        raise RuntimeError("Token OAuth do YouTube expirado e sem refresh_token. Refaça a autorização OAuth.")

    youtube = build("youtube", "v3", credentials=creds)
    body: dict[str, Any] = {
        "snippet": {
            "title": item["title"],
            "description": item.get("description", ""),
            "tags": item.get("tags", []),
            "categoryId": category_id,
        },
        "status": {
            "privacyStatus": os.environ.get("YOUTUBE_DEFAULT_PRIVACY", "private"),
        },
    }
    if publish_at:
        body["status"]["privacyStatus"] = "private"
        body["status"]["publishAt"] = publish_at

    media = MediaFileUpload(item["media_path"], chunksize=-1, resumable=True)
    resp = youtube.videos().insert(part="snippet,status", body=body, media_body=media).execute()
    video_id = resp.get("id")

    thumbnail_uploaded = False
    if video_id and thumb_path and Path(thumb_path).is_file():
        thumb_media = MediaFileUpload(str(thumb_path))
        youtube.thumbnails().set(videoId=video_id, media_body=thumb_media).execute()
        thumbnail_uploaded = True

    return {
        "platform": "youtube",
        "external_post_id": video_id,
        "categoryId": category_id,
        "thumbnail_uploaded": thumbnail_uploaded,
        "dry_run": False,
    }


def publish_tiktok(
    item: dict[str, Any],
    *,
    dry_run: bool = True,
    poll_interval_sec: float = 5.0,
    max_poll_attempts: int = 12,
) -> dict[str, Any]:
    _require_gate(item)
    mode = os.environ.get("TIKTOK_POST_MODE", "inbox_draft")
    endpoint = (
        "https://open.tiktokapis.com/v2/post/publish/video/init/"
        if mode == "direct_post"
        else "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"
    )
    if dry_run:
        return {
            "platform": "tiktok",
            "dry_run": True,
            "post_mode": mode,
            "endpoint": endpoint,
            "steps": [
                f"POST {endpoint}",
                "PUT upload_url (chunks 5–64 MB com Content-Range)",
                "POST https://open.tiktokapis.com/v2/post/publish/status/fetch/",
            ],
            "reminder": "Direct Post exige auditoria prévia do app; consulte /v2/post/creator_info/query/ antes de exibir opções.",
        }
    token = os.environ.get("TIKTOK_ACCESS_TOKEN")
    if not token:
        raise RuntimeError("TIKTOK_ACCESS_TOKEN ausente. Consulte docs/SOCIAL_APIS.md.")

    import requests  # type: ignore

    media_path = Path(item["media_path"])
    file_size = media_path.stat().st_size
    chunk_size, total_chunks = compute_tiktok_chunk_plan(file_size)
    payload: dict[str, Any] = {
        "source_info": {
            "source": "FILE_UPLOAD",
            "video_size": file_size,
            "chunk_size": chunk_size,
            "total_chunk_count": total_chunks,
        }
    }
    if mode == "direct_post":
        payload["post_info"] = {"title": item["title"], "privacy_level": "SELF_ONLY"}

    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"}
    init_resp = requests.post(endpoint, headers=headers, json=payload, timeout=30)
    init_resp.raise_for_status()
    init_json = init_resp.json()
    data = init_json.get("data") or {}
    upload_url = data.get("upload_url")
    publish_id = data.get("publish_id")
    if not upload_url or not publish_id:
        raise RuntimeError(f"Resposta inesperada do init do TikTok (faltam upload_url/publish_id): {init_json}")

    # Envio real dos bytes em chunks válidos (5–64 MB para arquivos > 64 MB)
    with media_path.open("rb") as fh:
        for idx in range(total_chunks):
            start = idx * chunk_size
            read_size = (file_size - start) if idx == total_chunks - 1 else chunk_size
            chunk = fh.read(read_size)
            end = start + len(chunk) - 1
            put_resp = requests.put(
                upload_url,
                headers={
                    "Content-Type": "video/mp4",
                    "Content-Length": str(len(chunk)),
                    "Content-Range": f"bytes {start}-{end}/{file_size}",
                },
                data=chunk,
                timeout=120,
            )
            put_resp.raise_for_status()

    # Consulta status do processamento
    status_info: dict[str, Any] = {}
    for attempt in range(max_poll_attempts):
        st_resp = requests.post(
            "https://open.tiktokapis.com/v2/post/publish/status/fetch/",
            headers=headers,
            json={"publish_id": publish_id},
            timeout=30,
        )
        st_resp.raise_for_status()
        status_info = (st_resp.json().get("data") or {})
        state = str(status_info.get("status") or "").upper()
        if state in {"PUBLISH_COMPLETE", "SEND_TO_USER_INBOX"}:
            break
        if state == "FAILED":
            raise RuntimeError(f"Publicação TikTok falhou: {status_info}")
        if attempt < max_poll_attempts - 1:
            time.sleep(poll_interval_sec)

    return {
        "platform": "tiktok",
        "dry_run": False,
        "publish_id": publish_id,
        "chunks_uploaded": total_chunks,
        "chunk_size_bytes": chunk_size,
        "status": status_info,
    }


def publish_instagram(
    item: dict[str, Any],
    *,
    dry_run: bool = True,
    poll_interval_sec: float = 5.0,
    max_poll_attempts: int = 24,
) -> dict[str, Any]:
    _require_gate(item)
    ig_user = os.environ.get("INSTAGRAM_IG_USER_ID", "<IG_USER_ID>")
    base_url = os.environ.get("INSTAGRAM_PUBLIC_MEDIA_BASE_URL", "").rstrip("/")
    video_name = Path(item["media_path"]).name
    public_url = f"{base_url}/{video_name}" if base_url else "<HTTPS_PUBLICO_OBRIGATORIO>"
    if dry_run:
        return {
            "platform": "instagram",
            "dry_run": True,
            "steps": [
                f"POST https://graph.facebook.com/v21.0/{ig_user}/media (media_type=REELS, video_url={public_url})",
                "GET /{creation_id}?fields=status_code até FINISHED",
                f"POST https://graph.facebook.com/v21.0/{ig_user}/media_publish",
            ],
        }
    token = os.environ.get("INSTAGRAM_ACCESS_TOKEN")
    if not (token and os.environ.get("INSTAGRAM_IG_USER_ID") and base_url):
        raise RuntimeError("INSTAGRAM_ACCESS_TOKEN, INSTAGRAM_IG_USER_ID e INSTAGRAM_PUBLIC_MEDIA_BASE_URL são obrigatórios.")

    import requests  # type: ignore

    create = requests.post(
        f"https://graph.facebook.com/v21.0/{ig_user}/media",
        data={
            "media_type": "REELS",
            "video_url": public_url,
            "caption": item.get("description") or item["title"],
            "access_token": token,
        },
        timeout=30,
    )
    create.raise_for_status()
    creation_id = create.json().get("id")
    if not creation_id:
        raise RuntimeError(f"Resposta inesperada ao criar container Reels: {create.json()}")

    status_code = "IN_PROGRESS"
    for attempt in range(max_poll_attempts):
        poll = requests.get(
            f"https://graph.facebook.com/v21.0/{creation_id}",
            params={"fields": "status_code,status", "access_token": token},
            timeout=30,
        )
        poll.raise_for_status()
        poll_data = poll.json()
        status_code = str(poll_data.get("status_code") or "").upper()
        if status_code == "FINISHED":
            break
        if status_code in {"ERROR", "EXPIRED"}:
            raise RuntimeError(f"Container Instagram falhou ({status_code}): {poll_data}")
        if attempt < max_poll_attempts - 1:
            time.sleep(poll_interval_sec)

    if status_code != "FINISHED":
        return {
            "platform": "instagram",
            "dry_run": False,
            "creation_id": creation_id,
            "status_code": status_code,
            "published": False,
            "note": "Container ainda em processamento; aguarde FINISHED antes de publicar novamente.",
        }

    pub = requests.post(
        f"https://graph.facebook.com/v21.0/{ig_user}/media_publish",
        data={"creation_id": creation_id, "access_token": token},
        timeout=30,
    )
    pub.raise_for_status()
    return {
        "platform": "instagram",
        "dry_run": False,
        "creation_id": creation_id,
        "external_post_id": pub.json().get("id"),
        "status_code": status_code,
        "published": True,
    }


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Adaptadores oficiais opt-in para redes sociais.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="Verifica variáveis de ambiente configuradas (sem expor segredos).")
    p_pub = sub.add_parser("dispatch", help="Envia item aprovado da fila (dry-run por padrão).")
    p_pub.add_argument("--queue", default="work/schedule_queue.json")
    p_pub.add_argument("--id", required=True)
    p_pub.add_argument("--execute", action="store_true", help="Executa chamada real à API (exige Portão 6 aprovado e credenciais).")

    args = parser.parse_args()
    if args.command == "doctor":
        import json

        print(json.dumps(check_credentials(), ensure_ascii=False, indent=2))
        return 0

    queue = load_json(Path(args.queue))
    item = next((i for i in queue.get("items", []) if i["id"] == args.id), None)
    if not item:
        raise SystemExit(f"Item não encontrado na fila: {args.id}")
    dry_run = not args.execute
    adapters = {"youtube": publish_youtube, "tiktok": publish_tiktok, "instagram": publish_instagram}
    result = adapters[item["platform"]](item, dry_run=dry_run)
    import json

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
