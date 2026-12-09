#!/usr/bin/env python3
"""Deterministic Layered SVG Compiler (v2) for Source-Bound Scientific Schematics.

Compiles diagram_spec.json into a clean, publication-grade, human- and
Inkscape/Illustrator-editable layered SVG with:
  - Semantic <g id="layer-..."> layers and selectable <text> nodes (never outlined)
  - Adaptive print-scale typography & stroke scaling so effective print pt meets journal specs
  - Nested compartment enclosures (parent_id), membrane bilayer & nuclear envelope visual cues
  - Node step/modification badges, quantitative value pills, and subtle card elevation
  - Port-distributed edges with parallel/reciprocal separation and obstacle-avoiding bypass gutters
  - SVG 1.1-compatible per-color markers (arrow, blunt T-bar, circle, diamond, open arrow)
  - 100%-synced Legend + embedded data-source-* provenance attributes on every semantic element
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
from xml.sax.saxutils import escape

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from font_utils import discover_system_fonts, estimate_text_width, has_cjk, resolve_font_stack, wrap_text  # noqa: E402

GRAMMAR_PATH = SKILL_ROOT / "references" / "relation_grammar.json"
PRESETS_PATH = SKILL_ROOT / "references" / "journal_presets.json"


def load_references() -> Tuple[Dict[str, Any], Dict[str, str], Dict[str, Any]]:
    grammar = json.loads(GRAMMAR_PATH.read_text(encoding="utf-8"))
    alias_map: Dict[str, str] = {}
    for canonical, cfg in grammar.get("edge_relations", {}).items():
        alias_map[canonical.lower()] = canonical
        for al in cfg.get("aliases", []):
            alias_map[al.lower()] = canonical
    presets = json.loads(PRESETS_PATH.read_text(encoding="utf-8")).get("presets", {})
    return grammar, alias_map, presets


def sanitize_id(raw: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(raw))


def color_slug(color: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "", str(color).upper()) or "DEFAULT"


def collect_all_text(spec: Dict[str, Any]) -> str:
    parts = [spec.get("title", ""), spec.get("subtitle", "")]
    for p in spec.get("panels", []):
        parts += [p.get("label", ""), p.get("title", "")]
    for c in spec.get("compartments", []):
        parts.append(c.get("label", ""))
    for n in spec.get("nodes", []):
        parts += [n.get("label", ""), n.get("subtitle", "")]
        for v in n.get("values", []):
            parts += [str(v.get("metric", "")), str(v.get("value", "")), str(v.get("unit", ""))]
    for e in spec.get("edges", []):
        parts.append(e.get("label", ""))
    for a in spec.get("annotations", []):
        parts.append(a.get("text", ""))
    return " ".join(str(x) for x in parts if x)


def format_values_line(node: Dict[str, Any]) -> str:
    vals = node.get("values") or []
    chunks = []
    for v in vals:
        m = str(v.get("metric", "")).strip()
        val = str(v.get("value", "")).strip()
        unit = str(v.get("unit", "")).strip()
        piece = f"{m}: {val}{(' ' + unit) if unit else ''}" if m else f"{val}{(' ' + unit) if unit else ''}"
        chunks.append(piece.strip())
    return " | ".join(chunks)


def measure_node(
    node: Dict[str, Any],
    role_cfg: Dict[str, Any],
    min_w: float,
    max_w: float,
    typo_scale: float = 1.0,
) -> Dict[str, Any]:
    """Compute wrapped lines and collision-safe box dimensions for a node."""
    label = str(node.get("label", ""))
    subtitle = str(node.get("subtitle", "") or "").strip()
    values_str = format_values_line(node)
    shape = (node.get("style") or {}).get("shape") or role_cfg.get("shape", "rounded_rect")

    label_fs = round(13.0 * typo_scale, 1)
    sub_fs = round(11.0 * typo_scale, 1)
    val_fs = round(10.6 * typo_scale, 1)
    pad_x = 14.0 + 3.0 * max(0.0, typo_scale - 1.0)
    pad_y = 10.0 + 2.5 * max(0.0, typo_scale - 1.0)
    if shape in ("diamond", "hexagon", "parallelogram"):
        pad_x *= 1.35
        pad_y *= 1.2

    # Grow max_w sublinearly with typo_scale so long labels wrap onto 2 lines
    # instead of expanding canvas_w proportionally and canceling print-scale gains.
    eff_max_w = max_w * (1.0 + 0.30 * max(0.0, typo_scale - 1.0))
    eff_min_w = min_w * (1.0 + 0.15 * max(0.0, typo_scale - 1.0))
    inner_max = max(84.0, eff_max_w - 2 * pad_x)
    label_lines = wrap_text(label, inner_max, label_fs, bold=True, max_lines=3)
    sub_lines = wrap_text(subtitle, inner_max, sub_fs, bold=False, max_lines=3) if subtitle else []
    val_lines = wrap_text(values_str, inner_max, val_fs, bold=False, max_lines=2) if values_str else []

    max_text_w = 0.0
    for ln in label_lines:
        max_text_w = max(max_text_w, estimate_text_width(ln, label_fs, bold=True))
    for ln in sub_lines:
        max_text_w = max(max_text_w, estimate_text_width(ln, sub_fs, bold=False))
    for ln in val_lines:
        max_text_w = max(max_text_w, estimate_text_width(ln, val_fs, bold=False) + 14.0)

    w = max(eff_min_w, min(eff_max_w + 26.0, max_text_w + 2 * pad_x))
    h = pad_y * 2 + len(label_lines) * (label_fs * 1.30)
    if sub_lines:
        h += 4.0 + len(sub_lines) * (sub_fs * 1.28)
    if val_lines:
        h += 7.0 + len(val_lines) * (val_fs * 1.32) + 4.0
    h = max(46.0 * (1.0 + 0.35 * max(0.0, typo_scale - 1.0)), h)

    if shape == "diamond":
        w = max(w * 1.28, 128.0)
        h = max(h * 1.38, 70.0)
    elif shape in ("hexagon", "parallelogram"):
        w = max(w * 1.15, 124.0)

    if node.get("width"):
        w = max(w, float(node["width"]))
    if node.get("height"):
        h = max(h, float(node["height"]))

    return {
        "w": round(w, 1),
        "h": round(h, 1),
        "shape": shape,
        "label_lines": label_lines,
        "sub_lines": sub_lines,
        "val_lines": val_lines,
        "label_fs": label_fs,
        "sub_fs": sub_fs,
        "val_fs": val_fs,
    }


def is_feedback_edge(edge: Dict[str, Any], canonical_rel: str) -> bool:
    route = str(edge.get("route", "auto")).lower()
    if route in ("bypass_top", "bypass_bottom"):
        return True
    return canonical_rel in ("feedback_positive", "feedback_negative")


def assign_ranks(
    nodes: List[Dict[str, Any]],
    edges: List[Dict[str, Any]],
    alias_map: Dict[str, str],
) -> Tuple[Dict[str, int], Set[str]]:
    node_ids = [n["id"] for n in nodes]
    id_set = set(node_ids)
    explicit_rank: Dict[str, int] = {n["id"]: int(n["rank"]) for n in nodes if n.get("rank") is not None}

    adj: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
    back_edges: Set[str] = set()
    for e in edges:
        eid = e["id"]
        u, v = e["source"], e["target"]
        if u not in id_set or v not in id_set:
            continue
        crel = alias_map.get(str(e.get("relation", "")).lower(), "sequence")
        if u == v or is_feedback_edge(e, crel):
            back_edges.add(eid)
            continue
        adj[u].append((v, eid))

    state: Dict[str, int] = {nid: 0 for nid in node_ids}

    def dfs(u: str) -> None:
        state[u] = 1
        for v, eid in adj.get(u, []):
            if eid in back_edges:
                continue
            if state[v] == 1:
                back_edges.add(eid)
            elif state[v] == 0:
                dfs(v)
        state[u] = 2

    for nid in node_ids:
        if state[nid] == 0:
            dfs(nid)

    dag_adj: Dict[str, List[str]] = defaultdict(list)
    indeg: Dict[str, int] = {nid: 0 for nid in node_ids}
    for e in edges:
        if e["id"] in back_edges:
            continue
        u, v = e["source"], e["target"]
        if u in id_set and v in id_set:
            dag_adj[u].append(v)
            indeg[v] += 1

    ranks: Dict[str, int] = {nid: explicit_rank.get(nid, 0) for nid in node_ids}
    q = deque([nid for nid in node_ids if indeg[nid] == 0])
    while q:
        u = q.popleft()
        for v in dag_adj[u]:
            if v not in explicit_rank:
                ranks[v] = max(ranks[v], ranks[u] + 1)
            indeg[v] -= 1
            if indeg[v] == 0:
                q.append(v)

    if ranks:
        min_r = min(ranks.values())
        if min_r != 0:
            for k in ranks:
                ranks[k] -= min_r
    return ranks, back_edges


def order_nodes_in_ranks(
    nodes: List[Dict[str, Any]],
    edges: List[Dict[str, Any]],
    ranks: Dict[str, int],
    back_edges: Set[str],
) -> Dict[int, List[str]]:
    by_rank: Dict[int, List[str]] = defaultdict(list)
    explicit_order = {n["id"]: n.get("order") for n in nodes}
    input_idx = {n["id"]: i for i, n in enumerate(nodes)}
    for n in nodes:
        by_rank[ranks[n["id"]]].append(n["id"])
    for r in by_rank:
        by_rank[r].sort(key=lambda nid: (0 if explicit_order[nid] is not None else 1, explicit_order[nid] if explicit_order[nid] is not None else input_idx[nid]))

    parents: Dict[str, List[str]] = defaultdict(list)
    children: Dict[str, List[str]] = defaultdict(list)
    for e in edges:
        if e["id"] in back_edges:
            continue
        u, v = e["source"], e["target"]
        if u in ranks and v in ranks:
            parents[v].append(u)
            children[u].append(v)

    sorted_ranks = sorted(by_rank.keys())
    for _ in range(2):
        pos = {nid: idx for r in sorted_ranks for idx, nid in enumerate(by_rank[r])}
        for r in sorted_ranks[1:]:
            def b_key(nid: str) -> Tuple[int, float, int]:
                if explicit_order[nid] is not None:
                    return (0, float(explicit_order[nid]), input_idx[nid])
                ps = [pos[p] for p in parents.get(nid, []) if p in pos]
                return (1, sum(ps) / len(ps) if ps else float(pos[nid]), input_idx[nid])
            by_rank[r].sort(key=b_key)
        pos = {nid: idx for r in sorted_ranks for idx, nid in enumerate(by_rank[r])}
        for r in reversed(sorted_ranks[:-1]):
            def f_key(nid: str) -> Tuple[int, float, int]:
                if explicit_order[nid] is not None:
                    return (0, float(explicit_order[nid]), input_idx[nid])
                cs = [pos[c] for c in children.get(nid, []) if c in pos]
                return (1, sum(cs) / len(cs) if cs else float(pos[nid]), input_idx[nid])
            by_rank[r].sort(key=f_key)
    return dict(by_rank)


def compute_compartment_boxes(
    compartments: List[Dict[str, Any]],
    nodes: List[Dict[str, Any]],
    node_boxes: Dict[str, Dict[str, float]],
    typo_scale: float = 1.0,
) -> Dict[str, Dict[str, float]]:
    comp_boxes: Dict[str, Dict[str, float]] = {}
    pad_x = 18.0
    pad_bottom = 18.0
    header_h = round(36.0 * max(1.0, typo_scale * 0.9), 1)
    # Process leaf compartments before parents
    children_map: Dict[str, List[str]] = defaultdict(list)
    for c in compartments:
        if c.get("parent_id"):
            children_map[c["parent_id"]].append(c["id"])

    def compute_one(cid: str, visited: Set[str]) -> Optional[Dict[str, float]]:
        if cid in comp_boxes:
            return comp_boxes[cid]
        if cid in visited:
            return None
        visited.add(cid)
        c = next((x for x in compartments if x["id"] == cid), None)
        if not c:
            return None
        rects = [node_boxes[n["id"]] for n in nodes if n.get("compartment_id") == cid and n["id"] in node_boxes]
        for child_cid in children_map.get(cid, []):
            cb = compute_one(child_cid, visited)
            if cb:
                rects.append(cb)
        if not rects:
            return None
        min_x = min(r["x"] for r in rects) - pad_x
        min_y = min(r["y"] for r in rects) - header_h - 10.0
        max_x = max(r["x"] + r["w"] for r in rects) + pad_x
        max_y = max(r["y"] + r["h"] for r in rects) + pad_bottom
        label_min_w = estimate_text_width(str(c.get("label", "")), 11.5 * typo_scale, bold=True) + 34.0
        w = max(max_x - min_x, label_min_w)
        comp_boxes[cid] = {"x": round(min_x, 1), "y": round(min_y, 1), "w": round(w, 1), "h": round(max_y - min_y, 1), "header_h": header_h}
        return comp_boxes[cid]

    for c in compartments:
        compute_one(c["id"], set())
    return comp_boxes


def layout_subgraph(
    nodes: List[Dict[str, Any]],
    edges: List[Dict[str, Any]],
    compartments: List[Dict[str, Any]],
    measures: Dict[str, Dict[str, Any]],
    alias_map: Dict[str, str],
    mode: str,
    direction: str,
    rank_gap: float,
    node_gap: float,
    typo_scale: float = 1.0,
) -> Tuple[Dict[str, Dict[str, float]], Dict[str, Dict[str, float]], Set[str], float, float]:
    if not nodes:
        return {}, {}, set(), 200.0, 120.0

    if mode == "explicit" and all(n.get("x") is not None and n.get("y") is not None for n in nodes):
        _, back_edges = assign_ranks(nodes, edges, alias_map)
        node_boxes: Dict[str, Dict[str, float]] = {}
        min_x = min(float(n["x"]) for n in nodes)
        min_y = min(float(n["y"]) for n in nodes)
        for n in nodes:
            m = measures[n["id"]]
            node_boxes[n["id"]] = {"x": round(float(n["x"]) - min_x, 1), "y": round(float(n["y"]) - min_y, 1), "w": m["w"], "h": m["h"], "rank": int(n.get("rank") or 0)}
        comp_boxes = compute_compartment_boxes(compartments, nodes, node_boxes, typo_scale)
        total_w = max(b["x"] + b["w"] for b in list(node_boxes.values()) + list(comp_boxes.values()))
        total_h = max(b["y"] + b["h"] for b in list(node_boxes.values()) + list(comp_boxes.values()))
        return node_boxes, comp_boxes, back_edges, total_w, total_h

    if compartments:
        return layout_with_compartments(nodes, edges, compartments, measures, alias_map, direction, rank_gap, node_gap, typo_scale)

    ranks, back_edges = assign_ranks(nodes, edges, alias_map)
    by_rank = order_nodes_in_ranks(nodes, edges, ranks, back_edges)
    sorted_ranks = sorted(by_rank.keys())

    # Auto-adapt rank_gap for edge labels between adjacent ranks
    edge_label_w = max(
        [estimate_text_width(str(e.get("label", "") or ""), 10.5 * typo_scale) + 26.0 for e in edges if e.get("label") and e["id"] not in back_edges]
        + [0.0]
    )
    eff_rank_gap = max(rank_gap, min(124.0, edge_label_w)) if direction == "LR" else max(rank_gap, 58.0)

    node_boxes = {}
    if direction == "LR":
        col_widths = {r: max(measures[nid]["w"] for nid in by_rank[r]) for r in sorted_ranks}
        col_heights = {r: sum(measures[nid]["h"] for nid in by_rank[r]) + node_gap * max(0, len(by_rank[r]) - 1) for r in sorted_ranks}
        max_col_h = max(col_heights.values()) if col_heights else 100.0
        cur_x = 0.0
        for r in sorted_ranks:
            cw, ch = col_widths[r], col_heights[r]
            cur_y = (max_col_h - ch) / 2.0
            for nid in by_rank[r]:
                m = measures[nid]
                node_boxes[nid] = {"x": round(cur_x + (cw - m["w"]) / 2.0, 1), "y": round(cur_y, 1), "w": m["w"], "h": m["h"], "rank": r}
                cur_y += m["h"] + node_gap
            cur_x += cw + eff_rank_gap
        total_w = max(120.0, cur_x - eff_rank_gap)
        total_h = max(80.0, max_col_h)
    else:
        row_heights = {r: max(measures[nid]["h"] for nid in by_rank[r]) for r in sorted_ranks}
        row_widths = {r: sum(measures[nid]["w"] for nid in by_rank[r]) + node_gap * max(0, len(by_rank[r]) - 1) for r in sorted_ranks}
        max_row_w = max(row_widths.values()) if row_widths else 160.0
        cur_y = 0.0
        for r in sorted_ranks:
            rh, rw = row_heights[r], row_widths[r]
            cur_x = (max_row_w - rw) / 2.0
            for nid in by_rank[r]:
                m = measures[nid]
                node_boxes[nid] = {"x": round(cur_x, 1), "y": round(cur_y + (rh - m["h"]) / 2.0, 1), "w": m["w"], "h": m["h"], "rank": r}
                cur_x += m["w"] + node_gap
            cur_y += rh + eff_rank_gap
        total_w = max(160.0, max_row_w)
        total_h = max(80.0, cur_y - eff_rank_gap)

    return node_boxes, {}, back_edges, round(total_w, 1), round(total_h, 1)


def layout_with_compartments(
    nodes: List[Dict[str, Any]],
    edges: List[Dict[str, Any]],
    compartments: List[Dict[str, Any]],
    measures: Dict[str, Dict[str, Any]],
    alias_map: Dict[str, str],
    direction: str,
    rank_gap: float,
    node_gap: float,
    typo_scale: float = 1.0,
) -> Tuple[Dict[str, Dict[str, float]], Dict[str, Dict[str, float]], Set[str], float, float]:
    """Layout compartments (supporting nested parent_id sub-compartments!) cleanly without overlaps."""
    _, back_edges = assign_ranks(nodes, edges, alias_map)
    comp_pad_x = 20.0
    comp_pad_y = 18.0
    header_h = round(36.0 * max(1.0, typo_scale * 0.9), 1)
    comp_gap = max(36.0, rank_gap * 0.72)

    comp_by_id = {c["id"]: c for c in compartments}
    children_of: Dict[Optional[str], List[Dict[str, Any]]] = defaultdict(list)
    for c in compartments:
        pid = c.get("parent_id")
        children_of[pid if pid in comp_by_id else None].append(c)
    for k in children_of:
        children_of[k].sort(key=lambda c: (int(c.get("order", 0)), c["id"]))

    def layout_comp_tree(cid: str) -> Tuple[Dict[str, Dict[str, float]], Dict[str, Dict[str, float]], float, float]:
        c = comp_by_id[cid]
        direct_nodes = [n for n in nodes if n.get("compartment_id") == cid]
        child_comps = children_of.get(cid, [])

        blocks: List[Tuple[str, Dict[str, Dict[str, float]], Dict[str, Dict[str, float]], float, float]] = []
        if direct_nodes:
            d_ids = {n["id"] for n in direct_nodes}
            d_edges = [e for e in edges if e["source"] in d_ids and e["target"] in d_ids]
            d_lbl_w = max([estimate_text_width(str(e.get("label", "") or ""), 10.5 * typo_scale) + 28.0 for e in d_edges if e.get("label")] + [0.0])
            eff_gap = max(62.0, rank_gap * 0.9, min(124.0, d_lbl_w))
            dn_boxes, _, _, dw, dh = layout_subgraph(
                direct_nodes, d_edges, [], measures, alias_map, "hierarchical", direction, eff_gap, max(node_gap, 28.0), typo_scale
            )
            blocks.append(("direct", dn_boxes, {}, dw, dh))

        for cc in child_comps:
            cn_boxes, cc_boxes, cw, ch = layout_comp_tree(cc["id"])
            if cn_boxes or cc_boxes:
                blocks.append((cc["id"], cn_boxes, cc_boxes, cw, ch))

        if not blocks:
            return {}, {}, 0.0, 0.0

        # Arrange sub-blocks sequentially inside this compartment
        sub_nodes: Dict[str, Dict[str, float]] = {}
        sub_comps: Dict[str, Dict[str, float]] = {}
        inner_gap = 24.0
        if direction == "LR":
            max_bh = max(b[4] for b in blocks)
            cx = 0.0
            for _, nb, cb, bw, bh in blocks:
                oy = (max_bh - bh) / 2.0
                for nid, b in nb.items():
                    sub_nodes[nid] = {**b, "x": round(cx + b["x"], 1), "y": round(oy + b["y"], 1)}
                for scid, sb in cb.items():
                    sub_comps[scid] = {**sb, "x": round(cx + sb["x"], 1), "y": round(oy + sb["y"], 1)}
                cx += bw + inner_gap
            inner_w = max(100.0, cx - inner_gap)
            inner_h = max_bh
        else:
            max_bw = max(b[3] for b in blocks)
            cy = 0.0
            for _, nb, cb, bw, bh in blocks:
                ox = (max_bw - bw) / 2.0
                for nid, b in nb.items():
                    sub_nodes[nid] = {**b, "x": round(ox + b["x"], 1), "y": round(cy + b["y"], 1)}
                for scid, sb in cb.items():
                    sub_comps[scid] = {**sb, "x": round(ox + sb["x"], 1), "y": round(cy + sb["y"], 1)}
                cy += bh + inner_gap
            inner_w = max_bw
            inner_h = max(80.0, cy - inner_gap)

        title_w = estimate_text_width(str(c.get("label", "")), 11.5 * typo_scale, bold=True) + 32.0
        box_w = max(inner_w + 2 * comp_pad_x, title_w)
        box_h = inner_h + header_h + comp_pad_y * 2
        x_shift = max(comp_pad_x, (box_w - inner_w) / 2.0)
        y_shift = header_h + comp_pad_y

        shifted_nodes = {nid: {**b, "x": round(b["x"] + x_shift, 1), "y": round(b["y"] + y_shift, 1)} for nid, b in sub_nodes.items()}
        shifted_comps = {scid: {**sb, "x": round(sb["x"] + x_shift, 1), "y": round(sb["y"] + y_shift, 1)} for scid, sb in sub_comps.items()}
        shifted_comps[cid] = {"x": 0.0, "y": 0.0, "w": round(box_w, 1), "h": round(box_h, 1), "header_h": header_h}
        return shifted_nodes, shifted_comps, round(box_w, 1), round(box_h, 1)

    top_blocks: List[Tuple[str, Dict[str, Dict[str, float]], Dict[str, Dict[str, float]], float, float]] = []
    for tc in children_of.get(None, []):
        nb, cb, bw, bh = layout_comp_tree(tc["id"])
        if nb or cb:
            top_blocks.append((tc["id"], nb, cb, bw, bh))

    ungrouped = [n for n in nodes if not n.get("compartment_id") or n.get("compartment_id") not in comp_by_id]
    if ungrouped:
        u_ids = {n["id"] for n in ungrouped}
        u_edges = [e for e in edges if e["source"] in u_ids and e["target"] in u_ids]
        unb, _, _, uw, uh = layout_subgraph(ungrouped, u_edges, [], measures, alias_map, "hierarchical", direction, rank_gap, node_gap, typo_scale)
        top_blocks.append(("__ungrouped__", unb, {}, round(uw + 12.0, 1), round(uh + 12.0, 1)))

    node_boxes: Dict[str, Dict[str, float]] = {}
    comp_boxes: Dict[str, Dict[str, float]] = {}

    if direction == "LR":
        max_h = max((b[4] for b in top_blocks), default=160.0)
        cur_x = 0.0
        for band_idx, (tid, nb, cb, bw, bh) in enumerate(top_blocks):
            y_off = 0.0 if tid != "__ungrouped__" else (max_h - bh) / 2.0
            # Equalize top-level compartment height cleanly for publication alignment
            if tid != "__ungrouped__" and tid in cb:
                extra_v = max(0.0, max_h - bh)
                cb[tid]["h"] = round(max_h, 1)
                inner_v_shift = extra_v / 2.0
            else:
                inner_v_shift = 0.0
            for nid, b in nb.items():
                node_boxes[nid] = {**b, "x": round(cur_x + b["x"], 1), "y": round(y_off + inner_v_shift + b["y"], 1), "rank": band_idx * 10 + int(b.get("rank", 0))}
            for cid, cbox in cb.items():
                vy = y_off if cid == tid else (y_off + inner_v_shift + cbox["y"])
                comp_boxes[cid] = {**cbox, "x": round(cur_x + cbox["x"], 1), "y": round(vy, 1)}
            cur_x += bw + comp_gap
        total_w = max(160.0, cur_x - comp_gap)
        total_h = max(120.0, max_h)
    else:
        max_w = max((b[3] for b in top_blocks), default=240.0)
        cur_y = 0.0
        for band_idx, (tid, nb, cb, bw, bh) in enumerate(top_blocks):
            if tid != "__ungrouped__" and tid in cb:
                extra_h = max(0.0, max_w - bw)
                cb[tid]["w"] = round(max_w, 1)
                inner_h_shift = extra_h / 2.0
            else:
                inner_h_shift = (max_w - bw) / 2.0
            for nid, b in nb.items():
                node_boxes[nid] = {**b, "x": round(inner_h_shift + b["x"], 1), "y": round(cur_y + b["y"], 1), "rank": band_idx * 10 + int(b.get("rank", 0))}
            for cid, cbox in cb.items():
                vx = 0.0 if cid == tid else (inner_h_shift + cbox["x"])
                comp_boxes[cid] = {**cbox, "x": round(vx, 1), "y": round(cur_y + cbox["y"], 1)}
            cur_y += bh + comp_gap
        total_w = max(200.0, max_w)
        total_h = max(120.0, cur_y - comp_gap)

    final_back_edges: Set[str] = set(back_edges)
    for e in edges:
        u, v = e["source"], e["target"]
        if u not in node_boxes or v not in node_boxes:
            continue
        bu, bv = node_boxes[u], node_boxes[v]
        if direction == "LR" and (bv["x"] + bv["w"] / 2.0) < (bu["x"] + bu["w"] / 2.0) - 20.0:
            final_back_edges.add(e["id"])
        elif direction == "TB" and (bv["y"] + bv["h"] / 2.0) < (bu["y"] + bu["h"] / 2.0) - 20.0:
            final_back_edges.add(e["id"])

    return node_boxes, comp_boxes, final_back_edges, round(total_w, 1), round(total_h, 1)


def segment_intersects_box(x1: float, y1: float, x2: float, y2: float, box: Dict[str, float], pad: float = 4.0) -> bool:
    bx1, by1 = box["x"] - pad, box["y"] - pad
    bx2, by2 = box["x"] + box["w"] + pad, box["y"] + box["h"] + pad
    if max(x1, x2) < bx1 or min(x1, x2) > bx2 or max(y1, y2) < by1 or min(y1, y2) > by2:
        return False
    for i in range(1, 12):
        t = i / 12.0
        if bx1 <= x1 + (x2 - x1) * t <= bx2 and by1 <= y1 + (y2 - y1) * t <= by2:
            return True
    return False


def rects_overlap(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float], pad: float = 2.0) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return not (ax + aw + pad <= bx or bx + bw + pad <= ax or ay + ah + pad <= by or by + bh + pad <= ay)


def route_edges(
    edges: List[Dict[str, Any]],
    node_boxes: Dict[str, Dict[str, float]],
    back_edges: Set[str],
    alias_map: Dict[str, str],
    direction: str,
    graph_bounds: Tuple[float, float, float, float],
    panel_directions: Optional[Dict[str, str]] = None,
    panel_boxes: Optional[Dict[str, Dict[str, float]]] = None,
    typo_scale: float = 1.0,
    extra_label_obstacles: Optional[List[Tuple[float, float, float, float]]] = None,
) -> Tuple[List[Dict[str, Any]], float, float]:
    gx0, gy0, gx1, gy1 = graph_bounds
    p_dirs = panel_directions or {}
    p_boxes = panel_boxes or {}
    top_bypass_idx = 0
    bot_bypass_idx = 0
    left_bypass_idx = 0
    right_bypass_idx = 0

    # Detect parallel edges sharing the same unordered node pair so we bow them apart cleanly
    pair_counts: Dict[Tuple[str, str], int] = defaultdict(int)
    pair_seen: Dict[Tuple[str, str], int] = defaultdict(int)
    for e in edges:
        key = tuple(sorted((str(e["source"]), str(e["target"]))))
        pair_counts[key] += 1

    plans: List[Dict[str, Any]] = []
    out_ports: Dict[Tuple[str, str], List[Tuple[float, int]]] = defaultdict(list)
    in_ports: Dict[Tuple[str, str], List[Tuple[float, int]]] = defaultdict(list)

    for idx, e in enumerate(edges):
        u, v = e["source"], e["target"]
        if u not in node_boxes or v not in node_boxes:
            continue
        bu, bv = node_boxes[u], node_boxes[v]
        pid_u, pid_v = bu.get("panel_id"), bv.get("panel_id")
        edge_panel = pid_u if (pid_u and pid_u == pid_v) else None
        eff_dir = p_dirs.get(edge_panel, direction) if edge_panel else direction
        crel = alias_map.get(str(e.get("relation", "")).lower(), "sequence")
        route_pref = str(e.get("route", "auto")).lower()

        ucx, ucy = bu["x"] + bu["w"] / 2.0, bu["y"] + bu["h"] / 2.0
        vcx, vcy = bv["x"] + bv["w"] / 2.0, bv["y"] + bv["h"] / 2.0

        is_back = e["id"] in back_edges or is_feedback_edge(e, crel)
        hits_obstacle = False
        if not is_back:
            for other_id, ob in node_boxes.items():
                if other_id in (u, v):
                    continue
                if segment_intersects_box(ucx, ucy, vcx, vcy, ob, pad=6.0):
                    hits_obstacle = True
                    break

        same_rank = abs(ucx - vcx) < max(bu["w"], bv["w"]) * 0.55 if eff_dir == "LR" else abs(ucy - vcy) < max(bu["h"], bv["h"]) * 0.55

        kind = "forward"
        if route_pref == "bypass_top":
            kind = "bypass_top"
        elif route_pref == "bypass_bottom":
            kind = "bypass_bottom"
        elif is_back:
            kind = ("bypass_top" if right_bypass_idx <= left_bypass_idx else "bypass_bottom") if eff_dir == "TB" else ("bypass_bottom" if bot_bypass_idx <= top_bypass_idx else "bypass_top")
        elif hits_obstacle:
            kind = "bypass_top" if top_bypass_idx <= bot_bypass_idx else "bypass_bottom"
        elif same_rank:
            kind = "same_rank"

        if kind == "bypass_top":
            src_side = tgt_side = "top" if eff_dir == "LR" else "right"
            lane = top_bypass_idx if eff_dir == "LR" else right_bypass_idx
            if eff_dir == "LR":
                top_bypass_idx += 1
            else:
                right_bypass_idx += 1
        elif kind == "bypass_bottom":
            src_side = tgt_side = "bottom" if eff_dir == "LR" else "left"
            lane = bot_bypass_idx if eff_dir == "LR" else left_bypass_idx
            if eff_dir == "LR":
                bot_bypass_idx += 1
            else:
                left_bypass_idx += 1
        elif kind == "same_rank":
            if eff_dir == "LR":
                src_side, tgt_side = ("bottom", "top") if vcy > ucy else ("top", "bottom")
            else:
                src_side, tgt_side = ("right", "left") if vcx > ucx else ("left", "right")
            lane = 0
        else:
            src_side, tgt_side = ("right", "left") if eff_dir == "LR" else ("bottom", "top")
            lane = 0

        pkey = tuple(sorted((str(u), str(v))))
        p_idx_here = pair_seen[pkey]
        pair_seen[pkey] += 1
        parallel_offset = 0.0
        if pair_counts[pkey] > 1 and kind in ("forward", "same_rank"):
            parallel_offset = (p_idx_here - (pair_counts[pkey] - 1) / 2.0) * 24.0

        sort_val_out = vcy if src_side in ("left", "right") else vcx
        sort_val_in = ucy if tgt_side in ("left", "right") else ucx
        out_ports[(u, src_side)].append((sort_val_out, idx))
        in_ports[(v, tgt_side)].append((sort_val_in, idx))

        plans.append(
            {
                "idx": idx,
                "edge": e,
                "canonical_rel": crel,
                "kind": kind,
                "eff_dir": eff_dir,
                "edge_panel": edge_panel,
                "src_side": src_side,
                "tgt_side": tgt_side,
                "lane": lane,
                "parallel_offset": parallel_offset,
            }
        )

    out_slot: Dict[Tuple[str, str, int], Tuple[int, int]] = {}
    for (nid, side), lst in out_ports.items():
        lst.sort(key=lambda t: (t[0], t[1]))
        for rank_i, (_, edge_idx) in enumerate(lst):
            out_slot[(nid, side, edge_idx)] = (rank_i, len(lst))

    in_slot: Dict[Tuple[str, str, int], Tuple[int, int]] = {}
    for (nid, side), lst in in_ports.items():
        lst.sort(key=lambda t: (t[0], t[1]))
        for rank_i, (_, edge_idx) in enumerate(lst):
            in_slot[(nid, side, edge_idx)] = (rank_i, len(lst))

    def port_xy(nid: str, side: str, slot_i: int, total: int, inset: float = 0.0) -> Tuple[float, float]:
        b = node_boxes[nid]
        frac = 0.2 + 0.6 * ((slot_i + 1.0) / (total + 1.0)) if total > 1 else 0.5
        if side == "right":
            return (b["x"] + b["w"] + inset, b["y"] + b["h"] * frac)
        if side == "left":
            return (b["x"] - inset, b["y"] + b["h"] * frac)
        if side == "bottom":
            return (b["x"] + b["w"] * frac, b["y"] + b["h"] + inset)
        return (b["x"] + b["w"] * frac, b["y"] - inset)

    placed_label_rects: List[Tuple[float, float, float, float]] = []
    node_rects = [(b["x"], b["y"], b["w"], b["h"]) for b in node_boxes.values()]
    obstacle_rects = node_rects + list(extra_label_obstacles or [])
    routed: List[Dict[str, Any]] = []

    extra_top = top_bypass_idx * 28.0 + (22.0 if top_bypass_idx else 0.0)
    extra_bot = bot_bypass_idx * 28.0 + (22.0 if bot_bypass_idx else 0.0)

    for p in plans:
        e = p["edge"]
        idx = p["idx"]
        u, v = e["source"], e["target"]
        si, st = out_slot[(u, p["src_side"], idx)]
        ti, tt = in_slot[(v, p["tgt_side"], idx)]
        x1, y1 = port_xy(u, p["src_side"], si, st, inset=1.0)
        x2, y2 = port_xy(v, p["tgt_side"], ti, tt, inset=3.5)

        kind = p["kind"]
        lane = p["lane"]
        eff_dir = p["eff_dir"]
        poff = p["parallel_offset"]
        edge_panel = p["edge_panel"]
        if edge_panel and edge_panel in p_boxes:
            pb = p_boxes[edge_panel]
            lx0, ly0, lx1, ly1 = pb["x"], pb["y"], pb["x"] + pb["w"], pb["y"] + pb["h"]
        else:
            lx0, ly0, lx1, ly1 = gx0, gy0, gx1, gy1

        if kind == "forward":
            if eff_dir == "LR":
                dx = max(24.0, abs(x2 - x1) * 0.45)
                d = f"M {x1:.1f} {y1:.1f} C {x1 + dx:.1f} {y1 + poff:.1f}, {x2 - dx:.1f} {y2 + poff:.1f}, {x2:.1f} {y2:.1f}"
                mx = 0.5 * (x1 + x2)
                my = 0.5 * (y1 + y2) + 0.75 * poff
                label_anchor = (mx, my - 10.0 if (abs(y1 - y2) < 10 and poff == 0) else my)
            else:
                dy = max(22.0, abs(y2 - y1) * 0.45)
                d = f"M {x1:.1f} {y1:.1f} C {x1 + poff:.1f} {y1 + dy:.1f}, {x2 + poff:.1f} {y2 - dy:.1f}, {x2:.1f} {y2:.1f}"
                mx = 0.5 * (x1 + x2) + 0.75 * poff
                my = 0.5 * (y1 + y2)
                label_anchor = (mx + 14.0 if (abs(x1 - x2) < 10 and poff == 0) else mx, my)
        elif kind == "same_rank":
            if poff != 0:
                mx, my = (x1 + x2) / 2.0 + poff, (y1 + y2) / 2.0
                d = f"M {x1:.1f} {y1:.1f} Q {mx:.1f} {my:.1f}, {x2:.1f} {y2:.1f}"
                label_anchor = (mx, my)
            else:
                d = f"M {x1:.1f} {y1:.1f} L {x2:.1f} {y2:.1f}"
                label_anchor = ((x1 + x2) / 2.0 + (18.0 if eff_dir == "LR" else 0.0), (y1 + y2) / 2.0 - (0.0 if eff_dir == "LR" else 10.0))
        elif kind in ("bypass_top", "bypass_bottom") and eff_dir == "LR":
            gutter_y = (ly0 - 24.0 - lane * 28.0) if kind == "bypass_top" else (ly1 + 24.0 + lane * 28.0)
            r = 8.0
            sx = 1.0 if x2 >= x1 else -1.0
            sy = -1.0 if kind == "bypass_top" else 1.0
            if abs(x2 - x1) < 2 * r:
                d = f"M {x1:.1f} {y1:.1f} L {x1:.1f} {gutter_y:.1f} L {x2:.1f} {gutter_y:.1f} L {x2:.1f} {y2:.1f}"
            else:
                d = (
                    f"M {x1:.1f} {y1:.1f} L {x1:.1f} {gutter_y - sy * r:.1f} "
                    f"Q {x1:.1f} {gutter_y:.1f}, {x1 + sx * r:.1f} {gutter_y:.1f} "
                    f"L {x2 - sx * r:.1f} {gutter_y:.1f} "
                    f"Q {x2:.1f} {gutter_y:.1f}, {x2:.1f} {gutter_y - sy * r:.1f} L {x2:.1f} {y2:.1f}"
                )
            label_anchor = ((x1 + x2) / 2.0, gutter_y)
        else:
            gutter_x = (lx1 + 26.0 + lane * 30.0) if kind == "bypass_top" else (lx0 - 26.0 - lane * 30.0)
            r = 8.0
            sx = 1.0 if kind == "bypass_top" else -1.0
            sy = 1.0 if y2 >= y1 else -1.0
            if abs(y2 - y1) < 2 * r:
                d = f"M {x1:.1f} {y1:.1f} L {gutter_x:.1f} {y1:.1f} L {gutter_x:.1f} {y2:.1f} L {x2:.1f} {y2:.1f}"
            else:
                d = (
                    f"M {x1:.1f} {y1:.1f} L {gutter_x - sx * r:.1f} {y1:.1f} "
                    f"Q {gutter_x:.1f} {y1:.1f}, {gutter_x:.1f} {y1 + sy * r:.1f} "
                    f"L {gutter_x:.1f} {y2 - sy * r:.1f} "
                    f"Q {gutter_x:.1f} {y2:.1f}, {gutter_x - sx * r:.1f} {y2:.1f} L {x2:.1f} {y2:.1f}"
                )
            label_anchor = (gutter_x, (y1 + y2) / 2.0)

        label_text = str(e.get("label", "") or "").strip()
        label_box = None
        if label_text:
            lfs = round(10.6 * typo_scale, 1)
            lw = estimate_text_width(label_text, lfs, bold=False) + 14.0
            lh = round(18.5 * max(1.0, typo_scale * 0.92), 1)
            cx, cy = label_anchor
            ep_clear = max(node_boxes[u]["h"], node_boxes[v]["h"]) / 2.0 + lh / 2.0 + 7.0
            candidates = [
                (cx, cy),
                (cx, cy - 18),
                (cx, cy + 18),
                (cx, cy - 34),
                (cx, cy + 34),
                (cx, cy - ep_clear),
                (cx, cy + ep_clear),
                (cx, cy - ep_clear - 22),
                (cx, cy + ep_clear + 22),
                (cx + 20, cy - ep_clear),
                (cx - 20, cy + ep_clear),
                (cx, cy - ep_clear - 44),
                (cx, cy + ep_clear + 44),
            ]
            chosen = None
            for cand_x, cand_y in candidates:
                rect = (cand_x - lw / 2.0, cand_y - lh / 2.0, lw, lh)
                if not any(rects_overlap(rect, nr, pad=4.0) for nr in obstacle_rects) and not any(rects_overlap(rect, lr, pad=3.0) for lr in placed_label_rects):
                    chosen = (cand_x, cand_y)
                    break
            if chosen is None:
                chosen = candidates[0]
                for cand_x, cand_y in candidates:
                    rect = (cand_x - lw / 2.0, cand_y - lh / 2.0, lw, lh)
                    if not any(rects_overlap(rect, nr, pad=4.0) for nr in node_rects) and not any(rects_overlap(rect, lr, pad=3.0) for lr in placed_label_rects):
                        chosen = (cand_x, cand_y)
                        break
            fx, fy = chosen
            lrect = (round(fx - lw / 2.0, 1), round(fy - lh / 2.0, 1), round(lw, 1), round(lh, 1))
            placed_label_rects.append(lrect)
            label_box = {"x": lrect[0], "y": lrect[1], "w": lrect[2], "h": lrect[3], "cx": round(fx, 1), "cy": round(fy, 1), "text": label_text, "font_size": lfs}

        routed.append({"edge": e, "canonical_rel": p["canonical_rel"], "path_d": d, "kind": kind, "start": [round(x1, 1), round(y1, 1)], "end": [round(x2, 1), round(y2, 1)], "label_box": label_box})

    return routed, extra_top, extra_bot


def render_marker_def(marker_type: str, color: str) -> Tuple[str, str]:
    mid = f"mk-{marker_type}-{color_slug(color)}"
    if marker_type == "arrow_filled":
        svg = f'    <marker id="{mid}" viewBox="0 0 10 10" refX="8.8" refY="5" markerWidth="7" markerHeight="7" orient="auto" markerUnits="strokeWidth">\n      <path d="M 0 1.2 L 9.2 5 L 0 8.8 z" fill="{color}" />\n    </marker>'
    elif marker_type == "arrow_filled_start":
        svg = f'    <marker id="{mid}" viewBox="0 0 10 10" refX="1.2" refY="5" markerWidth="7" markerHeight="7" orient="auto" markerUnits="strokeWidth">\n      <path d="M 10 1.2 L 0.8 5 L 10 8.8 z" fill="{color}" />\n    </marker>'
    elif marker_type == "arrow_open":
        svg = f'    <marker id="{mid}" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7.5" markerHeight="7.5" orient="auto" markerUnits="strokeWidth">\n      <path d="M 1 1.5 L 8.5 5 L 1 8.5" fill="none" stroke="{color}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" />\n    </marker>'
    elif marker_type == "tee_bar":
        svg = f'    <marker id="{mid}" viewBox="0 0 10 12" refX="7.5" refY="6" markerWidth="7.5" markerHeight="9" orient="auto" markerUnits="strokeWidth">\n      <line x1="7.5" y1="1" x2="7.5" y2="11" stroke="{color}" stroke-width="2.5" stroke-linecap="square" />\n    </marker>'
    elif marker_type == "diamond_filled":
        svg = f'    <marker id="{mid}" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7" orient="auto" markerUnits="strokeWidth">\n      <path d="M 1 5 L 5 1.5 L 9 5 L 5 8.5 z" fill="{color}" />\n    </marker>'
    elif marker_type == "circle_filled":
        svg = f'    <marker id="{mid}" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="5.5" markerHeight="5.5" orient="auto" markerUnits="strokeWidth">\n      <circle cx="5" cy="5" r="3.4" fill="{color}" />\n    </marker>'
    else:
        return "", ""
    return mid, svg


def render_node_shape(shape: str, x: float, y: float, w: float, h: float, rx: float, fill: str, stroke: str, sw: float, dasharray: Optional[str]) -> List[str]:
    da = f' stroke-dasharray="{dasharray}"' if dasharray else ""
    flt = ' filter="url(#card-shadow)"'
    if shape == "pill":
        r = round(min(rx, h / 2.0), 1)
        return [f'      <rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{r:.1f}" ry="{r:.1f}" fill="{fill}" stroke="{stroke}" stroke-width="{sw:.2f}"{da}{flt} />']
    if shape == "double_rect":
        r = round(rx, 1)
        r2 = max(2.0, r - 2.5)
        return [
            f'      <rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{r:.1f}" ry="{r:.1f}" fill="{fill}" stroke="{stroke}" stroke-width="{sw:.2f}"{da}{flt} />',
            f'      <rect x="{x + 3.8:.1f}" y="{y + 3.8:.1f}" width="{w - 7.6:.1f}" height="{h - 7.6:.1f}" rx="{r2:.1f}" ry="{r2:.1f}" fill="none" stroke="{stroke}" stroke-width="{max(1.0, sw * 0.65):.2f}" opacity="0.65" />',
        ]
    if shape == "diamond":
        mx, my = x + w / 2.0, y + h / 2.0
        pts = f"{mx:.1f},{y:.1f} {x + w:.1f},{my:.1f} {mx:.1f},{y + h:.1f} {x:.1f},{my:.1f}"
        return [f'      <polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="{sw:.2f}"{da}{flt} />']
    if shape == "hexagon":
        dx = min(18.0, w * 0.16)
        my = y + h / 2.0
        pts = f"{x + dx:.1f},{y:.1f} {x + w - dx:.1f},{y:.1f} {x + w:.1f},{my:.1f} {x + w - dx:.1f},{y + h:.1f} {x + dx:.1f},{y + h:.1f} {x:.1f},{my:.1f}"
        return [f'      <polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="{sw:.2f}"{da}{flt} />']
    if shape == "parallelogram":
        skew = min(14.0, w * 0.12)
        pts = f"{x + skew:.1f},{y:.1f} {x + w:.1f},{y:.1f} {x + w - skew:.1f},{y + h:.1f} {x:.1f},{y + h:.1f}"
        return [f'      <polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="{sw:.2f}"{da}{flt} />']
    if shape == "rect":
        return [f'      <rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="3" ry="3" fill="{fill}" stroke="{stroke}" stroke-width="{sw:.2f}"{da}{flt} />']
    return [f'      <rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx:.1f}" ry="{rx:.1f}" fill="{fill}" stroke="{stroke}" stroke-width="{sw:.2f}"{da}{flt} />']


def provenance_attrs(source_ref: Optional[Dict[str, Any]]) -> str:
    if not isinstance(source_ref, dict):
        return ""
    attrs = []
    if source_ref.get("file"):
        attrs.append(f'data-source-file="{escape(str(source_ref["file"]), {chr(34): "&quot;"})}"')
    if source_ref.get("locator"):
        attrs.append(f'data-source-locator="{escape(str(source_ref["locator"]), {chr(34): "&quot;"})}"')
    if source_ref.get("evidence"):
        attrs.append(f'data-source-evidence="{escape(str(source_ref["evidence"])[:180], {chr(34): "&quot;"})}"')
    if source_ref.get("confidence"):
        attrs.append(f'data-confidence="{escape(str(source_ref["confidence"]), {chr(34): "&quot;"})}"')
    return (" " + " ".join(attrs)) if attrs else ""


def _compile_once(
    spec: Dict[str, Any],
    grammar: Dict[str, Any],
    alias_map: Dict[str, str],
    preset: Dict[str, Any],
    preset_name: str,
    font_stack: str,
    font_meta: Dict[str, Any],
    typo_scale: float,
) -> Tuple[str, Dict[str, Any], Dict[str, Any], float, float]:
    node_roles_cfg = grammar.get("node_roles", {})
    edge_rels_cfg = grammar.get("edge_relations", {})
    comp_styles_cfg = grammar.get("compartment_styles", {})

    layout_cfg = spec.get("layout") or {}
    mode = str(layout_cfg.get("mode", "hierarchical"))
    direction = str(layout_cfg.get("direction", "LR")).upper()
    if direction not in ("LR", "TB"):
        direction = "LR"
    min_nw = float(layout_cfg.get("min_node_width", 104.0))
    max_nw = float(layout_cfg.get("max_node_width", 216.0))
    rank_gap = float(layout_cfg.get("rank_gap", 64.0))
    node_gap = float(layout_cfg.get("node_gap", 26.0))
    margin = float(layout_cfg.get("margin", 32.0))
    show_legend = bool(layout_cfg.get("show_legend", True))
    show_footer = bool(layout_cfg.get("show_provenance_footer", True))

    stroke_scale = max(1.0, typo_scale * 1.05)
    min_stroke_px = round(1.25 * stroke_scale, 2)
    title_fs = round(16.0 * max(1.0, typo_scale * 0.95), 1)
    subtitle_fs = round(11.2 * typo_scale, 1)
    comp_fs = round(11.6 * typo_scale, 1)
    legend_fs = round(10.6 * typo_scale, 1)
    footer_fs = round(10.6 * typo_scale, 1)
    badge_fs = round(10.6 * typo_scale, 1)

    nodes = spec.get("nodes", [])
    edges = spec.get("edges", [])
    compartments = spec.get("compartments", [])
    panels = spec.get("panels", [])
    annotations = spec.get("annotations", [])

    measures: Dict[str, Dict[str, Any]] = {}
    for n in nodes:
        rcfg = node_roles_cfg.get(n.get("role", "entity"), node_roles_cfg["entity"])
        measures[n["id"]] = measure_node(n, rcfg, min_nw, max_nw, typo_scale=typo_scale)

    all_node_boxes: Dict[str, Dict[str, float]] = {}
    all_comp_boxes: Dict[str, Dict[str, float]] = {}
    panel_boxes: Dict[str, Dict[str, float]] = {}
    all_back_edges: Set[str] = set()
    panel_directions: Dict[str, str] = {}

    title_h = round((44.0 if not spec.get("subtitle") else 64.0) * max(1.0, typo_scale * 0.92), 1)

    if panels:
        panel_gap = 36.0
        panel_pad = 22.0
        panel_header_h = round(34.0 * max(1.0, typo_scale * 0.92), 1)
        panel_sublayouts: Dict[str, Tuple[Dict[str, Dict[str, float]], Dict[str, Dict[str, float]], float, float, str]] = {}
        for p in panels:
            pid = p["id"]
            pdir = str(p.get("direction", direction)).upper()
            panel_directions[pid] = pdir
            p_nodes = [n for n in nodes if n.get("panel_id") == pid]
            p_nids = {n["id"] for n in p_nodes}
            p_edges = [e for e in edges if e["source"] in p_nids and e["target"] in p_nids]
            p_comps = [c for c in compartments if c.get("panel_id") == pid]
            nbs, cbs, bks, pw, ph = layout_subgraph(p_nodes, p_edges, p_comps, measures, alias_map, mode, pdir, rank_gap, node_gap, typo_scale)
            all_back_edges |= bks
            title_min_w = estimate_text_width(f"{p.get('label', '')}  {p.get('title', '')}", 13.0 * typo_scale, bold=True) + 34.0
            panel_sublayouts[pid] = (nbs, cbs, max(pw + 2 * panel_pad, title_min_w), ph + panel_header_h + 2 * panel_pad, pdir)

        rows_map: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
        for idx, p in enumerate(panels):
            rows_map[int(p.get("row", idx))].append(p)
        for r in rows_map:
            rows_map[r].sort(key=lambda x: int(x.get("col", 0)))

        cur_y = margin + title_h + 18.0
        max_total_x = 0.0
        for r in sorted(rows_map.keys()):
            row_panels = rows_map[r]
            row_h = max(panel_sublayouts[p["id"]][3] for p in row_panels)
            cur_x = margin
            for p in row_panels:
                pid = p["id"]
                nbs, cbs, pw, ph, _ = panel_sublayouts[pid]
                panel_boxes[pid] = {"x": round(cur_x, 1), "y": round(cur_y, 1), "w": round(pw, 1), "h": round(row_h, 1)}
                ox, oy = cur_x + panel_pad, cur_y + panel_header_h + panel_pad
                for nid, b in nbs.items():
                    all_node_boxes[nid] = {**b, "x": round(ox + b["x"], 1), "y": round(oy + b["y"], 1), "panel_id": pid}
                for cid, cb in cbs.items():
                    all_comp_boxes[cid] = {**cb, "x": round(ox + cb["x"], 1), "y": round(oy + cb["y"], 1)}
                cur_x += pw + panel_gap
            max_total_x = max(max_total_x, cur_x - panel_gap)
            cur_y += row_h + panel_gap
        content_x0, content_y0, content_x1, content_y1 = margin, margin + title_h + 18.0, max_total_x, cur_y - panel_gap
    else:
        nbs, cbs, bks, gw, gh = layout_subgraph(nodes, edges, compartments, measures, alias_map, mode, direction, rank_gap, node_gap, typo_scale)
        all_back_edges |= bks
        ox, oy = margin + 12.0, margin + title_h + 24.0
        for nid, b in nbs.items():
            all_node_boxes[nid] = {**b, "x": round(ox + b["x"], 1), "y": round(oy + b["y"], 1)}
        for cid, cb in cbs.items():
            all_comp_boxes[cid] = {**cb, "x": round(ox + cb["x"], 1), "y": round(oy + cb["y"], 1)}
        content_x0, content_y0, content_x1, content_y1 = ox, oy, ox + gw, oy + gh

    comp_header_obs = [(cb["x"], cb["y"], cb["w"], cb.get("header_h", 36.0)) for cb in all_comp_boxes.values()]
    routed_edges, extra_top, extra_bot = route_edges(
        edges, all_node_boxes, all_back_edges, alias_map, direction, (content_x0, content_y0, content_x1, content_y1),
        panel_directions=panel_directions, panel_boxes=panel_boxes, typo_scale=typo_scale,
        extra_label_obstacles=comp_header_obs,
    )
    if extra_top > 10.0:
        for b in all_node_boxes.values():
            b["y"] = round(b["y"] + extra_top, 1)
        for cb in all_comp_boxes.values():
            cb["y"] = round(cb["y"] + extra_top, 1)
        for pb in panel_boxes.values():
            pb["y"] = round(pb["y"] + extra_top, 1)
        content_y0 += extra_top
        content_y1 += extra_top
        comp_header_obs = [(cb["x"], cb["y"], cb["w"], cb.get("header_h", 36.0)) for cb in all_comp_boxes.values()]
        routed_edges, _, extra_bot = route_edges(
            edges, all_node_boxes, all_back_edges, alias_map, direction, (content_x0, content_y0, content_x1, content_y1),
            panel_directions=panel_directions, panel_boxes=panel_boxes, typo_scale=typo_scale,
            extra_label_obstacles=comp_header_obs,
        )

    all_x2 = [b["x"] + b["w"] for b in list(all_node_boxes.values()) + list(all_comp_boxes.values()) + list(panel_boxes.values())]
    for re_item in routed_edges:
        if re_item["label_box"]:
            all_x2.append(re_item["label_box"]["x"] + re_item["label_box"]["w"])
    title_w = max(estimate_text_width(str(spec.get("title", "")), title_fs, bold=True), estimate_text_width(str(spec.get("subtitle", "") or ""), subtitle_fs))
    canvas_w = round(max(float(layout_cfg.get("width_px", 0.0)), (max(all_x2) if all_x2 else 400.0) + margin + 18.0, title_w + 2 * margin + 24.0, 660.0), 1)

    ann_boxes: List[Dict[str, Any]] = []
    for ann in annotations:
        txt = str(ann.get("text", "")).strip()
        if not txt:
            continue
        afs = round(10.2 * typo_scale, 1)
        aw = estimate_text_width(txt, afs) + 14.0
        ah = round(20.0 * max(1.0, typo_scale * 0.92), 1)
        anchor_id = ann.get("anchor_node_id")
        if anchor_id and anchor_id in all_node_boxes:
            ab = all_node_boxes[anchor_id]
            pos = ann.get("position", "top")
            if pos == "bottom":
                ax, ay = ab["x"] + ab["w"] / 2.0 - aw / 2.0, ab["y"] + ab["h"] + 7.0
            elif pos == "right":
                ax, ay = ab["x"] + ab["w"] + 8.0, ab["y"] + ab["h"] / 2.0 - ah / 2.0
            elif pos == "left":
                ax, ay = ab["x"] - aw - 8.0, ab["y"] + ab["h"] / 2.0 - ah / 2.0
            else:
                ax, ay = ab["x"] + ab["w"] / 2.0 - aw / 2.0, ab["y"] - ah - 7.0
            ax = max(margin, min(canvas_w - margin - aw, ax))
        else:
            ax, ay = margin, content_y1 + extra_bot + 10.0
        ann_boxes.append({"ann": ann, "x": round(ax, 1), "y": round(ay, 1), "w": round(aw, 1), "h": ah, "font_size": afs})

    all_y2 = [content_y1 + extra_bot] + [b["y"] + b["h"] for b in list(all_node_boxes.values()) + list(all_comp_boxes.values()) + list(panel_boxes.values())]
    all_y2 += [ab["y"] + ab["h"] for ab in ann_boxes]
    all_y2 += [re_item["label_box"]["y"] + re_item["label_box"]["h"] for re_item in routed_edges if re_item["label_box"]]
    diagram_bottom = max(all_y2) + 24.0

    used_roles = list(dict.fromkeys(n.get("role", "entity") for n in nodes))
    used_rels = list(dict.fromkeys(re_item["canonical_rel"] for re_item in routed_edges))

    marker_defs: Dict[str, str] = {}

    def ensure_marker(mtype: Optional[str], color: str) -> Optional[str]:
        if not mtype:
            return None
        mid, msvg = render_marker_def(mtype, color)
        if mid and mid not in marker_defs:
            marker_defs[mid] = msvg
        return mid or None

    edge_render_info: List[Dict[str, Any]] = []
    for item in routed_edges:
        e = item["edge"]
        crel = item["canonical_rel"]
        rcfg = edge_rels_cfg.get(crel, edge_rels_cfg["sequence"])
        st = e.get("style") or {}
        stroke = st.get("stroke") or rcfg["stroke"]
        sw = round(float(st.get("stroke_width", rcfg["stroke_width"])) * stroke_scale, 2)
        da = st.get("stroke_dasharray", rcfg.get("stroke_dasharray"))
        m_end = ensure_marker(st.get("marker_end", rcfg.get("marker_end")), stroke)
        m_start = ensure_marker(st.get("marker_start", rcfg.get("marker_start")), stroke)
        edge_render_info.append({**item, "stroke": stroke, "stroke_width": sw, "stroke_dasharray": da, "marker_end_id": m_end, "marker_start_id": m_start, "polarity": rcfg.get("polarity", "neutral")})

    legend_entries: List[Dict[str, Any]] = []
    if show_legend:
        for role in used_roles:
            rcfg = node_roles_cfg.get(role, node_roles_cfg["entity"])
            legend_entries.append({"kind": "role", "key": role, "label": rcfg.get("label", role), "cfg": rcfg})
        for crel in used_rels:
            ecfg = edge_rels_cfg.get(crel, edge_rels_cfg["sequence"])
            legend_entries.append({"kind": "relation", "key": crel, "label": ecfg.get("label", crel), "cfg": ecfg, "marker_end_id": ensure_marker(ecfg.get("marker_end"), ecfg["stroke"]), "marker_start_id": ensure_marker(ecfg.get("marker_start"), ecfg["stroke"])})
        for li in (spec.get("data_binding") or {}).get("legend_items", []):
            legend_entries.append({"kind": "data_category", "key": li.get("category", ""), "label": str(li.get("label", li.get("category", ""))), "color": li.get("color", "#0072B2")})

    legend_y = round(diagram_bottom, 1)
    legend_h = 0.0
    legend_items_placed: List[Dict[str, Any]] = []
    if legend_entries:
        lx_start = margin + 14.0
        lx = lx_start
        ly = legend_y + round(36.0 * max(1.0, typo_scale * 0.9), 1)
        row_h = round(26.0 * max(1.0, typo_scale * 0.95), 1)
        max_lx = canvas_w - margin - 14.0
        for le in legend_entries:
            item_w = 42.0 + estimate_text_width(le["label"], legend_fs) + 22.0
            if lx + item_w > max_lx and lx > lx_start:
                lx = lx_start
                ly += row_h
            legend_items_placed.append({**le, "x": round(lx, 1), "y": round(ly, 1), "w": round(item_w, 1)})
            lx += item_w
        legend_h = round((ly - legend_y) + 24.0 * max(1.0, typo_scale * 0.9), 1)

    footer_y = round(legend_y + legend_h + (16.0 if legend_h else 4.0), 1)
    footer_h = round(24.0 * max(1.0, typo_scale * 0.9), 1) if show_footer else 0.0
    canvas_h = round(footer_y + footer_h + margin * 0.65, 1)

    # Sort compartments so parent compartments paint BEFORE nested children
    comp_depth: Dict[str, int] = {}
    parent_map = {c["id"]: c.get("parent_id") for c in compartments}
    for c in compartments:
        d, cur, seen_d = 0, c.get("parent_id"), {c["id"]}
        while cur and cur not in seen_d:
            seen_d.add(cur)
            d += 1
            cur = parent_map.get(cur)
        comp_depth[c["id"]] = d
    ordered_comps = sorted(compartments, key=lambda c: (comp_depth.get(c["id"], 0), int(c.get("order", 0))))

    lines: List[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" version="1.1" '
            f'width="{canvas_w:.0f}" height="{canvas_h:.0f}" viewBox="0 0 {canvas_w:.1f} {canvas_h:.1f}" '
            f'font-family="{escape(font_stack, {chr(34): "&quot;"})}" '
            f'data-spec-version="{escape(str(spec.get("spec_version", "1.0")))}" '
            f'data-case-id="{escape(str(spec.get("case_id", "")))}" '
            f'data-journal-preset="{escape(preset_name)}">'
        ),
        f'  <title>{escape(str(spec.get("title", "Scientific Diagram")))}</title>',
        "  <defs>",
        '    <filter id="card-shadow" x="-6%" y="-6%" width="114%" height="118%">',
        '      <feDropShadow dx="0" dy="1.4" stdDeviation="1.8" flood-color="#0F172A" flood-opacity="0.08" />',
        "    </filter>",
        *marker_defs.values(),
        "  </defs>",
        "",
        '  <g id="layer-background">',
        f'    <rect x="0" y="0" width="{canvas_w:.1f}" height="{canvas_h:.1f}" fill="#FFFFFF" />',
        "  </g>",
        "",
        '  <g id="layer-title-header">',
        f'    <text id="figure-title" x="{margin:.1f}" y="{margin + title_fs * 1.15:.1f}" font-size="{title_fs}" font-weight="700" fill="#0F172A">{escape(str(spec.get("title", "")))}</text>',
    ]
    if spec.get("subtitle"):
        lines.append(
            f'    <text id="figure-subtitle" x="{margin:.1f}" y="{margin + title_fs * 1.15 + subtitle_fs * 1.65:.1f}" font-size="{subtitle_fs}" font-weight="400" fill="#475569">{escape(str(spec["subtitle"]))}</text>'
        )
    lines.append("  </g>")

    lines += ["", '  <g id="layer-panels">']
    for p in panels:
        pid = p["id"]
        if pid not in panel_boxes:
            continue
        pb = panel_boxes[pid]
        lines.append(f'    <g id="panel-{sanitize_id(pid)}" data-panel-id="{escape(pid)}"{provenance_attrs(p.get("source_ref"))}>')
        lines.append(f'      <rect x="{pb["x"]:.1f}" y="{pb["y"]:.1f}" width="{pb["w"]:.1f}" height="{pb["h"]:.1f}" rx="10" ry="10" fill="#FCFDFF" stroke="#CBD5E1" stroke-width="{round(1.4 * stroke_scale, 2)}" />')
        lines.append(f'      <text id="panel-label-{sanitize_id(pid)}" x="{pb["x"] + 12.0:.1f}" y="{pb["y"] + 22.0 * max(1.0, typo_scale * 0.9):.1f}" font-size="{round(15.0 * typo_scale, 1)}" font-weight="700" fill="#0F172A">{escape(str(p.get("label", "")))}</text>')
        lines.append(f'      <text id="panel-title-{sanitize_id(pid)}" x="{pb["x"] + 36.0 * max(1.0, typo_scale * 0.9):.1f}" y="{pb["y"] + 21.5 * max(1.0, typo_scale * 0.9):.1f}" font-size="{round(12.2 * typo_scale, 1)}" font-weight="600" fill="#1E293B">{escape(str(p.get("title", "")))}</text>')
        lines.append("    </g>")
    lines.append("  </g>")

    lines += ["", '  <g id="layer-compartments">']
    for c in ordered_comps:
        cid = c["id"]
        if cid not in all_comp_boxes:
            continue
        cb = all_comp_boxes[cid]
        kind = c.get("kind", "physical")
        scfg = comp_styles_cfg.get(kind, comp_styles_cfg["physical"])
        fill = c.get("fill") or scfg["fill"]
        stroke = c.get("stroke") or scfg["stroke"]
        sw = round(float(scfg.get("stroke_width", 1.5)) * stroke_scale, 2)
        da = f' stroke-dasharray="{scfg["stroke_dasharray"]}"' if scfg.get("stroke_dasharray") else ""
        hh = cb.get("header_h", 36.0)
        lines.append(f'    <g id="comp-{sanitize_id(cid)}" data-compartment-id="{escape(cid)}" data-kind="{escape(kind)}"{provenance_attrs(c.get("source_ref"))}>')
        lines.append(f'      <rect x="{cb["x"]:.1f}" y="{cb["y"]:.1f}" width="{cb["w"]:.1f}" height="{cb["h"]:.1f}" rx="11" ry="11" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{da} />')
        # Biological membrane double-bilayer & nuclear double-envelope visual accents
        if kind == "membrane":
            lines.append(f'      <rect x="{cb["x"] + 4.5:.1f}" y="{cb["y"] + 4.5:.1f}" width="{cb["w"] - 9.0:.1f}" height="{cb["h"] - 9.0:.1f}" rx="8" ry="8" fill="none" stroke="{stroke}" stroke-width="{max(min_stroke_px, round(1.2 * stroke_scale, 2))}" opacity="0.55" />')
        elif kind == "nucleus":
            lines.append(f'      <rect x="{cb["x"] + 4.5:.1f}" y="{cb["y"] + 4.5:.1f}" width="{cb["w"] - 9.0:.1f}" height="{cb["h"] - 9.0:.1f}" rx="8" ry="8" fill="none" stroke="{stroke}" stroke-width="{max(min_stroke_px, round(1.2 * stroke_scale, 2))}" stroke-dasharray="6,4" opacity="0.5" />')
        lines.append(f'      <rect x="{cb["x"] + 1.5:.1f}" y="{cb["y"] + 1.5:.1f}" width="{cb["w"] - 3.0:.1f}" height="{hh - 4:.1f}" rx="9" ry="9" fill="{scfg["header_fill"]}" stroke="none" />')
        lines.append(f'      <text id="comp-label-{sanitize_id(cid)}" x="{cb["x"] + 13.0:.1f}" y="{cb["y"] + hh * 0.60:.1f}" font-size="{comp_fs}" font-weight="700" fill="{scfg["header_text"]}">{escape(str(c.get("label", "")))}</text>')
        lines.append("    </g>")
    lines.append("  </g>")

    lines += ["", '  <g id="layer-edges">']
    for item in edge_render_info:
        e = item["edge"]
        eid = sanitize_id(e["id"])
        da = f' stroke-dasharray="{item["stroke_dasharray"]}"' if item["stroke_dasharray"] else ""
        me = f' marker-end="url(#{item["marker_end_id"]})"' if item["marker_end_id"] else ""
        ms = f' marker-start="url(#{item["marker_start_id"]})"' if item["marker_start_id"] else ""
        lines.append(
            f'    <g id="edge-{eid}" data-edge-id="{escape(str(e["id"]))}" '
            f'data-source="{escape(str(e["source"]))}" data-target="{escape(str(e["target"]))}" '
            f'data-relation="{escape(item["canonical_rel"])}" data-polarity="{escape(item["polarity"])}"'
            f'{provenance_attrs(e.get("source_ref"))}>'
        )
        lines.append(f'      <path id="edge-path-{eid}" d="{item["path_d"]}" fill="none" stroke="{item["stroke"]}" stroke-width="{item["stroke_width"]}" stroke-linecap="round" stroke-linejoin="round"{da}{ms}{me} />')
        lb = item["label_box"]
        if lb:
            lines.append(f'      <rect x="{lb["x"]:.1f}" y="{lb["y"]:.1f}" width="{lb["w"]:.1f}" height="{lb["h"]:.1f}" rx="4" ry="4" fill="#FFFFFF" fill-opacity="0.96" stroke="#CBD5E1" stroke-width="{round(1.25 * stroke_scale, 2)}" />')
            lines.append(f'      <text id="edge-label-{eid}" x="{lb["cx"]:.1f}" y="{lb["cy"] + lb["font_size"] * 0.36:.1f}" text-anchor="middle" font-size="{lb["font_size"]}" font-weight="500" fill="#1E293B">{escape(lb["text"])}</text>')
        lines.append("    </g>")
    lines.append("  </g>")

    lines += ["", '  <g id="layer-nodes">']
    for n in nodes:
        nid = n["id"]
        if nid not in all_node_boxes:
            continue
        b = all_node_boxes[nid]
        m = measures[nid]
        role = n.get("role", "entity")
        rcfg = node_roles_cfg.get(role, node_roles_cfg["entity"])
        st = n.get("style") or {}
        fill = st.get("fill") or rcfg["fill"]
        stroke = st.get("stroke") or rcfg["stroke"]
        sw = round(float(st.get("stroke_width", rcfg["stroke_width"])) * stroke_scale, 2)
        da = st.get("stroke_dasharray", rcfg.get("stroke_dasharray"))
        rx = float(st.get("rx", rcfg.get("rx", 10)))
        text_color = st.get("text_color") or rcfg.get("text_color", "#0F172A")
        italic_attr = ' font-style="italic"' if rcfg.get("italic_label") else ""

        sid = sanitize_id(nid)
        lines.append(f'    <g id="node-{sid}" data-entity-id="{escape(nid)}" data-role="{escape(role)}"{provenance_attrs(n.get("source_ref"))}>')
        lines.extend(render_node_shape(m["shape"], b["x"], b["y"], b["w"], b["h"], rx, fill, stroke, sw, da))

        # Optional workflow step / modification circular badge on top-left corner
        badge_txt = n.get("step") if n.get("step") is not None else n.get("badge")
        if badge_txt is not None and str(badge_txt).strip():
            br = round(10.5 * max(1.0, typo_scale * 0.9), 1)
            bx, by = b["x"] + 2.0, b["y"] + 2.0
            lines.append(f'      <circle cx="{bx:.1f}" cy="{by:.1f}" r="{br:.1f}" fill="{stroke}" stroke="#FFFFFF" stroke-width="{max(min_stroke_px, round(1.5 * stroke_scale, 2))}" />')
            lines.append(f'      <text x="{bx:.1f}" y="{by + badge_fs * 0.36:.1f}" text-anchor="middle" font-size="{badge_fs}" font-weight="700" fill="#FFFFFF">{escape(str(badge_txt))}</text>')

        total_text_h = len(m["label_lines"]) * (m["label_fs"] * 1.30)
        if m["sub_lines"]:
            total_text_h += 4.0 + len(m["sub_lines"]) * (m["sub_fs"] * 1.28)
        if m["val_lines"]:
            total_text_h += 8.0 + len(m["val_lines"]) * (m["val_fs"] * 1.32)

        cx = b["x"] + b["w"] / 2.0
        ty = b["y"] + (b["h"] - total_text_h) / 2.0 + m["label_fs"] * 0.92

        for idx_l, ln in enumerate(m["label_lines"]):
            tid = f"node-label-{sid}" if idx_l == 0 else f"node-label-{sid}-{idx_l}"
            lines.append(f'      <text id="{tid}" x="{cx:.1f}" y="{ty:.1f}" text-anchor="middle" font-size="{m["label_fs"]}" font-weight="700"{italic_attr} fill="{text_color}">{escape(ln)}</text>')
            ty += m["label_fs"] * 1.30

        if m["sub_lines"]:
            ty += 3.0
            for idx_s, ln in enumerate(m["sub_lines"]):
                lines.append(f'      <text id="node-sub-{sid}-{idx_s}" x="{cx:.1f}" y="{ty:.1f}" text-anchor="middle" font-size="{m["sub_fs"]}" font-weight="400" fill="#334155">{escape(ln)}</text>')
                ty += m["sub_fs"] * 1.28

        if m["val_lines"]:
            ty += 5.0
            for idx_v, ln in enumerate(m["val_lines"]):
                pill_w = min(b["w"] - 16.0, estimate_text_width(ln, m["val_fs"], bold=True) + 14.0)
                pill_h = m["val_fs"] * 1.35
                lines.append(f'      <rect x="{cx - pill_w / 2.0:.1f}" y="{ty - m["val_fs"] * 0.92:.1f}" width="{pill_w:.1f}" height="{pill_h:.1f}" rx="4" ry="4" fill="#FFFFFF" fill-opacity="0.82" stroke="{stroke}" stroke-width="{max(min_stroke_px, round(1.15 * stroke_scale, 2))}" opacity="0.9" />')
                lines.append(f'      <text id="node-val-{sid}-{idx_v}" x="{cx:.1f}" y="{ty:.1f}" text-anchor="middle" font-size="{m["val_fs"]}" font-weight="600" fill="#0F766E">{escape(ln)}</text>')
                ty += m["val_fs"] * 1.32

        lines.append("    </g>")
    lines.append("  </g>")

    lines += ["", '  <g id="layer-annotations">']
    for idx_a, ab in enumerate(ann_boxes):
        ann = ab["ann"]
        aid = sanitize_id(ann.get("id", f"ann_{idx_a}"))
        lines.append(f'    <g id="ann-{aid}"{provenance_attrs(ann.get("source_ref"))}>')
        lines.append(f'      <rect x="{ab["x"]:.1f}" y="{ab["y"]:.1f}" width="{ab["w"]:.1f}" height="{ab["h"]:.1f}" rx="4" ry="4" fill="#FEFCE8" stroke="#CA8A04" stroke-width="{round(1.2 * stroke_scale, 2)}" />')
        lines.append(f'      <text id="ann-text-{aid}" x="{ab["x"] + ab["w"] / 2.0:.1f}" y="{ab["y"] + ab["h"] * 0.68:.1f}" text-anchor="middle" font-size="{ab["font_size"]}" fill="#713F12">{escape(str(ann["text"]))}</text>')
        lines.append("    </g>")
    lines.append("  </g>")

    lines += ["", '  <g id="layer-legend">']
    if legend_items_placed:
        lines.append(f'    <rect x="{margin:.1f}" y="{legend_y:.1f}" width="{canvas_w - 2 * margin:.1f}" height="{legend_h:.1f}" rx="8" ry="8" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="{round(1.3 * stroke_scale, 2)}" />')
        lines.append(f'    <text id="legend-title" x="{margin + 13.0:.1f}" y="{legend_y + 18.0 * max(1.0, typo_scale * 0.9):.1f}" font-size="{round(11.0 * typo_scale, 1)}" font-weight="700" fill="#334155">Legend</text>')
        for idx_le, le in enumerate(legend_items_placed):
            lx, ly = le["x"], le["y"]
            lid = sanitize_id(f"{le['kind']}-{le['key']}-{idx_le}")
            lines.append(f'    <g id="legend-item-{lid}" data-legend-kind="{escape(le["kind"])}" data-legend-key="{escape(le["key"])}">')
            if le["kind"] == "role":
                cfg = le["cfg"]
                da = f' stroke-dasharray="{cfg["stroke_dasharray"]}"' if cfg.get("stroke_dasharray") else ""
                lines.append(f'      <rect x="{lx:.1f}" y="{ly - 10.0:.1f}" width="26" height="14" rx="4" ry="4" fill="{cfg["fill"]}" stroke="{cfg["stroke"]}" stroke-width="{round(1.4 * stroke_scale, 2)}"{da} />')
            elif le["kind"] == "relation":
                cfg = le["cfg"]
                da = f' stroke-dasharray="{cfg["stroke_dasharray"]}"' if cfg.get("stroke_dasharray") else ""
                me = f' marker-end="url(#{le["marker_end_id"]})"' if le.get("marker_end_id") else ""
                ms = f' marker-start="url(#{le["marker_start_id"]})"' if le.get("marker_start_id") else ""
                lines.append(f'      <line x1="{lx:.1f}" y1="{ly - 2.5:.1f}" x2="{lx + 28.0:.1f}" y2="{ly - 2.5:.1f}" stroke="{cfg["stroke"]}" stroke-width="{round(cfg["stroke_width"] * stroke_scale, 2)}"{da}{ms}{me} />')
            else:
                lines.append(f'      <rect x="{lx:.1f}" y="{ly - 9.5:.1f}" width="14" height="13" rx="2" ry="2" fill="{le["color"]}" stroke="#334155" stroke-width="{round(1.1 * stroke_scale, 2)}" />')
            lines.append(f'      <text x="{lx + 39.0:.1f}" y="{ly + 1.4:.1f}" font-size="{legend_fs}" fill="#1E293B">{escape(le["label"])}</text>')
            lines.append("    </g>")
    lines.append("  </g>")

    if show_footer:
        grounded = sum(1 for n in nodes if isinstance(n.get("source_ref"), dict)) + sum(1 for e in edges if isinstance(e.get("source_ref"), dict))
        total_el = len(nodes) + len(edges)
        footer_text = f"Editable Layered SVG | Case: {spec.get('case_id', 'unknown')} | Preset: {preset_name} | Grounded: {grounded}/{total_el}"
        lines += [
            "",
            '  <g id="layer-provenance-footer">',
            f'    <text id="provenance-footer" x="{margin:.1f}" y="{footer_y + 14.0 * max(1.0, typo_scale * 0.9):.1f}" font-size="{footer_fs}" fill="#64748B">{escape(footer_text)}</text>',
            "  </g>",
        ]

    lines.append("</svg>")
    svg_text = "\n".join(lines) + "\n"

    layout_geometry = {
        "canvas": {"width": canvas_w, "height": canvas_h, "journal_preset": preset_name, "typo_scale": round(typo_scale, 3)},
        "font": font_meta,
        "panels": panel_boxes,
        "compartments": all_comp_boxes,
        "nodes": all_node_boxes,
        "edge_labels": [{"edge_id": item["edge"]["id"], **item["label_box"]} for item in edge_render_info if item["label_box"]],
        "annotations": [{"id": ab["ann"].get("id"), "x": ab["x"], "y": ab["y"], "w": ab["w"], "h": ab["h"]} for ab in ann_boxes],
        "legend_bounds": {"x": margin, "y": legend_y, "w": round(canvas_w - 2 * margin, 1), "h": legend_h} if legend_h else None,
    }
    provenance_ledger = {
        "case_id": spec.get("case_id"),
        "spec_version": spec.get("spec_version"),
        "sources": spec.get("sources", []),
        "elements": [
            {"kind": "compartment", "id": c["id"], "label": c.get("label"), "parent_id": c.get("parent_id"), "source_ref": c.get("source_ref")}
            for c in compartments
        ]
        + [
            {"kind": "node", "id": n["id"], "label": n.get("label"), "role": n.get("role"), "values": n.get("values", []), "source_ref": n.get("source_ref")}
            for n in nodes
        ]
        + [
            {"kind": "edge", "id": e["id"], "source": e["source"], "target": e["target"], "relation": alias_map.get(str(e.get("relation", "")).lower(), e.get("relation")), "label": e.get("label"), "source_ref": e.get("source_ref")}
            for e in edges
        ]
        + [{"kind": "annotation", "id": a.get("id"), "text": a.get("text"), "source_ref": a.get("source_ref")} for a in annotations],
        "uncertainties": spec.get("uncertainties", []),
    }
    # Measure exact minimum font size emitted across the entire SVG so print convergence is exact
    all_fs_vals = [float(x) for x in re.findall(r'font-size="([0-9.]+)"', svg_text)]
    actual_min_fs = min(all_fs_vals) if all_fs_vals else footer_fs
    return svg_text, layout_geometry, provenance_ledger, canvas_w, actual_min_fs


def compile_schematic(spec: Dict[str, Any]) -> Tuple[str, Dict[str, Any], Dict[str, Any]]:
    """Compile diagram_spec.json with automatic print-scale typography convergence."""
    grammar, alias_map, presets = load_references()
    preset_name = spec.get("journal_preset", "nature_double")
    preset = presets.get(preset_name, presets.get("nature_double", {}))
    all_text = collect_all_text(spec)
    font_info = discover_system_fonts()
    font_stack, font_meta = resolve_font_stack(need_cjk=has_cjk(all_text), preferred=preset.get("preferred_fonts"), font_info=font_info)

    width_pt = float(preset.get("width_mm", 183.0)) / 25.4 * 72.0
    min_pt_req = float(preset.get("min_font_pt", 5.0))
    typo_scale = 1.0
    svg_text, geom, prov, cw, min_fs = _compile_once(spec, grammar, alias_map, preset, preset_name, font_stack, font_meta, typo_scale=typo_scale)
    for _ in range(3):
        eff_pt = min_fs * (width_pt / max(1.0, cw))
        if eff_pt >= min_pt_req * 1.02 or typo_scale >= 2.4:
            break
        ratio = (min_pt_req * 1.08) / max(0.5, eff_pt)
        typo_scale = min(2.4, round(typo_scale * ratio, 3))
        svg_text, geom, prov, cw, min_fs = _compile_once(spec, grammar, alias_map, preset, preset_name, font_stack, font_meta, typo_scale=typo_scale)
    return svg_text, geom, prov


def main() -> int:
    ap = argparse.ArgumentParser(description="Compile Source-Bound Diagram IR (JSON) to layered editable SVG.")
    ap.add_argument("--spec", required=True, help="Path to diagram_spec.json.")
    ap.add_argument("--out-svg", required=True, help="Output path for editable SVG.")
    ap.add_argument("--out-geometry", default=None, help="Optional output path for layout_geometry.json.")
    ap.add_argument("--out-provenance", default=None, help="Optional output path for provenance.json.")
    args = ap.parse_args()

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig"))
    svg_text, geom, prov = compile_schematic(spec)

    out_svg = Path(args.out_svg)
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    out_svg.write_text(svg_text, encoding="utf-8")

    if args.out_geometry:
        gp = Path(args.out_geometry)
        gp.parent.mkdir(parents=True, exist_ok=True)
        gp.write_text(json.dumps(geom, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.out_provenance:
        pp = Path(args.out_provenance)
        pp.parent.mkdir(parents=True, exist_ok=True)
        pp.write_text(json.dumps(prov, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(
        json.dumps(
            {
                "status": "ok",
                "svg": str(out_svg),
                "canvas": geom["canvas"],
                "nodes": len(geom["nodes"]),
                "compartments": len(geom["compartments"]),
                "font_primary": geom["font"]["primary_family"],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
