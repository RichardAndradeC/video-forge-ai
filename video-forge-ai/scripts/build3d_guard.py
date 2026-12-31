#!/usr/bin/env python3
"""Portão pré-render para storyboards build3d (100% Python stdlib, custo zero).

Valida um `build3d_storyboard.json` antes de acionar Playwright/WebGL ou FFmpeg:
- `schema_valid`: conformidade com `schemas/build3d_storyboard.schema.json`.
- `duration_in_range`: 60–150 s por padrão (`--allow-short` para spike Fase 0 / testes).
- `beat_chain_alternates`: usa `beats[].kind` (`hook|problem|solution|payoff`) de forma
  determinística — sem heurística textual.
- `valid_sfx_cues`: aceita apenas tipos reais de `build_audio.synthesize_sfx()` ou `"none"`
  (reprova `"pop"` e nomes desconhecidos).
- `valid_part_types`: aceita apenas peças existentes em `BUILDERS` (sem fallback silencioso para `box`).
- `every_part_labeled`: todo beat com `parts_add` não-vazio exige `label.text`.
- `payoff_has_number`: exige número concreto (`\\d`) no `narration` ou `label.metric` do `payoff`.
- `label_outside_caption_zone`: garante que rótulos não invadam a faixa reservada à
  legenda cinética (`height - margin_v - band_height_px`).
- `no_duplicate_part_ids`: impede colisão de IDs em `parts_add[]`.
- `no_empty_first_beat`: exige ao menos 1 peça em `beats[0].parts_add` (evita frame 0 vazio).
- `caption_zone_safe`: para 9:16, exige `margin_v >= 320`.
- `no_external_urls`: barra referências `http://` ou `https://` no storyboard/template.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from common import configure_utf8, load_json, validate_against_schema

# Espelho exato dos tipos suportados por scripts/build_audio.py::synthesize_sfx() + "none"
VALID_SFX_CUES: frozenset[str] = frozenset(
    {
        "none",
        "click",
        "paper_land",
        "whoosh",
        "whoosh_long",
        "sub_hit",
        "marker",
        "chalk",
        "horn_distant",
    }
)

# Espelho exato de BUILDERS em templates/scene_build3d_base.html e schemas/build3d_storyboard.schema.json
VALID_PART_TYPES: frozenset[str] = frozenset(
    {
        # Primitivas genéricas compostas (independentes de tema)
        "base",
        "panel",
        "tap",
        "tree",
        "character",
        "house",
        "box",
        "cylinder",
        "pipe",
        "cone",
        "slab",
        "arch",
        # Peças hidráulicas/legadas
        "ground_pad",
        "gutter",
        "downspout",
        "first_flush",
        "filter_box",
        "tank",
        "overflow_pipe",
        "pump",
        "drip_network",
        "rain_cloud",
        "debris_leaves",
    }
)

URL_RE = re.compile(r"https?://", flags=re.IGNORECASE)


def _walk_strings(obj: Any, path: str = "$") -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    if isinstance(obj, str):
        found.append((path, obj))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            found.extend(_walk_strings(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            found.extend(_walk_strings(item, f"{path}[{idx}]"))
    return found


def check_build3d_storyboard(
    sb: dict[str, Any],
    *,
    template_html: str | None = None,
    words: list[dict[str, Any]] | None = None,
    allow_short: bool = False,
    min_duration_sec: float = 60.0,
    max_duration_sec: float = 150.0,
    strict: bool = False,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Retorna `(checks, warnings)` no mesmo formato de `storyboard_guard.py`."""
    checks: list[dict[str, Any]] = []
    warnings: list[str] = []

    def add_check(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "passed": bool(ok), "detail": detail})

    # 1) schema_valid
    schema_errors = validate_against_schema(sb, "build3d_storyboard.schema.json")
    if schema_errors:
        add_check("schema_valid", False, "; ".join(schema_errors[:5]))
    else:
        add_check("schema_valid", True, "storyboard válido perante build3d_storyboard.schema.json.")

    beats = sb.get("beats") if isinstance(sb.get("beats"), list) else []
    width = int(sb.get("width") or 1080)
    height = int(sb.get("height") or 1920)
    cap_zone = sb.get("caption_zone") if isinstance(sb.get("caption_zone"), dict) else {}
    margin_v = int(cap_zone.get("margin_v") or 380)
    band_h = int(cap_zone.get("band_height_px") or 220)
    caption_top_y = height - margin_v - band_h

    # 2) duration_in_range
    total_dur = round(sum(float(b.get("duration_sec") or 0.0) for b in beats if isinstance(b, dict)), 3)
    if allow_short:
        ok_dur = total_dur > 0.0 and total_dur <= max_duration_sec
        detail = (
            f"duração={total_dur:.1f}s (modo --allow-short; teto={max_duration_sec:.0f}s)."
            if ok_dur
            else f"duração={total_dur:.1f}s fora de (0, {max_duration_sec:.0f}s]."
        )
        add_check("duration_in_range", ok_dur, detail)
    else:
        ok_dur = min_duration_sec <= total_dur <= max_duration_sec
        detail = (
            f"duração={total_dur:.1f}s dentro de [{min_duration_sec:.0f}s, {max_duration_sec:.0f}s]."
            if ok_dur
            else (
                f"duração={total_dur:.1f}s fora da faixa [{min_duration_sec:.0f}s, {max_duration_sec:.0f}s]. "
                "Use --allow-short para spikes ou testes curtos."
            )
        )
        add_check("duration_in_range", ok_dur, detail)

    # 3) beat_chain_alternates (determinístico via beats[].kind)
    kinds = [str(b.get("kind") or "").strip().lower() for b in beats if isinstance(b, dict)]
    chain_issues: list[str] = []
    if not kinds:
        chain_issues.append("nenhum beat encontrado")
    else:
        if kinds[0] != "hook":
            chain_issues.append(f"primeiro beat deve ser kind='hook' (recebido {kinds[0]!r})")
        if not allow_short:
            if "problem" not in kinds:
                chain_issues.append("ausência de beat kind='problem'")
            if "solution" not in kinds:
                chain_issues.append("ausência de beat kind='solution'")
            if kinds[-1] not in {"payoff", "solution"}:
                chain_issues.append(f"último beat deve ser 'payoff' ou 'solution' (recebido {kinds[-1]!r})")
        # Nunca permite dois `problem` seguidos; bloqueia 3 beats consecutivos do mesmo tipo
        run_len = 1
        for i in range(1, len(kinds)):
            if kinds[i] == "problem" and kinds[i - 1] == "problem":
                chain_issues.append(f"dois beats 'problem' consecutivos nos índices {i - 1} e {i}")
                break
            if kinds[i] == kinds[i - 1]:
                run_len += 1
                if run_len >= 3:
                    chain_issues.append(f"3 beats consecutivos com kind={kinds[i]!r} no índice {i}")
                    break
            else:
                run_len = 1
    if chain_issues:
        add_check("beat_chain_alternates", False, "; ".join(chain_issues))
    else:
        add_check("beat_chain_alternates", True, f"cadeia válida: {' -> '.join(kinds)}")

    # 4) valid_sfx_cues
    bad_sfx: list[str] = []
    for idx, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        cue = b.get("sfx_cue")
        if cue is None:
            continue
        cue_str = str(cue).strip()
        if cue_str not in VALID_SFX_CUES:
            bid = str(b.get("id") or f"beat_{idx + 1}")
            bad_sfx.append(f"{bid}:{cue_str!r}")
    if bad_sfx:
        add_check(
            "valid_sfx_cues",
            False,
            (
                f"sfx_cue inválido ({', '.join(bad_sfx)}). Tipos reais de build_audio.py: "
                f"{', '.join(sorted(VALID_SFX_CUES))}."
            ),
        )
    else:
        add_check("valid_sfx_cues", True, "todos os sfx_cue existem em build_audio.py.")

    # 5) no_duplicate_part_ids
    seen_parts: set[str] = set()
    dup_parts: list[str] = []
    for b in beats:
        if not isinstance(b, dict):
            continue
        for p in b.get("parts_add") or []:
            if not isinstance(p, dict):
                continue
            pid = str(p.get("id") or "").strip()
            if not pid:
                continue
            if pid in seen_parts:
                dup_parts.append(pid)
            seen_parts.add(pid)
    if dup_parts:
        add_check("no_duplicate_part_ids", False, f"IDs duplicados em parts_add: {', '.join(sorted(set(dup_parts)))}")
    else:
        add_check("no_duplicate_part_ids", True, f"{len(seen_parts)} peça(s) com IDs únicos.")

    # 5b) valid_part_types (impede fallback silencioso para box)
    bad_types: list[str] = []
    for idx, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        bid = str(b.get("id") or f"beat_{idx + 1}")
        for p in b.get("parts_add") or []:
            if not isinstance(p, dict):
                continue
            ptype = str(p.get("type") or "").strip()
            if ptype not in VALID_PART_TYPES:
                bad_types.append(f"{bid}:{p.get('id', '?')}={ptype!r}")
    if bad_types:
        add_check(
            "valid_part_types",
            False,
            f"tipo(s) de peça desconhecido(s) (sem fallback para box): {', '.join(bad_types)}.",
        )
    else:
        add_check("valid_part_types", True, "todos os tipos de peça existem em BUILDERS.")

    # 5c) every_part_labeled (peça nova exige rótulo visível no beat)
    unlabeled_beats: list[str] = []
    for idx, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        if b.get("parts_add"):
            lbl = b.get("label") if isinstance(b.get("label"), dict) else {}
            if not str(lbl.get("text") or "").strip():
                unlabeled_beats.append(str(b.get("id") or f"beat_{idx + 1}"))
    if unlabeled_beats:
        add_check(
            "every_part_labeled",
            False,
            f"beat(s) adicionam peça sem label.text: {', '.join(unlabeled_beats)}.",
        )
    else:
        add_check("every_part_labeled", True, "todo beat com peça nova possui rótulo.")

    # 5d) payoff_has_number (payoff precisa de número concreto na narração ou métrica)
    payoff_beats = [b for b in beats if isinstance(b, dict) and str(b.get("kind") or "").lower() == "payoff"]
    if payoff_beats:
        missing_num: list[str] = []
        for idx, b in enumerate(payoff_beats):
            narr = str(b.get("narration") or "")
            metric = str((b.get("label") or {}).get("metric") or "") if isinstance(b.get("label"), dict) else ""
            if not re.search(r"\d", f"{narr} {metric}"):
                missing_num.append(str(b.get("id") or f"payoff_{idx + 1}"))
        if missing_num:
            add_check(
                "payoff_has_number",
                False,
                f"beat(s) de payoff sem número concreto em narration ou label.metric: {', '.join(missing_num)}.",
            )
        else:
            add_check("payoff_has_number", True, "payoff contém número concreto.")
    elif not allow_short:
        add_check("payoff_has_number", False, "storyboard sem beat kind='payoff' contendo número concreto.")
    else:
        add_check("payoff_has_number", True, "não aplicável em modo --allow-short sem payoff.")

    # 6) no_empty_first_beat (evita frame 0 vazio)
    first_parts = beats[0].get("parts_add") if (beats and isinstance(beats[0], dict)) else []
    if not first_parts:
        add_check("no_empty_first_beat", False, "beats[0].parts_add está vazio; adicione o cenário base no hook.")
    else:
        add_check("no_empty_first_beat", True, f"beats[0] inicializa {len(first_parts)} peça(s).")

    # 7) caption_zone_safe (9:16 exige margin_v >= 320)
    if height > width and margin_v < 320:
        add_check(
            "caption_zone_safe",
            False,
            f"9:16 exige caption_zone.margin_v >= 320 px (atual={margin_v} px).",
        )
    else:
        add_check(
            "caption_zone_safe",
            True,
            f"caption_zone margin_v={margin_v}px, band_height={band_h}px (topo={caption_top_y}px).",
        )

    # 8) label_outside_caption_zone (estimativa conservadora de altura do cartão: 180 px)
    est_label_half_h = 90
    label_collisions: list[str] = []
    for idx, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        lbl = b.get("label")
        if not isinstance(lbl, dict) or not str(lbl.get("text") or "").strip():
            continue
        y_ratio = float(lbl.get("y_ratio") if lbl.get("y_ratio") is not None else 0.25)
        est_bottom = height * y_ratio + est_label_half_h
        if est_bottom > caption_top_y - 16:
            bid = str(b.get("id") or f"beat_{idx + 1}")
            label_collisions.append(f"{bid}(y_ratio={y_ratio:.2f}, bottom≈{est_bottom:.0f}px > {caption_top_y - 16}px)")
    if label_collisions:
        add_check(
            "label_outside_caption_zone",
            False,
            f"rótulo próximo/sobre a faixa da legenda cinética: {', '.join(label_collisions)}.",
        )
    else:
        add_check("label_outside_caption_zone", True, "rótulos configurados acima da faixa de legenda cinética.")

    # 9) no_external_urls (storyboard + template HTML opcional)
    ext_hits = [f"{p}={s[:60]}" for p, s in _walk_strings(sb) if URL_RE.search(s)]
    if template_html and URL_RE.search(template_html):
        ext_hits.append("template_html contém http(s)://")
    if ext_hits:
        add_check("no_external_urls", False, f"referência externa/CDN detectada (zero-CDN obrigatório): {', '.join(ext_hits[:4])}")
    else:
        add_check("no_external_urls", True, "nenhuma URL externa detectada.")

    # 10) aviso opcional: trigger_word não encontrado na narração do próprio beat
    if words is not None:
        from render_build3d import normalize_token  # import tardio evita ciclo

        word_norm_set = {normalize_token(str(w.get("text", ""))) for w in words if isinstance(w, dict)}
        missing_triggers: list[str] = []
        for idx, b in enumerate(beats):
            if not isinstance(b, dict):
                continue
            tw = str(b.get("trigger_word") or "").strip()
            if not tw:
                continue
            tw_norm = normalize_token(tw)
            if tw_norm and tw_norm not in word_norm_set:
                missing_triggers.append(f"{b.get('id', f'beat_{idx + 1}')}:{tw!r}")
        if missing_triggers:
            msg = f"trigger_word não encontrado em palavras.json (usará fallback de início do beat): {', '.join(missing_triggers)}"
            if strict:
                add_check("trigger_words_present", False, msg)
            else:
                warnings.append(msg)
                add_check("trigger_words_present", True, f"[AVISO] {msg}")

    return checks, warnings


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Valida build3d_storyboard.json antes do render (custo zero).")
    parser.add_argument("storyboard", help="Caminho para build3d_storyboard.json.")
    parser.add_argument("--template", default=None, help="Template HTML opcional para validar ausência de CDNs.")
    parser.add_argument("--words", default=None, help="palavras.json opcional para conferir trigger_word.")
    parser.add_argument("--allow-short", action="store_true", help="Permite duração < 60s (spike Fase 0 / testes).")
    parser.add_argument("--min-duration", type=float, default=60.0)
    parser.add_argument("--max-duration", type=float, default=150.0)
    parser.add_argument("--strict", action="store_true", help="Transforma avisos em reprovação.")
    args = parser.parse_args()

    sb = load_json(Path(args.storyboard).resolve())
    tpl_html = Path(args.template).resolve().read_text(encoding="utf-8") if args.template else None
    words_list: list[dict[str, Any]] | None = None
    if args.words:
        wdata = load_json(Path(args.words).resolve())
        words_list = list(wdata.get("words", wdata if isinstance(wdata, list) else []))

    checks, warnings = check_build3d_storyboard(
        sb,
        template_html=tpl_html,
        words=words_list,
        allow_short=args.allow_short,
        min_duration_sec=args.min_duration,
        max_duration_sec=args.max_duration,
        strict=args.strict,
    )
    passed = all(c["passed"] for c in checks)
    print(
        json.dumps(
            {
                "passed": passed,
                "allow_short": bool(args.allow_short),
                "strict": bool(args.strict),
                "checks": checks,
                "warnings": warnings,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if not passed:
        failed = [c["check"] for c in checks if not c["passed"]]
        print(f"[ERRO] build3d_guard reprovou: {', '.join(failed)}", file=sys.stderr)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
