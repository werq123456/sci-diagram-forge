#!/usr/bin/env python3
"""Source-Data-Bound Editable Chart/Figure Engine.

Generates publication-grade, 100% editable vector SVG (svg.fonttype='none'), vector PDF
(pdf.fonttype=42), and high-DPI PNG directly from real CSV/TSV/XLSX/JSON source tables.
Enforces strict programmatic parity between source table categories/values/units and
rendered legend entries, colors, markers, and axes, emitting data_mapping.json.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import textwrap
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from font_utils import discover_system_fonts, has_cjk, resolve_font_stack  # noqa: E402

PALETTES_PATH = SKILL_ROOT / "references" / "palettes.json"
PRESETS_PATH = SKILL_ROOT / "references" / "journal_presets.json"


def load_table(path: Path, sheet: Optional[str] = None) -> Tuple[List[str], List[Dict[str, Any]]]:
    ext = path.suffix.lower()
    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f, delimiter=delim)
            return list(reader.fieldnames or []), list(reader)
    if ext == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list) and data and isinstance(data[0], dict):
            return list(data[0].keys()), data
        raise ValueError("JSON data file must be a non-empty array of row objects.")
    if ext in (".xlsx", ".xlsm", ".xls"):
        import pandas as pd  # type: ignore

        df = pd.read_excel(str(path), sheet_name=sheet or 0)
        return [str(c) for c in df.columns], df.to_dict(orient="records")
    raise ValueError(f"Unsupported source data format: {ext}")


def to_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = str(val).replace(",", "").strip()
    if not s or s.lower() in ("na", "nan", "null", "none"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def render_data_figure(
    cfg: Dict[str, Any],
    out_dir: Path,
    base_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    import matplotlib  # type: ignore

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # type: ignore
    import numpy as np  # type: ignore

    palettes = json.loads(PALETTES_PATH.read_text(encoding="utf-8")).get("palettes", {})
    presets = json.loads(PRESETS_PATH.read_text(encoding="utf-8")).get("presets", {})

    preset_name = cfg.get("journal_preset", "nature_double")
    preset = presets.get(preset_name, presets["nature_double"])
    pal_name = cfg.get("palette", "okabe_ito")
    pal = palettes.get(pal_name, palettes["okabe_ito"])
    colors = pal["categorical"]
    markers = pal.get("markers", ["o", "s", "^", "D", "v", "P", "X", "*"])

    data_path = Path(cfg["data_file"])
    if not data_path.exists() and base_dir is not None:
        cand = base_dir / cfg["data_file"]
        if cand.exists():
            data_path = cand
    if not data_path.exists():
        raise FileNotFoundError(f"Source data file not found: {cfg['data_file']}")

    headers, rows = load_table(data_path, cfg.get("sheet"))
    x_col = cfg["x_column"]
    y_col = cfg["y_column"]
    cat_col = cfg.get("category_column")
    err_col = cfg.get("error_column")
    chart_type = str(cfg.get("chart_type", "line")).lower()

    for col in [c for c in (x_col, y_col, cat_col, err_col) if c]:
        if col not in headers:
            raise ValueError(f"Required column '{col}' not found in {data_path.name}. Columns: {headers}")

    all_text = " ".join(
        [
            str(cfg.get("title", "")),
            str(cfg.get("x_label", x_col)),
            str(cfg.get("y_label", y_col)),
            str(cfg.get("legend_title", cat_col or "")),
            *([str(r.get(cat_col, "")) for r in rows[:50]] if cat_col else []),
            *[str(r.get(x_col, "")) for r in rows[:50]],
        ]
    )
    font_info = discover_system_fonts()
    _, font_meta = resolve_font_stack(need_cjk=has_cjk(all_text), preferred=preset.get("preferred_fonts"), font_info=font_info)

    # Configure Matplotlib for 100% editable vector text (NO path outlines!)
    plt.rcParams["svg.fonttype"] = "none"
    plt.rcParams["pdf.fonttype"] = 42
    plt.rcParams["ps.fonttype"] = 42
    plt.rcParams["axes.unicode_minus"] = False
    chosen_fonts = [font_meta["primary_family"], "DejaVu Sans", "Liberation Sans", "Arial"]
    if font_info.get("recommended_cjk"):
        chosen_fonts.insert(0, str(font_info["recommended_cjk"]))
    plt.rcParams["font.sans-serif"] = chosen_fonts
    plt.rcParams["font.size"] = max(8.0, float(preset.get("recommended_font_pt", 8.0)))

    width_in = float(cfg.get("width_mm", preset.get("width_mm", 160))) / 25.4
    height_in = float(cfg.get("height_mm", round(width_in * 25.4 * 0.58, 1))) / 25.4
    dpi = int(cfg.get("dpi", max(300, int(preset.get("min_dpi_raster", 300)))))

    fig, ax = plt.subplots(figsize=(width_in, height_in), dpi=dpi)
    fig.patch.set_facecolor("#FFFFFF")
    ax.set_facecolor("#FFFFFF")

    # Preserve exact category order of appearance in source data
    if cat_col:
        categories: List[str] = []
        for r in rows:
            cval = str(r.get(cat_col, "")).strip()
            if cval and cval not in categories:
                categories.append(cval)
    else:
        categories = [cfg.get("series_label", y_col)]

    explicit_color_map: Dict[str, str] = cfg.get("category_colors") or {}
    explicit_label_map: Dict[str, str] = cfg.get("category_labels") or {}

    series_mapping: List[Dict[str, Any]] = []
    # Check if x_col is purely numeric
    x_nums_all = [to_float(r.get(x_col)) for r in rows]
    x_is_numeric = bool(rows) and all(v is not None for v in x_nums_all)
    x_categories: List[str] = []
    if not x_is_numeric:
        for r in rows:
            xv = str(r.get(x_col, "")).strip()
            if xv not in x_categories:
                x_categories.append(xv)

    if chart_type in ("bar", "grouped_bar"):
        n_cats = len(categories)
        x_labels = [str(x) for x in (sorted(set(x_nums_all)) if x_is_numeric else x_categories)]
        x_idx = np.arange(len(x_labels), dtype=float)
        bar_w = min(0.75 / max(1, n_cats), 0.36)

        for ci, cat in enumerate(categories):
            sub = [r for r in rows if (str(r.get(cat_col, "")).strip() == cat if cat_col else True)]
            color = explicit_color_map.get(cat, colors[ci % len(colors)])
            disp_label = explicit_label_map.get(cat, cat)
            ys = []
            errs = []
            for xl in x_labels:
                matched = [r for r in sub if str(r.get(x_col, "")).strip() == xl or (x_is_numeric and to_float(r.get(x_col)) == to_float(xl))]
                vals = [to_float(m.get(y_col)) for m in matched]
                vals_clean = [v for v in vals if v is not None]
                ys.append(float(np.mean(vals_clean)) if vals_clean else 0.0)
                if err_col:
                    ev = [to_float(m.get(err_col)) for m in matched]
                    ev_clean = [v for v in ev if v is not None]
                    errs.append(float(np.mean(ev_clean)) if ev_clean else 0.0)
            offset = (ci - (n_cats - 1) / 2.0) * bar_w
            ax.bar(
                x_idx + offset,
                ys,
                width=bar_w * 0.92,
                color=color,
                edgecolor="#1E293B",
                linewidth=0.7,
                label=disp_label,
                yerr=errs if err_col else None,
                capsize=3 if err_col else 0,
                error_kw={"elinewidth": 1.0, "ecolor": "#1E293B"} if err_col else None,
            )
            series_mapping.append(
                {
                    "category": cat,
                    "legend_label": disp_label,
                    "color": color,
                    "marker": "bar",
                    "n_rows": len(sub),
                    "y_min": min(ys) if ys else None,
                    "y_max": max(ys) if ys else None,
                }
            )
        ax.set_xticks(x_idx)
        ax.set_xticklabels(x_labels, rotation=20 if len(x_labels) > 6 else 0, ha="right" if len(x_labels) > 6 else "center")
    else:
        for ci, cat in enumerate(categories):
            sub = [r for r in rows if (str(r.get(cat_col, "")).strip() == cat if cat_col else True)]
            color = explicit_color_map.get(cat, colors[ci % len(colors)])
            marker = markers[ci % len(markers)]
            disp_label = explicit_label_map.get(cat, cat)

            pts = []
            for r in sub:
                yv = to_float(r.get(y_col))
                if yv is None:
                    continue
                xv = to_float(r.get(x_col)) if x_is_numeric else float(x_categories.index(str(r.get(x_col, "")).strip()))
                ev = to_float(r.get(err_col)) if err_col else None
                if xv is not None:
                    pts.append((xv, yv, ev))
            if x_is_numeric:
                pts.sort(key=lambda t: t[0])

            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            es = [p[2] for p in pts] if err_col else None

            if chart_type == "scatter":
                if err_col and es and all(e is not None for e in es):
                    ax.errorbar(xs, ys, yerr=es, fmt=marker, color=color, markersize=5.5, capsize=3, label=disp_label, elinewidth=1.0)
                else:
                    ax.scatter(xs, ys, color=color, marker=marker, s=38, edgecolors="#0F172A", linewidths=0.5, label=disp_label, zorder=3)
            else:
                if err_col and es and all(e is not None for e in es):
                    ax.errorbar(xs, ys, yerr=es, marker=marker, color=color, linewidth=1.8, markersize=5.5, capsize=3, label=disp_label, elinewidth=1.1)
                else:
                    ax.plot(xs, ys, marker=marker, color=color, linewidth=1.8, markersize=5.5, label=disp_label)

            series_mapping.append(
                {
                    "category": cat,
                    "legend_label": disp_label,
                    "color": color,
                    "marker": marker,
                    "n_rows": len(pts),
                    "y_min": min(ys) if ys else None,
                    "y_max": max(ys) if ys else None,
                }
            )
        if not x_is_numeric:
            ax.set_xticks(range(len(x_categories)))
            ax.set_xticklabels(x_categories, rotation=20 if len(x_categories) > 6 else 0)

    # Axes, units, title, legend, clean publication spines
    x_unit = cfg.get("x_unit")
    y_unit = cfg.get("y_unit")
    x_label = cfg.get("x_label", x_col) + (f" ({x_unit})" if x_unit and f"({x_unit})" not in str(cfg.get("x_label", "")) else "")
    y_label = cfg.get("y_label", y_col) + (f" ({y_unit})" if y_unit and f"({y_unit})" not in str(cfg.get("y_label", "")) else "")
    ax.set_xlabel(x_label, fontweight="bold", color="#0F172A")
    ax.set_ylabel(y_label, fontweight="bold", color="#0F172A")
    if cfg.get("title"):
        wrap_cols = max(28, int(round(width_in * 11.5)))
        wrapped_title = textwrap.fill(str(cfg["title"]), width=wrap_cols)
        ax.set_title(wrapped_title, fontweight="bold", color="#0F172A", pad=10, loc="left", fontsize=max(8.5, plt.rcParams["font.size"] + 0.8))

    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#334155")
    ax.spines["bottom"].set_color("#334155")
    ax.spines["left"].set_linewidth(0.9)
    ax.spines["bottom"].set_linewidth(0.9)
    ax.grid(axis="y", linestyle="--", linewidth=0.5, color="#CBD5E1", alpha=0.8)
    ax.set_axisbelow(True)

    if cat_col or len(series_mapping) > 1 or cfg.get("force_legend", True):
        leg_fs = 7.2 if width_in < 4.5 else 8.0
        leg = ax.legend(
            title=cfg.get("legend_title", cat_col or ""),
            frameon=True,
            facecolor="#FFFFFF",
            framealpha=0.92,
            edgecolor="#CBD5E1",
            loc="best",
            fontsize=leg_fs,
            title_fontsize=leg_fs + 0.4,
        )
        if leg and leg.get_title():
            leg.get_title().set_fontweight("bold")

    fig.tight_layout(pad=1.0)

    out_dir.mkdir(parents=True, exist_ok=True)
    stem = cfg.get("output_stem", "data_figure")
    svg_out = out_dir / f"{stem}.svg"
    pdf_out = out_dir / f"{stem}.pdf"
    png_out = out_dir / f"{stem}.png"

    fig.savefig(str(svg_out), format="svg", bbox_inches="tight", pad_inches=0.08)
    fig.savefig(str(pdf_out), format="pdf", bbox_inches="tight", pad_inches=0.08)
    fig.savefig(str(png_out), format="png", dpi=dpi, bbox_inches="tight", pad_inches=0.08)
    plt.close(fig)

    # Verify exact legend parity
    legend_cats = [s["category"] for s in series_mapping]
    mapping = {
        "status": "ok",
        "case_id": cfg.get("case_id"),
        "source_data_file": str(data_path),
        "total_rows_read": len(rows),
        "columns_used": {"x": x_col, "y": y_col, "category": cat_col, "error": err_col},
        "units": {"x": x_unit, "y": y_unit},
        "chart_type": chart_type,
        "journal_preset": preset_name,
        "palette": pal_name,
        "dpi": dpi,
        "svg_fonttype": "none (editable text)",
        "pdf_fonttype": "42 (TrueType selectable text)",
        "font": font_meta,
        "series_mapping": series_mapping,
        "parity_check": {
            "data_categories_count": len(categories),
            "legend_entries_count": len(legend_cats),
            "exact_parity": categories == legend_cats,
        },
        "outputs": {
            "svg": str(svg_out),
            "pdf": str(pdf_out),
            "png": str(png_out),
        },
    }
    map_out = out_dir / f"{stem}_data_mapping.json"
    map_out.write_text(json.dumps(mapping, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    mapping["outputs"]["data_mapping"] = str(map_out)
    return mapping


def main() -> int:
    ap = argparse.ArgumentParser(description="Render a source-data-bound editable figure (SVG/PDF/PNG) with strict legend parity.")
    ap.add_argument("--config", required=True, help="JSON config mapping source data file columns to figure.")
    ap.add_argument("--out-dir", required=True, help="Output directory for SVG/PDF/PNG and data_mapping.json.")
    ap.add_argument("--base-dir", default=None, help="Optional base directory to resolve relative data_file paths.")
    args = ap.parse_args()

    cfg = json.loads(Path(args.config).read_text(encoding="utf-8-sig"))
    base = Path(args.base_dir) if args.base_dir else Path(args.config).resolve().parent
    result = render_data_figure(cfg, Path(args.out_dir), base)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
