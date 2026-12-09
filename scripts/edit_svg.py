#!/usr/bin/env python3
"""Non-Destructive Source-Preserving SVG Editor (v2, XLink-Safe).

Modifies an existing editable SVG DOM in-place (semantic relationship schematics,
Matplotlib/ggplot2 data charts, Inkscape/Illustrator SVGs) via declarative JSON patch
operations without flattening layers, converting text to paths, corrupting xlink:href
references (<use>/<image>), or disturbing untouched elements.

Automatically protects against label overflow by expanding parent <rect> boxes when needed
and emits a complete element-level edit_changelog.json.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from font_utils import discover_system_fonts, estimate_text_width, has_cjk, resolve_font_stack  # noqa: E402
from render_schematic import load_references, render_marker_def, sanitize_id  # noqa: E402

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK_NS)

PALETTES_PATH = SKILL_ROOT / "references" / "palettes.json"
PRESETS_PATH = SKILL_ROOT / "references" / "journal_presets.json"


def qname(tag: str) -> str:
    return f"{{{SVG_NS}}}{tag}"


def local_tag(elem: ET.Element) -> str:
    return elem.tag.split("}")[-1]


def build_parent_map(root: ET.Element) -> Dict[ET.Element, ET.Element]:
    return {child: parent for parent in root.iter() for child in parent}


def norm_hex(color: str) -> str:
    s = (color or "").strip().lower()
    if len(s) == 4 and s.startswith("#"):
        return "#" + "".join(ch * 2 for ch in s[1:])
    return s


def find_target(
    root: ET.Element,
    target_id: Optional[str] = None,
    match_text: Optional[str] = None,
) -> Optional[ET.Element]:
    if target_id:
        for elem in root.iter():
            if elem.attrib.get("id") == target_id:
                return elem
    if match_text:
        needle = match_text.strip()
        for elem in root.iter():
            if local_tag(elem) in ("text", "tspan"):
                full = "".join(elem.itertext()).strip()
                if full == needle or needle in full:
                    return elem
    return None


def parse_style(style_str: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for part in (style_str or "").split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def format_style(style_dict: Dict[str, str]) -> str:
    return "; ".join(f"{k}: {v}" for k, v in style_dict.items())


def get_element_text(elem: ET.Element) -> str:
    return "".join(elem.itertext()).strip()


def set_element_text(elem: ET.Element, new_text: str) -> None:
    tspans = [c for c in list(elem) if local_tag(c) == "tspan"]
    if tspans and not (elem.text and elem.text.strip()):
        lines = new_text.split("\n")
        for idx, ts in enumerate(tspans):
            ts.text = lines[idx] if idx < len(lines) else ""
    else:
        for c in tspans:
            elem.remove(c)
        elem.text = new_text


def ensure_defs_marker(root: ET.Element, marker_type: str, color: str) -> Optional[str]:
    mid, marker_xml = render_marker_def(marker_type, color)
    if not mid or not marker_xml:
        return None
    defs = None
    for child in list(root):
        if local_tag(child) == "defs":
            defs = child
            break
    if defs is None:
        defs = ET.Element(qname("defs"))
        root.insert(0, defs)
    for existing in defs.iter():
        if existing.attrib.get("id") == mid:
            return mid
    wrapped = f'<svg xmlns="{SVG_NS}">{marker_xml}</svg>'
    m_elem = ET.fromstring(wrapped)[0]
    defs.append(m_elem)
    return mid


def maybe_expand_parent_box(
    text_elem: ET.Element,
    new_text: str,
    parent_map: Dict[ET.Element, ET.Element],
) -> Optional[Dict[str, Any]]:
    """Expand sibling primary <rect> symmetrically if updated text would overflow its container."""
    parent = parent_map.get(text_elem)
    if parent is None or local_tag(parent) != "g":
        return None
    rects = [c for c in list(parent) if local_tag(c) == "rect"]
    if not rects:
        return None
    rect = rects[0]
    try:
        rx = float(rect.attrib.get("x", "0"))
        rw = float(rect.attrib.get("width", "0"))
    except ValueError:
        return None
    if rw <= 0:
        return None

    fs_raw = text_elem.attrib.get("font-size", "11")
    m = re.search(r"([0-9.]+)", str(fs_raw))
    fs = float(m.group(1)) if m else 11.0
    bold = str(text_elem.attrib.get("font-weight", "")).lower() in ("bold", "600", "700", "800")
    needed_w = estimate_text_width(new_text, fs, bold=bold) + 28.0
    if needed_w <= rw:
        return None

    delta = round(needed_w - rw, 1)
    new_x = round(rx - delta / 2.0, 1)
    new_w = round(needed_w, 1)
    rect.set("x", f"{new_x:.1f}")
    rect.set("width", f"{new_w:.1f}")
    # Also expand double_rect inner frame if present
    if len(rects) >= 2:
        try:
            r2 = rects[1]
            r2x = float(r2.attrib.get("x", "0"))
            r2w = float(r2.attrib.get("width", "0"))
            if abs((r2x - rx) - 3.5) < 2.0 and r2w > 0:
                r2.set("x", f"{new_x + 3.5:.1f}")
                r2.set("width", f"{new_w - 7.0:.1f}")
        except ValueError:
            pass
    return {"rect_old_w": rw, "rect_new_w": new_w, "expanded_by_px": delta}


def stamp_source_ref(elem: ET.Element, source_ref: Optional[Dict[str, Any]]) -> None:
    if not isinstance(source_ref, dict):
        return
    if source_ref.get("file"):
        elem.set("data-source-file", str(source_ref["file"]))
    if source_ref.get("locator"):
        elem.set("data-source-locator", str(source_ref["locator"]))
    if source_ref.get("evidence"):
        elem.set("data-source-evidence", str(source_ref["evidence"])[:180])


def sync_legend_from_data(
    root: ET.Element,
    op: Dict[str, Any],
    base_dir: Path,
) -> Dict[str, Any]:
    """Rebuild/sync <g id="layer-legend"> category items directly from a CSV/TSV/JSON table."""
    data_file = op.get("data_file")
    cat_col = op.get("category_column")
    if not data_file or not cat_col:
        return {"applied": False, "error": "sync_data_legend requires data_file and category_column."}

    fpath = Path(data_file)
    if not fpath.exists():
        cand = base_dir / data_file
        if cand.exists():
            fpath = cand
    if not fpath.exists():
        return {"applied": False, "error": f"Data file not found: {data_file}"}

    categories: List[str] = []
    ext = fpath.suffix.lower()
    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        with fpath.open("r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f, delimiter=delim):
                val = str(row.get(cat_col, "")).strip()
                if val and val not in categories:
                    categories.append(val)
    elif ext == ".json":
        rows = json.loads(fpath.read_text(encoding="utf-8-sig"))
        if isinstance(rows, list):
            for row in rows:
                val = str(row.get(cat_col, "")).strip()
                if val and val not in categories:
                    categories.append(val)
    else:
        return {"applied": False, "error": f"Unsupported data format: {ext}"}

    palettes = json.loads(PALETTES_PATH.read_text(encoding="utf-8")).get("palettes", {})
    pal_name = op.get("palette", "okabe_ito")
    colors = palettes.get(pal_name, palettes["okabe_ito"])["categorical"]

    legend_layer = find_target(root, target_id="layer-legend")
    vb = (root.attrib.get("viewBox") or "0 0 800 600").split()
    canvas_w = float(vb[2]) if len(vb) >= 4 else 800.0
    canvas_h = float(vb[3]) if len(vb) >= 4 else 600.0

    if legend_layer is None:
        legend_layer = ET.SubElement(root, qname("g"), {"id": "layer-legend"})
        ly = canvas_h - 46.0
    else:
        to_remove = [
            c for c in list(legend_layer)
            if c.attrib.get("data-legend-kind") == "data_category"
        ]
        for rem in to_remove:
            legend_layer.remove(rem)
        existing_rects = [c for c in list(legend_layer) if local_tag(c) == "rect"]
        if existing_rects:
            leg_rect = existing_rects[0]
            old_y = float(leg_rect.attrib.get("y", str(canvas_h - 52.0)))
            old_h = float(leg_rect.attrib.get("height", "44.0"))
            ly = old_y + old_h - 4.0
            extra_h = 28.0
            leg_rect.set("height", f"{old_h + extra_h:.1f}")
            footer_g = find_target(root, target_id="layer-provenance-footer")
            if footer_g is not None:
                for ch in footer_g.iter():
                    if local_tag(ch) == "text" and "y" in ch.attrib:
                        ch.set("y", f"{float(ch.attrib['y']) + extra_h:.1f}")
            new_h = round(canvas_h + extra_h, 1)
            root.set("height", f"{new_h:.0f}")
            root.set("viewBox", f"0 0 {canvas_w:.1f} {new_h:.1f}")
            bg = find_target(root, target_id="layer-background")
            if bg is not None:
                for br in bg:
                    if local_tag(br) == "rect":
                        br.set("height", f"{new_h:.1f}")
        else:
            ly = canvas_h - 46.0

    margin = 34.0
    lx = margin + 14.0
    synced_map = []
    for idx, cat in enumerate(categories):
        col = colors[idx % len(colors)]
        g = ET.SubElement(
            legend_layer,
            qname("g"),
            {
                "id": f"legend-data-{sanitize_id(cat)}",
                "data-legend-kind": "data_category",
                "data-legend-key": cat,
                "data-source-file": fpath.name,
            },
        )
        ET.SubElement(
            g,
            qname("rect"),
            {
                "x": f"{lx:.1f}",
                "y": f"{ly:.1f}",
                "width": "14",
                "height": "13",
                "rx": "2",
                "fill": col,
                "stroke": "#334155",
                "stroke-width": "1.0",
            },
        )
        t = ET.SubElement(
            g,
            qname("text"),
            {"x": f"{lx + 20.0:.1f}", "y": f"{ly + 10.5:.1f}", "font-size": "10.0", "fill": "#1E293B"},
        )
        t.text = cat
        synced_map.append({"category": cat, "color": col})
        lx += 36.0 + estimate_text_width(cat, 10.0)

    return {"applied": True, "synced_categories": synced_map, "source_file": str(fpath)}


def apply_edit_ops(
    svg_path: Path,
    ops_spec: Dict[str, Any],
    out_svg_path: Path,
) -> Dict[str, Any]:
    grammar, alias_map, _ = load_references()
    edge_rels_cfg = grammar.get("edge_relations", {})
    presets = json.loads(PRESETS_PATH.read_text(encoding="utf-8")).get("presets", {})

    tree = ET.parse(str(svg_path))
    root = tree.getroot()
    total_before = sum(1 for _ in root.iter())
    modified_nodes = set()
    changelog_entries: List[Dict[str, Any]] = []
    errors: List[str] = []

    for idx, op in enumerate(ops_spec.get("operations", []), start=1):
        parent_map = build_parent_map(root)
        op_type = op.get("op")
        tid = op.get("target_id")
        match_text = op.get("match_text")
        entry: Dict[str, Any] = {
            "index": idx,
            "op": op_type,
            "target_id": tid,
            "reason": op.get("reason"),
            "source_ref": op.get("source_ref"),
            "applied": False,
        }

        if op_type == "update_text":
            elem = find_target(root, tid, match_text)
            if elem is None:
                entry["error"] = f"Target not found (target_id={tid}, match_text={match_text})"
                errors.append(entry["error"])
            else:
                before = get_element_text(elem)
                new_text = str(op.get("new_text", ""))
                set_element_text(elem, new_text)
                stamp_source_ref(elem, op.get("source_ref"))
                entry["before"] = before
                entry["after"] = new_text
                entry["matched_id"] = elem.attrib.get("id")
                if op.get("auto_expand_box", True):
                    exp = maybe_expand_parent_box(elem, new_text, parent_map)
                    if exp:
                        entry["box_expansion"] = exp
                entry["applied"] = True
                modified_nodes.add(id(elem))

        elif op_type == "replace_text":
            new_text = str(op.get("new_text", ""))
            exact = bool(op.get("exact", False))
            changes = []
            for el in root.iter():
                if tid and el.attrib.get("id") == tid:
                    before = "".join(el.itertext())
                    set_element_text(el, new_text)
                    stamp_source_ref(el, op.get("source_ref"))
                    ch_item: Dict[str, Any] = {"id": tid, "before": before, "after": new_text}
                    if op.get("auto_expand_box", False):
                        exp = maybe_expand_parent_box(el, new_text, parent_map)
                        if exp:
                            ch_item["box_expansion"] = exp
                    changes.append(ch_item)
                    modified_nodes.add(id(el))
                    break
                if not tid and match_text and local_tag(el) == "text":
                    before = "".join(el.itertext())
                    b_strip = before.strip()
                    if (exact and b_strip == match_text) or (not exact and match_text in before):
                        after = new_text if exact else before.replace(match_text, new_text)
                        set_element_text(el, after)
                        stamp_source_ref(el, op.get("source_ref"))
                        changes.append({"id": el.attrib.get("id"), "before": before, "after": after})
                        modified_nodes.add(id(el))
            if not changes:
                entry["error"] = f"replace_text matched 0 elements (target_id={tid}, match_text={match_text})"
                errors.append(entry["error"])
            else:
                entry["applied"] = True
                entry["changes"] = changes

        elif op_type == "replace_color":
            old_c = norm_hex(str(op.get("old_color", "")))
            new_c = str(op.get("new_color", "")).strip()
            count = 0
            for el in root.iter():
                hit = False
                for attr in ("fill", "stroke"):
                    if attr in el.attrib and norm_hex(el.attrib[attr]) == old_c:
                        el.set(attr, new_c)
                        hit = True
                if "style" in el.attrib:
                    st = parse_style(el.attrib["style"])
                    st_changed = False
                    for prop in ("fill", "stroke"):
                        if prop in st and norm_hex(st[prop]) == old_c:
                            st[prop] = new_c
                            st_changed = True
                    if st_changed:
                        el.set("style", format_style(st))
                        hit = True
                if hit:
                    count += 1
                    modified_nodes.add(id(el))
            if count == 0:
                entry["error"] = f"replace_color found 0 elements matching '{old_c}'."
                errors.append(entry["error"])
            else:
                entry["applied"] = True
                entry["elements_recolored"] = count
                entry["old_color"] = old_c
                entry["new_color"] = new_c

        elif op_type == "apply_journal_style":
            pname = str(op.get("journal_preset", "nature_double"))
            preset = presets.get(pname, presets["nature_double"])
            all_txt = " ".join("".join(e.itertext()) for e in root.iter() if local_tag(e) == "text")
            font_css, fmeta = resolve_font_stack(
                need_cjk=has_cjk(all_txt),
                preferred=preset.get("preferred_fonts"),
                font_info=discover_system_fonts(),
            )
            text_updated = 0
            for el in root.iter():
                if local_tag(el) == "text":
                    st = parse_style(el.attrib.get("style", ""))
                    if "font-family" in st or "style" in el.attrib:
                        st["font-family"] = font_css
                        el.set("style", format_style(st))
                    else:
                        el.set("font-family", font_css)
                    text_updated += 1
                    modified_nodes.add(id(el))
            root.set("data-journal-preset", pname)
            entry["applied"] = True
            entry["journal_preset"] = pname
            entry["font_applied"] = fmeta["primary_family"]
            entry["text_elements_updated"] = text_updated

        elif op_type == "set_transparent_background":
            make_trans = bool(op.get("transparent", True))
            changed = 0
            for el in root.iter():
                eid = el.attrib.get("id", "")
                if eid in ("patch_1", "layer-background"):
                    for sub in el.iter():
                        if local_tag(sub) in ("path", "rect"):
                            st = parse_style(sub.attrib.get("style", ""))
                            if "fill" in st or sub.attrib.get("fill"):
                                new_fill = "none" if make_trans else "#ffffff"
                                if "fill" in st:
                                    st["fill"] = new_fill
                                    sub.set("style", format_style(st))
                                else:
                                    sub.set("fill", new_fill)
                                changed += 1
                                modified_nodes.add(id(sub))
            entry["applied"] = changed > 0
            entry["background_elements_updated"] = changed
            if changed == 0:
                entry["note"] = "No standard patch_1 / layer-background fill found."

        elif op_type in ("update_style", "update_attr"):
            elem = find_target(root, tid, match_text)
            if elem is None:
                entry["error"] = f"Target not found (target_id={tid})"
                errors.append(entry["error"])
            else:
                before_attrs = dict(elem.attrib)
                for k, v in (op.get("attrs") or {}).items():
                    elem.set(str(k), str(v))
                if op.get("style"):
                    st_map = parse_style(elem.attrib.get("style", ""))
                    for k, v in op["style"].items():
                        if k in elem.attrib:
                            elem.set(str(k), str(v))
                        else:
                            st_map[str(k)] = str(v)
                    if st_map:
                        elem.set("style", format_style(st_map))
                stamp_source_ref(elem, op.get("source_ref"))
                entry["before"] = before_attrs
                entry["after"] = dict(elem.attrib)
                entry["applied"] = True
                modified_nodes.add(id(elem))

        elif op_type == "replace_marker":
            elem = find_target(root, tid, match_text)
            if elem is None:
                entry["error"] = f"Target edge element not found (target_id={tid})"
                errors.append(entry["error"])
            else:
                target_shape = elem
                if local_tag(elem) == "g":
                    for ch in list(elem):
                        if local_tag(ch) in ("path", "line", "polyline"):
                            target_shape = ch
                            break
                raw_rel = str(op.get("relation", "")).lower()
                crel = alias_map.get(raw_rel)
                if not crel:
                    entry["error"] = f"Unknown relation '{op.get('relation')}' in replace_marker."
                    errors.append(entry["error"])
                else:
                    rcfg = edge_rels_cfg[crel]
                    before = {
                        "stroke": target_shape.attrib.get("stroke"),
                        "marker-end": target_shape.attrib.get("marker-end"),
                        "marker-start": target_shape.attrib.get("marker-start"),
                        "stroke-dasharray": target_shape.attrib.get("stroke-dasharray"),
                        "data-relation": elem.attrib.get("data-relation"),
                    }
                    stroke = (op.get("style") or {}).get("stroke") or rcfg["stroke"]
                    target_shape.set("stroke", stroke)
                    target_shape.set("stroke-width", str(rcfg["stroke_width"]))
                    if rcfg.get("stroke_dasharray"):
                        target_shape.set("stroke-dasharray", str(rcfg["stroke_dasharray"]))
                    elif "stroke-dasharray" in target_shape.attrib:
                        del target_shape.attrib["stroke-dasharray"]

                    m_end = ensure_defs_marker(root, rcfg.get("marker_end") or "", stroke)
                    m_start = ensure_defs_marker(root, rcfg.get("marker_start") or "", stroke)
                    if m_end:
                        target_shape.set("marker-end", f"url(#{m_end})")
                    elif "marker-end" in target_shape.attrib:
                        del target_shape.attrib["marker-end"]
                    if m_start:
                        target_shape.set("marker-start", f"url(#{m_start})")
                    elif "marker-start" in target_shape.attrib:
                        del target_shape.attrib["marker-start"]

                    elem.set("data-relation", crel)
                    elem.set("data-polarity", rcfg.get("polarity", "neutral"))
                    stamp_source_ref(elem, op.get("source_ref"))
                    entry["before"] = before
                    entry["after"] = {
                        "stroke": stroke,
                        "marker-end": target_shape.attrib.get("marker-end"),
                        "marker-start": target_shape.attrib.get("marker-start"),
                        "data-relation": crel,
                        "data-polarity": rcfg.get("polarity"),
                    }
                    entry["applied"] = True
                    modified_nodes.add(id(elem))

        elif op_type == "move_element":
            elem = find_target(root, tid, match_text)
            if elem is None:
                entry["error"] = f"Target not found (target_id={tid})"
                errors.append(entry["error"])
            else:
                dx = float(op.get("dx", 0.0))
                dy = float(op.get("dy", 0.0))
                prev_tf = elem.attrib.get("transform", "").strip()
                new_tf = f"{prev_tf} translate({dx:.1f}, {dy:.1f})".strip()
                elem.set("transform", new_tf)
                entry["before"] = prev_tf
                entry["after"] = new_tf
                entry["applied"] = True
                modified_nodes.add(id(elem))

        elif op_type == "resize_box":
            elem = find_target(root, tid, match_text)
            if elem is None:
                entry["error"] = f"Target not found (target_id={tid})"
                errors.append(entry["error"])
            else:
                rect = elem
                if local_tag(elem) == "g":
                    rects = [c for c in list(elem) if local_tag(c) == "rect"]
                    rect = rects[0] if rects else elem
                before = {"width": rect.attrib.get("width"), "height": rect.attrib.get("height")}
                if op.get("width") is not None:
                    rect.set("width", f"{float(op['width']):.1f}")
                if op.get("height") is not None:
                    rect.set("height", f"{float(op['height']):.1f}")
                entry["before"] = before
                entry["after"] = {"width": rect.attrib.get("width"), "height": rect.attrib.get("height")}
                entry["applied"] = True
                modified_nodes.add(id(elem))

        elif op_type == "remove_element":
            elem = find_target(root, tid, match_text)
            if elem is None or elem not in parent_map:
                entry["error"] = f"Target not found or root cannot be removed (target_id={tid})"
                errors.append(entry["error"])
            else:
                parent_map[elem].remove(elem)
                entry["before"] = {"tag": local_tag(elem), "id": elem.attrib.get("id")}
                entry["after"] = None
                entry["applied"] = True
                modified_nodes.add(id(elem))

        elif op_type in ("add_text", "add_annotation_text", "add_rect", "add_path"):
            parent = find_target(root, op.get("parent_id")) if op.get("parent_id") else root
            if parent is None:
                parent = root
            tag_name = "text" if op_type in ("add_text", "add_annotation_text") else op_type.replace("add_", "")
            attrs = {str(k): str(v) for k, v in (op.get("attrs") or {}).items()}
            if op_type == "add_annotation_text":
                attrs.setdefault("font-size", str(op.get("font_size", 9.0)))
                attrs.setdefault("fill", "#0F172A")
            if op.get("element_id") or (op_type == "add_annotation_text" and tid):
                attrs["id"] = str(op.get("element_id") or tid)
            if op.get("x") is not None:
                attrs["x"] = str(op["x"])
            if op.get("y") is not None:
                attrs["y"] = str(op["y"])
            if op.get("width") is not None:
                attrs["width"] = str(op["width"])
            if op.get("height") is not None:
                attrs["height"] = str(op["height"])
            if op.get("d") is not None:
                attrs["d"] = str(op["d"])
            new_el = ET.SubElement(parent, qname(tag_name), attrs)
            if tag_name == "text":
                new_el.text = str(op.get("new_text", ""))
            stamp_source_ref(new_el, op.get("source_ref"))
            entry["after"] = {"tag": tag_name, "attrs": attrs, "text": new_el.text}
            entry["applied"] = True
            modified_nodes.add(id(new_el))

        elif op_type == "sync_data_legend":
            res = sync_legend_from_data(root, op, svg_path.parent)
            entry.update(res)
            if not res.get("applied"):
                errors.append(res.get("error", "sync_data_legend failed"))
            else:
                modified_nodes.add("layer-legend")

        elif op_type == "verify_legend_against_table":
            df = op.get("data_file")
            ccol = op.get("category_column")
            fpath = Path(df) if df else Path("")
            if not fpath.exists():
                cand = svg_path.parent / str(df)
                if cand.exists():
                    fpath = cand
            if not fpath.exists() or not ccol:
                err = f"verify_legend_against_table missing file '{df}' or category_column '{ccol}'."
                entry["error"] = err
                errors.append(err)
            else:
                delim = "\t" if fpath.suffix.lower() == ".tsv" else ","
                with fpath.open("r", encoding="utf-8-sig", newline="") as f:
                    cats = sorted(
                        {
                            str(r.get(ccol, "")).strip()
                            for r in csv.DictReader(f, delimiter=delim)
                            if str(r.get(ccol, "")).strip()
                        }
                    )
                svg_texts = [get_element_text(e) for e in root.iter() if local_tag(e) == "text"]
                missing = [c for c in cats if not any(c in t for t in svg_texts)]
                entry["applied"] = not missing
                entry["table_categories"] = cats
                entry["missing_in_svg"] = missing
                if missing:
                    errors.append(f"Categories in {fpath.name}[{ccol}] missing from SVG text: {missing}")
        else:
            entry["error"] = f"Unsupported op: {op_type}"
            errors.append(entry["error"])

        changelog_entries.append(entry)

    # Preserve original XML whitespace (critical for Matplotlib <text>/<tspan> fidelity)
    out_svg_path.parent.mkdir(parents=True, exist_ok=True)
    tree.write(str(out_svg_path), encoding="utf-8", xml_declaration=True)

    total_after = sum(1 for _ in root.iter())
    preserved_pct = round(max(0.0, 100.0 * (total_before - len(modified_nodes)) / max(1, total_before)), 2)

    return {
        "status": "ok" if not errors else "partial_with_errors",
        "source_svg": str(svg_path),
        "edited_svg": str(out_svg_path),
        "case_id": ops_spec.get("case_id"),
        "operations_total": len(changelog_entries),
        "operations_applied": sum(1 for c in changelog_entries if c.get("applied")),
        "errors": errors,
        "xlink_namespace_registered": True,
        "preservation_stats": {
            "total_xml_elements_before": total_before,
            "total_xml_elements_after": total_after,
            "distinct_targets_modified": len(modified_nodes),
            "untouched_elements_preserved_pct": preserved_pct,
        },
        "changelog": changelog_entries,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Apply non-destructive xlink-safe edit operations to an existing SVG.")
    ap.add_argument("--svg", required=True, help="Input editable SVG path.")
    ap.add_argument("--ops", required=True, help="JSON edit operations file.")
    ap.add_argument("--out-svg", required=True, help="Output edited SVG path.")
    ap.add_argument("--out-changelog", default=None, help="Optional path to save edit_changelog.json.")
    args = ap.parse_args()

    ops_spec = json.loads(Path(args.ops).read_text(encoding="utf-8-sig"))
    report = apply_edit_ops(Path(args.svg), ops_spec, Path(args.out_svg))

    payload = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out_changelog:
        cp = Path(args.out_changelog)
        cp.parent.mkdir(parents=True, exist_ok=True)
        cp.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 0 if not report["errors"] else 1


if __name__ == "__main__":
    sys.exit(main())
