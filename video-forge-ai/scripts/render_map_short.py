#!/usr/bin/env python3
"""Renderizador determinístico HTML/SVG/MapLibre -> FFmpeg (BT.709 yuv420p direto).

Elimina o re-encode separado aplicando `scale=in_range=pc:out_range=tv,format=yuv420p`
e tags BT.709 já na primeira passada do FFmpeg. Suporta `--preview` para o Portão 4.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any

from common import configure_utf8, find_ffmpeg, load_json, write_render_manifest

CONFIG_MARKER = "<!-- VF_CONFIG -->"


def inject_config_html(scene_html: str, config: dict[str, Any]) -> str:
    """Injeta window.__CONFIG__ via marcador único (ou </head>) sem depender de replace('<script>')."""
    config_js = json.dumps(config, ensure_ascii=False).replace("</", "<\\/")
    snippet = f"<script>window.__CONFIG__ = {config_js};</script>"
    if CONFIG_MARKER in scene_html:
        return scene_html.replace(CONFIG_MARKER, snippet, 1)
    lower = scene_html.lower()
    head_close = lower.find("</head>")
    if head_close != -1:
        return f"{scene_html[:head_close]}  {snippet}\n{scene_html[head_close:]}"
    raise ValueError("Template HTML não possui marcador <!-- VF_CONFIG --> nem tag </head>.")


def sync_stage_assets(assets_dir: Path, stage_assets: Path) -> None:
    """Atualiza os assets do stage removendo sobras antigas de outros projetos."""
    if stage_assets.exists() or stage_assets.is_symlink():
        if stage_assets.is_symlink() or stage_assets.is_file():
            stage_assets.unlink()
        else:
            shutil.rmtree(stage_assets)
    shutil.copytree(assets_dir, stage_assets, dirs_exist_ok=True)


def _serve_dir(directory: Path) -> tuple[http.server.ThreadingHTTPServer, int]:
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(directory))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Renderiza cena MapLibre/HTML em MP4 BT.709 ou frames de preview.")
    parser.add_argument("--scene", required=True, help="Arquivo scene_map_base.html.")
    parser.add_argument("--project", required=True, help="Arquivo project.json.")
    parser.add_argument("--audio", required=True, help="Arquivo mix_final.wav.")
    parser.add_argument("--words", required=True, help="Arquivo palavras.json.")
    parser.add_argument("--assets", required=True, help="Diretório com paper_texture.png e grain_*.jpg.")
    parser.add_argument("--out", required=True, help="Saída .mp4 (ou diretório de preview com --preview).")
    parser.add_argument("--preview", action="store_true", help="Salva quadros-chave para revisão no Portão 4.")
    parser.add_argument("--png", action="store_true", help="Usa frames PNG lossless no pipe (mais nítido para texto/mapa).")
    parser.add_argument("--crf", type=int, default=22)
    args = parser.parse_args()

    from playwright.sync_api import sync_playwright  # type: ignore

    project = load_json(Path(args.project).resolve())
    words_data = load_json(Path(args.words).resolve())
    scene_html = Path(args.scene).resolve().read_text(encoding="utf-8")
    assets_dir = Path(args.assets).resolve()
    out_path = Path(args.out).resolve()

    width = int(project.get("width", 1080))
    height = int(project.get("height", 1920))
    fps = int(project.get("fps", 30))
    duration = float(project.get("duration_sec", 37.8))
    total_frames = int(round(duration * fps))

    # Monta pasta de staging HTTP local para evitar bloqueio CORS/file://
    stage_dir = out_path.parent / ".render_stage"
    stage_dir.mkdir(parents=True, exist_ok=True)
    injected_html = inject_config_html(
        scene_html,
        {
            "project": project,
            "words": words_data.get("words", []),
            "assetsBase": "./assets",
        },
    )
    (stage_dir / "index.html").write_text(injected_html, encoding="utf-8")
    sync_stage_assets(assets_dir, stage_dir / "assets")

    server, port = _serve_dir(stage_dir)
    url = f"http://127.0.0.1:{port}/index.html"

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=[
                    "--use-gl=angle",
                    "--use-angle=swiftshader-webgl",
                    "--enable-webgl",
                    "--ignore-gpu-blocklist",
                    "--enable-unsafe-swiftshader",
                ],
            )
            page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
            page.goto(url, wait_until="networkidle")
            page.evaluate("() => window.prewarm()")

            if args.preview:
                preview_dir = out_path if out_path.suffix == "" else out_path.parent / "preview_frames"
                preview_dir.mkdir(parents=True, exist_ok=True)
                scenes = project.get("scenes", [])
                timestamps = [round((s["start"] + s["end"]) / 2.0, 2) for s in scenes] or [0.5, duration / 2.0, max(0.5, duration - 1.0)]
                ext = "png" if args.png else "jpg"
                for i, ts in enumerate(timestamps):
                    page.evaluate("(t) => window.renderAt(t)", ts)
                    frame_file = preview_dir / f"preview_{i:02d}_{ts:.2f}s.{ext}"
                    if args.png:
                        page.screenshot(path=str(frame_file), type="png")
                    else:
                        page.screenshot(path=str(frame_file), type="jpeg", quality=92)
                print(f"[OK] {len(timestamps)} quadros de preview salvos em {preview_dir}.")
                browser.close()
                return 0

            ffmpeg = find_ffmpeg()
            if not ffmpeg:
                raise RuntimeError("FFmpeg não encontrado.")

            out_path.parent.mkdir(parents=True, exist_ok=True)
            in_codec = "png" if args.png else "mjpeg"
            vf_scale = "scale=out_range=tv,format=yuv420p" if args.png else "scale=in_range=pc:out_range=tv,format=yuv420p"
            ff_cmd = [
                ffmpeg,
                "-y",
                "-f",
                "image2pipe",
                "-vcodec",
                in_codec,
                "-framerate",
                str(fps),
                "-i",
                "-",
                "-i",
                str(Path(args.audio).resolve()),
                "-vf",
                vf_scale,
                "-c:v",
                "libx264",
                "-profile:v",
                "high",
                "-preset",
                "medium",
                "-crf",
                str(args.crf),
                "-color_range",
                "tv",
                "-color_primaries",
                "bt709",
                "-color_trc",
                "bt709",
                "-colorspace",
                "bt709",
                "-af",
                "apad",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-ar",
                "48000",
                "-t",
                f"{duration:.3f}",
                "-movflags",
                "+faststart",
                str(out_path),
            ]
            proc = subprocess.Popen(ff_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
            assert proc.stdin is not None
            pipe_error: str | None = None
            try:
                for f in range(total_frames):
                    ts = f / fps
                    page.evaluate("(t) => window.renderAt(t)", ts)
                    frame_bytes = page.screenshot(type="png") if args.png else page.screenshot(type="jpeg", quality=92)
                    try:
                        proc.stdin.write(frame_bytes)
                    except (BrokenPipeError, OSError) as exc:
                        pipe_error = f"Pipe do FFmpeg encerrado no frame {f}/{total_frames}: {exc}"
                        break
            finally:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
                stderr_out = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
                proc.wait()
                browser.close()
            if pipe_error or proc.returncode != 0:
                tail = (stderr_out or "")[-800:]
                raise RuntimeError(f"{pipe_error or f'FFmpeg retornou código {proc.returncode}'}\n{tail}")
            write_render_manifest(
                out_path,
                viral_preset="off",
                captions_burned=False,
                words=str(Path(args.words).resolve()),
                source="render_map_short",
                extra={"note": "MapLibre/HTML (sem queima ASS separada)"},
            )
            mode_label = "PNG lossless" if args.png else "JPEG q92"
            print(f"[OK] Render BT.709 concluído ({mode_label}): {out_path} ({total_frames} frames).")
            return 0
    finally:
        server.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
