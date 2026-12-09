#!/usr/bin/env python3
"""Dynamic Output Contract Assembler & Validator for /app/output/result.json (v2).

Reads /input/case.json (to discover case_id and every required output_contract field),
merges verified artifact paths, SHA-256 source hashes, corpus grounding stats, provenance
ledger, edit changelog, 6-checkpoint preflight audit, honest status, and uncertainties into
/app/output/result.json, and validates artifact existence.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def load_optional_json(path_str: Optional[str]) -> Optional[Dict[str, Any]]:
    if not path_str:
        return None
    p = Path(path_str)
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8-sig"))


def extract_contract_keys(output_contract: Any) -> List[str]:
    """Extract required top-level field names from heterogeneous output_contract definitions."""
    if isinstance(output_contract, list):
        return [str(k) for k in output_contract if isinstance(k, str)]
    if isinstance(output_contract, dict):
        if isinstance(output_contract.get("required"), list):
            return [str(k) for k in output_contract["required"]]
        if isinstance(output_contract.get("fields"), list):
            keys = []
            for item in output_contract["fields"]:
                if isinstance(item, str):
                    keys.append(item)
                elif isinstance(item, dict) and item.get("name"):
                    keys.append(str(item["name"]))
            return keys
        if isinstance(output_contract.get("properties"), dict):
            return [str(k) for k in output_contract["properties"].keys()]
        return [str(k) for k in output_contract.keys() if k not in ("description", "notes", "format", "type")]
    return []


def verify_artifact_list(paths: List[str]) -> Tuple[List[Dict[str, Any]], List[str]]:
    verified = []
    missing = []
    for p_str in paths:
        p = Path(p_str)
        if p.exists() and p.is_file() and p.stat().st_size > 0:
            verified.append(
                {
                    "path": str(p),
                    "filename": p.name,
                    "format": p.suffix.lower().lstrip("."),
                    "size_bytes": p.stat().st_size,
                    "exists": True,
                }
            )
        else:
            missing.append(p_str)
    return verified, missing


def main() -> int:
    ap = argparse.ArgumentParser(description="Assemble and verify /app/output/result.json against case output_contract.")
    ap.add_argument("--case-json", default="/input/case.json", help="Path to /input/case.json.")
    ap.add_argument("--case-id", default=None, help="Explicit case_id override.")
    ap.add_argument("--status", default="completed", choices=["completed", "partial", "blocked", "failed"])
    ap.add_argument("--summary", default="", help="Concise factual summary of generated/edited deliverables.")
    ap.add_argument("--editable-source", action="append", default=[], help="Editable source file path (repeatable).")
    ap.add_argument("--export-file", action="append", default=[], help="Rendered export file path (repeatable).")
    ap.add_argument("--intake-json", default=None, help="Optional intake_report.json (adds SHA-256 source_hashes).")
    ap.add_argument("--spec-json", default=None, help="Path to diagram_spec.json.")
    ap.add_argument("--validation-json", default=None, help="Path to spec_validation.json.")
    ap.add_argument("--provenance-json", default=None, help="Path to provenance.json.")
    ap.add_argument("--changelog-json", default=None, help="Path to edit_changelog.json.")
    ap.add_argument("--data-mapping-json", default=None, help="Path to data_mapping.json.")
    ap.add_argument("--export-check-json", default=None, help="Path to export_check.json.")
    ap.add_argument("--uncertainty", action="append", default=[], help="Honest uncertainty or limitation note (repeatable).")
    ap.add_argument("--extra-fields", default=None, help="Optional JSON file containing extra output_contract fields.")
    ap.add_argument("--out", default="/app/output/result.json", help="Output result.json path.")
    args = ap.parse_args()

    case_data = load_optional_json(args.case_json) or {}
    case_id = args.case_id or case_data.get("case_id") or case_data.get("id") or "unknown_case"

    editable_ok, editable_missing = verify_artifact_list(args.editable_source)
    exports_ok, exports_missing = verify_artifact_list(args.export_file)

    intake_data = load_optional_json(args.intake_json)
    val_data = load_optional_json(args.validation_json)
    prov_data = load_optional_json(args.provenance_json)
    change_data = load_optional_json(args.changelog_json)
    map_data = load_optional_json(args.data_mapping_json)
    check_data = load_optional_json(args.export_check_json)
    extra_data = load_optional_json(args.extra_fields) or {}

    # Aggregate SHA-256 source hashes from intake_report.json and/or data_mapping.json
    source_hashes: Dict[str, Any] = {}
    if intake_data and isinstance(intake_data.get("source_hashes"), dict):
        source_hashes.update(intake_data["source_hashes"])
    if map_data and isinstance(map_data.get("source_files"), dict):
        for fname, info in map_data["source_files"].items():
            if fname not in source_hashes and isinstance(info, dict) and info.get("sha256"):
                source_hashes[fname] = info["sha256"]

    uncertainties: List[Any] = list(args.uncertainty)
    if prov_data and prov_data.get("uncertainties"):
        uncertainties.extend(prov_data["uncertainties"])
    if check_data and check_data.get("warnings"):
        for w in check_data["warnings"]:
            uncertainties.append({"source": "export_preflight", "note": w})
    if editable_missing or exports_missing:
        uncertainties.append(
            {
                "source": "artifact_check",
                "note": f"Missing declared artifacts: editable={editable_missing}, exports={exports_missing}",
            }
        )

    effective_status = args.status
    if (editable_missing or exports_missing) and effective_status == "completed":
        effective_status = "partial"

    result: Dict[str, Any] = {
        "case_id": case_id,
        "status": effective_status,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "summary": args.summary or f"Deliverables generated for {case_id} ({len(editable_ok)} editable source(s), {len(exports_ok)} export(s)).",
        "editable_sources": editable_ok,
        "exports": exports_ok,
        "primary_editable_source": editable_ok[0]["path"] if editable_ok else None,
        "primary_exports": {e["format"]: e["path"] for e in exports_ok},
        "source_hashes": source_hashes,
        "provenance_and_changes": {
            "spec_path": args.spec_json,
            "provenance_path": args.provenance_json,
            "sources": prov_data.get("sources", []) if prov_data else [],
            "element_count": len(prov_data.get("elements", [])) if prov_data else None,
            "spec_validation_verdict": val_data.get("verdict") if val_data else None,
            "provenance_coverage_pct": (val_data.get("stats", {}).get("provenance_coverage_pct") if val_data else None),
            "corpus_grounding_pct": (val_data.get("stats", {}).get("corpus_grounding_pct") if val_data else None),
            "edit_changelog_path": args.changelog_json,
            "edit_summary": {
                "operations_applied": change_data.get("operations_applied"),
                "preservation_stats": change_data.get("preservation_stats"),
                "xlink_namespace_registered": change_data.get("xlink_namespace_registered"),
            }
            if change_data
            else None,
            "data_mapping_path": args.data_mapping_json,
            "data_legend_parity": map_data.get("parity_check") if map_data else None,
            "svg_lineage_injection": map_data.get("svg_lineage_injection") if map_data else None,
        },
        "export_check": {
            "report_path": args.export_check_json,
            "verdict": check_data.get("verdict") if check_data else None,
            "journal_preset": check_data.get("journal_preset") if check_data else None,
            "checkpoints_passed": check_data.get("checkpoints_passed") if check_data else None,
            "checkpoints_total": check_data.get("checkpoints_total") if check_data else None,
            "six_checkpoint_audit": check_data.get("checkpoints") if check_data else None,
            "svg_editable_texts": check_data.get("svg_audit", {}).get("selectable_text_count") if check_data else None,
            "png_audit": check_data.get("png_audit") if check_data else None,
            "pdf_audit": check_data.get("pdf_audit") if check_data else None,
        }
        if check_data
        else None,
        "uncertainties": uncertainties,
    }

    for k, v in extra_data.items():
        result[k] = v

    contract_keys = extract_contract_keys(case_data.get("output_contract"))
    alias_fallback = {
        "editable_source": result["primary_editable_source"],
        "editable_source_file": result["primary_editable_source"],
        "editable_files": [e["path"] for e in editable_ok],
        "export_files": [e["path"] for e in exports_ok],
        "exported_artifacts": exports_ok,
        "artifacts": editable_ok + exports_ok,
        "sources": result["provenance_and_changes"]["sources"],
        "provenance": result["provenance_and_changes"],
        "change_record": result["provenance_and_changes"].get("edit_summary") or [],
        "change_records": result["provenance_and_changes"].get("edit_summary") or [],
        "export_checks": result["export_check"],
        "uncertainty": uncertainties,
        "limitations": uncertainties,
    }
    missing_contract_keys: List[str] = []
    for ck in contract_keys:
        if ck not in result:
            if ck in alias_fallback:
                result[ck] = alias_fallback[ck]
            else:
                missing_contract_keys.append(ck)

    result["contract_check"] = {
        "declared_contract_keys": contract_keys,
        "missing_contract_keys": missing_contract_keys,
        "missing_artifacts": editable_missing + exports_missing,
        "all_verified": (not missing_contract_keys) and (not editable_missing) and (not exports_missing),
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(
        json.dumps(
            {
                "status": result["status"],
                "out": str(out_path),
                "case_id": case_id,
                "contract_check": result["contract_check"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if result["contract_check"]["all_verified"] else 1


if __name__ == "__main__":
    sys.exit(main())
