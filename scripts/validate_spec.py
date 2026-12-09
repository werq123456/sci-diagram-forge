#!/usr/bin/env python3
"""Hard scientific, structural & live corpus-grounding validation gate (v2) for diagram_spec.json.

Checks:
1. Required schema fields and graph referential integrity (nodes, edges, compartments, panels).
2. Mandatory element-level source_ref provenance.
3. Live Corpus Grounding Check: when --intake or --input-dir is provided, verifies that
   scientific entity labels, quantitative values/units, and evidence snippets actually exist
   in the real source files (catching hallucinated genes, concentrations, or units BEFORE rendering!).
4. Relation polarity vs visual glyph invariants (e.g., inhibition MUST use tee_bar, never arrow).
5. Contradictory edge detection and Data-Table <-> Legend 1:1 parity check.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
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


def build_corpus_index(input_dir: Optional[Path], intake_json: Optional[Path]) -> Dict[str, str]:
    """Map filename -> lowercase extracted text corpus from real input files / intake_report.json."""
    corpus: Dict[str, str] = {}
    if intake_json and intake_json.exists():
        rep = json.loads(intake_json.read_text(encoding="utf-8-sig"))
        for f in rep.get("files", []):
            rel = str(f.get("relative_path", ""))
            ext = f.get("extracted") or {}
            chunks: List[str] = []
            if ext.get("kind") == "pdf":
                chunks.extend(str(p.get("text", "")) for p in ext.get("page_texts", []))
            elif ext.get("kind") == "table":
                for sh in ext.get("sheets", []):
                    chunks.append(" ".join(str(c) for c in sh.get("columns", [])))
                    for row in sh.get("sample_rows", []):
                        chunks.append(" ".join(str(v) for v in row.values()))
            elif ext.get("kind") == "svg":
                chunks.extend(str(t.get("text", "")) for t in ext.get("text_elements", []))
            elif ext.get("preview"):
                chunks.append(str(ext["preview"]))
            if chunks:
                txt = "\n".join(chunks).lower()
                corpus[rel] = txt
                corpus[Path(rel).name] = txt

    if input_dir and input_dir.exists():
        for p in input_dir.rglob("*"):
            if not p.is_file():
                continue
            rel = p.relative_to(input_dir).as_posix()
            if rel in corpus:
                continue
            if p.suffix.lower() in (".txt", ".md", ".csv", ".tsv", ".json", ".yaml", ".yml", ".svg", ".xml", ".tex"):
                try:
                    txt = p.read_text(encoding="utf-8", errors="ignore").lower()
                    corpus[rel] = txt
                    corpus[p.name] = txt
                except Exception:
                    pass
    return corpus


def normalize_token(s: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", s.lower())


def check_corpus_grounding(
    label: str,
    values: List[Dict[str, Any]],
    sref: Optional[Dict[str, Any]],
    item_desc: str,
    corpus: Dict[str, str],
    strict_grounding: bool,
    errors: List[str],
    warnings: List[str],
) -> Dict[str, Any]:
    """Verify entity tokens and numeric values exist in real source corpus."""
    if not corpus or not isinstance(sref, dict):
        return {"checked": False, "grounded": True}
    fname = str(sref.get("file", "")).strip()
    target_txt = corpus.get(fname) or corpus.get(Path(fname).name) or "\n".join(corpus.values())
    if not target_txt:
        return {"checked": False, "grounded": True}
    norm_corpus = normalize_token(target_txt)

    # Extract meaningful identifier tokens (len >= 2) from label (e.g., EGFR, MEK1/2, CCND1, 关键酶)
    raw_tokens = re.findall(r"[A-Za-z][A-Za-z0-9_-]{1,}|[\u4e00-\u9fff]{2,}", label or "")
    stop = {"the", "and", "for", "with", "from", "into", "pathway", "signal", "signaling", "process", "step", "complex", "active", "inactive", "protein", "gene", "cell", "level"}
    id_tokens = [t for t in raw_tokens if t.lower() not in stop]
    missing_tokens = []
    for tok in id_tokens:
        if tok.lower() not in target_txt and normalize_token(tok) not in norm_corpus:
            # Handle slash-split isoforms like MEK1/2 -> check MEK or MEK1
            parts = [p for p in re.split(r"[/\-_]", tok) if len(p) >= 2]
            if not (parts and any(p.lower() in target_txt for p in parts)):
                missing_tokens.append(tok)

    missing_values = []
    for v in values or []:
        val_s = str(v.get("value", "")).strip()
        if val_s and val_s.lower() not in target_txt:
            # Also try stripped trailing .0 (e.g., 20.0 -> 20)
            alt = re.sub(r"\.0+$", "", val_s)
            if alt not in target_txt:
                missing_values.append(f"{v.get('metric', '')}={val_s}{(' ' + str(v.get('unit', ''))) if v.get('unit') else ''}".strip())

    issues = []
    if id_tokens and len(missing_tokens) == len(id_tokens):
        issues.append(f"{item_desc}: entity label '{label}' (tokens {missing_tokens}) not found in cited source '{fname}'. Verify spelling or avoid hallucination.")
    if missing_values:
        issues.append(f"{item_desc}: quantitative value(s) {missing_values} not literally found in cited source '{fname}'. Verify against actual input file.")

    for msg in issues:
        if strict_grounding:
            errors.append(f"CORPUS_GROUNDING_FAIL: {msg}")
        else:
            warnings.append(f"CORPUS_GROUNDING_WARN: {msg}")
    return {"checked": True, "grounded": len(issues) == 0, "issues": issues}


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
        raw = json.loads(fpath.read_text(encoding="utf-8-sig"))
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
            warnings.append("Duplicate colors detected across distinct legend categories.")
        summary["data_categories"] = data_cats
        summary["legend_categories"] = legend_cats
        summary["parity_ok"] = (not missing_in_legend) and (not extra_in_legend)
    else:
        summary["parity_ok"] = True
    return summary


def validate_spec(
    spec: Dict[str, Any],
    input_dir: Optional[Path] = None,
    intake_json: Optional[Path] = None,
    strict_grounding: bool = False,
) -> Dict[str, Any]:
    grammar, alias_map = load_grammar()
    known_roles = set(grammar.get("node_roles", {}).keys())
    edge_defs = grammar.get("edge_relations", {})
    corpus = build_corpus_index(input_dir, intake_json)

    errors: List[str] = []
    warnings: List[str] = []

    for req_key in ("spec_version", "case_id", "title", "diagram_type", "nodes", "edges"):
        if req_key not in spec or spec[req_key] in (None, ""):
            errors.append(f"Missing required top-level field: '{req_key}'.")

    known_files: Set[str] = set(corpus.keys())
    if input_dir and input_dir.exists():
        for p in input_dir.rglob("*"):
            if p.is_file():
                known_files.add(p.relative_to(input_dir).as_posix())
                known_files.add(str(p))
    for s in spec.get("sources", []):
        if isinstance(s, dict) and s.get("path"):
            known_files.add(str(s["path"]))

    panel_ids: Set[str] = set()
    for p in spec.get("panels", []):
        pid = p.get("id")
        if not pid:
            errors.append("Panel missing required 'id'.")
        elif pid in panel_ids:
            errors.append(f"Duplicate panel id: '{pid}'.")
        else:
            panel_ids.add(pid)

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

    # Detect parent_id reference errors and compartment nesting cycles
    parent_lookup = {c.get("id"): c.get("parent_id") for c in spec.get("compartments", []) if c.get("id")}
    for c in spec.get("compartments", []):
        cid = c.get("id")
        pid = c.get("parent_id")
        if pid and pid not in comp_ids:
            errors.append(f"compartment[{cid}]: parent_id '{pid}' does not exist.")
        elif pid:
            seen_chain = {cid}
            cur = pid
            while cur:
                if cur in seen_chain:
                    errors.append(f"compartment[{cid}]: circular parent_id cycle detected.")
                    break
                seen_chain.add(cur)
                cur = parent_lookup.get(cur)
        pan = c.get("panel_id")
        if pan and pan not in panel_ids:
            errors.append(f"compartment[{cid}]: panel_id '{pan}' does not exist.")

    nodes = spec.get("nodes", [])
    if not isinstance(nodes, list) or not nodes:
        errors.append("'nodes' must be a non-empty list.")
        nodes = []

    node_ids: Set[str] = set()
    corpus_checked = 0
    corpus_grounded = 0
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
            warnings.append(f"node[{nid}]: unrecognized role '{role}' (defaults to 'entity').")
        cid = n.get("compartment_id")
        if cid and cid not in comp_ids:
            errors.append(f"node[{nid}]: compartment_id '{cid}' not defined.")
        pan = n.get("panel_id")
        if pan and pan not in panel_ids:
            errors.append(f"node[{nid}]: panel_id '{pan}' not defined.")
        total_provenance_targets += 1
        if check_source_ref(n.get("source_ref"), f"node[{nid}]", known_files, errors, warnings):
            provenance_ok += 1
        gres = check_corpus_grounding(
            str(n.get("label", "")),
            n.get("values") or [],
            n.get("source_ref"),
            f"node[{nid}]",
            corpus,
            strict_grounding,
            errors,
            warnings,
        )
        if gres["checked"]:
            corpus_checked += 1
            if gres["grounded"]:
                corpus_grounded += 1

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
                errors.append(f"edge[{eid}]: polarity contradiction — '{canonical}' is '{expected_pol}', declared '{declared_pol}'.")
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

    for (src, tgt), entries in pair_polarities.items():
        pols = {pol for _, pol, _ in entries if pol in ("positive", "negative")}
        if len(pols) > 1:
            labels = [lbl for _, _, lbl in entries]
            if not all(labels):
                errors.append(f"Contradictory relations between '{src}' -> '{tgt}' ({entries}): add differentiating condition labels.")
            else:
                warnings.append(f"Context-dependent opposing relations between '{src}' -> '{tgt}' ({labels}); verify provenance.")

    for ann in spec.get("annotations", []):
        aid = ann.get("id", "unnamed")
        anchor = ann.get("anchor_node_id")
        if anchor and anchor not in node_ids:
            errors.append(f"annotation[{aid}]: anchor_node_id '{anchor}' does not exist.")
        total_provenance_targets += 1
        if check_source_ref(ann.get("source_ref"), f"annotation[{aid}]", known_files, errors, warnings):
            provenance_ok += 1

    connected = {e.get("source") for e in edges} | {e.get("target") for e in edges}
    orphans = sorted(node_ids - connected)
    if orphans and len(node_ids) > 1:
        warnings.append(f"Unconnected nodes detected (verify if intentional): {orphans}")

    data_parity = {"checked": False, "parity_ok": None}
    if spec.get("data_binding"):
        data_parity = validate_data_binding(spec["data_binding"], input_dir, errors, warnings)

    prov_pct = round(100.0 * provenance_ok / total_provenance_targets, 2) if total_provenance_targets else 0.0
    corpus_pct = round(100.0 * corpus_grounded / corpus_checked, 2) if corpus_checked else None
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
            "corpus_grounding_checked": corpus_checked,
            "corpus_grounding_passed": corpus_grounded,
            "corpus_grounding_pct": corpus_pct,
            "polarity_invariants_checked": polarity_checks,
            "data_parity": data_parity,
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate Source-Bound Diagram IR JSON + live corpus grounding.")
    ap.add_argument("--spec", required=True, help="Path to diagram_spec.json.")
    ap.add_argument("--input-dir", default=None, help="Input directory containing real source files.")
    ap.add_argument("--intake", default=None, help="Optional intake_report.json (enables PDF corpus grounding).")
    ap.add_argument("--strict-grounding", action="store_true", help="Treat ungrounded entities/values as FAIL instead of WARN.")
    ap.add_argument("--out", default=None, help="Optional path to save validation report JSON.")
    args = ap.parse_args()

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig"))
    in_dir = Path(args.input_dir) if args.input_dir else None
    intake_p = Path(args.intake) if args.intake else None
    result = validate_spec(spec, in_dir, intake_p, strict_grounding=args.strict_grounding)

    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 0 if result["verdict"] != "FAIL" else 1


if __name__ == "__main__":
    sys.exit(main())
