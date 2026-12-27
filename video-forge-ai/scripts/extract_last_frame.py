#!/usr/bin/env python3
"""Módulo C — Extrator de Último Frame Limpo (Scene Chaining para Minidramas).

Extrai frames da reta final do vídeo via FFmpeg, avalia nitidez (variância do
Laplaciano em escala de cinza) e rejeita frames escuros/fade ou borrados. Se o
último frame estiver abaixo do limite, seleciona o frame válido mais nítido na
janela final e registra a decisão no log JSON.
"""

from __future__ import annotations

import argparse
import shutil
import statistics
import tempfile
from pathlib import Path
from typing import Any

from common import configure_utf8, find_ffmpeg, probe_media, run_cmd, save_json


def laplacian_sharpness(gray: Any) -> float:
    """Calcula variância do operador Laplaciano (2D) via NumPy puro (zero dependência extra)."""
    import numpy as np  # type: ignore

    arr = gray.astype(np.float32)
    if arr.shape[0] < 3 or arr.shape[1] < 3:
        return 0.0
    lap = (
        arr[:-2, 1:-1]
        + arr[2:, 1:-1]
        + arr[1:-1, :-2]
        + arr[1:-1, 2:]
        - 4.0 * arr[1:-1, 1:-1]
    )
    return float(np.var(lap))


def evaluate_frame_quality(image_path: Path, min_sharpness: float = 35.0, min_luma: float = 12.0) -> dict[str, Any]:
    """Retorna métricas de nitidez e luminância média para um frame PNG/JPG."""
    import numpy as np  # type: ignore
    from PIL import Image  # type: ignore

    gray = np.asarray(Image.open(image_path).convert("L"), dtype=np.float32)
    sharp = laplacian_sharpness(gray)
    mean_luma = float(np.mean(gray))
    std_luma = float(np.std(gray))
    is_black_or_fade = mean_luma < min_luma or std_luma < 6.0
    is_valid = (not is_black_or_fade) and sharp >= min_sharpness
    return {
        "file": image_path.name,
        "sharpness": round(sharp, 2),
        "mean_luma": round(mean_luma, 2),
        "std_luma": round(std_luma, 2),
        "is_black_or_fade": is_black_or_fade,
        "is_relative_fade": False,
        "is_valid": is_valid,
    }


def flag_fade_candidates(
    metrics_list: list[dict[str, Any]],
    *,
    min_sharpness: float = 35.0,
    min_luma: float = 12.0,
    min_luma_ratio: float = 0.65,
    fade_drop_ratio: float = 0.18,
) -> list[dict[str, Any]]:
    """Rejeita frames em fade-out usando limiar relativo à mediana da janela e queda monotônica."""
    if not metrics_list:
        return []
    lumas = [float(m["mean_luma"]) for m in metrics_list]
    median_luma = float(statistics.median(lumas))
    relative_floor = max(min_luma, median_luma * min_luma_ratio)
    peak_luma = max(lumas)

    # Detecta tendência de fade-out na cauda (últimos frames caindo de forma consistente)
    trailing_fade_indices: set[int] = set()
    if len(lumas) >= 3 and peak_luma > min_luma:
        for idx in range(len(lumas) - 1, 0, -1):
            curr = lumas[idx]
            prev = lumas[idx - 1]
            # Marca queda progressiva relevante em relação ao pico ou mediana da janela
            if curr < prev * 0.96 and curr < max(median_luma, peak_luma) * (1.0 - fade_drop_ratio):
                trailing_fade_indices.add(idx)
            else:
                break

    flagged: list[dict[str, Any]] = []
    for idx, m in enumerate(metrics_list):
        item = dict(m)
        mean_luma = float(item["mean_luma"])
        std_luma = float(item["std_luma"])
        sharp = float(item["sharpness"])
        abs_bad = mean_luma < min_luma or std_luma < 6.0
        rel_fade = (median_luma > min_luma and mean_luma < relative_floor) or (idx in trailing_fade_indices)
        item["median_luma"] = round(median_luma, 2)
        item["luma_floor"] = round(relative_floor, 2)
        item["is_relative_fade"] = bool(rel_fade)
        item["is_black_or_fade"] = bool(abs_bad or rel_fade)
        item["is_valid"] = (not item["is_black_or_fade"]) and sharp >= min_sharpness
        flagged.append(item)
    return flagged


def select_best_from_metrics(
    evaluations: list[tuple[Path, dict[str, Any]]],
    *,
    min_sharpness: float = 35.0,
    min_luma: float = 12.0,
    min_luma_ratio: float = 0.65,
) -> tuple[Path, dict[str, Any]]:
    """Seleciona o melhor frame a partir de métricas já calculadas (testável sem NumPy)."""
    if not evaluations:
        raise ValueError("Nenhum frame disponível para avaliação.")
    paths = [p for p, _ in evaluations]
    flagged = flag_fade_candidates(
        [e for _, e in evaluations],
        min_sharpness=min_sharpness,
        min_luma=min_luma,
        min_luma_ratio=min_luma_ratio,
    )
    enriched = list(zip(paths, flagged))
    last_path, last_eval = enriched[-1]
    if last_eval["is_valid"]:
        return last_path, {
            "selected": str(last_path.name),
            "fallback_used": False,
            "reason": "Último frame aprovado em nitidez e luminância (sem fade).",
            "selected_metrics": last_eval,
            "candidates": flagged,
        }

    # Procura de trás para frente pelo frame válido mais próximo do fim
    for path, ev in reversed(enriched[:-1]):
        if ev["is_valid"]:
            return path, {
                "selected": str(path.name),
                "fallback_used": True,
                "reason": "Último frame rejeitado (fade relativo/escuro/borrão); selecionado frame válido mais próximo do fim.",
                "selected_metrics": ev,
                "candidates": flagged,
            }

    # Se nenhum atingir todos os critérios, evita frames de fade e escolhe o mais nítido disponível
    non_black = [(p, e) for p, e in enriched if not e["is_black_or_fade"]]
    pool = non_black if non_black else enriched
    best_path, best_eval = max(pool, key=lambda item: (item[1]["mean_luma"] >= item[1]["luma_floor"], item[1]["sharpness"]))
    return best_path, {
        "selected": str(best_path.name),
        "fallback_used": True,
        "reason": "Nenhum frame atingiu o limite ideal; selecionado o mais nítido disponível sem fade na reta final.",
        "selected_metrics": best_eval,
        "candidates": flagged,
    }


def select_best_tail_frame(
    frame_paths: list[Path],
    *,
    min_sharpness: float = 35.0,
    min_luma: float = 12.0,
    min_luma_ratio: float = 0.65,
) -> tuple[Path, dict[str, Any]]:
    """Prefere o último frame se válido; senão escolhe o frame válido mais próximo do fim."""
    if not frame_paths:
        raise ValueError("Nenhum frame disponível para avaliação.")
    evaluations = [(p, evaluate_frame_quality(p, min_sharpness=min_sharpness, min_luma=min_luma)) for p in frame_paths]
    return select_best_from_metrics(
        evaluations,
        min_sharpness=min_sharpness,
        min_luma=min_luma,
        min_luma_ratio=min_luma_ratio,
    )


def extract_last_clean_frame(
    video_path: Path,
    output_path: Path,
    *,
    tail_seconds: float = 1.5,
    sample_fps: float = 4.0,
    min_sharpness: float = 35.0,
    min_luma: float = 12.0,
    min_luma_ratio: float = 0.65,
) -> dict[str, Any]:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg não encontrado.")
    meta = probe_media(video_path)
    duration = float(meta["duration_sec"])
    start_sec = max(0.0, duration - tail_seconds)

    with tempfile.TemporaryDirectory(prefix="vf_tail_") as tmpdir:
        tmp = Path(tmpdir)
        run_cmd(
            [
                ffmpeg,
                "-y",
                "-ss",
                f"{start_sec:.3f}",
                "-i",
                str(video_path),
                "-vf",
                f"fps={sample_fps}",
                str(tmp / "frame_%03d.png"),
            ],
            check=True,
        )
        candidates = sorted(tmp.glob("frame_*.png"))
        best_frame, report = select_best_tail_frame(
            candidates,
            min_sharpness=min_sharpness,
            min_luma=min_luma,
            min_luma_ratio=min_luma_ratio,
        )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(best_frame, output_path)
        report["source_video"] = str(video_path)
        report["output_frame"] = str(output_path)
        report["tail_window_sec"] = [round(start_sec, 3), round(duration, 3)]
        return report


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Extrai último frame limpo para encadeamento de cenas.")
    parser.add_argument("--input", required=True, help="Vídeo da cena anterior.")
    parser.add_argument("--output", required=True, help="Imagem PNG de saída (first_frame da próxima cena).")
    parser.add_argument("--tail-seconds", type=float, default=1.5)
    parser.add_argument("--sample-fps", type=float, default=4.0)
    parser.add_argument("--min-sharpness", type=float, default=35.0)
    parser.add_argument("--min-luma", type=float, default=12.0)
    parser.add_argument("--min-luma-ratio", type=float, default=0.65, help="Fração mínima da mediana de luminância da janela (rejeita fade-out).")
    parser.add_argument("--report", help="Caminho opcional para salvar relatório JSON.")
    args = parser.parse_args()

    report = extract_last_clean_frame(
        Path(args.input).resolve(),
        Path(args.output).resolve(),
        tail_seconds=args.tail_seconds,
        sample_fps=args.sample_fps,
        min_sharpness=args.min_sharpness,
        min_luma=args.min_luma,
        min_luma_ratio=args.min_luma_ratio,
    )
    if args.report:
        save_json(Path(args.report).resolve(), report)
    print(f"[OK] Frame salvo em {args.output} (fallback={report['fallback_used']}, nitidez={report['selected_metrics']['sharpness']}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
