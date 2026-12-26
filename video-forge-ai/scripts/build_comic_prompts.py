#!/usr/bin/env python3
"""Gera pacotes de prompts consistentes para histórias ilustradas / Comic 2D.

Funciona 100% grátis sem APIs pagas:
- Exporta `prompts_quadros.json` e `prompts_quadros.md` prontos para a própria IA
  do usuário (ferramenta nativa de imagem ou SVG em camadas) ou para modelos
  locais gratuitos (ComfyUI / SDXL / Flux).
- Opcionalmente envia para um servidor **local** do ComfyUI (`127.0.0.1:8188`)
  quando `--local-comfy-url` e `--workflow` forem informados explicitamente.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from common import configure_utf8, load_json, save_json, validate_against_schema


def is_local_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    if host in {"localhost", ""}:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def build_scene_prompt(storyboard: dict[str, Any], scene: dict[str, Any]) -> dict[str, Any]:
    """Combina direção global + âncoras de personagem + ação da cena."""
    art = storyboard.get("art_direction", {})
    global_style = art.get("global_style_prompt", "").strip()
    negative = art.get("negative_prompt", "").strip()

    char_map = {c["id"]: c for c in storyboard.get("characters", [])}
    anchors: list[str] = []
    for cid in scene.get("characters_in_scene", []):
        char = char_map.get(cid)
        if char and char.get("visual_anchor"):
            anchors.append(f"{char['name']}: {char['visual_anchor']}")

    parts = [global_style]
    if anchors:
        parts.append("Consistent characters: " + " | ".join(anchors))
    parts.append("Scene: " + scene["prompt_en"].strip())

    # Reforça espaço superior limpo na cena 1 para o título de capa
    if scene.get("id") == storyboard.get("scenes", [{}])[0].get("id"):
        parts.append("Leave clean headroom in upper third for bold comic cover title.")

    return {
        "scene_id": scene["id"],
        "duration_sec": scene["duration_sec"],
        "camera_motion": scene["camera_motion"],
        "emotion": scene.get("emotion", ""),
        "characters": scene.get("characters_in_scene", []),
        "positive_prompt": ". ".join(p.rstrip(".") for p in parts if p) + ".",
        "negative_prompt": negative,
        "recommended_size": f"{storyboard.get('width', 1080)}x{storyboard.get('height', 1920)}",
        "output_filename": f"{scene['id']}.png",
    }


def build_prompt_pack(storyboard: dict[str, Any]) -> dict[str, Any]:
    errors = validate_against_schema(storyboard, "comic_storyboard.schema.json")
    if errors:
        raise ValueError(f"Storyboard inválido: {errors}")
    items = [build_scene_prompt(storyboard, sc) for sc in storyboard.get("scenes", [])]
    return {
        "project_id": storyboard["project_id"],
        "title": storyboard["title"],
        "style_id": storyboard["style_id"],
        "scene_count": len(items),
        "characters": storyboard.get("characters", []),
        "prompts": items,
    }


def render_prompts_markdown(pack: dict[str, Any]) -> str:
    lines = [
        f"# Prompts de Ilustração — {pack['title']}",
        "",
        f"- **Projeto:** `{pack['project_id']}` | **Estilo:** `{pack['style_id']}` | **Cenas:** {pack['scene_count']}",
        "- **Dica de consistência:** gere uma folha de referência do(s) personagem(ns) primeiro e reutilize como imagem de referência nas cenas seguintes (localmente no ComfyUI/SDXL/Flux ou na sua própria IA).",
        "",
        "## Personagens (Âncoras Fixas)",
        "",
    ]
    for ch in pack.get("characters", []):
        lines.append(f"- **{ch['name']} (`{ch['id']}`):** {ch['visual_anchor']}")
    lines.extend(["", "## Cenas", ""])
    for item in pack["prompts"]:
        lines.extend(
            [
                f"### {item['scene_id']} ({item['duration_sec']}s · `{item['camera_motion']}`)",
                f"- **Arquivo sugerido:** `panels/{item['output_filename']}` ({item['recommended_size']})",
                f"- **Prompt positivo:** {item['positive_prompt']}",
                f"- **Prompt negativo:** {item['negative_prompt']}",
                "",
            ]
        )
    return "\n".join(lines)


def dispatch_local_comfyui(
    comfy_url: str,
    workflow_path: Path,
    pack: dict[str, Any],
    *,
    allow_lan: bool = False,
) -> list[str]:
    """Envia prompts para um ComfyUI local (sem API paga externa)."""
    if not allow_lan and not is_local_url(comfy_url):
        raise PermissionError(
            f"URL não local bloqueada por segurança ({comfy_url}). Use localhost/127.0.0.1 ou passe --allow-lan."
        )
    base_workflow = json.dumps(load_json(workflow_path), ensure_ascii=False)
    queued_ids: list[str] = []
    endpoint = comfy_url.rstrip("/") + "/prompt"
    for item in pack["prompts"]:
        wf_str = (
            base_workflow.replace("{{POSITIVE_PROMPT}}", item["positive_prompt"].replace('"', '\\"'))
            .replace("{{NEGATIVE_PROMPT}}", item["negative_prompt"].replace('"', '\\"'))
            .replace("{{FILENAME_PREFIX}}", f"{pack['project_id']}_{item['scene_id']}")
        )
        payload = json.dumps({"prompt": json.loads(wf_str)}).encode("utf-8")
        req = urllib.request.Request(endpoint, data=payload, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            queued_ids.append(str(data.get("prompt_id", "")))
    return queued_ids


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Gera prompts consistentes Comic 2D (grátis/local).")
    parser.add_argument("storyboard", help="Caminho para comic_storyboard.json.")
    parser.add_argument("--out-dir", default="work/comic_prompts")
    parser.add_argument("--local-comfy-url", default=None, help="Ex.: http://127.0.0.1:8188 (opcional, local).")
    parser.add_argument("--workflow", default=None, help="Workflow API JSON do ComfyUI com {{POSITIVE_PROMPT}}.")
    parser.add_argument("--allow-lan", action="store_true", help="Permite endereço ComfyUI na rede local.")
    args = parser.parse_args()

    sb = load_json(Path(args.storyboard).resolve())
    pack = build_prompt_pack(sb)
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    save_json(out_dir / "prompts_quadros.json", pack)
    (out_dir / "prompts_quadros.md").write_text(render_prompts_markdown(pack), encoding="utf-8")
    print(f"[OK] Pacote salvo em {out_dir} ({pack['scene_count']} cenas).")

    if args.local_comfy_url:
        if not args.workflow:
            raise SystemExit("[ERRO] Informe --workflow com o JSON de API do seu ComfyUI local.")
        ids = dispatch_local_comfyui(
            args.local_comfy_url, Path(args.workflow).resolve(), pack, allow_lan=args.allow_lan
        )
        print(f"[OK] {len(ids)} prompts enfileirados no ComfyUI local: {ids}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
