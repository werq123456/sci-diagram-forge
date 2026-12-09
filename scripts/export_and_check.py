#!/usr/bin/env python3
"""Multi-Backend Scientific Figure Exporter & 6-Checkpoint Automated Preflight QA (v2).

Exports editable SVG to publication-ready PDF and >=300 DPI PNG using an auto-detected
backend chain, then evaluates 6 structured publication checkpoints:
  1. Entities & Grounding (provenance coverage, corpus grounding, zero broken refs)
  2. Polarity & Grammar (T-bar inhibition vs pointed-arrow activation invariants)
  3. Spatial Layout & Collisions (node/label overlaps, text overflow, canvas/border clipping)
  4. Legend & Data Parity (table-to-legend consistency and active legend completeness)
  5. Editable Source & Lineage (selectable <text>, semantic layers, xlink integrity, data-source-*)
  6. Export & Journal Compliance (print-scale font/stroke pt, effective DPI, PDF selectable text)
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from font_utils import discover_system_fonts, estimate_text_width, has_cjk  # noqa: E402

PRESETS_PATH = SKILL_ROOT / "references" / "journal_presets.json"


def parse_svg_canvas(svg_path: Path) -> Tuple[float, float, ET.Element]:
    tree = ET.parse(str(svg_path))
    root = tree.getroot()
    vb = (root.attrib.get("viewBox") or "").replace(",", " ").split()
    if len(vb) == 4:
        w, h = float(vb[2]), float(vb[3])
    else:
        w_m = re.search(r"([0-9.]+)", str(root.attrib.get("width", "800")))
        h_m = re.search(r"([0-9.]+)", str(root.attrib.get("height", "600")))
        w = float(w_m.group(1)) if w_m else 800.0
        h = float(h_m.group(1)) if h_m else 600.0
    return w, h, root


def find_browser_binary() -> Optional[str]:
    for cand in ("chromium", "chromium-browser", "google-chrome", "chrome", "msedge"):
        found = shutil.which(cand)
        if found:
            return found
    if os.name == "nt":
        win_paths = [
            Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
            Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
        ]
        for wp in win_paths:
            if wp.exists():
                return str(wp)
    return None


def render_svg_via_browser(
    browser_bin: str,
    svg_path: Path,
    out_png: Optional[Path],
    out_pdf: Optional[Path],
    target_w_px: int,
    target_h_px: int,
    scale: float,
) -> Dict[str, Any]:
    """Use headless Chromium/Edge to render crisp SVG->PNG and SVG->vector PDF."""
    res: Dict[str, Any] = {"backend": Path(browser_bin).name, "png_ok": False, "pdf_ok": False, "notes": []}
    svg_content = svg_path.read_text(encoding="utf-8")
    svg_w, svg_h, _ = parse_svg_canvas(svg_path)
    html = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
  @page {{ size: {svg_w}px {svg_h}px; margin: 0; }}
  html, body {{ margin: 0; padding: 0; width: {svg_w}px; height: {svg_h}px; background: #ffffff; overflow: hidden; }}
  svg {{ display: block; width: {svg_w}px; height: {svg_h}px; }}
</style>
</head>
<body>{svg_content}</body>
</html>
"""
    with tempfile.TemporaryDirectory(prefix="sci_svg_render_") as td:
        html_path = Path(td) / "render.html"
        html_path.write_text(html, encoding="utf-8")
        file_url = html_path.resolve().as_uri()
        common_flags = [
            browser_bin,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--hide-scrollbars",
        ]
        if out_png is not None:
            out_png.parent.mkdir(parents=True, exist_ok=True)
            cmd = common_flags + [
                f"--window-size={int(math.ceil(svg_w))},{int(math.ceil(svg_h))}",
                f"--force-device-scale-factor={scale:.3f}",
                f"--screenshot={out_png.resolve()}",
                file_url,
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
            if proc.returncode == 0 and out_png.exists() and out_png.stat().st_size > 100:
                res["png_ok"] = True
            else:
                cmd_legacy = [c if c != "--headless=new" else "--headless" for c in cmd]
                proc2 = subprocess.run(cmd_legacy, capture_output=True, text=True, timeout=60, check=False)
                if proc2.returncode == 0 and out_png.exists() and out_png.stat().st_size > 100:
                    res["png_ok"] = True
                else:
                    res["notes"].append(f"browser png failed: {proc.stderr[:200]}")

        if out_pdf is not None:
            out_pdf.parent.mkdir(parents=True, exist_ok=True)
            cmd = common_flags + [
                "--print-to-pdf-no-header",
                "--no-pdf-header-footer",
                f"--print-to-pdf={out_pdf.resolve()}",
                file_url,
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
            if proc.returncode == 0 and out_pdf.exists() and out_pdf.stat().st_size > 100:
                res["pdf_ok"] = True
            else:
                res["notes"].append(f"browser pdf failed: {proc.stderr[:200]}")
    return res


def export_svg(
    svg_path: Path,
    out_png: Optional[Path],
    out_pdf: Optional[Path],
    width_mm: float,
    dpi: int,
) -> Dict[str, Any]:
    """Export SVG to PNG and PDF using the highest-fidelity available backend."""
    svg_w, svg_h, _ = parse_svg_canvas(svg_path)
    target_w_px = max(int(round(width_mm / 25.4 * dpi)), int(round(svg_w * 2)))
    scale = max(1.5, target_w_px / max(1.0, svg_w))
    target_h_px = int(round(svg_h * scale))

    status: Dict[str, Any] = {
        "png": {"requested": out_png is not None, "ok": False, "path": str(out_png) if out_png else None, "backend": None},
        "pdf": {"requested": out_pdf is not None, "ok": False, "path": str(out_pdf) if out_pdf else None, "backend": None},
        "attempts": [],
    }

    # 1. Inkscape
    inkscape = shutil.which("inkscape")
    if inkscape:
        if out_pdf and not status["pdf"]["ok"]:
            out_pdf.parent.mkdir(parents=True, exist_ok=True)
            p = subprocess.run([inkscape, str(svg_path), "--export-type=pdf", f"--export-filename={out_pdf}"], capture_output=True, text=True, timeout=60, check=False)
            status["attempts"].append({"backend": "inkscape", "target": "pdf", "rc": p.returncode})
            if p.returncode == 0 and out_pdf.exists() and out_pdf.stat().st_size > 100:
                status["pdf"].update({"ok": True, "backend": "inkscape"})
        if out_png and not status["png"]["ok"]:
            out_png.parent.mkdir(parents=True, exist_ok=True)
            p = subprocess.run([inkscape, str(svg_path), "--export-type=png", f"--export-width={target_w_px}", f"--export-filename={out_png}"], capture_output=True, text=True, timeout=60, check=False)
            status["attempts"].append({"backend": "inkscape", "target": "png", "rc": p.returncode})
            if p.returncode == 0 and out_png.exists() and out_png.stat().st_size > 100:
                status["png"].update({"ok": True, "backend": "inkscape"})

    # 2. rsvg-convert
    rsvg = shutil.which("rsvg-convert")
    if rsvg:
        if out_pdf and not status["pdf"]["ok"]:
            out_pdf.parent.mkdir(parents=True, exist_ok=True)
            p = subprocess.run([rsvg, "-f", "pdf", "-o", str(out_pdf), str(svg_path)], capture_output=True, text=True, timeout=45, check=False)
            status["attempts"].append({"backend": "rsvg-convert", "target": "pdf", "rc": p.returncode})
            if p.returncode == 0 and out_pdf.exists() and out_pdf.stat().st_size > 100:
                status["pdf"].update({"ok": True, "backend": "rsvg-convert"})
        if out_png and not status["png"]["ok"]:
            out_png.parent.mkdir(parents=True, exist_ok=True)
            p = subprocess.run([rsvg, "-w", str(target_w_px), "-o", str(out_png), str(svg_path)], capture_output=True, text=True, timeout=45, check=False)
            status["attempts"].append({"backend": "rsvg-convert", "target": "png", "rc": p.returncode})
            if p.returncode == 0 and out_png.exists() and out_png.stat().st_size > 100:
                status["png"].update({"ok": True, "backend": "rsvg-convert"})

    # 3. CairoSVG
    if importlib.util.find_spec("cairosvg") is not None and ((out_pdf and not status["pdf"]["ok"]) or (out_png and not status["png"]["ok"])):
        try:
            import cairosvg  # type: ignore

            if out_pdf and not status["pdf"]["ok"]:
                out_pdf.parent.mkdir(parents=True, exist_ok=True)
                cairosvg.svg2pdf(url=str(svg_path), write_to=str(out_pdf))
                if out_pdf.exists() and out_pdf.stat().st_size > 100:
                    status["pdf"].update({"ok": True, "backend": "cairosvg"})
            if out_png and not status["png"]["ok"]:
                out_png.parent.mkdir(parents=True, exist_ok=True)
                cairosvg.svg2png(url=str(svg_path), write_to=str(out_png), output_width=target_w_px)
                if out_png.exists() and out_png.stat().st_size > 100:
                    status["png"].update({"ok": True, "backend": "cairosvg"})
        except Exception as exc:
            status["attempts"].append({"backend": "cairosvg", "error": str(exc)})

    # 4. Headless Chromium / Chrome / Edge
    browser_bin = find_browser_binary()
    if browser_bin and ((out_pdf and not status["pdf"]["ok"]) or (out_png and not status["png"]["ok"])):
        try:
            bres = render_svg_via_browser(
                browser_bin,
                svg_path,
                out_png if (out_png and not status["png"]["ok"]) else None,
                out_pdf if (out_pdf and not status["pdf"]["ok"]) else None,
                target_w_px,
                target_h_px,
                scale=min(scale, 4.0),
            )
            status["attempts"].append(bres)
            if bres["png_ok"]:
                status["png"].update({"ok": True, "backend": bres["backend"]})
            if bres["pdf_ok"]:
                status["pdf"].update({"ok": True, "backend": bres["backend"]})
        except Exception as exc:
            status["attempts"].append({"backend": browser_bin, "error": str(exc)})

    # 5. Playwright Python API
    if importlib.util.find_spec("playwright") is not None and ((out_pdf and not status["pdf"]["ok"]) or (out_png and not status["png"]["ok"])):
        try:
            from playwright.sync_api import sync_playwright  # type: ignore

            svg_content = svg_path.read_text(encoding="utf-8")
            html = (
                f'<!DOCTYPE html><html><head><meta charset="utf-8"><style>'
                f'@page {{ size: {svg_w}px {svg_h}px; margin: 0; }}'
                f'html,body{{margin:0;padding:0;width:{svg_w}px;height:{svg_h}px;background:#fff;}}'
                f'</style></head><body>{svg_content}</body></html>'
            )
            with sync_playwright() as p:
                browser = p.chromium.launch()
                ctx = browser.new_context(
                    viewport={"width": int(math.ceil(svg_w)), "height": int(math.ceil(svg_h))},
                    device_scale_factor=min(scale, 4.0),
                )
                page = ctx.new_page()
                page.set_content(html, wait_until="load")
                if out_png and not status["png"]["ok"]:
                    out_png.parent.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=str(out_png), full_page=True)
                    if out_png.exists() and out_png.stat().st_size > 100:
                        status["png"].update({"ok": True, "backend": "playwright"})
                if out_pdf and not status["pdf"]["ok"]:
                    out_pdf.parent.mkdir(parents=True, exist_ok=True)
                    page.pdf(path=str(out_pdf), width=f"{svg_w}px", height=f"{svg_h}px", print_background=True)
                    if out_pdf.exists() and out_pdf.stat().st_size > 100:
                        status["pdf"].update({"ok": True, "backend": "playwright"})
                browser.close()
        except Exception as exc:
            status["attempts"].append({"backend": "playwright", "error": str(exc)})

    # 6. PyMuPDF (fitz) fallback
    if importlib.util.find_spec("fitz") is not None and ((out_pdf and not status["pdf"]["ok"]) or (out_png and not status["png"]["ok"])):
        try:
            import fitz  # type: ignore

            if out_pdf and not status["pdf"]["ok"]:
                out_pdf.parent.mkdir(parents=True, exist_ok=True)
                doc = fitz.open(str(svg_path))
                out_pdf.write_bytes(doc.convert_to_pdf())
                doc.close()
                if out_pdf.exists() and out_pdf.stat().st_size > 100:
                    status["pdf"].update({"ok": True, "backend": "pymupdf"})
            if out_png and not status["png"]["ok"]:
                out_png.parent.mkdir(parents=True, exist_ok=True)
                src = out_pdf if (out_pdf and out_pdf.exists()) else svg_path
                doc = fitz.open(str(src))
                page = doc[0]
                zoom = max(2.0, target_w_px / max(1.0, page.rect.width))
                pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
                pix.save(str(out_png))
                doc.close()
                if out_png.exists() and out_png.stat().st_size > 100:
                    status["png"].update({"ok": True, "backend": "pymupdf"})
        except Exception as exc:
            status["attempts"].append({"backend": "pymupdf", "error": str(exc)})

    # 7. pdftoppm fallback for PNG
    pdftoppm = shutil.which("pdftoppm")
    if pdftoppm and out_png and not status["png"]["ok"] and out_pdf and out_pdf.exists():
        try:
            out_png.parent.mkdir(parents=True, exist_ok=True)
            prefix = out_png.with_suffix("")
            p = subprocess.run([pdftoppm, "-png", "-singlefile", "-r", str(dpi), str(out_pdf), str(prefix)], capture_output=True, text=True, timeout=45, check=False)
            if p.returncode == 0 and out_png.exists() and out_png.stat().st_size > 100:
                status["png"].update({"ok": True, "backend": "pdftoppm"})
        except Exception as exc:
            status["attempts"].append({"backend": "pdftoppm", "error": str(exc)})

    return status


def audit_svg_dom_and_geometry(
    svg_path: Path,
    geometry_path: Optional[Path],
    preset: Dict[str, Any],
) -> Dict[str, Any]:
    """Check editability, xlink integrity, provenance, polarity markers, collisions, overflow, and print scale."""
    raw_svg_text = svg_path.read_text(encoding="utf-8", errors="replace")
    svg_w, svg_h, root = parse_svg_canvas(svg_path)
    errors: List[str] = []
    warnings: List[str] = []
    fixes: List[str] = []

    layers: List[str] = []
    text_nodes: List[Dict[str, str]] = []
    semantic_elements = 0
    grounded_elements = 0
    chart_lineage_elements = 0
    polarity_violations: List[str] = []
    min_font_px = 999.0
    min_stroke_px = 999.0
    all_text_concat: List[str] = []
    broken_images: List[str] = []
    has_legend_layer = False

    # Detect corrupted ns1:href serialization bug that breaks <use>/<image> in browsers
    corrupted_xlink = bool(re.search(r"\bns\d+:href=", raw_svg_text))
    if corrupted_xlink:
        errors.append("SVG contains corrupted 'nsN:href=' namespace prefix (breaks <use>/<image> rendering in HTML5/browsers).")
        fixes.append("Register ET.register_namespace('xlink', 'http://www.w3.org/1999/xlink') before serializing SVG.")

    for elem in root.iter():
        tag = elem.tag.split("}")[-1]
        eid = elem.attrib.get("id", "")
        if tag == "g" and (eid.startswith("layer-") or eid == "figure_1"):
            layers.append(eid)
        if eid == "layer-legend" or "legend" in eid.lower():
            has_legend_layer = True
        if tag == "g" and (elem.attrib.get("data-entity-id") or elem.attrib.get("data-edge-id")):
            semantic_elements += 1
            if elem.attrib.get("data-source-file"):
                grounded_elements += 1
            pol = elem.attrib.get("data-polarity")
            if elem.attrib.get("data-edge-id") and pol in ("positive", "negative"):
                for ch in elem:
                    if ch.tag.split("}")[-1] in ("path", "line"):
                        me = ch.attrib.get("marker-end", "")
                        if pol == "negative" and "arrow" in me:
                            polarity_violations.append(f"{eid}: negative polarity uses arrow marker '{me}'")
                        if pol == "positive" and "tee_bar" in me:
                            polarity_violations.append(f"{eid}: positive polarity uses tee_bar marker '{me}'")
        if elem.attrib.get("data-glyph-kind") or elem.attrib.get("data-source-sha256"):
            chart_lineage_elements += 1
        if tag == "text":
            txt = "".join(elem.itertext()).strip()
            if txt:
                text_nodes.append({"id": eid, "text": txt})
                all_text_concat.append(txt)
                fs_str = str(elem.attrib.get("font-size", ""))
                if not fs_str and "style" in elem.attrib:
                    m_st = re.search(r"font-size\s*:\s*([0-9.]+)", elem.attrib["style"])
                    if m_st:
                        fs_str = m_st.group(1)
                fs_m = re.search(r"([0-9.]+)", fs_str)
                if fs_m:
                    min_font_px = min(min_font_px, float(fs_m.group(1)))
        if tag in ("path", "line", "rect", "polygon", "circle"):
            sw_str = str(elem.attrib.get("stroke-width", ""))
            stroke_val = elem.attrib.get("stroke", "")
            if not sw_str and "style" in elem.attrib:
                m_sw = re.search(r"stroke-width\s*:\s*([0-9.]+)", elem.attrib["style"])
                if m_sw:
                    sw_str = m_sw.group(1)
            if not stroke_val and "style" in elem.attrib:
                m_sc = re.search(r"stroke\s*:\s*([^;]+)", elem.attrib["style"])
                if m_sc:
                    stroke_val = m_sc.group(1).strip()
            sw_m = re.search(r"([0-9.]+)", sw_str)
            if sw_m and stroke_val and stroke_val != "none":
                val = float(sw_m.group(1))
                if val > 0:
                    min_stroke_px = min(min_stroke_px, val)
        if tag == "image":
            href = elem.attrib.get("href") or elem.attrib.get("{http://www.w3.org/1999/xlink}href") or ""
            if href and not href.startswith("data:") and not (svg_path.parent / href).exists():
                broken_images.append(href)

    if not text_nodes:
        errors.append("SVG contains 0 selectable <text> nodes (text appears outlined or rasterized).")
    if polarity_violations:
        errors.extend([f"Polarity-marker violation: {v}" for v in polarity_violations])
    if broken_images:
        errors.append(f"SVG contains broken external <image> hrefs: {broken_images}")

    # Text-overflow check inside grouped <rect> containers directly from SVG DOM
    text_overflows: List[Dict[str, Any]] = []
    for elem in root.iter():
        if elem.tag.split("}")[-1] != "g":
            continue
        children = list(elem)
        rects = [c for c in children if c.tag.split("}")[-1] == "rect"]
        texts = [c for c in children if c.tag.split("}")[-1] == "text"]
        if not rects or not texts:
            continue
        gid = elem.attrib.get("id", "")
        if gid.startswith(("panel-", "comp-", "layer-", "legend-", "axes_", "figure_")) or elem.attrib.get("data-legend-kind"):
            continue
        try:
            rw = float(rects[0].attrib.get("width", "0"))
        except ValueError:
            continue
        if rw <= 0:
            continue
        for t in texts:
            txt = "".join(t.itertext()).strip()
            if not txt:
                continue
            fs_m = re.search(r"([0-9.]+)", str(t.attrib.get("font-size", "11")))
            fs = float(fs_m.group(1)) if fs_m else 11.0
            bold = str(t.attrib.get("font-weight", "")).lower() in ("bold", "600", "700", "800")
            est_w = estimate_text_width(txt, fs, bold=bold)
            if est_w > rw - 2.0:
                overflow = round(est_w - rw, 1)
                text_overflows.append({"group_id": gid, "text": txt, "est_w": round(est_w, 1), "box_w": rw, "overflow_px": overflow})
                warnings.append(f"Text overflow risk in '{gid}': '{txt[:35]}' est_w={est_w:.1f}px > box_w={rw:.1f}px")
                fixes.append(f"Increase box width of '{gid}' by at least +{max(12, int(overflow + 14))}px or wrap label.")

    # Geometry collision & clipping checks using layout_geometry.json (or DOM fallback)
    node_overlaps: List[Dict[str, Any]] = []
    label_overlaps: List[Dict[str, Any]] = []
    clipped_items: List[str] = []

    geom: Optional[Dict[str, Any]] = None
    if geometry_path and geometry_path.exists():
        geom = json.loads(geometry_path.read_text(encoding="utf-8-sig"))

    node_boxes: Dict[str, Dict[str, float]] = {}
    if geom and geom.get("nodes"):
        node_boxes = geom["nodes"]
    else:
        for elem in root.iter():
            if elem.tag.split("}")[-1] == "g" and elem.attrib.get("data-entity-id"):
                rects = [c for c in list(elem) if c.tag.split("}")[-1] == "rect"]
                if rects:
                    try:
                        node_boxes[elem.attrib["data-entity-id"]] = {
                            "x": float(rects[0].attrib.get("x", "0")),
                            "y": float(rects[0].attrib.get("y", "0")),
                            "w": float(rects[0].attrib.get("width", "0")),
                            "h": float(rects[0].attrib.get("height", "0")),
                        }
                    except ValueError:
                        pass

    nids = list(node_boxes.keys())
    for i in range(len(nids)):
        a = node_boxes[nids[i]]
        if a["x"] < 0 or a["y"] < 0 or a["x"] + a["w"] > svg_w or a["y"] + a["h"] > svg_h:
            clipped_items.append(f"node:{nids[i]}")
            errors.append(f"Node '{nids[i]}' clips outside SVG viewBox (0,0,{svg_w},{svg_h}).")
        for j in range(i + 1, len(nids)):
            b = node_boxes[nids[j]]
            ox = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
            oy = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
            if ox > 1.0 and oy > 1.0:
                node_overlaps.append({"a": nids[i], "b": nids[j], "overlap_w": round(ox, 1), "overlap_h": round(oy, 1)})
                errors.append(f"Node overlap: '{nids[i]}' overlaps '{nids[j]}' by {ox:.1f}x{oy:.1f}px.")
                fixes.append(f"Increase node_gap/rank_gap or move '{nids[j]}' away from '{nids[i]}'.")

    if geom and geom.get("edge_labels"):
        for lb in geom["edge_labels"]:
            if lb["x"] < 0 or lb["y"] < 0 or lb["x"] + lb["w"] > svg_w or lb["y"] + lb["h"] > svg_h:
                clipped_items.append(f"edge_label:{lb.get('edge_id')}")
                warnings.append(f"Edge label for '{lb.get('edge_id')}' nears/clips canvas boundary.")
            for nid, nb in node_boxes.items():
                ox = min(lb["x"] + lb["w"], nb["x"] + nb["w"]) - max(lb["x"], nb["x"])
                oy = min(lb["y"] + lb["h"], nb["y"] + nb["h"]) - max(lb["y"], nb["y"])
                if ox > 2.0 and oy > 2.0:
                    label_overlaps.append({"edge_id": lb.get("edge_id"), "node_id": nid, "overlap_px": [round(ox, 1), round(oy, 1)]})
                    warnings.append(f"Edge label '{lb.get('edge_id')}' overlaps node '{nid}'.")

    # Effective print typography & stroke check scaled to journal width_mm
    # Note: Matplotlib SVGs express viewBox in pt directly (width="518pt"); schematics express px.
    width_mm = float(preset.get("width_mm", 183.0))
    width_pt = width_mm / 25.4 * 72.0
    px_to_pt_scale = width_pt / max(1.0, svg_w)
    eff_min_font_pt = round(min_font_px * px_to_pt_scale, 2) if min_font_px < 999 else None
    eff_min_stroke_pt = round(min_stroke_px * px_to_pt_scale, 2) if min_stroke_px < 999 else None

    if eff_min_font_pt is not None and eff_min_font_pt < float(preset.get("min_font_pt", 5.0)):
        warnings.append(
            f"Minimum effective print font size {eff_min_font_pt}pt at {width_mm}mm width is below journal min {preset.get('min_font_pt')}pt."
        )
        fixes.append("Re-render with render_schematic.py v2 adaptive print-scale or choose a wider journal_preset.")
    if eff_min_stroke_pt is not None and eff_min_stroke_pt < float(preset.get("min_stroke_pt", 0.5)) * 0.7:
        warnings.append(
            f"Minimum effective stroke width {eff_min_stroke_pt}pt may print thin at {width_mm}mm width."
        )

    font_info = discover_system_fonts()
    needs_cjk = has_cjk(" ".join(all_text_concat))
    if needs_cjk and not font_info.get("cjk_available"):
        warnings.append("Diagram contains CJK characters, but no CJK font was detected by font discovery; verify rendered PNG for tofu glyphs.")

    prov_pct = round(100.0 * grounded_elements / semantic_elements, 2) if semantic_elements else (100.0 if chart_lineage_elements > 0 else None)
    return {
        "canvas_px": {"width": svg_w, "height": svg_h},
        "layers_found": layers,
        "has_legend_layer": has_legend_layer,
        "selectable_text_count": len(text_nodes),
        "semantic_elements": semantic_elements,
        "grounded_elements": grounded_elements,
        "chart_lineage_elements": chart_lineage_elements,
        "provenance_coverage_pct": prov_pct,
        "xlink_intact": not corrupted_xlink,
        "broken_images": broken_images,
        "polarity_violations": polarity_violations,
        "node_overlaps": node_overlaps,
        "edge_label_overlaps": label_overlaps,
        "text_overflows": text_overflows,
        "clipped_items": clipped_items,
        "print_scale_at_preset_width_mm": {
            "width_mm": width_mm,
            "effective_min_font_pt": eff_min_font_pt,
            "effective_min_stroke_pt": eff_min_stroke_pt,
            "preset_min_font_pt": preset.get("min_font_pt"),
            "preset_min_stroke_pt": preset.get("min_stroke_pt"),
        },
        "needs_cjk": needs_cjk,
        "cjk_font_available": bool(font_info.get("cjk_available")),
        "errors": errors,
        "warnings": warnings,
        "actionable_fixes": fixes,
    }


def audit_png(png_path: Path, width_mm: float, min_dpi: int) -> Dict[str, Any]:
    """Verify rendered PNG dimensions, effective DPI, non-blank content, and border clipping."""
    info: Dict[str, Any] = {"exists": png_path.exists(), "errors": [], "warnings": []}
    if not png_path.exists():
        info["errors"].append(f"PNG file not found: {png_path}")
        return info
    data = png_path.read_bytes()
    info["size_bytes"] = len(data)
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        info["errors"].append("Invalid PNG header.")
        return info
    w, h = struct.unpack(">II", data[16:24])
    eff_dpi = round(w / (width_mm / 25.4), 1)
    info.update({"width_px": w, "height_px": h, "effective_dpi_at_preset": eff_dpi})
    if eff_dpi < min_dpi * 0.9:
        info["warnings"].append(f"Effective PNG DPI ({eff_dpi}) is below preset minimum ({min_dpi} DPI).")

    if importlib.util.find_spec("PIL") is not None and importlib.util.find_spec("numpy") is not None:
        try:
            from PIL import Image  # type: ignore
            import numpy as np  # type: ignore

            img = Image.open(str(png_path)).convert("RGB")
            arr = np.asarray(img)
            ink = np.any(arr < 245, axis=2)
            ink_ratio = float(ink.mean())
            border_ink = bool(ink[:2, :].any() or ink[-2:, :].any() or ink[:, :2].any() or ink[:, -2:].any())
            info["ink_coverage_pct"] = round(ink_ratio * 100.0, 2)
            info["border_clipping_detected"] = border_ink
            if ink_ratio < 0.002:
                info["errors"].append("Rendered PNG appears nearly blank (<0.2% non-white pixels).")
            if ink_ratio > 0.85:
                info["warnings"].append("Rendered PNG has very high ink density (>85%); verify background fill.")
            if border_ink:
                info["warnings"].append("Non-background ink touches the outermost 2px border; check margin clipping.")
        except Exception as exc:
            info["warnings"].append(f"Pixel visual audit skipped: {exc}")
    return info


def audit_pdf(pdf_path: Path) -> Dict[str, Any]:
    """Verify PDF header and confirm selectable embedded text."""
    info: Dict[str, Any] = {"exists": pdf_path.exists(), "errors": [], "warnings": []}
    if not pdf_path.exists():
        info["errors"].append(f"PDF file not found: {pdf_path}")
        return info
    raw = pdf_path.read_bytes()
    info["size_bytes"] = len(raw)
    if not raw.startswith(b"%PDF-"):
        info["errors"].append("Invalid PDF header.")
        return info
    extracted = None
    if importlib.util.find_spec("fitz") is not None:
        try:
            import fitz  # type: ignore

            doc = fitz.open(str(pdf_path))
            info["pages"] = len(doc)
            extracted = "\n".join(p.get_text("text") or "" for p in doc).strip()
            doc.close()
        except Exception:
            pass
    if extracted is None and shutil.which("pdftotext"):
        proc = subprocess.run([shutil.which("pdftotext"), str(pdf_path), "-"], capture_output=True, text=True, timeout=20, check=False)
        if proc.returncode == 0:
            extracted = proc.stdout.strip()
    if extracted is not None:
        info["selectable_text_chars"] = len(extracted)
        info["text_selectable"] = len(extracted) > 0
        if len(extracted) == 0:
            info["warnings"].append("Exported PDF has 0 selectable text characters (renderer may have outlined text).")
    return info


def build_six_checkpoints(
    dom_audit: Dict[str, Any],
    png_audit: Optional[Dict[str, Any]],
    pdf_audit: Optional[Dict[str, Any]],
    export_res: Dict[str, Any],
    val_data: Optional[Dict[str, Any]],
    map_data: Optional[Dict[str, Any]],
    preset: Dict[str, Any],
) -> Dict[str, Dict[str, Any]]:
    """Aggregate all objective checks into 6 structured publication checkpoints."""
    # 1. Entities & Grounding
    prov_pct = dom_audit.get("provenance_coverage_pct")
    corpus_pct = (val_data.get("stats", {}).get("corpus_grounding_pct") if val_data else None)
    cp1_status = "PASS"
    if dom_audit["broken_images"] or (val_data and val_data.get("verdict") == "FAIL"):
        cp1_status = "FAIL"
    elif (prov_pct is not None and prov_pct < 100.0) or (corpus_pct is not None and corpus_pct < 100.0):
        cp1_status = "WARN"

    # 2. Polarity & Grammar
    cp2_status = "FAIL" if dom_audit["polarity_violations"] else "PASS"

    # 3. Spatial Layout & Collisions
    border_clip = bool(png_audit and png_audit.get("border_clipping_detected"))
    cp3_status = "PASS"
    if dom_audit["node_overlaps"] or dom_audit["clipped_items"]:
        cp3_status = "FAIL"
    elif dom_audit["edge_label_overlaps"] or dom_audit["text_overflows"] or border_clip:
        cp3_status = "WARN"

    # 4. Legend & Data Parity
    parity_exact = (map_data.get("parity_check", {}).get("exact_parity") if map_data else None)
    cp4_status = "PASS"
    if parity_exact is False:
        cp4_status = "FAIL"
    elif parity_exact is None and not dom_audit.get("has_legend_layer"):
        cp4_status = "WARN"

    # 5. Editable Source & Lineage
    cp5_status = "PASS"
    if dom_audit["selectable_text_count"] <= 0 or not dom_audit["xlink_intact"]:
        cp5_status = "FAIL"
    elif not dom_audit["layers_found"]:
        cp5_status = "WARN"

    # 6. Export & Journal Compliance
    ps = dom_audit["print_scale_at_preset_width_mm"]
    eff_font = ps.get("effective_min_font_pt")
    eff_stroke = ps.get("effective_min_stroke_pt")
    cp6_status = "PASS"
    if (export_res["png"]["requested"] and not export_res["png"]["ok"]) or (png_audit and png_audit["errors"]) or (pdf_audit and pdf_audit["errors"]):
        cp6_status = "FAIL"
    elif (
        (export_res["pdf"]["requested"] and not export_res["pdf"]["ok"])
        or (eff_font is not None and eff_font < float(preset.get("min_font_pt", 5.0)))
        or (eff_stroke is not None and eff_stroke < float(preset.get("min_stroke_pt", 0.5)) * 0.7)
        or (png_audit and png_audit["warnings"])
        or (pdf_audit and pdf_audit["warnings"])
    ):
        cp6_status = "WARN"

    return {
        "1_entities_and_grounding": {
            "status": cp1_status,
            "provenance_coverage_pct": prov_pct,
            "corpus_grounding_pct": corpus_pct,
            "broken_images": len(dom_audit["broken_images"]),
        },
        "2_polarity_and_grammar": {
            "status": cp2_status,
            "polarity_violations": len(dom_audit["polarity_violations"]),
        },
        "3_spatial_layout_and_collisions": {
            "status": cp3_status,
            "node_overlaps": len(dom_audit["node_overlaps"]),
            "edge_label_overlaps": len(dom_audit["edge_label_overlaps"]),
            "text_overflows": len(dom_audit["text_overflows"]),
            "clipped_items": len(dom_audit["clipped_items"]),
            "border_clipping_detected": border_clip,
        },
        "4_legend_and_data_parity": {
            "status": cp4_status,
            "has_legend_layer": dom_audit.get("has_legend_layer"),
            "data_table_exact_parity": parity_exact,
        },
        "5_editable_source_and_lineage": {
            "status": cp5_status,
            "selectable_text_count": dom_audit["selectable_text_count"],
            "layers_count": len(dom_audit["layers_found"]),
            "xlink_intact": dom_audit["xlink_intact"],
            "lineage_elements": dom_audit["grounded_elements"] + dom_audit["chart_lineage_elements"],
        },
        "6_export_and_journal_compliance": {
            "status": cp6_status,
            "effective_min_font_pt": eff_font,
            "preset_min_font_pt": preset.get("min_font_pt"),
            "effective_min_stroke_pt": eff_stroke,
            "png_effective_dpi": png_audit.get("effective_dpi_at_preset") if png_audit else None,
            "pdf_text_selectable": pdf_audit.get("text_selectable") if pdf_audit else None,
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Export editable SVG to PDF/PNG and run 6-checkpoint publication preflight QA.")
    ap.add_argument("--svg", required=True, help="Input editable SVG file.")
    ap.add_argument("--geometry", default=None, help="Optional layout_geometry.json from render_schematic.py.")
    ap.add_argument("--validation", default=None, help="Optional spec_validation.json for corpus grounding checkpoint.")
    ap.add_argument("--data-mapping", default=None, help="Optional *_data_mapping.json for legend parity checkpoint.")
    ap.add_argument("--out-png", default=None, help="Output high-DPI PNG path.")
    ap.add_argument("--out-pdf", default=None, help="Output vector PDF path.")
    ap.add_argument("--preset", default="nature_double", help="Journal preset key from references/journal_presets.json.")
    ap.add_argument("--dpi", type=int, default=300, help="Target raster export DPI (default: 300).")
    ap.add_argument("--out-report", default=None, help="Optional path to save export_check.json.")
    args = ap.parse_args()

    presets = json.loads(PRESETS_PATH.read_text(encoding="utf-8")).get("presets", {})
    preset = presets.get(args.preset, presets["nature_double"])
    width_mm = float(preset.get("width_mm", 183.0))
    dpi = max(args.dpi, int(preset.get("min_dpi_raster", 300)))

    svg_path = Path(args.svg)
    out_png = Path(args.out_png) if args.out_png else None
    out_pdf = Path(args.out_pdf) if args.out_pdf else None
    geom_path = Path(args.geometry) if args.geometry else None
    val_data = json.loads(Path(args.validation).read_text(encoding="utf-8-sig")) if args.validation and Path(args.validation).exists() else None
    map_data = json.loads(Path(args.data_mapping).read_text(encoding="utf-8-sig")) if args.data_mapping and Path(args.data_mapping).exists() else None

    export_res = export_svg(svg_path, out_png, out_pdf, width_mm, dpi)
    dom_audit = audit_svg_dom_and_geometry(svg_path, geom_path, preset)
    png_audit = audit_png(out_png, width_mm, int(preset.get("min_dpi_raster", 300))) if out_png else None
    pdf_audit = audit_pdf(out_pdf) if out_pdf else None

    all_errors = list(dom_audit["errors"])
    all_warnings = list(dom_audit["warnings"])
    if out_png and not export_res["png"]["ok"]:
        all_errors.append("PNG export failed across all detected backends.")
    if out_pdf and not export_res["pdf"]["ok"]:
        all_warnings.append("PDF export failed across all detected backends.")
    if png_audit:
        all_errors.extend(png_audit["errors"])
        all_warnings.extend(png_audit["warnings"])
    if pdf_audit:
        all_errors.extend(pdf_audit["errors"])
        all_warnings.extend(pdf_audit["warnings"])

    checkpoints = build_six_checkpoints(dom_audit, png_audit, pdf_audit, export_res, val_data, map_data, preset)
    verdict = "FAIL" if all_errors else ("WARN" if all_warnings else "PASS")
    report = {
        "verdict": verdict,
        "svg": str(svg_path),
        "journal_preset": args.preset,
        "target_dpi": dpi,
        "checkpoints": checkpoints,
        "checkpoints_passed": sum(1 for c in checkpoints.values() if c["status"] == "PASS"),
        "checkpoints_total": len(checkpoints),
        "export": export_res,
        "svg_audit": dom_audit,
        "png_audit": png_audit,
        "pdf_audit": pdf_audit,
        "errors": all_errors,
        "warnings": all_warnings,
        "actionable_fixes": dom_audit["actionable_fixes"],
    }

    payload = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out_report:
        rp = Path(args.out_report)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 0 if verdict != "FAIL" else 1


if __name__ == "__main__":
    sys.exit(main())
