#!/usr/bin/env python3
"""Recorte de fundo local de pessoas/objetos (`rembg` MIT opcional + fallback editorial).

- Quando `rembg` está instalado, remove o fundo gerando PNG RGBA transparente e
  opcionalmente adiciona borda estilo adesivo/papel para colagem em camadas.
- Quando `rembg` NÃO está instalado, informa claramente e aplica fallback gracioso
  com borda editorial recortada (sem travar o pipeline).
"""

from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path
from typing import Any

from common import configure_utf8, save_json


def has_rembg() -> bool:
    return importlib.util.find_spec("rembg") is not None


def add_sticker_border(img_rgba: Any, border_px: int = 12, color: tuple[int, int, int, int] = (244, 240, 232, 255)) -> Any:
    """Adiciona contorno sólido suave ao redor do canal alfa para estética de colagem."""
    from PIL import Image, ImageFilter

    if border_px <= 0:
        return img_rgba
    alpha = img_rgba.getchannel("A")
    # Dilata a máscara com MaxFilter ímpar
    size = border_px * 2 + 1
    if size > 25:
        dilated = alpha
        remaining = border_px
        while remaining > 0:
            step = min(6, remaining)
            dilated = dilated.filter(ImageFilter.MaxFilter(step * 2 + 1))
            remaining -= step
    else:
        dilated = alpha.filter(ImageFilter.MaxFilter(size))

    outline = Image.new("RGBA", img_rgba.size, color)
    canvas = Image.new("RGBA", img_rgba.size, (0, 0, 0, 0))
    canvas.paste(outline, (0, 0), mask=dilated)
    canvas.alpha_composite(img_rgba)
    return canvas


def process_cutout(
    src_path: Path,
    dst_path: Path,
    *,
    sticker_border: int = 10,
    style: str = "natural",
    allow_fallback: bool = True,
) -> dict[str, Any]:
    if not src_path.exists():
        raise FileNotFoundError(f"Imagem não encontrada: {src_path}")

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    if has_rembg():
        from io import BytesIO
        from PIL import Image  # type: ignore
        from rembg import remove  # type: ignore

        raw_out = remove(src_path.read_bytes())
        img = Image.open(BytesIO(raw_out)).convert("RGBA")
        if sticker_border > 0:
            img = add_sticker_border(img, border_px=sticker_border)
        img.save(dst_path, optimize=True)
        return {
            "engine": "rembg",
            "fallback_used": False,
            "input": str(src_path),
            "output": str(dst_path),
            "sticker_border_px": sticker_border,
        }

    if not allow_fallback:
        raise RuntimeError(
            "rembg não está instalado. Instale com: pip install 'rembg[cpu]' (opcional) ou use --fallback."
        )

    # Fallback editorial sem IA (borda de papel irregular tipo tesoura)
    from build_assets import make_scissor_cutout

    make_scissor_cutout(src_path, dst_path, style=style if style != "natural" else "sat", border=max(12, sticker_border))
    return {
        "engine": "scissor_fallback",
        "fallback_used": True,
        "input": str(src_path),
        "output": str(dst_path),
        "notice": "rembg ausente; aplicado recorte editorial tipo tesoura. Para transparência alfa real: pip install 'rembg[cpu]'.",
    }


def main() -> int:
    configure_utf8()
    parser = argparse.ArgumentParser(description="Remove fundo local de pessoas/objetos (rembg opcional + fallback).")
    parser.add_argument("input", nargs="?", help="Imagem de entrada.")
    parser.add_argument("--out", help="PNG RGBA de saída.")
    parser.add_argument("--border", type=int, default=10, help="Borda estilo adesivo/papel em pixels (0 = sem borda).")
    parser.add_argument("--style", choices=["natural", "bw", "sepia", "sat", "vintage_map"], default="natural")
    parser.add_argument("--strict", action="store_true", help="Falha em vez de usar fallback se rembg não estiver instalado.")
    parser.add_argument("--check", action="store_true", help="Apenas verifica se rembg está disponível.")
    parser.add_argument("--report-out", default=None)
    args = parser.parse_args()

    if args.check:
        print(f"rembg disponível: {'sim' if has_rembg() else 'não (opcional — pip install rembg[cpu])'}")
        return 0
    if not args.input or not args.out:
        parser.error("Informe imagem de entrada e --out (ou use --check).")

    report = process_cutout(
        Path(args.input).resolve(),
        Path(args.out).resolve(),
        sticker_border=args.border,
        style=args.style,
        allow_fallback=not args.strict,
    )
    if args.report_out:
        save_json(Path(args.report_out).resolve(), report)
    print(f"[OK] Recorte gerado via {report['engine']}: {report['output']}")
    if report.get("notice"):
        print(f"[INFO] {report['notice']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
