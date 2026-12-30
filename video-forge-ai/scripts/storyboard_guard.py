#!/usr/bin/env python3
"""Portão pré-render para storyboards comic (custo zero, 100% Python stdlib).

Valida um `comic_storyboard.json` contra as regras visuais anti-erro conhecidas antes
de disparar qualquer execução do FFmpeg:
- `no_flash_first_scene`: proíbe `scenes[0].flash_in` (evita frame de abertura branco).
- `comic_caption_vs_kinetic`: proíbe `comic_caption` não-vazio quando legenda cinética
  está ativa com `palavras.json` (ambas ocupam a zona inferior e se sobrepõem).
- `cover_title_present`: verifica `cover.line_top` e `cover.line_accent` preenchidos
  (aviso por padrão; vira reprovação com `strict=True`).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from common import configure_utf8, load_json
from viral_preset import resolve_viral_preset


def check_storyboard(
    sb: dict[str, Any],
    preset_cfg: dict[str, Any] | None = None,
    *,
    has_words: bool = True,
    strict: bool = False,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Retorna `(checks, warnings)` no formato `[{"check", "passed", "detail"}, ...]`."""
    cfg = preset_cfg or resolve_viral_preset("off", flow="comic")
    scenes = sb.get("scenes") if isinstance(sb.get("scenes"), list) else []
    checks: list[dict[str, Any]] = []
    warnings: list[str] = []

    def add_check(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "passed": bool(ok), "detail": detail})

    # 1) no_flash_first_scene
    first_flash = bool(scenes and isinstance(scenes[0], dict) and scenes[0].get("flash_in"))
    if first_flash:
        add_check(
            "no_flash_first_scene",
            False,
            "flash_in na cena 1 gera frame de abertura branco; desligue ou mova o flash para uma cena posterior.",
        )
    else:
        add_check("no_flash_first_scene", True, "cena 1 sem flash_in.")

    # 2) comic_caption_vs_kinetic (só morde quando legenda cinética será de fato queimada)
    kinetic_active = bool(cfg.get("kinetic_captions")) and bool(has_words)
    if kinetic_active:
        offending: list[str] = []
        for idx, sc in enumerate(scenes):
            if not isinstance(sc, dict):
                continue
            cap = str(sc.get("comic_caption") or "").strip()
            if cap:
                offending.append(str(sc.get("id") or f"cena_{idx + 1}"))
        if offending:
            add_check(
                "comic_caption_vs_kinetic",
                False,
                (
                    f"comic_caption não-vazio conflita com legenda cinética (zona inferior/MarginV=440 vs ~365) "
                    f"nas cenas: {', '.join(offending)}. Esvazie comic_caption ou desligue o preset viral."
                ),
            )
        else:
            add_check("comic_caption_vs_kinetic", True, "nenhum comic_caption conflitando com legenda cinética.")
    else:
        reason = "sem legenda cinética ativa" if not cfg.get("kinetic_captions") else "sem palavras.json (karaokê não queimado)"
        add_check("comic_caption_vs_kinetic", True, f"não aplicável ({reason}).")

    # 3) cover_title_present (schema usa cover.line_top e cover.line_accent, não cover.title)
    is_viral = str(cfg.get("name", "off")) != "off"
    if is_viral:
        cover = sb.get("cover") if isinstance(sb.get("cover"), dict) else {}
        line_top = str(cover.get("line_top") or "").strip()
        line_accent = str(cover.get("line_accent") or "").strip()
        missing: list[str] = []
        if not line_top:
            missing.append("cover.line_top")
        if not line_accent:
            missing.append("cover.line_accent")
        if missing:
            msg = (
                f"Campos de capa vazios/ausentes ({', '.join(missing)}): "
                "o gancho visual dos primeiros segundos fica comprometido."
            )
            if strict:
                add_check("cover_title_present", False, msg)
            else:
                warnings.append(msg)
                add_check("cover_title_present", True, f"[AVISO] {msg}")
        else:
            add_check("cover_title_present", True, "cover.line_top e cover.line_accent preenchidos.")

    return checks, warnings


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Valida comic_storyboard.json antes do render (custo zero).")
    parser.add_argument("storyboard", help="Caminho para comic_storyboard.json.")
    parser.add_argument("--viral-preset", choices=["off", "retencao_dinamica", "ritmo_narracao"], default="off")
    parser.add_argument("--no-words", action="store_true", help="Indica que o render não receberá palavras.json.")
    parser.add_argument("--strict", action="store_true", help="Transforma avisos (ex.: capa vazia) em reprovação.")
    args = parser.parse_args()

    sb = load_json(Path(args.storyboard).resolve())
    preset_cfg = resolve_viral_preset(args.viral_preset, flow="comic")
    checks, warnings = check_storyboard(sb, preset_cfg, has_words=not args.no_words, strict=args.strict)
    passed = all(c["passed"] for c in checks)
    print(
        json.dumps(
            {
                "passed": passed,
                "viral_preset": preset_cfg["name"],
                "strict": bool(args.strict),
                "checks": checks,
                "warnings": warnings,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
