#!/usr/bin/env python3
"""Extract page-indexed text or render an exact crop of a source PDF."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

import fitz


def source_info(path):
    return {"file": str(path), "sha256": sha256(path.read_bytes()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    extract = sub.add_parser("extract")
    extract.add_argument("pdf", type=Path)
    extract.add_argument("--report", type=Path, required=True)
    crop = sub.add_parser("crop")
    crop.add_argument("pdf", type=Path)
    crop.add_argument("png", type=Path)
    crop.add_argument("--page", required=True, type=int, help="One-based PDF page number")
    crop.add_argument("--rect", nargs=4, type=float, required=True,
                      metavar=("X0", "Y0", "X1", "Y1"), help="Top-left-origin PDF point coordinates")
    crop.add_argument("--dpi", type=int, default=240)
    crop.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    paths = [args.pdf, args.report] + ([args.png] if args.action == "crop" else [])
    if len({p.resolve() for p in paths}) != len(paths):
        parser.error("Keep the input, report and output paths distinct")
    try:
        with fitz.open(str(args.pdf)) as doc:
            if not doc.is_pdf or not doc.page_count:
                raise ValueError("An actual nonempty PDF source is required")
            if doc.needs_pass:
                raise ValueError("Source PDF is encrypted; obtain the authorized readable copy")
            report = {**source_info(args.pdf), "page_count": doc.page_count, "pdf_metadata": doc.metadata}
            if args.action == "extract":
                items = []
                for n, page in enumerate(doc, start=1):
                    text = page.get_text(sort=True)
                    items.append({"pdf_page": n, "printed_label": page.get_label(),
                                  "rotation": page.rotation, "size_points": list(page.rect)[2:],
                                  "status": "selectable_text_found" if text.strip() else "needs_ocr",
                                  "text": text})
                report["pages"] = items
            else:
                if not 1 <= args.page <= doc.page_count or not 72 <= args.dpi <= 600:
                    raise ValueError("The requested page or raster DPI is out of bounds")
                page = doc[args.page-1]
                bounds = fitz.Rect(args.rect)
                if not bounds.is_valid or bounds.is_empty or bounds not in page.rect:
                    raise ValueError("Crop must be a nonempty region contained in the rendered PDF page")
                pixels = page.get_pixmap(dpi=args.dpi, clip=bounds, alpha=False)
                args.png.parent.mkdir(parents=True, exist_ok=True)
                pixels.save(str(args.png))
                report["crop"] = {"page": args.page, "printed_label": page.get_label(),
                                  "page_rotation": page.rotation, "rect_points": list(bounds),
                                  "dpi": args.dpi, "pixel_size": [pixels.width, pixels.height],
                                  "png": str(args.png), "sha256": source_info(args.png)["sha256"]}
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    except (ValueError, RuntimeError, OSError) as error:
        parser.exit(1, f"paper: {error}\n")


if __name__ == "__main__":
    main()
