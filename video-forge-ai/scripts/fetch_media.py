#!/usr/bin/env python3
"""Busca e baixa mídia real licenciada (Wikimedia Commons e NASA Images API).

100% grátis, sem chave obrigatória e com registro automático de atribuições
(`attributions.json` e `ATRIBUICOES_PROJETO.md`) para preservar créditos CC BY.
"""

from __future__ import annotations

import argparse
import json
import re
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from common import configure_utf8, save_json

USER_AGENT = "video-forge-ai/1.0 (https://github.com/local/video-forge-ai; educational documentary tool)"
ALLOWED_LICENSE_TOKENS = ("public domain", "cc0", "cc-by", "cc by", "pd-", "no restrictions")


def _get_json(url: str, timeout: int = 12) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:48] or "media"


RESTRICTED_LICENSE_RE = re.compile(
    r"(?<![a-z])(nc|nd|non[\s_-]?commercial|no[\s_-]?derivatives|non[\s_-]?free|fair\s+use)(?![a-z])"
)


def is_license_allowed(license_name: str) -> bool:
    low = (license_name or "").strip().lower()
    if not low:
        return False
    if RESTRICTED_LICENSE_RE.search(low):
        return False
    return any(tok in low for tok in ALLOWED_LICENSE_TOKENS)


def search_wikimedia(query: str, limit: int = 5) -> list[dict[str, Any]]:
    params = urllib.parse.urlencode(
        {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrnamespace": "6",
            "gsrsearch": f"{query} filetype:bitmap",
            "gsrlimit": str(max(1, min(limit, 20))),
            "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata",
            "iiurlwidth": "1600",
        }
    )
    data = _get_json(f"https://commons.wikimedia.org/w/api.php?{params}")
    pages = (data.get("query") or {}).get("pages") or {}
    results: list[dict[str, Any]] = []
    for page in pages.values():
        infos = page.get("imageinfo") or []
        if not infos:
            continue
        ii = infos[0]
        mime = ii.get("mime", "")
        if mime not in {"image/jpeg", "image/png", "image/webp"}:
            continue
        meta = ii.get("extmetadata") or {}
        lic = (meta.get("LicenseShortName") or {}).get("value", "")
        artist = re.sub(r"<[^>]+>", "", (meta.get("Artist") or {}).get("value", "Desconhecido")).strip()
        if not is_license_allowed(lic):
            continue
        results.append(
            {
                "source": "wikimedia_commons",
                "title": page.get("title", ""),
                "url": ii.get("thumburl") or ii.get("url"),
                "page_url": ii.get("descriptionurl", ""),
                "width": int(ii.get("width") or 0),
                "height": int(ii.get("height") or 0),
                "mime": mime,
                "license": lic,
                "author": artist,
            }
        )
    return results


def search_nasa(query: str, limit: int = 5) -> list[dict[str, Any]]:
    params = urllib.parse.urlencode({"q": query, "media_type": "image", "page_size": str(max(1, min(limit, 20)))})
    data = _get_json(f"https://images-api.nasa.gov/search?{params}")
    items = (data.get("collection") or {}).get("items") or []
    results: list[dict[str, Any]] = []
    for item in items:
        meta_list = item.get("data") or []
        links = item.get("links") or []
        if not meta_list or not links:
            continue
        m = meta_list[0]
        img_url = next((l.get("href") for l in links if l.get("render") == "image"), None)
        if not img_url:
            continue
        nasa_id = m.get("nasa_id", "")
        results.append(
            {
                "source": "nasa_images",
                "title": m.get("title", nasa_id),
                "url": img_url,
                "page_url": f"https://images.nasa.gov/details/{nasa_id}",
                "width": 0,
                "height": 0,
                "mime": "image/jpeg",
                "license": "Public Domain (NASA)",
                "author": m.get("center") or "NASA",
            }
        )
    return results


def download_item(item: dict[str, Any], out_dir: Path, filename: str | None = None) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    ext = ".png" if item.get("mime") == "image/png" else ".jpg"
    fname = filename or f"{item['source']}_{_slugify(item['title'])}{ext}"
    dest = out_dir / fname
    req = urllib.request.Request(item["url"], headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=25) as resp:
        dest.write_bytes(resp.read())
    return dest


def write_attributions_md(records: list[dict[str, Any]], out_path: Path) -> None:
    lines = [
        "# Atribuições de Mídia Baixada",
        "",
        "| Arquivo | Fonte | Autor | Licença | Página Original |",
        "| --- | --- | --- | --- | --- |",
    ]
    for r in records:
        lines.append(
            f"| `{r['local_file']}` | {r['source']} | {r['author']} | **{r['license']}** | {r['page_url']} |"
        )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Busca e baixa mídia licenciada (NASA / Wikimedia Commons).")
    parser.add_argument("query", help="Termo de busca (ex.: 'Suez Canal Ever Given NASA').")
    parser.add_argument("--source", choices=["both", "nasa", "wikimedia"], default="both")
    parser.add_argument("--limit", type=int, default=4)
    parser.add_argument("--download", type=int, default=0, help="Quantidade máxima de arquivos a baixar automaticamente (0 = apenas listar).")
    parser.add_argument("--out", default="work/fotos")
    args = parser.parse_args()

    found: list[dict[str, Any]] = []
    if args.source in {"both", "nasa"}:
        try:
            found.extend(search_nasa(args.query, limit=args.limit))
        except Exception as exc:
            print(f"[AVISO] Falha na busca NASA: {exc}")
    if args.source in {"both", "wikimedia"}:
        try:
            found.extend(search_wikimedia(args.query, limit=args.limit))
        except Exception as exc:
            print(f"[AVISO] Falha na busca Wikimedia: {exc}")

    if not found:
        print("[INFO] Nenhum item com licença aberta compatível encontrado.")
        return 0

    out_dir = Path(args.out).resolve()
    if args.download <= 0:
        print(json.dumps(found, ensure_ascii=False, indent=2))
        return 0

    saved: list[dict[str, Any]] = []
    for item in found[: args.download]:
        dest = download_item(item, out_dir)
        rec = dict(item)
        rec["local_file"] = dest.name
        saved.append(rec)
        print(f"[OK] Baixado: {dest.name} ({item['license']})")

    ledger_path = out_dir / "attributions.json"
    existing = json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path.exists() else []
    merged = existing + saved
    save_json(ledger_path, merged)
    write_attributions_md(merged, out_dir / "ATRIBUICOES_PROJETO.md")
    print(f"[OK] Créditos registrados em {out_dir}/ATRIBUICOES_PROJETO.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
