#!/usr/bin/env python3
"""Orquestrador Ponta a Ponta do Pipeline Documental (Suporta `--auto`).

Executa automaticamente todas as etapas 100% grátis/locais:
  1. Narração + WordBoundary (generate_voice.py)
  2. Assets procedurais (build_assets.py)
  3. SFX + cama sonora + ducking + -14 LUFS + sfx_map.json (build_audio.py)
  4. Preview de quadros-chave (render_map_short.py --preview)
  5. Render final BT.709 em passada única (render_map_short.py)
  6. Auditoria técnica automática (qa_check.py)

Regras de segurança preservadas mesmo com `--auto`:
- Nunca aciona geradores pagos de IA nem gasta créditos sem confirmação explícita.
- Nunca publica em redes sociais (apenas exporta localmente ou adiciona em fila `local_only`).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from common import configure_utf8, load_json, run_cmd

SCRIPTS_DIR = Path(__file__).resolve().parent


def build_pipeline_steps(
    *,
    project_path: Path,
    script_path: Path,
    scene_path: Path,
    work_dir: Path,
    out_mp4: Path,
    skip_preview: bool = False,
    skip_qa: bool = False,
    auto: bool = False,
    strict: bool = False,
) -> list[dict[str, object]]:
    project = load_json(project_path)
    voice = project.get("voice", {})
    audio_dir = work_dir / "audio"
    assets_dir = work_dir / "assets"

    steps: list[dict[str, object]] = [
        {
            "id": "voice",
            "label": "Narração edge-tts + WordBoundary",
            "cmd": [
                sys.executable,
                str(SCRIPTS_DIR / "generate_voice.py"),
                "--script", str(script_path),
                "--out", str(audio_dir),
                "--voice", str(voice.get("name", "pt-BR-AntonioNeural")),
                "--rate", str(voice.get("rate", "+6%")),
                "--pitch", str(voice.get("pitch", "-2Hz")),
            ],
        },
        {
            "id": "assets",
            "label": "Textura de papel fBM, grão, fitas e recortes",
            "cmd": [
                sys.executable,
                str(SCRIPTS_DIR / "build_assets.py"),
                "--project", str(project_path),
                "--width", str(project.get("width", 1080)),
                "--height", str(project.get("height", 1920)),
                "--out", str(assets_dir),
            ],
        },
        {
            "id": "audio",
            "label": "Mixagem SFX + cama sonora + loudnorm (-14 LUFS)",
            "cmd": [
                sys.executable,
                str(SCRIPTS_DIR / "build_audio.py"),
                "--voice", str(audio_dir / "voz.wav"),
                "--words", str(audio_dir / "palavras.json"),
                "--project", str(project_path),
                "--out", str(audio_dir),
            ],
        },
    ]

    if not skip_preview:
        steps.append(
            {
                "id": "preview",
                "label": "Quadros-chave de preview (Portão 4)",
                "cmd": [
                    sys.executable,
                    str(SCRIPTS_DIR / "render_map_short.py"),
                    "--scene", str(scene_path),
                    "--project", str(project_path),
                    "--audio", str(audio_dir / "mix_final.wav"),
                    "--words", str(audio_dir / "palavras.json"),
                    "--assets", str(assets_dir),
                    "--out", str(work_dir / "preview_frames"),
                    "--preview",
                ],
                "gate_after": not auto,
            }
        )

    steps.append(
        {
            "id": "render",
            "label": "Render final H.264 BT.709 (passada única)",
            "cmd": [
                sys.executable,
                str(SCRIPTS_DIR / "render_map_short.py"),
                "--scene", str(scene_path),
                "--project", str(project_path),
                "--audio", str(audio_dir / "mix_final.wav"),
                "--words", str(audio_dir / "palavras.json"),
                "--assets", str(assets_dir),
                "--out", str(out_mp4),
            ],
        }
    )

    if not skip_qa:
        qa_cmd = [
            sys.executable,
            str(SCRIPTS_DIR / "qa_check.py"),
            str(out_mp4),
            "--format", str(project.get("format", "9:16")),
            "--target-lufs", str(project.get("target_lufs", -14.0)),
            "--sfx-map", str(audio_dir / "sfx_map.json"),
            "--words", str(audio_dir / "palavras.json"),
            "--render-manifest", f"{out_mp4}.render.json",
            "--report-out", str(work_dir / "qa_report.json"),
        ]
        if strict:
            qa_cmd.append("--strict")
        steps.append(
            {
                "id": "qa",
                "label": "Auditoria técnica e visual automática (Portão 5)",
                "cmd": qa_cmd,
            }
        )
    return steps


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Executa o pipeline documental completo (suporta --auto).")
    parser.add_argument("--project", required=True, help="Caminho para project.json.")
    parser.add_argument("--script", required=True, help="Arquivo .md ou .txt com o roteiro.")
    parser.add_argument("--scene", default=str(SCRIPTS_DIR.parent / "templates" / "scene_map_base.html"))
    parser.add_argument("--work", default="work/run")
    parser.add_argument("--out", required=True, help="Caminho final do .mp4.")
    parser.add_argument("--auto", action="store_true", help="Modo autônomo: pula pausas nos portões gratuitos/locais.")
    parser.add_argument("--skip-preview", action="store_true")
    parser.add_argument("--skip-qa", action="store_true")
    parser.add_argument("--strict", action="store_true", help="Transforma warnings do QA em reprovação.")
    parser.add_argument("--dry-run", action="store_true", help="Mostra o plano de execução sem rodar.")
    args = parser.parse_args()

    if args.skip_qa:
        print("[AVISO] --skip-qa ativado: auditoria técnica e visual (Portão 5) foi PULADA (apenas rascunho).", file=sys.stderr)

    steps = build_pipeline_steps(
        project_path=Path(args.project).resolve(),
        script_path=Path(args.script).resolve(),
        scene_path=Path(args.scene).resolve(),
        work_dir=Path(args.work).resolve(),
        out_mp4=Path(args.out).resolve(),
        skip_preview=args.skip_preview,
        skip_qa=args.skip_qa,
        auto=args.auto,
        strict=args.strict,
    )

    if args.dry_run:
        print(json.dumps({"auto_mode": args.auto, "steps": steps}, ensure_ascii=False, indent=2))
        return 0

    for idx, step in enumerate(steps, start=1):
        print(f"\n[{idx}/{len(steps)}] {step['label']} ...")
        proc = run_cmd(list(step["cmd"]), check=False, capture=False)  # type: ignore[arg-type]
        if proc.returncode != 0:
            print(f"[ERRO] Etapa '{step['id']}' falhou (código {proc.returncode}).")
            return proc.returncode
        if step.get("gate_after"):
            print("\n[PORTÃO 4] Revise os quadros de preview em work/preview_frames.")
            ans = input("Deseja prosseguir para o render final? [s/N]: ").strip().lower()
            if ans not in {"s", "sim", "y", "yes"}:
                print("Execução pausada no Portão 4 pelo usuário.")
                return 0

    print(f"\n[OK] Pipeline concluído! Saída: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
