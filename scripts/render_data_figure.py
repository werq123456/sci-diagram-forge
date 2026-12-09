#!/usr/bin/env python3
"""Source-Data-Bound Editable Chart/Figure Engine (v2 — 10-Type Multi-Panel + SVG Lineage).

Generates publication-grade, 100% editable vector SVG (svg.fonttype='none'), selectable-text
PDF (pdf.fonttype=42), and high-DPI PNG/EPS/TIFF directly from real CSV/TSV/XLSX/JSON tables.

Supports:
  - Both single-panel flat v1 configs AND multi-panel v2 specs (`panels[]`)
  - 10 scientific chart types: bar, grouped_bar, stacked_bar, line, scatter,
    box, violin, heatmap, volcano, dotplot
  - Automatic SHA-256 source hashing & xlink-safe `data-source-*` SVG DOM lineage injection
  - Explicit error bar definitions (SD / SEM / 95% CI / column), raw-point strip overlay
    (`show_points`), group sample sizes (`show_n`), and source-grounded significance brackets
  - Strict programmatic legend-to-table parity emitted in `*_data_mapping.json`
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import math
import re
import sys
import textwrap
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from font_utils import discover_system_fonts, has_cjk, resolve_font_stack  # noqa: E402

PALETTES_PATH = SKILL_ROOT / "references" / "palettes.json"
PRESETS_PATH = SKILL_ROOT / "references" / "journal_presets.json"
SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK_NS)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def slug(raw: Any) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(raw)).strip("_") or "item"


def load_table(path: Path, sheet: Optional[str] = None) -> Tuple[List[str], List[Dict[str, Any]]]:
    ext = path.suffix.lower()
    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f, delimiter=delim)
            return list(reader.fieldnames or []), list(reader)
    if ext == ".json":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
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
    if not s or s.lower() in ("na", "n/a", "nan", "null", "none", ""):
        return None
    try:
        v = float(s)
        return None if (math.isnan(v) or math.isinf(v)) else v
    except ValueError:
        return None


def apply_filter(indexed_rows: List[Tuple[int, Dict[str, Any]]], filt: Optional[List[Dict[str, Any]]]) -> List[Tuple[int, Dict[str, Any]]]:
    if not filt:
        return indexed_rows
    out: List[Tuple[int, Dict[str, Any]]] = []
    for ridx, r in indexed_rows:
        keep = True
        for cond in filt:
            col = cond.get("column")
            op = str(cond.get("op", "=="))
            val = cond.get("value")
            raw = r.get(col)
            sraw = str(raw).strip() if raw is not None else ""
            if op == "==":
                keep = sraw == str(val)
            elif op == "!=":
                keep = sraw != str(val)
            elif op == "in":
                keep = sraw in [str(x) for x in (val or [])]
            elif op == "not_in":
                keep = sraw not in [str(x) for x in (val or [])]
            else:
                fraw, fval = to_float(raw), to_float(val)
                if fraw is None or fval is None:
                    keep = False
                elif op == ">":
                    keep = fraw > fval
                elif op == ">=":
                    keep = fraw >= fval
                elif op == "<":
                    keep = fraw < fval
                elif op == "<=":
                    keep = fraw <= fval
            if not keep:
                break
        if keep:
            out.append((ridx, r))
    return out


def aggregate_values(vals: List[float], mode: str) -> float:
    import numpy as np  # type: ignore

    if not vals:
        return 0.0
    if mode == "median":
        return float(np.median(vals))
    if mode == "sum":
        return float(np.sum(vals))
    return float(np.mean(vals))


def compute_error(vals: List[float], err_vals: List[float], err_mode: str) -> Optional[float]:
    import numpy as np  # type: ignore

    if err_mode == "none":
        return None
    if err_mode == "column":
        return float(np.mean(err_vals)) if err_vals else None
    if len(vals) < 2:
        return 0.0
    sd = float(np.std(vals, ddof=1))
    if err_mode == "sd":
        return sd
    sem = sd / math.sqrt(len(vals))
    if err_mode == "sem":
        return sem
    if err_mode == "ci95":
        return 1.96 * sem
    return None


def axis_title_with_unit(label: str, unit: Optional[str]) -> str:
    label = str(label or "").strip()
    unit = str(unit or "").strip()
    if unit and f"({unit})" not in label and f"[{unit}]" not in label:
        return f"{label} ({unit})"
    return label


def normalize_to_panels(cfg: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], bool]:
    """Normalize either a flat single-panel v1 config or multi-panel v2 config into a panels list."""
    if isinstance(cfg.get("panels"), list) and cfg["panels"]:
        return cfg["panels"], False
    panel = dict(cfg)
    panel.setdefault("panel_id", "p0")
    return [panel], True


def draw_significance_brackets(
    ax: Any,
    sigs: List[Dict[str, Any]],
    anchor_map: Dict[str, Tuple[float, float]],
    y_top_init: float,
    pid: str,
    glyphs: List[Dict[str, Any]],
    font_pt: float,
) -> float:
    if not sigs:
        return y_top_init
    y_min, _ = ax.get_ylim()
    span = max(1e-6, y_top_init - min(0.0, y_min))
    step = span * 0.10
    cur_y = y_top_init + span * 0.06
    for idx, sig in enumerate(sigs):
        ka = str(sig.get("group_a", ""))
        kb = str(sig.get("group_b", ""))
        xg = sig.get("x_group")
        key_a = f"{xg}::{ka}" if xg and f"{xg}::{ka}" in anchor_map else ka
        key_b = f"{xg}::{kb}" if xg and f"{xg}::{kb}" in anchor_map else kb
        if key_a not in anchor_map or key_b not in anchor_map:
            continue
        xa, ya = anchor_map[key_a]
        xb, yb = anchor_map[key_b]
        y_line = max(cur_y, max(ya, yb) + span * 0.05)
        h = span * 0.03
        gid = f"glyph-{slug(pid)}-sig-{idx}"
        ln = ax.plot([xa, xa, xb, xb], [y_line - h, y_line, y_line, y_line - h], color="#0F172A", linewidth=0.95, clip_on=False)[0]
        ln.set_gid(gid)
        lbl = str(sig.get("label", ""))
        ax.text(
            (xa + xb) / 2.0,
            y_line + span * 0.015,
            lbl,
            ha="center",
            va="bottom",
            fontsize=max(6.5, font_pt),
            fontweight="bold",
            color="#0F172A",
        )
        glyphs.append(
            {
                "gid": gid,
                "kind": "significance_bracket",
                "group_a": ka,
                "group_b": kb,
                "label": lbl,
                "p_value": sig.get("p_value"),
                "source_ref": sig.get("source_ref"),
            }
        )
        cur_y = y_line + step
    return cur_y + span * 0.06


def inject_svg_lineage(svg_path: Path, lineage: Dict[str, Any]) -> Dict[str, Any]:
    """Post-process Matplotlib SVG DOM (xlink-safe) to stamp data-source-* onto every glyph group."""
    tree = ET.parse(str(svg_path))
    root = tree.getroot()

    gid_lookup: Dict[str, Dict[str, Any]] = {}
    for p in lineage.get("panels", []):
        sf = p.get("source_file_name", "")
        sh = p.get("source_sha256", "")
        unit = p.get("y_unit") or p.get("colorbar_unit") or ""
        for g in p.get("glyphs", []):
            gid_lookup[g["gid"]] = {**g, "source_file_name": sf, "source_sha256": sh, "unit": unit}

    stamped = 0
    for elem in root.iter():
        eid = elem.attrib.get("id")
        if eid and eid in gid_lookup:
            info = gid_lookup[eid]
            elem.set("data-glyph-kind", str(info.get("kind", "")))
            if info.get("source_file_name"):
                elem.set("data-source-file", str(info["source_file_name"]))
            if info.get("source_sha256"):
                elem.set("data-source-sha256", str(info["source_sha256"])[:16])
            if info.get("source_rows"):
                rows_list = info["source_rows"]
                rows_str = ",".join(str(r) for r in rows_list[:20]) + (f"...(+{len(rows_list) - 20})" if len(rows_list) > 20 else "")
                elem.set("data-source-rows", rows_str)
            if info.get("plotted_value") is not None:
                elem.set("data-plotted-value", f"{float(info['plotted_value']):.6g}")
            if info.get("error_value") is not None:
                elem.set("data-error-value", f"{float(info['error_value']):.6g}")
            if info.get("error_definition"):
                elem.set("data-error-def", str(info["error_definition"]))
            if info.get("n") is not None:
                elem.set("data-n", str(info["n"]))
            if info.get("category") is not None:
                elem.set("data-category", str(info["category"]))
            if info.get("unit"):
                elem.set("data-unit", str(info["unit"]))
            stamped += 1

    root.set("data-case-id", str(lineage.get("case_id", "")))
    root.set("data-journal-preset", str(lineage.get("journal_preset", "")))
    root.set("data-engine-version", "2.0")
    tree.write(str(svg_path), encoding="utf-8", xml_declaration=True)
    return {"glyphs_recorded": len(gid_lookup), "svg_groups_stamped": stamped}


def render_data_figure(
    cfg: Dict[str, Any],
    out_dir: Path,
    base_dir: Optional[Path] = None,
    preset_override: Optional[str] = None,
    transparent_override: Optional[bool] = None,
) -> Dict[str, Any]:
    import matplotlib  # type: ignore

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # type: ignore
    import numpy as np  # type: ignore

    pal_doc = json.loads(PALETTES_PATH.read_text(encoding="utf-8"))
    palettes = pal_doc.get("palettes", {})
    semantic = pal_doc.get("semantic", {})
    presets = json.loads(PRESETS_PATH.read_text(encoding="utf-8")).get("presets", {})

    preset_name = preset_override or cfg.get("journal_preset", "nature_double")
    preset = presets.get(preset_name, presets["nature_double"])
    pal_name = cfg.get("palette", "okabe_ito")
    pal = palettes.get(pal_name, palettes["okabe_ito"])
    colors = pal["categorical"]
    markers = pal.get("markers", ["o", "s", "^", "D", "v", "P", "X", "*"])

    panels, is_flat_single = normalize_to_panels(cfg)
    loaded_panels: List[Tuple[Dict[str, Any], Path, str, List[str], List[Tuple[int, Dict[str, Any]]]]] = []
    source_hashes: Dict[str, Dict[str, Any]] = {}

    for p in panels:
        df_rel = p["data_file"]
        df_path = Path(df_rel)
        if not df_path.exists() and base_dir is not None:
            cand = base_dir / df_rel
            if cand.exists():
                df_path = cand
        if not df_path.exists():
            raise FileNotFoundError(f"Source data file not found: {df_rel}")
        fhash = sha256_file(df_path)
        source_hashes[df_path.name] = {"path": str(df_path), "sha256": fhash, "size_bytes": df_path.stat().st_size}
        headers, raw_rows = load_table(df_path, p.get("sheet"))
        # Validate required columns early
        for col_key in ("x_column", "y_column", "category_column", "error_column", "row_label_column", "size_column", "color_column", "label_column"):
            cval = p.get(col_key)
            if cval and cval not in headers:
                raise ValueError(f"Required column '{cval}' not found in {df_path.name}. Columns: {headers}")
        for vc in p.get("value_columns") or []:
            if vc not in headers:
                raise ValueError(f"Value column '{vc}' not found in {df_path.name}. Columns: {headers}")
        indexed = [(idx, r) for idx, r in enumerate(raw_rows, start=2)]
        indexed = apply_filter(indexed, p.get("filter"))
        loaded_panels.append((p, df_path, fhash, headers, indexed))

    # CJK font detection across all labels and table rows
    text_parts = [str(cfg.get("title", "")), str(cfg.get("caption_note", ""))]
    for p, _, _, _, indexed in loaded_panels:
        for k in ("title", "x_label", "y_label", "legend_title", "colorbar_label", "error_definition"):
            if p.get(k):
                text_parts.append(str(p[k]))
        for ck in ("x_column", "category_column", "row_label_column", "label_column"):
            col = p.get(ck)
            if col:
                for _, r in indexed[:60]:
                    if r.get(col) is not None:
                        text_parts.append(str(r[col]))
        for vc in p.get("value_columns") or []:
            text_parts.append(str(vc))
    font_info = discover_system_fonts()
    _, font_meta = resolve_font_stack(
        need_cjk=has_cjk(" ".join(text_parts)),
        preferred=preset.get("preferred_fonts"),
        font_info=font_info,
    )

    # Derive journal-compliant typography from journal_presets.json
    base_pt = max(7.5, float(preset.get("recommended_font_pt", 8.0)))
    tick_pt = max(6.5, base_pt - 0.5)
    axis_label_pt = base_pt + 0.5
    title_pt = base_pt + 1.0
    panel_label_pt = base_pt + 3.0
    legend_pt = max(6.5, base_pt - 0.7)
    axis_lw = max(0.75, float(preset.get("min_stroke_pt", 0.5)) * 1.6)
    data_lw = max(1.4, axis_lw * 1.9)
    marker_sz = 5.0 if float(preset.get("width_mm", 160)) >= 120 else 4.2

    plt.rcParams["svg.fonttype"] = "none"
    plt.rcParams["pdf.fonttype"] = 42
    plt.rcParams["ps.fonttype"] = 42
    plt.rcParams["axes.unicode_minus"] = False
    chosen_fonts = [str(font_meta["primary_family"]), "DejaVu Sans", "Liberation Sans", "Arial"]
    if has_cjk(" ".join(text_parts)) and font_info.get("recommended_cjk"):
        chosen_fonts.insert(0, str(font_info["recommended_cjk"]))
    plt.rcParams["font.family"] = "sans-serif"
    plt.rcParams["font.sans-serif"] = chosen_fonts
    plt.rcParams["font.size"] = base_pt
    plt.rcParams["axes.linewidth"] = axis_lw
    plt.rcParams["xtick.major.width"] = axis_lw
    plt.rcParams["ytick.major.width"] = axis_lw
    plt.rcParams["xtick.labelsize"] = tick_pt
    plt.rcParams["ytick.labelsize"] = tick_pt
    plt.rcParams["axes.labelsize"] = axis_label_pt
    plt.rcParams["legend.fontsize"] = legend_pt

    layout_cfg = cfg.get("layout") or {}
    n_panels = len(panels)
    cols = int(layout_cfg.get("cols", min(2, n_panels)))
    rows_grid = int(layout_cfg.get("rows", math.ceil(n_panels / max(1, cols))))

    width_mm = float(cfg.get("width_mm", preset.get("width_mm", 160)))
    default_h_mm = round(width_mm * (0.58 if n_panels == 1 else 0.52 * rows_grid), 1)
    height_mm = float(cfg.get("height_mm", min(default_h_mm, float(preset.get("max_height_mm", 240)))))
    dpi = int(cfg.get("dpi", max(300, int(preset.get("min_dpi_raster", 300)))))
    transparent = bool(cfg.get("transparent", False)) if transparent_override is None else transparent_override

    fig = plt.figure(figsize=(width_mm / 25.4, height_mm / 25.4), dpi=dpi, constrained_layout=True)
    if not transparent:
        fig.patch.set_facecolor("#FFFFFF")
    else:
        fig.patch.set_alpha(0.0)

    gs = fig.add_gridspec(
        rows_grid,
        cols,
        width_ratios=layout_cfg.get("width_ratios"),
        height_ratios=layout_cfg.get("height_ratios"),
    )

    if n_panels > 1 and cfg.get("title"):
        wrap_w = max(40, int(round((width_mm / 25.4) * 11.5)))
        fig.suptitle(
            textwrap.fill(str(cfg["title"]), width=wrap_w),
            fontsize=title_pt + 1.0,
            fontweight="bold",
            color="#0F172A",
            x=0.02,
            ha="left",
        )

    rng = np.random.default_rng(42)
    panel_lineages: List[Dict[str, Any]] = []
    footer_notes: List[str] = []

    for p_idx, (p, df_path, fhash, headers, indexed_rows) in enumerate(loaded_panels):
        ax = fig.add_subplot(gs[p_idx // cols, p_idx % cols])
        if not transparent:
            ax.set_facecolor("#FFFFFF")
        else:
            ax.set_facecolor("none")

        pid = str(p.get("panel_id", f"p{p_idx}"))
        plabel = p.get("panel_label") or (chr(65 + p_idx) if n_panels > 1 else None)
        ctype = str(p.get("chart_type", "line")).lower()
        err_mode = str(p.get("error_mode", "column" if p.get("error_column") else "none")).lower()
        err_def = str(p.get("error_definition", "") or "").strip()
        agg_mode = str(p.get("aggregate", "mean")).lower()
        explicit_colors: Dict[str, str] = p.get("category_colors") or {}
        explicit_labels: Dict[str, str] = p.get("category_labels") or {}

        glyphs: List[Dict[str, Any]] = []
        series_map: List[Dict[str, Any]] = []
        anchor_map: Dict[str, Tuple[float, float]] = {}
        y_top_data = 0.0
        raw_categories_seen: List[str] = []

        def get_ordered_unique(col_name: str, explicit_order: Optional[List[str]]) -> List[str]:
            seen: List[str] = []
            for _, r in indexed_rows:
                val = str(r.get(col_name, "")).strip()
                if val and val not in seen:
                    seen.append(val)
            if explicit_order:
                ordered = [x for x in explicit_order if x in seen]
                for x in seen:
                    if x not in ordered:
                        ordered.append(x)
                return ordered
            return seen

        if ctype in ("bar", "grouped_bar"):
            x_col = p["x_column"]
            y_col = p["y_column"]
            cat_col = p.get("category_column")
            err_col = p.get("error_column")
            x_cats = get_ordered_unique(x_col, p.get("x_order"))
            cats = get_ordered_unique(cat_col, p.get("category_order")) if cat_col else [p.get("series_label", p.get("y_label", y_col))]
            raw_categories_seen = list(cats)
            x_idx = np.arange(len(x_cats), dtype=float)
            n_cats = len(cats)
            bar_w = min(0.76 / max(1, n_cats), 0.55 if n_cats == 1 else 0.36)

            for ci, cat in enumerate(cats):
                col_hex = explicit_colors.get(cat, colors[ci % len(colors)])
                disp_label = explicit_labels.get(cat, cat)
                cat_total_n = 0
                ys_all: List[float] = []
                for xi, xk in enumerate(x_cats):
                    matched = [
                        (ridx, r)
                        for ridx, r in indexed_rows
                        if str(r.get(x_col, "")).strip() == xk and (not cat_col or str(r.get(cat_col, "")).strip() == cat)
                    ]
                    valid_pairs = [(ridx, to_float(r.get(y_col)), to_float(r.get(err_col)) if err_col else None) for ridx, r in matched]
                    valid_pairs = [(ridx, yv, ev) for ridx, yv, ev in valid_pairs if yv is not None]
                    yvals = [yv for _, yv, _ in valid_pairs]
                    evals = [ev for _, _, ev in valid_pairs if ev is not None]
                    row_ids = [ridx for ridx, _, _ in valid_pairs]
                    cat_total_n += len(yvals)
                    plotted = aggregate_values(yvals, agg_mode)
                    ys_all.append(plotted)
                    err_v = compute_error(yvals, evals, err_mode)
                    xpos = float(x_idx[xi] + (ci - (n_cats - 1) / 2.0) * bar_w)
                    gid = f"glyph-{slug(pid)}-bar-{slug(cat)}-{xi}"
                    bar_color = explicit_colors.get(xk, colors[xi % len(colors)]) if (n_cats == 1 and not cat_col) else col_hex

                    rect = ax.bar(
                        [xpos],
                        [plotted],
                        width=bar_w * 0.88,
                        color=bar_color,
                        edgecolor="#0F172A",
                        linewidth=0.7,
                        label=disp_label if (xi == 0 and cat_col) else None,
                        zorder=2,
                    )[0]
                    rect.set_gid(gid)

                    top_here = plotted
                    if err_v is not None:
                        eb = ax.errorbar(
                            [xpos],
                            [plotted],
                            yerr=[err_v],
                            fmt="none",
                            ecolor="#0F172A",
                            elinewidth=0.95,
                            capsize=2.8,
                            zorder=4,
                        )
                        for ln in eb[2]:
                            ln.set_gid(f"{gid}-err")
                        top_here = max(top_here, plotted + err_v)

                    if p.get("show_points") and len(yvals) > 1:
                        jitter = rng.uniform(-bar_w * 0.22, bar_w * 0.22, size=len(yvals))
                        sc = ax.scatter(
                            xpos + jitter,
                            yvals,
                            s=max(10, marker_sz ** 2 * 0.6),
                            color="#FFFFFF",
                            edgecolors="#0F172A",
                            linewidths=0.7,
                            zorder=5,
                        )
                        sc.set_gid(f"{gid}-pts")
                        top_here = max(top_here, max(yvals))

                    y_top_data = max(y_top_data, top_here)
                    anchor_map[f"{xk}::{cat}"] = (xpos, top_here)
                    if not cat_col:
                        anchor_map[xk] = (xpos, top_here)
                    if len(x_cats) == 1:
                        anchor_map[cat] = (xpos, top_here)

                    glyphs.append(
                        {
                            "gid": gid,
                            "kind": "bar",
                            "x_key": xk,
                            "category": cat if cat_col else xk,
                            "source_rows": row_ids,
                            "raw_values": yvals,
                            "plotted_value": round(plotted, 6),
                            "error_value": round(err_v, 6) if err_v is not None else None,
                            "error_definition": err_def or None,
                            "n": len(yvals),
                        }
                    )
                if cat_col:
                    series_map.append(
                        {
                            "category": cat,
                            "legend_label": disp_label,
                            "color": col_hex,
                            "marker": "bar",
                            "n_rows": cat_total_n,
                            "y_min": min(ys_all) if ys_all else None,
                            "y_max": max(ys_all) if ys_all else None,
                        }
                    )
                else:
                    raw_categories_seen = list(x_cats)
                    for xi, xk in enumerate(x_cats):
                        cnt = sum(g["n"] for g in glyphs if g["x_key"] == xk)
                        series_map.append(
                            {
                                "category": xk,
                                "legend_label": explicit_labels.get(xk, xk),
                                "color": explicit_colors.get(xk, colors[xi % len(colors)]),
                                "marker": "bar",
                                "n_rows": cnt,
                            }
                        )

            tlabels = [
                f"{xk}\n(n={sum(g['n'] for g in glyphs if g['x_key'] == xk)})" if (p.get("show_n") and not cat_col) else xk
                for xk in x_cats
            ]
            ax.set_xticks(x_idx)
            rot = 24 if (len(x_cats) > 5 or any(len(s) > 12 for s in x_cats)) else 0
            ax.set_xticklabels(tlabels, rotation=rot, ha="right" if rot else "center")

        elif ctype == "stacked_bar":
            x_col, y_col, cat_col = p["x_column"], p["y_column"], p["category_column"]
            x_cats = get_ordered_unique(x_col, p.get("x_order"))
            cats = get_ordered_unique(cat_col, p.get("category_order"))
            raw_categories_seen = list(cats)
            x_idx = np.arange(len(x_cats), dtype=float)
            bottoms = np.zeros(len(x_cats), dtype=float)

            for ci, cat in enumerate(cats):
                col_hex = explicit_colors.get(cat, colors[ci % len(colors)])
                disp_label = explicit_labels.get(cat, cat)
                cat_n = 0
                for xi, xk in enumerate(x_cats):
                    matched = [
                        (ridx, to_float(r.get(y_col)))
                        for ridx, r in indexed_rows
                        if str(r.get(x_col, "")).strip() == xk and str(r.get(cat_col, "")).strip() == cat
                    ]
                    valid = [(ridx, yv) for ridx, yv in matched if yv is not None]
                    yvals = [yv for _, yv in valid]
                    row_ids = [ridx for ridx, _ in valid]
                    cat_n += len(yvals)
                    val = aggregate_values(yvals, agg_mode if agg_mode != "none" else "sum")
                    gid = f"glyph-{slug(pid)}-stack-{slug(cat)}-{xi}"
                    rect = ax.bar(
                        [x_idx[xi]],
                        [val],
                        bottom=[bottoms[xi]],
                        width=0.58,
                        color=col_hex,
                        edgecolor="#0F172A",
                        linewidth=0.65,
                        label=disp_label if xi == 0 else None,
                        zorder=2,
                    )[0]
                    rect.set_gid(gid)
                    bottoms[xi] += val
                    y_top_data = max(y_top_data, float(bottoms[xi]))
                    glyphs.append(
                        {"gid": gid, "kind": "stacked_bar_segment", "x_key": xk, "category": cat, "source_rows": row_ids, "raw_values": yvals, "plotted_value": round(val, 6), "n": len(yvals)}
                    )
                series_map.append({"category": cat, "legend_label": disp_label, "color": col_hex, "marker": "bar", "n_rows": cat_n})
            ax.set_xticks(x_idx)
            ax.set_xticklabels(x_cats, rotation=22 if len(x_cats) > 5 else 0, ha="right" if len(x_cats) > 5 else "center")

        elif ctype in ("line", "scatter"):
            x_col, y_col = p["x_column"], p["y_column"]
            cat_col = p.get("category_column")
            err_col = p.get("error_column")
            size_col = p.get("size_column")
            cats = get_ordered_unique(cat_col, p.get("category_order")) if cat_col else [p.get("series_label", y_col)]
            raw_categories_seen = list(cats)

            all_x_nums = [to_float(r.get(x_col)) for _, r in indexed_rows]
            x_is_num = bool(indexed_rows) and all(v is not None for v in all_x_nums)
            x_cats = [] if x_is_num else get_ordered_unique(x_col, p.get("x_order"))

            for ci, cat in enumerate(cats):
                col_hex = explicit_colors.get(cat, colors[ci % len(colors)])
                mk = markers[ci % len(markers)]
                disp_label = explicit_labels.get(cat, cat)
                sub = [(ridx, r) for ridx, r in indexed_rows if (not cat_col or str(r.get(cat_col, "")).strip() == cat)]

                if ctype == "line":
                    grouped: Dict[Any, List[Tuple[int, float, Optional[float]]]] = {}
                    for ridx, r in sub:
                        yv = to_float(r.get(y_col))
                        if yv is None:
                            continue
                        xk = to_float(r.get(x_col)) if x_is_num else str(r.get(x_col, "")).strip()
                        ev = to_float(r.get(err_col)) if err_col else None
                        if xk is not None:
                            grouped.setdefault(xk, []).append((ridx, yv, ev))
                    x_keys = sorted(grouped.keys()) if x_is_num else [xk for xk in x_cats if xk in grouped]
                    xs_plot, ys_plot, es_plot, all_rows_cat = [], [], [], []
                    gid_line = f"glyph-{slug(pid)}-line-{slug(cat)}"
                    for xk in x_keys:
                        pts = grouped[xk]
                        yvals = [t[1] for t in pts]
                        evals = [t[2] for t in pts if t[2] is not None]
                        rids = [t[0] for t in pts]
                        all_rows_cat.extend(rids)
                        xv = float(xk) if x_is_num else float(x_cats.index(xk))
                        yv = aggregate_values(yvals, agg_mode)
                        ev = compute_error(yvals, evals, err_mode)
                        xs_plot.append(xv)
                        ys_plot.append(yv)
                        es_plot.append(ev)
                        y_top_data = max(y_top_data, yv + (ev or 0.0))
                        glyphs.append(
                            {
                                "gid": gid_line,
                                "kind": "line_point",
                                "x_key": xk,
                                "category": cat,
                                "source_rows": rids,
                                "raw_values": yvals,
                                "plotted_value": round(yv, 6),
                                "error_value": round(ev, 6) if ev is not None else None,
                                "error_definition": err_def or None,
                                "n": len(yvals),
                            }
                        )
                    lbl_txt = f"{disp_label} (n={len(all_rows_cat)})" if (p.get("show_n") and cat_col) else disp_label
                    if err_mode != "none" and any(e is not None for e in es_plot):
                        eb = ax.errorbar(
                            xs_plot,
                            ys_plot,
                            yerr=[e or 0.0 for e in es_plot],
                            color=col_hex,
                            marker=mk,
                            linewidth=data_lw,
                            markersize=marker_sz,
                            capsize=2.8,
                            elinewidth=1.0,
                            label=lbl_txt,
                            zorder=3,
                        )
                        eb[0].set_gid(gid_line)
                    else:
                        ln = ax.plot(
                            xs_plot,
                            ys_plot,
                            color=col_hex,
                            marker=mk,
                            linewidth=data_lw,
                            markersize=marker_sz,
                            label=lbl_txt,
                            zorder=3,
                        )[0]
                        ln.set_gid(gid_line)
                    series_map.append(
                        {
                            "category": cat,
                            "legend_label": disp_label,
                            "color": col_hex,
                            "marker": mk,
                            "n_rows": len(all_rows_cat),
                            "y_min": min(ys_plot) if ys_plot else None,
                            "y_max": max(ys_plot) if ys_plot else None,
                        }
                    )
                else:
                    pts_x, pts_y, pts_s, pts_r = [], [], [], []
                    for ridx, r in sub:
                        yv = to_float(r.get(y_col))
                        xv = to_float(r.get(x_col)) if x_is_num else (float(x_cats.index(str(r.get(x_col, "")).strip())) if str(r.get(x_col, "")).strip() in x_cats else None)
                        if xv is None or yv is None:
                            continue
                        pts_x.append(xv)
                        pts_y.append(yv)
                        pts_r.append(ridx)
                        sv = to_float(r.get(size_col)) if size_col else None
                        pts_s.append(max(18.0, sv * 6.0) if sv is not None else marker_sz ** 2 * 1.4)
                        y_top_data = max(y_top_data, yv)
                    gid_sc = f"glyph-{slug(pid)}-scatter-{slug(cat)}"
                    lbl_txt = f"{disp_label} (n={len(pts_y)})" if (p.get("show_n") and cat_col) else disp_label
                    sc = ax.scatter(
                        pts_x,
                        pts_y,
                        s=pts_s,
                        color=col_hex,
                        marker=mk,
                        edgecolors="#0F172A",
                        linewidths=0.45,
                        alpha=0.88,
                        label=lbl_txt,
                        zorder=3,
                    )
                    sc.set_gid(gid_sc)
                    glyphs.append(
                        {"gid": gid_sc, "kind": "scatter_series", "category": cat, "source_rows": pts_r, "plotted_value": round(float(np.mean(pts_y)), 6) if pts_y else None, "n": len(pts_y)}
                    )
                    series_map.append(
                        {
                            "category": cat,
                            "legend_label": disp_label,
                            "color": col_hex,
                            "marker": mk,
                            "n_rows": len(pts_y),
                            "y_min": min(pts_y) if pts_y else None,
                            "y_max": max(pts_y) if pts_y else None,
                        }
                    )
            if not x_is_num:
                ax.set_xticks(range(len(x_cats)))
                ax.set_xticklabels(x_cats, rotation=22 if len(x_cats) > 5 else 0, ha="right" if len(x_cats) > 5 else "center")

        elif ctype in ("box", "violin"):
            x_col, y_col = p["x_column"], p["y_column"]
            x_cats = get_ordered_unique(x_col, p.get("x_order"))
            raw_categories_seen = list(x_cats)
            data_groups, row_groups = [], []
            for xk in x_cats:
                valid = [(ridx, to_float(r.get(y_col))) for ridx, r in indexed_rows if str(r.get(x_col, "")).strip() == xk]
                valid = [(ridx, yv) for ridx, yv in valid if yv is not None]
                data_groups.append([yv for _, yv in valid])
                row_groups.append([ridx for ridx, _ in valid])
            positions = np.arange(len(x_cats), dtype=float)

            if ctype == "box":
                bp = ax.boxplot(
                    data_groups,
                    positions=positions,
                    widths=0.52,
                    patch_artist=True,
                    showfliers=not bool(p.get("show_points", True)),
                    medianprops={"color": "#0F172A", "linewidth": 1.4},
                    whiskerprops={"color": "#334155", "linewidth": 1.0},
                    capprops={"color": "#334155", "linewidth": 1.0},
                )
                for xi, patch in enumerate(bp["boxes"]):
                    col_hex = explicit_colors.get(x_cats[xi], colors[xi % len(colors)])
                    patch.set_facecolor(col_hex)
                    patch.set_alpha(0.72)
                    patch.set_edgecolor("#0F172A")
                    patch.set_linewidth(0.85)
                    patch.set_gid(f"glyph-{slug(pid)}-box-{slug(x_cats[xi])}")
            else:
                vp = ax.violinplot(data_groups, positions=positions, widths=0.65, showmedians=True, showextrema=True)
                for xi, body in enumerate(vp["bodies"]):
                    col_hex = explicit_colors.get(x_cats[xi], colors[xi % len(colors)])
                    body.set_facecolor(col_hex)
                    body.set_alpha(0.65)
                    body.set_edgecolor("#0F172A")
                    body.set_linewidth(0.8)
                    body.set_gid(f"glyph-{slug(pid)}-violin-{slug(x_cats[xi])}")

            for xi, (xk, vals, rids) in enumerate(zip(x_cats, data_groups, row_groups)):
                col_hex = explicit_colors.get(xk, colors[xi % len(colors)])
                if p.get("show_points", True) and vals:
                    jitter = rng.uniform(-0.14, 0.14, size=len(vals))
                    sc = ax.scatter(
                        positions[xi] + jitter,
                        vals,
                        s=max(10, marker_sz ** 2 * 0.65),
                        color="#FFFFFF",
                        edgecolors="#0F172A",
                        linewidths=0.7,
                        zorder=4,
                    )
                    sc.set_gid(f"glyph-{slug(pid)}-{ctype}-pts-{slug(xk)}")
                top_v = max(vals) if vals else 0.0
                y_top_data = max(y_top_data, top_v)
                anchor_map[xk] = (float(positions[xi]), top_v)
                med = float(np.median(vals)) if vals else 0.0
                glyphs.append(
                    {
                        "gid": f"glyph-{slug(pid)}-{ctype}-{slug(xk)}",
                        "kind": ctype,
                        "x_key": xk,
                        "category": xk,
                        "source_rows": rids,
                        "raw_values": vals,
                        "plotted_value": round(med, 6),
                        "error_definition": "Median & IQR" if ctype == "box" else "Kernel density & Median",
                        "n": len(vals),
                    }
                )
                series_map.append({"category": xk, "legend_label": explicit_labels.get(xk, xk), "color": col_hex, "marker": ctype, "n_rows": len(vals)})

            tlabels = [f"{xk}\n(n={len(vals)})" if p.get("show_n", True) else xk for xk, vals in zip(x_cats, data_groups)]
            ax.set_xticks(positions)
            ax.set_xticklabels(tlabels, rotation=22 if len(x_cats) > 5 else 0, ha="right" if len(x_cats) > 5 else "center")

        elif ctype == "heatmap":
            if p.get("row_label_column") and p.get("value_columns"):
                rl_col = p["row_label_column"]
                vcols = list(p["value_columns"])
                row_labels = [str(r.get(rl_col, "")).strip() for _, r in indexed_rows]
                mat = np.zeros((len(indexed_rows), len(vcols)), dtype=float)
                for ri, (ridx, r) in enumerate(indexed_rows):
                    for ci, vc in enumerate(vcols):
                        val = to_float(r.get(vc))
                        mat[ri, ci] = val if val is not None else np.nan
                        glyphs.append(
                            {"gid": f"glyph-{slug(pid)}-heat-{ri}-{ci}", "kind": "heatmap_cell", "x_key": vc, "category": row_labels[ri], "source_rows": [ridx], "plotted_value": round(val, 6) if val is not None else None, "n": 1 if val is not None else 0}
                        )
                col_labels = vcols
            else:
                x_col, y_col, c_col = p["x_column"], p["y_column"], p["color_column"]
                col_labels = get_ordered_unique(x_col, p.get("x_order"))
                row_labels = get_ordered_unique(y_col, p.get("category_order"))
                mat = np.full((len(row_labels), len(col_labels)), np.nan, dtype=float)
                for ridx, r in indexed_rows:
                    xk, yk, val = str(r.get(x_col, "")).strip(), str(r.get(y_col, "")).strip(), to_float(r.get(c_col))
                    if xk in col_labels and yk in row_labels and val is not None:
                        ri, ci = row_labels.index(yk), col_labels.index(xk)
                        mat[ri, ci] = val
                        glyphs.append({"gid": f"glyph-{slug(pid)}-heat-{ri}-{ci}", "kind": "heatmap_cell", "x_key": xk, "category": yk, "source_rows": [ridx], "plotted_value": round(val, 6), "n": 1})

            center_zero = bool(p.get("center_zero", False)) or (np.nanmin(mat) < 0 < np.nanmax(mat))
            cmap = p.get("colormap") or ("RdBu_r" if center_zero else "viridis")
            if center_zero:
                vmax = float(np.nanmax(np.abs(mat))) if not np.all(np.isnan(mat)) else 1.0
                vmin = -vmax
            else:
                vmin = float(np.nanmin(mat)) if not np.all(np.isnan(mat)) else 0.0
                vmax = float(np.nanmax(mat)) if not np.all(np.isnan(mat)) else 1.0

            im = ax.imshow(mat, aspect="auto", cmap=cmap, vmin=vmin, vmax=vmax)
            im.set_gid(f"glyph-{slug(pid)}-heatmap-matrix")
            ax.set_xticks(range(len(col_labels)))
            ax.set_xticklabels(col_labels, rotation=28, ha="right")
            ax.set_yticks(range(len(row_labels)))
            ax.set_yticklabels(row_labels)

            if p.get("annotate_cells", True) and mat.size <= 120:
                span_c = max(1e-6, vmax - vmin)
                for ri in range(mat.shape[0]):
                    for ci in range(mat.shape[1]):
                        v = mat[ri, ci]
                        if np.isnan(v):
                            continue
                        norm_v = (v - vmin) / span_c
                        txt_col = "#FFFFFF" if (norm_v < 0.28 or norm_v > 0.78) else "#0F172A"
                        t = ax.text(ci, ri, f"{v:.2f}", ha="center", va="center", fontsize=max(5.8, tick_pt - 0.8), color=txt_col)
                        t.set_gid(f"glyph-{slug(pid)}-heat-{ri}-{ci}")

            cbar = fig.colorbar(im, ax=ax, fraction=0.055, pad=0.03)
            cbar_lbl = axis_title_with_unit(p.get("colorbar_label", "Value"), p.get("colorbar_unit"))
            cbar.set_label(cbar_lbl, fontsize=axis_label_pt - 0.5, fontweight="bold")
            cbar.ax.tick_params(labelsize=tick_pt - 0.5)
            raw_categories_seen = [cbar_lbl]
            series_map.append({"category": cbar_lbl, "legend_label": cbar_lbl, "color": cmap, "marker": "colorbar", "n_rows": int(np.sum(~np.isnan(mat)))})

        elif ctype == "volcano":
            x_col, y_col = p["x_column"], p["y_column"]
            lbl_col = p.get("label_column")
            fc_thr = float(p.get("fc_threshold", 1.0))
            p_thr = float(p.get("p_threshold", 0.05))
            y_thr = p_thr if p.get("p_is_neg_log10") else (-math.log10(max(1e-300, p_thr)))

            buckets: Dict[str, List[Tuple[int, float, float, str]]] = {"Up": [], "Down": [], "NS": []}
            for ridx, r in indexed_rows:
                fc, pv = to_float(r.get(x_col)), to_float(r.get(y_col))
                if fc is None or pv is None:
                    continue
                nlogp = pv if p.get("p_is_neg_log10") else -math.log10(max(1e-300, pv))
                lbl = str(r.get(lbl_col, "")).strip() if lbl_col else ""
                if nlogp >= y_thr and fc >= fc_thr:
                    buckets["Up"].append((ridx, fc, nlogp, lbl))
                elif nlogp >= y_thr and fc <= -fc_thr:
                    buckets["Down"].append((ridx, fc, nlogp, lbl))
                else:
                    buckets["NS"].append((ridx, fc, nlogp, lbl))
                y_top_data = max(y_top_data, nlogp)

            col_map = {"Up": semantic.get("negative", "#C0392B"), "Down": semantic.get("highlight", "#1D4ED8"), "NS": "#94A3B8"}
            raw_categories_seen = ["NS", "Down", "Up"]
            for bname in ("NS", "Down", "Up"):
                pts = buckets[bname]
                gid = f"glyph-{slug(pid)}-volcano-{bname}"
                sc = ax.scatter(
                    [t[1] for t in pts],
                    [t[2] for t in pts],
                    s=16 if bname == "NS" else 24,
                    color=col_map[bname],
                    alpha=0.55 if bname == "NS" else 0.88,
                    edgecolors="none" if bname == "NS" else "#0F172A",
                    linewidths=0.35,
                    label=f"{bname} (n={len(pts)})",
                    zorder=2 if bname == "NS" else 3,
                )
                sc.set_gid(gid)
                glyphs.append({"gid": gid, "kind": "volcano_group", "category": bname, "source_rows": [t[0] for t in pts], "n": len(pts)})
                series_map.append({"category": bname, "legend_label": f"{bname} (n={len(pts)})", "color": col_map[bname], "marker": "o", "n_rows": len(pts)})

            ax.axvline(fc_thr, linestyle="--", linewidth=0.8, color="#64748B")
            ax.axvline(-fc_thr, linestyle="--", linewidth=0.8, color="#64748B")
            ax.axhline(y_thr, linestyle="--", linewidth=0.8, color="#64748B")
            sig_pts = sorted(buckets["Up"] + buckets["Down"], key=lambda t: t[2], reverse=True)[: int(p.get("top_labels", 8))]
            for idx_s, (_, fc, nlogp, lbl) in enumerate(sig_pts):
                if lbl:
                    dx = 4 if fc >= 0 else -4
                    ax.annotate(lbl, (fc, nlogp), xytext=(dx, 3 + (idx_s % 2) * 5), textcoords="offset points", fontsize=max(5.8, tick_pt - 0.6), ha="left" if fc >= 0 else "right", color="#0F172A")

        elif ctype == "dotplot":
            x_col, y_col = p["x_column"], p["y_column"]
            s_col, c_col = p["size_column"], p["color_column"]
            x_cats = get_ordered_unique(x_col, p.get("x_order"))
            y_cats = get_ordered_unique(y_col, p.get("category_order"))
            xs, ys, ss, cs, rids = [], [], [], [], []
            for ridx, r in indexed_rows:
                xk, yk = str(r.get(x_col, "")).strip(), str(r.get(y_col, "")).strip()
                sv, cv = to_float(r.get(s_col)), to_float(r.get(c_col))
                if xk in x_cats and yk in y_cats and sv is not None and cv is not None:
                    xs.append(x_cats.index(xk))
                    ys.append(y_cats.index(yk))
                    ss.append(sv)
                    cs.append(cv)
                    rids.append(ridx)
                    glyphs.append({"gid": f"glyph-{slug(pid)}-dot-{ridx}", "kind": "dotplot_point", "x_key": xk, "category": yk, "source_rows": [ridx], "plotted_value": round(cv, 6), "n": 1})
            max_s = max(ss) if ss else 1.0
            sizes_pt = [22.0 + 180.0 * (v / max(1e-9, max_s)) for v in ss]
            cmap = p.get("colormap", "viridis")
            sc = ax.scatter(xs, ys, s=sizes_pt, c=cs, cmap=cmap, edgecolors="#0F172A", linewidths=0.55, zorder=3)
            sc.set_gid(f"glyph-{slug(pid)}-dotplot")
            ax.set_xticks(range(len(x_cats)))
            ax.set_xticklabels(x_cats, rotation=24, ha="right")
            ax.set_yticks(range(len(y_cats)))
            ax.set_yticklabels(y_cats)
            ax.set_xlim(-0.5, len(x_cats) - 0.5)
            ax.set_ylim(-0.5, len(y_cats) - 0.5)
            cbar = fig.colorbar(sc, ax=ax, fraction=0.055, pad=0.03)
            cbar.set_label(axis_title_with_unit(p.get("colorbar_label", c_col), p.get("colorbar_unit")), fontsize=axis_label_pt - 0.5, fontweight="bold")
            raw_categories_seen = [c_col]
            series_map.append({"category": c_col, "legend_label": c_col, "color": cmap, "marker": "dot", "n_rows": len(rids)})

        else:
            raise ValueError(f"Unsupported chart_type '{ctype}'. Choose from: bar, grouped_bar, stacked_bar, line, scatter, box, violin, heatmap, volcano, dotplot.")

        # Significance brackets
        if p.get("significance"):
            y_needed = draw_significance_brackets(ax, p["significance"], anchor_map, y_top_data, pid, glyphs, tick_pt)
            cur_lo, cur_hi = ax.get_ylim()
            if y_needed > cur_hi:
                ax.set_ylim(cur_lo, y_needed)

        # Scales & axis limits
        if ctype not in ("heatmap", "dotplot"):
            if p.get("x_scale") == "log":
                ax.set_xscale("log")
            if p.get("y_scale") == "log":
                ax.set_yscale("log")
            if p.get("x_lim"):
                ax.set_xlim(p["x_lim"][0], p["x_lim"][1])
            if p.get("y_lim"):
                ax.set_ylim(p["y_lim"][0], p["y_lim"][1])
            elif ctype in ("bar", "grouped_bar", "stacked_bar") and p.get("y_scale", "linear") == "linear":
                lo, hi = ax.get_ylim()
                if lo >= 0:
                    ax.set_ylim(0, hi * 1.12)

        # Axis labels with units
        if ctype != "heatmap":
            xl = axis_title_with_unit(p.get("x_label", p.get("x_column", "")), p.get("x_unit"))
            yl = axis_title_with_unit(p.get("y_label", p.get("y_column", "")), p.get("y_unit"))
            if xl:
                ax.set_xlabel(xl, fontweight="bold", color="#0F172A")
            if yl:
                ax.set_ylabel(yl, fontweight="bold", color="#0F172A")
        else:
            if p.get("x_label"):
                ax.set_xlabel(str(p["x_label"]), fontweight="bold", color="#0F172A")
            if p.get("y_label"):
                ax.set_ylabel(str(p["y_label"]), fontweight="bold", color="#0F172A")

        # Clean publication spines & subtle grid
        if ctype != "heatmap":
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
        for sp in ax.spines.values():
            sp.set_color("#334155")
        if ctype not in ("heatmap", "volcano", "dotplot"):
            ax.grid(axis="y", linestyle="--", linewidth=0.5, color="#CBD5E1", alpha=0.8)
            ax.set_axisbelow(True)

        # Panel title & bold panel letter
        panel_title = p.get("title") or (cfg.get("title") if n_panels == 1 else "")
        if panel_title:
            panel_w_in = (width_mm / 25.4) / max(1, cols)
            wrap_c = max(24, int(round(panel_w_in * 10.5)))
            ax.set_title(textwrap.fill(str(panel_title), width=wrap_c), fontweight="bold", color="#0F172A", loc="left", pad=8, fontsize=title_pt)
        if plabel:
            ax.text(-0.14, 1.07, str(plabel), transform=ax.transAxes, fontsize=panel_label_pt, fontweight="bold", color="#0F172A", va="bottom", ha="left")

        handles, _ = ax.get_legend_handles_labels()
        if handles:
            leg = ax.legend(
                title=p.get("legend_title", p.get("category_column", "") or ""),
                loc=p.get("legend_loc", "best"),
                frameon=True,
                facecolor="#FFFFFF",
                framealpha=0.92,
                edgecolor="#CBD5E1",
                fontsize=legend_pt,
                title_fontsize=legend_pt + 0.4,
            )
            if leg and leg.get_title():
                leg.get_title().set_fontweight("bold")

        if err_def:
            footer_notes.append(f"{(plabel + ': ') if plabel else ''}Error bars = {err_def}")

        legend_cats = [s["category"] for s in series_map]
        panel_lineages.append(
            {
                "panel_id": pid,
                "panel_label": plabel,
                "chart_type": ctype,
                "source_file": str(df_path),
                "source_file_name": df_path.name,
                "source_sha256": fhash,
                "columns_used": {
                    k: p.get(k)
                    for k in ("x_column", "y_column", "category_column", "error_column", "row_label_column", "value_columns", "size_column", "color_column", "label_column")
                    if p.get(k)
                },
                "x_unit": p.get("x_unit"),
                "y_unit": p.get("y_unit"),
                "colorbar_unit": p.get("colorbar_unit"),
                "error_mode": err_mode,
                "error_definition": err_def or None,
                "rows_used": len(indexed_rows),
                "series_mapping": series_map,
                "parity_check": {
                    "data_categories_count": len(raw_categories_seen),
                    "legend_entries_count": len(legend_cats),
                    "exact_parity": raw_categories_seen == legend_cats,
                },
                "glyphs": glyphs,
            }
        )

    # Error-definition & caption footnote
    caption_parts = []
    if footer_notes:
        caption_parts.append("; ".join(dict.fromkeys(footer_notes)))
    if cfg.get("caption_note"):
        caption_parts.append(str(cfg["caption_note"]))
    if caption_parts:
        fig.text(0.01, -0.02, " | ".join(caption_parts), fontsize=max(6.0, tick_pt - 0.5), color="#475569", ha="left", va="top")

    out_dir.mkdir(parents=True, exist_ok=True)
    stem = cfg.get("output_stem", "data_figure")
    formats = [str(f).lower() for f in cfg.get("export_formats", ["svg", "pdf", "png"])]
    if "svg" not in formats:
        formats.insert(0, "svg")

    outputs: Dict[str, str] = {}
    save_kw = {"bbox_inches": "tight", "pad_inches": 0.10, "transparent": transparent}

    svg_out = out_dir / f"{stem}.svg"
    fig.savefig(str(svg_out), format="svg", **save_kw)
    outputs["svg"] = str(svg_out)

    if "pdf" in formats:
        pdf_out = out_dir / f"{stem}.pdf"
        fig.savefig(str(pdf_out), format="pdf", **save_kw)
        outputs["pdf"] = str(pdf_out)

    if "png" in formats:
        png_out = out_dir / f"{stem}.png"
        fig.savefig(str(png_out), format="png", dpi=dpi, **save_kw)
        outputs["png"] = str(png_out)

    if "eps" in formats:
        eps_out = out_dir / f"{stem}.eps"
        fig.savefig(str(eps_out), format="eps", bbox_inches="tight", pad_inches=0.10)
        outputs["eps"] = str(eps_out)

    if "tiff" in formats:
        tiff_out = out_dir / f"{stem}.tiff"
        if importlib.util.find_spec("PIL") is not None and "png" in outputs:
            from PIL import Image  # type: ignore

            Image.open(outputs["png"]).save(str(tiff_out), format="TIFF", compression="tiff_lzw", dpi=(dpi, dpi))
        else:
            fig.savefig(str(tiff_out), format="tiff", dpi=dpi, **save_kw)
        outputs["tiff"] = str(tiff_out)

    plt.close(fig)

    # Assemble backward-compatible + v2 lineage mapping payload
    first_p = panel_lineages[0]
    all_parity_ok = all(pl["parity_check"]["exact_parity"] for pl in panel_lineages)
    mapping: Dict[str, Any] = {
        "status": "ok",
        "engine_version": "2.0",
        "case_id": cfg.get("case_id"),
        "title": cfg.get("title"),
        "source_data_file": first_p["source_file"],
        "total_rows_read": sum(pl["rows_used"] for pl in panel_lineages),
        "columns_used": first_p["columns_used"],
        "units": {"x": first_p["x_unit"], "y": first_p["y_unit"]},
        "chart_type": first_p["chart_type"] if is_flat_single else "multi_panel",
        "journal_preset": preset_name,
        "palette": pal_name,
        "physical_size_mm": {"width": width_mm, "height": height_mm},
        "dpi": dpi,
        "transparent": transparent,
        "svg_fonttype": "none (editable text)",
        "pdf_fonttype": "42 (TrueType selectable text)",
        "font": font_meta,
        "source_files": source_hashes,
        "series_mapping": first_p["series_mapping"],
        "parity_check": {
            "data_categories_count": first_p["parity_check"]["data_categories_count"],
            "legend_entries_count": first_p["parity_check"]["legend_entries_count"],
            "exact_parity": all_parity_ok,
        },
        "panels": panel_lineages,
        "outputs": outputs,
    }

    injection_stats = inject_svg_lineage(svg_out, mapping)
    mapping["svg_lineage_injection"] = injection_stats

    map_out = out_dir / f"{stem}_data_mapping.json"
    map_out.write_text(json.dumps(mapping, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    mapping["outputs"]["data_mapping"] = str(map_out)

    spec_out = out_dir / f"{stem}_spec.json"
    spec_out.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    mapping["outputs"]["config_spec"] = str(spec_out)
    return mapping


def main() -> int:
    ap = argparse.ArgumentParser(description="Render source-data-bound editable scientific figures (10 types, multi-panel, SVG lineage).")
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--config", help="JSON config mapping source data file columns to figure (flat single-panel or multi-panel).")
    group.add_argument("--spec", help="Alias for --config.")
    ap.add_argument("--out-dir", required=True, help="Output directory for SVG/PDF/PNG and data_mapping.json.")
    ap.add_argument("--base-dir", default=None, help="Optional base directory to resolve relative data_file paths.")
    ap.add_argument("--preset", default=None, help="Optional journal_preset override.")
    ap.add_argument("--transparent", action="store_true", help="Override background to transparent.")
    args = ap.parse_args()

    cfg_path = Path(args.config or args.spec)
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    base = Path(args.base_dir) if args.base_dir else cfg_path.resolve().parent
    result = render_data_figure(
        cfg,
        Path(args.out_dir),
        base_dir=base,
        preset_override=args.preset,
        transparent_override=True if args.transparent else None,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
