#!/usr/bin/env python3
"""Hard scientific & structural validation gate for Source-Bound Diagram IR (diagram_spec.json).

Checks:
1. Required schema fields and graph referential integrity (nodes, edges, compartments, panels).
2. Mandatory element-level source_ref provenance (anti-hallucination gate).
3. Relation polarity vs visual glyph invariants (e.g., inhibition MUST use tee_bar, never arrow).
4. Contradictory edge detection (same source->target with opposing polarities without disambiguating label).
5. Data-table <-> legend parity check when data_binding is supplied.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

SKILL_ROOT = Path(__file__).resolve().parent.parent
GRAMMAR_PATH = SKILL_ROOT / "references" / "relation_grammar.json"


def load_grammar() -> Tuple[Dict[str, Any], Dict[str, str]]:
    grammar = json.loads(GRAMMAR_PATH.read_text(encoding="utf-8"))
    alias_map: Dict[str, str] = {}
    for canonical, cfg in grammar.get("edge_relations", {}).items():
        alias_map[canonical.lower()] = canonical
        for al in cfg.get("aliases", []):
            alias_map[al.lower()] = canonical
    return grammar, alias_map


def check_source_ref(
    ref: Any,
    item_desc: str,
    known_files: Set[str],
    errors: List[str],
    warnings: List[str],
) -> bool:
    if not isinstance(ref, dict):
        errors.append(f"{item_desc}: missing required source_ref object.")
        return False
    f = str(ref.get("file", "")).strip()
    loc = str(ref.get("locator", "")).strip()
    ev = str(ref.get("evidence", "")).strip()
    if not f or not loc or not ev:
        errors.append(f"{item_desc}: source_ref must include non-empty file, locator, and evidence.")
        return False
    if known_files:
        base = Path(f).name
        if f not in known_files and base not in {Path(k).name for k in known_files}:
            warnings.append(f"{item_desc}: source_ref.file '{f}' not matched directly in input directory.")
    return True


def validate_data_binding(
    binding: Dict[str, Any],
    input_dir: Optional[Path],
    errors: List[str],
    warnings: List[str],
) -> Dict[str, Any]:
    summary: Dict[str, Any] = {"checked": False, "parity_ok": None}
    data_file = binding.get("data_file")
    if not data_file:
        warnings.append("data_binding specified without data_file.")
        return summary

    fpath = Path(data_file)
    if not fpath.exists() and input_dir is not None:
        cand = input_dir / data_file
        if cand.exists():
            fpath = cand
    if not fpath.exists():
        errors.append(f"data_binding.data_file not found: {data_file}")
        summary["parity_ok"] = False
        return summary

    rows: List[Dict[str, Any]] = []
    headers: List[str] = []
    ext = fpath.suffix.lower()
    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        with fpath.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f, delimiter=delim)
            headers = list(reader.fieldnames or [])
            rows = list(reader)
    elif ext == ".json":
        raw = json.loads(fpath.read_text(encoding="utf-8"))
        if isinstance(raw, list) and raw and isinstance(raw[0], dict):
            rows = raw
            headers = list(raw[0].keys())
    else:
        warnings.append(f"data_binding parity check skipped for unsupported format '{ext}'.")
        return summary

    summary["checked"] = True
    summary["row_count"] = len(rows)
    cat_col = binding.get("category_column")
    if cat_col and cat_col not in headers:
        errors.append(f"data_binding.category_column '{cat_col}' not found in {fpath.name} columns {headers}.")
        summary["parity_ok"] = False
        return summary

    for vc in binding.get("value_columns", []):
        if vc not in headers:
            errors.append(f"data_binding.value_columns '{vc}' missing from {fpath.name}.")

    legend_items = binding.get("legend_items", [])
    if cat_col and legend_items:
        data_cats = sorted({str(r.get(cat_col, "")).strip() for r in rows if str(r.get(cat_col, "")).strip()})
        legend_cats = sorted({str(li.get("category", "")).strip() for li in legend_items})
        missing_in_legend = sorted(set(data_cats) - set(legend_cats))
        extra_in_legend = sorted(set(legend_cats) - set(data_cats))
        if missing_in_legend:
            errors.append(f"Data-legend mismatch: categories in data missing from legend: {missing_in_legend}")
        if extra_in_legend:
            errors.append(f"Data-legend mismatch: phantom categories in legend not in data: {extra_in_legend}")

        colors = [str(li.get("color", "")).strip().lower() for li in legend_items]
        if len(colors) != len(set(colors)):
            warnings.append("Duplicate colors detected across distinct legend categories; risk of visual ambiguity.")
        summary["data_categories"] = data_cats
        summary["legend_categories"] = legend_cats
        summary["parity_ok"] = (not missing_in_legend) and (not extra_in_legend)
    else:
        summary["parity_ok"] = True
    return summary


def validate_spec(spec: Dict[str, Any], input_dir: Optional[Path] = None) -> Dict[str, Any]:
    grammar, alias_map = load_grammar()
    known_roles = set(grammar.get("node_roles", {}).keys())
    edge_defs = grammar.get("edge_relations", {})

    errors: List[str] = []
    warnings: List[str] = []

    for req_key in ("spec_version", "case_id", "title", "diagram_type", "nodes", "edges"):
        if req_key not in spec or spec[req_key] in (None, ""):
            errors.append(f"Missing required top-level field: '{req_key}'.")

    known_files: Set[str] = set()
    if input_dir and input_dir.exists():
        for p in input_dir.rglob("*"):
            if p.is_file():
                known_files.add(p.relative_to(input_dir).as_posix())
                known_files.add(str(p))
    for s in spec.get("sources", []):
        if isinstance(s, dict) and s.get("path"):
            known_files.add(str(s["path"]))

    # Panels
    panel_ids: Set[str] = set()
    for p in spec.get("panels", []):
        pid = p.get("id")
        if not pid:
            errors.append("Panel missing required 'id'.")
        elif pid in panel_ids:
            errors.append(f"Duplicate panel id: '{pid}'.")
        else:
            panel_ids.add(pid)

    # Compartments
    comp_ids: Set[str] = set()
    total_provenance_targets = 0
    provenance_ok = 0
    for c in spec.get("compartments", []):
        cid = c.get("id")
        if not cid:
            errors.append("Compartment missing required 'id'.")
            continue
        if cid in comp_ids:
            errors.append(f"Duplicate compartment id: '{cid}'.")
        comp_ids.add(cid)
        total_provenance_targets += 1
        if check_source_ref(c.get("source_ref"), f"compartment[{cid}]", known_files, errors, warnings):
            provenance_ok += 1

    for c in spec.get("compartments", []):
        pid = c.get("parent_id")
        if pid and pid not in comp_ids:
            errors.append(f"compartment[{c.get('id')}]: parent_id '{pid}' does not exist.")
        pan = c.get("panel_id")
        if pan and pan not in panel_ids:
            errors.append(f"compartment[{c.get('id')}]: panel_id '{pan}' does not exist.")

    # Nodes
    nodes = spec.get("nodes", [])
    if not isinstance(nodes, list) or not nodes:
        errors.append("'nodes' must be a non-empty list.")
        nodes = []

    node_ids: Set[str] = set()
    for n in nodes:
        nid = n.get("id")
        if not nid:
            errors.append("Node missing required 'id'.")
            continue
        if nid in node_ids:
            errors.append(f"Duplicate node id: '{nid}'.")
        node_ids.add(nid)
        if not str(n.get("label", "")).strip():
            errors.append(f"node[{nid}]: empty label.")
        role = str(n.get("role", "entity"))
        if role not in known_roles:
            warnings.append(f"node[{nid}]: unrecognized role '{role}' (will default to 'entity' styling).")
        cid = n.get("compartment_id")
        if cid and cid not in comp_ids:
            errors.append(f"node[{nid}]: compartment_id '{cid}' not defined in compartments.")
        pan = n.get("panel_id")
        if pan and pan not in panel_ids:
            errors.append(f"node[{nid}]: panel_id '{pan}' not defined in panels.")
        total_provenance_targets += 1
        if check_source_ref(n.get("source_ref"), f"node[{nid}]", known_files, errors, warnings):
            provenance_ok += 1

    # Edges & Polarity Invariants
    edges = spec.get("edges", [])
    edge_ids: Set[str] = set()
    pair_polarities: Dict[Tuple[str, str], List[Tuple[str, str, str]]] = {}
    polarity_checks = 0

    for e in edges:
        eid = e.get("id")
        if not eid:
            errors.append("Edge missing required 'id'.")
            continue
        if eid in edge_ids:
            errors.append(f"Duplicate edge id: '{eid}'.")
        edge_ids.add(eid)

        src = e.get("source")
        tgt = e.get("target")
        if src not in node_ids:
            errors.append(f"edge[{eid}]: source node '{src}' does not exist.")
        if tgt not in node_ids:
            errors.append(f"edge[{eid}]: target node '{tgt}' does not exist.")
        if src == tgt and src is not None:
            warnings.append(f"edge[{eid}]: self-loop on '{src}'; verify scientific validity.")

        raw_rel = str(e.get("relation", "")).strip().lower()
        canonical = alias_map.get(raw_rel)
        if not canonical:
            errors.append(f"edge[{eid}]: unknown relation '{e.get('relation')}'. Allowed: {sorted(edge_defs.keys())}")
        else:
            rel_cfg = edge_defs[canonical]
            expected_pol = rel_cfg["polarity"]
            declared_pol = e.get("polarity")
            polarity_checks += 1
            if declared_pol and declared_pol != expected_pol:
                errors.append(
                    f"edge[{eid}]: polarity contradiction — relation '{canonical}' has canonical polarity "
                    f"'{expected_pol}', but edge declares '{declared_pol}'."
                )
            # Check explicit marker override does not violate polarity invariant
            style_override = e.get("style") or {}
            marker_override = style_override.get("marker_end")
            if expected_pol == "negative" and marker_override and "arrow" in str(marker_override):
                errors.append(f"edge[{eid}]: INVARIANT VIOLATION — negative/inhibition edge cannot use pointed arrow marker.")
            if expected_pol == "positive" and marker_override and "tee" in str(marker_override):
                errors.append(f"edge[{eid}]: INVARIANT VIOLATION — positive/activation edge cannot use tee_bar marker.")
            if src and tgt:
                pair_polarities.setdefault((src, tgt), []).append((eid, expected_pol, str(e.get("label", "")).strip()))

        total_provenance_targets += 1
        if check_source_ref(e.get("source_ref"), f"edge[{eid}]", known_files, errors, warnings):
            provenance_ok += 1

    # Detect unresolved contradictory polarities on identical (source, target)
    for (src, tgt), entries in pair_polarities.items():
        pols = {pol for _, pol, _ in entries if pol in ("positive", "negative")}
        if len(pols) > 1:
            labels = [lbl for _, _, lbl in entries]
            if not all(labels):
                errors.append(
                    f"Contradictory relations between '{src}' -> '{tgt}' ({entries}): "
                    "positive and negative edges require explicit differentiating condition labels and uncertainty notes."
                )
            else:
                warnings.append(
                    f"Context-dependent opposing relations between '{src}' -> '{tgt}' ({labels}); verify both conditions are documented in provenance."
                )

    # Annotations
    for ann in spec.get("annotations", []):
        aid = ann.get("id", "unnamed")
        anchor = ann.get("anchor_node_id")
        if anchor and anchor not in node_ids:
            errors.append(f"annotation[{aid}]: anchor_node_id '{anchor}' does not exist.")
        total_provenance_targets += 1
        if check_source_ref(ann.get("source_ref"), f"annotation[{aid}]", known_files, errors, warnings):
            provenance_ok += 1

    # Check isolated nodes
    connected = {e.get("source") for e in edges} | {e.get("target") for e in edges}
    orphans = sorted(node_ids - connected)
    if orphans and len(node_ids) > 1:
        warnings.append(f"Unconnected nodes detected (verify if intentional): {orphans}")

    # Optional data binding parity
    data_parity = {"checked": False, "parity_ok": None}
    if spec.get("data_binding"):
        data_parity = validate_data_binding(spec["data_binding"], input_dir, errors, warnings)

    prov_pct = round(100.0 * provenance_ok / total_provenance_targets, 2) if total_provenance_targets else 0.0
    verdict = "FAIL" if errors else ("WARN" if warnings else "PASS")

    return {
        "verdict": verdict,
        "case_id": spec.get("case_id"),
        "errors": errors,
        "warnings": warnings,
        "stats": {
            "panels": len(panel_ids),
            "compartments": len(comp_ids),
            "nodes": len(node_ids),
            "edges": len(edge_ids),
            "annotations": len(spec.get("annotations", [])),
            "provenance_checked": total_provenance_targets,
            "provenance_valid": provenance_ok,
            "provenance_coverage_pct": prov_pct,
            "polarity_invariants_checked": polarity_checks,
            "data_parity": data_parity,
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate a Source-Bound Diagram IR JSON specification.")
    ap.add_argument("--spec", required=True, help="Path to diagram_spec.json.")
    ap.add_argument("--input-dir", default=None, help="Optional input directory to verify cited source files.")
    ap.add_argument("--out", default=None, help="Optional path to save validation report JSON.")
    args = ap.parse_args()

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig"))
    in_dir = Path(args.input_dir) if args.input_dir else None
    result = validate_spec(spec, in_dir)

    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 0 if result["verdict"] != "FAIL" else 1


if __name__ == "__main__":
    sys.exit(main())
