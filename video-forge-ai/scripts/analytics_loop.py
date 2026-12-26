#!/usr/bin/env python3
"""Módulo E — Loop de Feedback por Desempenho e Atualização de `learnings.md`.

Importa CSV de métricas reais (ou exportadas manualmente das plataformas — funciona
desde o dia 1 sem aprovação de API), calcula KPIs, valida contra schema e gera
relatório + Aprendizados Ativos para guiar os próximos roteiros e edições.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
from collections import defaultdict
from pathlib import Path
from typing import Any

from common import configure_utf8, save_json, validate_against_schema


def _to_int(val: str | None) -> int:
    try:
        return int(float(val or 0))
    except ValueError:
        return 0


def _to_float(val: str | None) -> float:
    try:
        return float(val or 0.0)
    except ValueError:
        return 0.0


def load_metrics_csv(csv_path: Path) -> list[dict[str, Any]]:
    videos: list[dict[str, Any]] = []
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            ctr_raw = (row.get("ctr_pct") or "").strip()
            videos.append(
                {
                    "video_id": (row.get("video_id") or "").strip(),
                    "title": (row.get("title") or "").strip(),
                    "platform": (row.get("platform") or "youtube").strip().lower(),
                    "format": (row.get("format") or "9:16").strip(),
                    "published_at": (row.get("published_at") or "").strip(),
                    "hook_style": (row.get("hook_style") or "nao_classificado").strip(),
                    "duration_sec": _to_float(row.get("duration_sec")),
                    "views": _to_int(row.get("views")),
                    "hook_retention_pct": _to_float(row.get("hook_retention_pct")),
                    "avg_watch_time_sec": _to_float(row.get("avg_watch_time_sec")),
                    "completion_rate_pct": _to_float(row.get("completion_rate_pct")),
                    "likes": _to_int(row.get("likes")),
                    "comments": _to_int(row.get("comments")),
                    "saves": _to_int(row.get("saves")),
                    "shares": _to_int(row.get("shares")),
                    "ctr_pct": _to_float(ctr_raw) if ctr_raw != "" else None,
                }
            )
    return videos


def analyze_metrics(videos: list[dict[str, Any]], timezone: str = "America/Bahia") -> dict[str, Any]:
    if not videos:
        return {
            "schema_version": "1.0.0",
            "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "timezone": timezone,
            "summary": {
                "total_videos": 0,
                "total_views": 0,
                "avg_hook_retention_pct": 0.0,
                "avg_watch_time_sec": 0.0,
                "avg_completion_rate_pct": 0.0,
                "engagement_rate_pct": 0.0,
                "best_posting_window": "Sem dados suficientes",
            },
            "videos": [],
            "recommendations": ["Registre ao menos 3 vídeos publicados para gerar recomendações estatísticas."],
        }

    total_views = sum(v["views"] for v in videos)
    total_eng = sum(v["likes"] + v["comments"] + v["saves"] + v["shares"] for v in videos)
    avg_hook = sum(v["hook_retention_pct"] for v in videos) / len(videos)
    avg_watch = sum(v["avg_watch_time_sec"] for v in videos) / len(videos)
    avg_comp = sum(v["completion_rate_pct"] for v in videos) / len(videos)
    eng_rate = (total_eng / total_views * 100.0) if total_views > 0 else 0.0

    # Melhor estilo de hook por retenção inicial
    by_hook: dict[str, list[float]] = defaultdict(list)
    by_hour: dict[str, list[int]] = defaultdict(list)
    for v in videos:
        by_hook[v["hook_style"]].append(v["hook_retention_pct"])
        if "T" in v["published_at"]:
            hour = v["published_at"].split("T", 1)[1][:2]
            by_hour[f"{hour}:00"].append(v["views"])

    best_hook = max(by_hook.items(), key=lambda item: sum(item[1]) / len(item[1]))[0]
    best_hook_val = sum(by_hook[best_hook]) / len(by_hook[best_hook])
    best_window = (
        max(by_hour.items(), key=lambda item: sum(item[1]) / len(item[1]))[0]
        if by_hour
        else "Definir após 5+ publicações"
    )

    recommendations = [
        f"Priorizar o padrão de gancho '{best_hook}' (retenção média nos primeiros 3s: {best_hook_val:.1f}%).",
        f"Concentrar testes principais próximos da janela {best_window} ({timezone}).",
    ]
    if avg_hook < 65.0:
        recommendations.append("Retenção do hook abaixo de 65%: abrir com contradição visual mais direta nos primeiros 1,5s.")
    if avg_comp < 35.0:
        recommendations.append("Taxa de conclusão abaixo de 35%: reduzir duração ou inserir quebra de padrão a cada 4–6 segundos.")
    if eng_rate >= 6.0:
        recommendations.append("Engajamento saudável (≥ 6%): manter pergunta final natural em vez de CTA comercial.")

    return {
        "schema_version": "1.0.0",
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "timezone": timezone,
        "summary": {
            "total_videos": len(videos),
            "total_views": total_views,
            "avg_hook_retention_pct": round(avg_hook, 2),
            "avg_watch_time_sec": round(avg_watch, 2),
            "avg_completion_rate_pct": round(avg_comp, 2),
            "engagement_rate_pct": round(eng_rate, 2),
            "best_posting_window": best_window,
        },
        "videos": videos,
        "recommendations": recommendations,
    }


def render_learnings_md(report: dict[str, Any]) -> str:
    s = report["summary"]
    lines = [
        "# Aprendizados Ativos (`analytics/learnings.md`)",
        "",
        f"> Atualizado automaticamente em `{report['generated_at']}` ({report['timezone']}).",
        "> **Privacidade:** este arquivo contém apenas agregados operacionais e hipóteses criativas — nunca tokens ou dados pessoais.",
        "",
        "## Resumo Atual",
        f"- **Vídeos analisados:** {s['total_videos']}",
        f"- **Visualizações totais:** {s['total_views']}",
        f"- **Retenção média no hook (3s):** {s['avg_hook_retention_pct']}%",
        f"- **Tempo médio assistido:** {s['avg_watch_time_sec']} s",
        f"- **Taxa média de conclusão:** {s['avg_completion_rate_pct']}%",
        f"- **Taxa de engajamento:** {s['engagement_rate_pct']}%",
        f"- **Melhor janela observada:** `{s['best_posting_window']}`",
        "",
        "## Diretrizes para os Próximos Roteiros e Edições",
        *[f"- {rec}" for rec in report["recommendations"]],
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Analisa CSV de métricas e atualiza analytics/learnings.md.")
    parser.add_argument("--csv", required=True, help="CSV de métricas importadas.")
    parser.add_argument("--timezone", default="America/Bahia")
    parser.add_argument("--json-out", default="work/metrics_report.json")
    parser.add_argument("--learnings-out", default="analytics/learnings.md")
    parser.add_argument("--report-out", default=None)
    args = parser.parse_args()

    videos = load_metrics_csv(Path(args.csv).resolve())
    report = analyze_metrics(videos, timezone=args.timezone)
    errors = validate_against_schema(report, "metrics_report.schema.json")
    if errors:
        raise SystemExit(f"[ERRO] Relatório de métricas inválido: {errors}")

    save_json(Path(args.json_out).resolve(), report)
    md = render_learnings_md(report)
    Path(args.learnings_out).resolve().parent.mkdir(parents=True, exist_ok=True)
    Path(args.learnings_out).resolve().write_text(md, encoding="utf-8")
    if args.report_out:
        Path(args.report_out).resolve().parent.mkdir(parents=True, exist_ok=True)
        Path(args.report_out).resolve().write_text(md, encoding="utf-8")
    print(f"[OK] Métricas processadas ({len(videos)} vídeos). learnings.md atualizado em {args.learnings_out}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
