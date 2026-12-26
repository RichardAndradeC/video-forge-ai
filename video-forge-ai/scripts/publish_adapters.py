#!/usr/bin/env python3
"""Módulo E — Adaptadores Oficiais (OPT-IN) para YouTube, TikTok e Instagram.

Regras obrigatórias:
- Todas as credenciais vêm exclusivamente de variáveis de ambiente (`.env` fora do Git).
- Nunca envia nada sem `gate_approved_by_user=True` (Portão 6).
- Transparência total sobre requisitos de OAuth, auditoria (TikTok Direct Post)
  e conta Profissional + URL HTTPS pública (Instagram Reels).
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Any

from common import configure_utf8, load_json


def check_credentials() -> dict[str, dict[str, Any]]:
    """Diagnostica quais integrações oficiais têm variáveis configuradas (sem exibir valores)."""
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


def publish_youtube(item: dict[str, Any], *, dry_run: bool = True) -> dict[str, Any]:
    _require_gate(item)
    if dry_run:
        return {
            "platform": "youtube",
            "dry_run": True,
            "endpoint": "videos.insert",
            "privacyStatus": os.environ.get("YOUTUBE_DEFAULT_PRIVACY", "private"),
            "publishAt": item.get("scheduled_for") if item.get("mode") == "scheduled" else None,
        }
    token_file = os.environ.get("YOUTUBE_TOKEN_FILE")
    if not token_file or not Path(token_file).exists():
        raise RuntimeError("YOUTUBE_TOKEN_FILE não configurado ou inexistente. Configure OAuth conforme docs/SOCIAL_APIS.md.")

    from google.oauth2.credentials import Credentials  # type: ignore
    from googleapiclient.discovery import build  # type: ignore
    from googleapiclient.http import MediaFileUpload  # type: ignore

    creds = Credentials.from_authorized_user_file(token_file, ["https://www.googleapis.com/auth/youtube.upload"])
    youtube = build("youtube", "v3", credentials=creds)
    body: dict[str, Any] = {
        "snippet": {
            "title": item["title"],
            "description": item.get("description", ""),
            "tags": item.get("tags", []),
            "categoryId": "27",
        },
        "status": {
            "privacyStatus": os.environ.get("YOUTUBE_DEFAULT_PRIVACY", "private"),
        },
    }
    if item.get("mode") == "scheduled" and item.get("scheduled_for"):
        body["status"]["privacyStatus"] = "private"
        body["status"]["publishAt"] = item["scheduled_for"]

    media = MediaFileUpload(item["media_path"], chunksize=-1, resumable=True)
    resp = youtube.videos().insert(part="snippet,status", body=body, media_body=media).execute()
    return {"platform": "youtube", "external_post_id": resp.get("id"), "dry_run": False}


def publish_tiktok(item: dict[str, Any], *, dry_run: bool = True) -> dict[str, Any]:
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
            "reminder": "Direct Post exige auditoria prévia do app; consulte /v2/post/creator_info/query/ antes de exibir opções.",
        }
    token = os.environ.get("TIKTOK_ACCESS_TOKEN")
    if not token:
        raise RuntimeError("TIKTOK_ACCESS_TOKEN ausente. Consulte docs/SOCIAL_APIS.md.")

    import requests  # type: ignore

    file_size = Path(item["media_path"]).stat().st_size
    payload: dict[str, Any] = {
        "source_info": {
            "source": "FILE_UPLOAD",
            "video_size": file_size,
            "chunk_size": file_size,
            "total_chunk_count": 1,
        }
    }
    if mode == "direct_post":
        payload["post_info"] = {"title": item["title"], "privacy_level": "SELF_ONLY"}

    resp = requests.post(
        endpoint,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"},
        json=payload,
        timeout=30,
    )
    resp.raise_for_status()
    return {"platform": "tiktok", "dry_run": False, "init_response": resp.json()}


def publish_instagram(item: dict[str, Any], *, dry_run: bool = True) -> dict[str, Any]:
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
    return {"platform": "instagram", "dry_run": False, "creation_id": creation_id, "note": "Aguarde status_code=FINISHED antes de chamar media_publish."}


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
