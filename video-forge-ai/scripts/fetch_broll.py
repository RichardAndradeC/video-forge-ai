#!/usr/bin/env python3
"""Buscador opcional de B-roll em vídeo gratuito (Pexels e Pixabay).

Requer chaves gratuitas em variáveis de ambiente (nunca commitadas):
- PEXELS_API_KEY (https://www.pexels.com/api/)
- PIXABAY_API_KEY (https://pixabay.com/api/docs/)

Quando nenhuma chave estiver configurada, informa com transparência e indica o
fallback imediato sem chave (`scripts/fetch_media.py` — NASA / Wikimedia Commons).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from common import configure_utf8, load_project_env, save_json

USER_AGENT = "video-forge-ai/2.0 (broll fetcher)"


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:40] or "broll"


def _get_json(url: str, headers: dict[str, str] | None = None, timeout: int = 12) -> Any:
    hdrs = {"User-Agent": USER_AGENT}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def matches_orientation(width: int, height: int, orientation: str) -> bool:
    if width <= 0 or height <= 0:
        return False
    if orientation == "any":
        return True
    if orientation == "portrait":
        return height > width
    if orientation == "landscape":
        return width > height
    if orientation == "square":
        return abs(width - height) <= max(width, height) * 0.1
    return True


def parse_pexels_videos(payload: dict[str, Any], orientation: str = "portrait") -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for v in payload.get("videos", []):
        files = [f for f in v.get("video_files", []) if f.get("file_type") == "video/mp4" and f.get("link")]
        if not files:
            continue
        # Prefere maior resolução até 1920px no maior lado
        files.sort(key=lambda f: int(f.get("width", 0)) * int(f.get("height", 0)), reverse=True)
        chosen = next((f for f in files if max(int(f.get("width", 0)), int(f.get("height", 0))) <= 1920), files[0])
        w, h = int(chosen.get("width", 0)), int(chosen.get("height", 0))
        if not matches_orientation(w, h, orientation):
            continue
        items.append(
            {
                "source": "pexels",
                "id": str(v.get("id", "")),
                "url": chosen["link"],
                "page_url": v.get("url", ""),
                "width": w,
                "height": h,
                "duration_sec": float(v.get("duration") or 0.0),
                "author": (v.get("user") or {}).get("name", "Pexels Creator"),
                "license": "Pexels License (gratuita)",
            }
        )
    return items


def parse_pixabay_videos(payload: dict[str, Any], orientation: str = "landscape") -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for hit in payload.get("hits", []):
        videos = hit.get("videos") or {}
        chosen = videos.get("large") or videos.get("medium") or videos.get("small")
        if not chosen or not chosen.get("url"):
            continue
        w, h = int(chosen.get("width", 0)), int(chosen.get("height", 0))
        if not matches_orientation(w, h, orientation):
            continue
        items.append(
            {
                "source": "pixabay",
                "id": str(hit.get("id", "")),
                "url": chosen["url"],
                "page_url": hit.get("pageURL", ""),
                "width": w,
                "height": h,
                "duration_sec": float(hit.get("duration") or 0.0),
                "author": hit.get("user", "Pixabay Creator"),
                "license": "Pixabay Content License (gratuita)",
            }
        )
    return items


def write_broll_attributions(records: list[dict[str, Any]], out_path: Path) -> None:
    lines = [
        "# Atribuições de B-roll em Vídeo",
        "",
        "| Arquivo | Fonte | Autor | Licença | Resolução | Página Original |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for r in records:
        lines.append(
            f"| `{r['local_file']}` | {r['source']} | {r['author']} | {r['license']} | {r['width']}x{r['height']} | {r['page_url']} |"
        )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Busca e baixa B-roll MP4 gratuito via Pexels / Pixabay.")
    parser.add_argument("query", nargs="?", help="Palavra-chave (ex.: 'cargo ship ocean').")
    parser.add_argument("--provider", choices=["auto", "pexels", "pixabay"], default="auto")
    parser.add_argument("--orientation", choices=["portrait", "landscape", "square", "any"], default="portrait")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--download", type=int, default=0, help="Quantidade a baixar (0 = apenas listar).")
    parser.add_argument("--out", default="work/broll")
    parser.add_argument("--doctor", action="store_true", help="Mostra quais chaves opcionais estão configuradas.")
    args = parser.parse_args()

    load_project_env()
    has_pexels = bool(os.environ.get("PEXELS_API_KEY"))
    has_pixabay = bool(os.environ.get("PIXABAY_API_KEY"))

    if args.doctor:
        print(json.dumps({"pexels_configured": has_pexels, "pixabay_configured": has_pixabay}, indent=2))
        return 0

    if not args.query:
        parser.error("Informe uma palavra-chave ou use --doctor.")

    if not (has_pexels or has_pixabay):
        print("[INFO] Nenhuma chave PEXELS_API_KEY ou PIXABAY_API_KEY configurada no ambiente.")
        print("Configure uma chave gratuita no `.env` ou use o buscador sem chave:")
        print(f"  python scripts/fetch_media.py \"{args.query}\" --source both --download 3")
        return 2

    results: list[dict[str, Any]] = []
    if args.provider in {"auto", "pexels"} and has_pexels:
        params = urllib.parse.urlencode({"query": args.query, "per_page": str(args.limit), "orientation": args.orientation})
        try:
            payload = _get_json(
                f"https://api.pexels.com/videos/search?{params}",
                headers={"Authorization": os.environ["PEXELS_API_KEY"]},
            )
            results.extend(parse_pexels_videos(payload, orientation=args.orientation))
        except Exception as exc:
            print(f"[AVISO] Erro na consulta Pexels: {exc}")

    if args.provider in {"auto", "pixabay"} and has_pixabay:
        params = urllib.parse.urlencode(
            {"key": os.environ["PIXABAY_API_KEY"], "q": args.query, "per_page": str(max(3, args.limit))}
        )
        try:
            payload = _get_json(f"https://pixabay.com/api/videos/?{params}")
            results.extend(parse_pixabay_videos(payload, orientation=args.orientation))
        except Exception as exc:
            print(f"[AVISO] Erro na consulta Pixabay: {exc}")

    if args.download <= 0:
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[dict[str, Any]] = []
    for item in results[: args.download]:
        fname = f"{item['source']}_{_slugify(args.query)}_{item['id']}.mp4"
        dest = out_dir / fname
        req = urllib.request.Request(item["url"], headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=45) as resp:
            dest.write_bytes(resp.read())
        rec = dict(item)
        rec["local_file"] = fname
        saved.append(rec)
        print(f"[OK] Baixado: {dest.name} ({item['width']}x{item['height']}, {item['duration_sec']}s)")

    if saved:
        ledger_path = out_dir / "broll_attributions.json"
        existing = json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path.exists() else []
        merged = existing + saved
        save_json(ledger_path, merged)
        write_broll_attributions(merged, out_dir / "ATRIBUICOES_BROLL.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
