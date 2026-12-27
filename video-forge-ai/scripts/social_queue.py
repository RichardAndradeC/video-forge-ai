#!/usr/bin/env python3
"""Módulo E — Fila Local de Agendamento e Calendário Exportável (Funciona no Dia 1).

Não exige OAuth nem aprovação externa: gerencia fila em JSON validado por schema,
fuso horário padrão `America/Bahia`, exporta CSV e calendário `.ics`.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import os
import uuid
from pathlib import Path
from typing import Any

from common import configure_utf8, load_json, save_json, validate_against_schema

DEFAULT_QUEUE_PATH = Path("work/schedule_queue.json")


def load_or_init_queue(path: Path, timezone: str = "America/Bahia") -> dict[str, Any]:
    if path.exists():
        return load_json(path)
    return {
        "schema_version": "1.0.0",
        "timezone": timezone,
        "default_mode": os.environ.get("VF_PUBLISH_MODE", "local_only"),
        "items": [],
    }


def add_item(
    queue_path: Path,
    *,
    title: str,
    media_path: str,
    platform: str,
    scheduled_for: str,
    fmt: str = "9:16",
    mode: str = "local_only",
    description: str = "",
    tags: list[str] | None = None,
    gate_approved: bool = False,
) -> dict[str, Any]:
    queue = load_or_init_queue(queue_path)
    status = "queued" if mode == "local_only" else ("scheduled" if gate_approved else "awaiting_gate")
    item = {
        "id": uuid.uuid4().hex[:10],
        "title": title[:150],
        "description": description,
        "tags": tags or [],
        "media_path": media_path,
        "platform": platform,
        "format": fmt,
        "mode": mode,
        "status": status,
        "scheduled_for": scheduled_for,
        "gate_approved_by_user": gate_approved,
        "chapters_path": None,
        "external_post_id": None,
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    queue["items"].append(item)
    errors = validate_against_schema(queue, "schedule_queue.schema.json")
    if errors:
        raise ValueError(f"Fila inválida: {errors}")
    save_json(queue_path, queue)
    return item


def escape_ics_text(value: str) -> str:
    """Escapa texto para campos TEXT do iCalendar (RFC 5545)."""
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace("\r\n", "\\n")
        .replace("\r", "\\n")
        .replace("\n", "\\n")
        .replace(";", "\\;")
        .replace(",", "\\,")
    )


def parse_scheduled_datetime(raw: str, tz_name: str = "America/Bahia") -> dt.datetime:
    """Interpreta ISO-8601 exigindo offset explícito ou aplicando ZoneInfo(tz_name)."""
    dt_obj = dt.datetime.fromisoformat(raw)
    if dt_obj.tzinfo is not None:
        return dt_obj
    try:
        from zoneinfo import ZoneInfo

        return dt_obj.replace(tzinfo=ZoneInfo(tz_name))
    except Exception as exc:
        raise ValueError(
            f"Datetime sem fuso horário ('{raw}') e base IANA '{tz_name}' indisponível. "
            "Informe offset explícito (ex.: -03:00) ou instale o pacote `tzdata`."
        ) from exc


def export_ics(queue: dict[str, Any], out_path: Path) -> None:
    tz_name = str(queue.get("timezone", "America/Bahia"))
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//video-forge-ai//Calendario Local//PT-BR",
        f"X-WR-TIMEZONE:{escape_ics_text(tz_name)}",
    ]
    for item in queue.get("items", []):
        dt_obj = parse_scheduled_datetime(item["scheduled_for"], tz_name=tz_name)
        stamp = dt_obj.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        summary = escape_ics_text(f"[{item['platform'].upper()}] {item['title']}")
        description = escape_ics_text(
            f"Modo: {item['mode']} | Status: {item['status']} | Arquivo: {item['media_path']}"
        )
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{item['id']}@video-forge-ai.local",
                f"DTSTAMP:{dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')}",
                f"DTSTART:{stamp}",
                f"SUMMARY:{summary}",
                f"DESCRIPTION:{description}",
                "END:VEVENT",
            ]
        )
    lines.append("END:VCALENDAR")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")


def export_csv(queue: dict[str, Any], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fields = ["id", "platform", "format", "title", "scheduled_for", "mode", "status", "gate_approved_by_user", "media_path"]
    with out_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for item in queue.get("items", []):
            writer.writerow({k: item.get(k, "") for k in fields})


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Fila local de agendamento e exportação ICS/CSV.")
    parser.add_argument("--queue", default=str(DEFAULT_QUEUE_PATH))
    sub = parser.add_subparsers(dest="command", required=True)

    p_add = sub.add_parser("add", help="Adiciona vídeo à fila local.")
    p_add.add_argument("--title", required=True)
    p_add.add_argument("--file", required=True)
    p_add.add_argument("--platform", choices=["youtube", "tiktok", "instagram"], required=True)
    p_add.add_argument("--format", choices=["9:16", "16:9"], default="9:16")
    p_add.add_argument("--scheduled-for", required=True, help="ISO-8601 (ex.: 2026-12-28T18:00:00-03:00).")
    p_add.add_argument("--mode", choices=["local_only", "draft", "scheduled"], default="local_only")
    p_add.add_argument("--description", default="")
    p_add.add_argument("--tags", default="")
    p_add.add_argument("--approve-gate", action="store_true")

    sub.add_parser("list", help="Lista itens da fila.")

    p_ics = sub.add_parser("export-ics", help="Exporta calendário .ics.")
    p_ics.add_argument("--out", default="out/calendario.ics")

    p_csv = sub.add_parser("export-csv", help="Exporta fila como CSV.")
    p_csv.add_argument("--out", default="out/calendario.csv")

    args = parser.parse_args()
    qpath = Path(args.queue)

    if args.command == "add":
        tags = [t.strip() for t in args.tags.split(",") if t.strip()]
        item = add_item(
            qpath,
            title=args.title,
            media_path=args.file,
            platform=args.platform,
            scheduled_for=args.scheduled_for,
            fmt=args.format,
            mode=args.mode,
            description=args.description,
            tags=tags,
            gate_approved=args.approve_gate,
        )
        print(f"[OK] Item adicionado: {item['id']} ({item['platform']}, status={item['status']}).")
        return 0

    queue = load_or_init_queue(qpath)
    if args.command == "list":
        for it in queue["items"]:
            print(f"- {it['id']} | {it['platform']} | {it['scheduled_for']} | {it['status']} | {it['title']}")
        return 0

    if args.command == "export-ics":
        export_ics(queue, Path(args.out))
        print(f"[OK] Calendário ICS exportado: {args.out}")
        return 0

    export_csv(queue, Path(args.out))
    print(f"[OK] CSV exportado: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
