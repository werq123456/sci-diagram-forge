#!/usr/bin/env python3
"""End-to-end self-test & failure-injection verification suite for sci-diagram-forge.

Tests:
  1. Mode A: Biological pathway schematic with compartments, activation/inhibition T-bar,
     feedback loop, quantitative concentrations/units, provenance grounding, SVG->PDF/PNG export & QA.
  2. Mode B: Source-data-bound editable chart (CSV -> SVG/PDF/PNG) + data-update parity redraw check.
  3. Mode C: Source-preserving SVG edit (polarity fix, text update with auto box expansion, legend sync).
  4. Failure injection: Missing source_ref, polarity-marker contradiction, data-legend mismatch,
     and opposing-edge conflict MUST all be caught by validate_spec.py (exit code != 0).
  5. Result contract assembly: build_result.py verifies dynamic output_contract & artifact existence.
  6. Submission package audit: <=50 UTF-8 text files, <=500KB/file, <=2MB total, no symlinks/binaries.
"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent


def run_py(script_name: str, args: List[str], expect_ok: bool = True) -> subprocess.CompletedProcess:
    cmd = [sys.executable, str(SCRIPT_DIR / script_name)] + args
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
    if expect_ok and proc.returncode != 0:
        raise AssertionError(
            f"{script_name} failed (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    if not expect_ok and proc.returncode == 0:
        raise AssertionError(f"{script_name} was expected to FAIL but exited 0:\nSTDOUT:\n{proc.stdout}")
    return proc


def verify_submission_constraints(root: Path) -> Dict[str, Any]:
    files = []
    symlinks = []
    binary_or_non_utf8 = []
    oversized = []
    total_bytes = 0

    for p in sorted(root.rglob("*")):
        if any(part in (".git", "__pycache__", ".pytest_cache") for part in p.parts):
            continue
        if p.is_symlink():
            symlinks.append(str(p.relative_to(root)))
            continue
        if not p.is_file():
            continue
        raw = p.read_bytes()
        sz = len(raw)
        total_bytes += sz
        rel = p.relative_to(root).as_posix()
        files.append({"path": rel, "bytes": sz})
        if sz > 500 * 1024:
            oversized.append(rel)
        try:
            if b"\x00" in raw:
                raise UnicodeDecodeError("utf-8", raw, 0, 1, "NUL byte")
            raw.decode("utf-8")
        except UnicodeDecodeError:
            binary_or_non_utf8.append(rel)

    skill_md = root / "SKILL.md"
    fm_ok = False
    if skill_md.exists():
        txt = skill_md.read_text(encoding="utf-8")
        fm_ok = txt.startswith("---\n") and "name:" in txt[:400] and "description:" in txt[:600]

    ok = (
        len(files) <= 50
        and total_bytes <= 2 * 1024 * 1024
        and not symlinks
        and not binary_or_non_utf8
        and not oversized
        and fm_ok
    )
    return {
        "ok": ok,
        "file_count": len(files),
        "max_files": 50,
        "total_bytes": total_bytes,
        "max_total_bytes": 2 * 1024 * 1024,
        "symlinks": symlinks,
        "non_utf8_files": binary_or_non_utf8,
        "oversized_files": oversized,
        "skill_md_frontmatter_ok": fm_ok,
    }


def main() -> int:
    summary: Dict[str, Any] = {"tests": {}}

    with tempfile.TemporaryDirectory(prefix="sci_diagram_selftest_") as td:
        tmp = Path(td)
        in_dir = tmp / "input"
        work_dir = tmp / "work"
        out_dir = tmp / "output"
        in_dir.mkdir()
        work_dir.mkdir()
        out_dir.mkdir()

        # Prepare synthetic test case inputs
        (in_dir / "paper_excerpt.txt").write_text(
            "Figure 3 primary text: EGF (20 ng/mL) binds EGFR at the plasma membrane, activating RAS-RAF-MEK-ERK "
            "signaling in cytosol. Active p-ERK translocates to the nucleus to induce CCND1 transcription (6 h). "
            "Trametinib (10 nM) directly inhibits MEK1/2. Nuclear DUSP6 mediates negative feedback inhibiting p-ERK.\n",
            encoding="utf-8",
        )
        csv_v1 = in_dir / "dose_response.csv"
        csv_v1.write_text(
            "Time_h,Treatment,pERK_Rel,SEM\n"
            "0,Vehicle,1.00,0.05\n"
            "2,Vehicle,2.85,0.14\n"
            "6,Vehicle,3.40,0.18\n"
            "0,Trametinib 10nM,1.00,0.04\n"
            "2,Trametinib 10nM,0.62,0.07\n"
            "6,Trametinib 10nM,0.38,0.05\n",
            encoding="utf-8",
        )
        case_json = in_dir / "case.json"
        case_json.write_text(
            json.dumps(
                {
                    "case_id": "selftest-case-01",
                    "title": "Synthetic MAPK Mechanism & Data Redraw Verification",
                    "output_contract": {
                        "required": ["case_id", "status", "editable_sources", "exports", "provenance_and_changes", "uncertainties"]
                    },
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        # Test 0: Intake inspection
        run_py("intake_inspect.py", ["--input-dir", str(in_dir), "--out-json", str(work_dir / "intake.json"), "--out-md", str(work_dir / "intake.md")])
        intake = json.loads((work_dir / "intake.json").read_text(encoding="utf-8"))
        assert intake["case_id"] == "selftest-case-01"
        assert len(intake["files"]) == 3
        summary["tests"]["intake_inspect"] = "PASS"

        # Test 1 (Mode A): Biological mechanism schematic
        spec = {
            "spec_version": "1.0",
            "case_id": "selftest-case-01",
            "title": "EGF-EGFR-MAPK Signaling & Trametinib Inhibition",
            "subtitle": "Source-bound editable schematic with subcellular compartments and DUSP6 negative feedback",
            "diagram_type": "mechanism",
            "journal_preset": "nature_double",
            "layout": {"mode": "swimlane", "direction": "LR", "rank_gap": 68, "node_gap": 26},
            "sources": [{"source_id": "S1", "path": "paper_excerpt.txt", "type": "text"}],
            "compartments": [
                {"id": "c_extra", "label": "Extracellular", "kind": "physical", "order": 0, "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "EGF (20 ng/mL)"}},
                {"id": "c_mem", "label": "Plasma Membrane", "kind": "membrane", "order": 1, "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "binds EGFR at the plasma membrane"}},
                {"id": "c_cyto", "label": "Cytosol", "kind": "physical", "order": 2, "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "RAS-RAF-MEK-ERK signaling in cytosol"}},
                {"id": "c_nuc", "label": "Nucleus", "kind": "nucleus", "order": 3, "source_ref": {"file": "paper_excerpt.txt", "locator": "L2", "evidence": "translocates to the nucleus to induce CCND1"}},
            ],
            "nodes": [
                {"id": "egf", "label": "EGF", "role": "stimulus", "compartment_id": "c_extra", "values": [{"metric": "Dose", "value": 20, "unit": "ng/mL"}], "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "EGF (20 ng/mL)"}},
                {"id": "egfr", "label": "EGFR", "subtitle": "RTK dimer", "role": "receptor", "compartment_id": "c_mem", "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "binds EGFR at the plasma membrane"}},
                {"id": "ras_raf", "label": "RAS / RAF", "role": "complex", "compartment_id": "c_cyto", "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "activating RAS-RAF-MEK-ERK"}},
                {"id": "mek", "label": "MEK1/2", "role": "protein", "compartment_id": "c_cyto", "source_ref": {"file": "paper_excerpt.txt", "locator": "L3", "evidence": "inhibits MEK1/2"}},
                {"id": "tram", "label": "Trametinib", "role": "stimulus", "compartment_id": "c_cyto", "values": [{"metric": "Conc", "value": 10, "unit": "nM"}], "source_ref": {"file": "paper_excerpt.txt", "locator": "L3", "evidence": "Trametinib (10 nM)"}},
                {"id": "erk", "label": "p-ERK1/2", "role": "protein", "compartment_id": "c_cyto", "source_ref": {"file": "paper_excerpt.txt", "locator": "L2", "evidence": "Active p-ERK"}},
                {"id": "ccnd1", "label": "CCND1", "subtitle": "Transcription", "role": "gene", "compartment_id": "c_nuc", "values": [{"metric": "Peak", "value": 6, "unit": "h"}], "source_ref": {"file": "paper_excerpt.txt", "locator": "L2", "evidence": "induce CCND1 transcription (6 h)"}},
                {"id": "dusp6", "label": "DUSP6", "subtitle": "Phosphatase", "role": "protein", "compartment_id": "c_nuc", "source_ref": {"file": "paper_excerpt.txt", "locator": "L3", "evidence": "Nuclear DUSP6 mediates negative feedback"}},
            ],
            "edges": [
                {"id": "e1", "source": "egf", "target": "egfr", "relation": "binds", "label": "Ligand binding", "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "EGF binds EGFR"}},
                {"id": "e2", "source": "egfr", "target": "ras_raf", "relation": "activates", "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "activating RAS-RAF"}},
                {"id": "e3", "source": "ras_raf", "target": "mek", "relation": "modifies", "label": "+P", "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "RAS-RAF-MEK"}},
                {"id": "e4", "source": "tram", "target": "mek", "relation": "inhibits", "label": "10 nM", "source_ref": {"file": "paper_excerpt.txt", "locator": "L3", "evidence": "Trametinib (10 nM) directly inhibits MEK1/2"}},
                {"id": "e5", "source": "mek", "target": "erk", "relation": "modifies", "label": "+P", "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "MEK-ERK"}},
                {"id": "e6", "source": "erk", "target": "ccnd1", "relation": "translocates", "label": "Nuclear import", "source_ref": {"file": "paper_excerpt.txt", "locator": "L2", "evidence": "Active p-ERK translocates to the nucleus"}},
                {"id": "e7", "source": "erk", "target": "dusp6", "relation": "activates", "source_ref": {"file": "paper_excerpt.txt", "locator": "L3", "evidence": "DUSP6 negative feedback"}},
                {"id": "e8", "source": "dusp6", "target": "erk", "relation": "feedback_negative", "label": "Dephosphorylation", "source_ref": {"file": "paper_excerpt.txt", "locator": "L3", "evidence": "Nuclear DUSP6 mediates negative feedback inhibiting p-ERK"}},
            ],
        }
        spec_path = work_dir / "diagram_spec.json"
        spec_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")

        run_py("validate_spec.py", ["--spec", str(spec_path), "--input-dir", str(in_dir), "--out", str(work_dir / "val.json")])
        val_res = json.loads((work_dir / "val.json").read_text(encoding="utf-8"))
        assert val_res["verdict"] == "PASS"
        assert val_res["stats"]["provenance_coverage_pct"] == 100.0

        svg_path = out_dir / "mechanism.svg"
        run_py(
            "render_schematic.py",
            ["--spec", str(spec_path), "--out-svg", str(svg_path), "--out-geometry", str(work_dir / "geom.json"), "--out-provenance", str(out_dir / "provenance.json")],
        )
        run_py(
            "export_and_check.py",
            [
                "--svg", str(svg_path),
                "--geometry", str(work_dir / "geom.json"),
                "--out-png", str(out_dir / "mechanism.png"),
                "--out-pdf", str(out_dir / "mechanism.pdf"),
                "--preset", "nature_double",
                "--out-report", str(out_dir / "export_check.json"),
            ],
        )
        chk = json.loads((out_dir / "export_check.json").read_text(encoding="utf-8"))
        assert chk["verdict"] != "FAIL", f"Unexpected FAIL: {chk['errors']}"
        assert chk["svg_audit"]["node_overlaps"] == []
        assert chk["svg_audit"]["polarity_violations"] == []
        assert chk["png_audit"]["exists"]
        summary["tests"]["mode_a_schematic_and_export"] = {
            "verdict": chk["verdict"],
            "png_backend": chk["export"]["png"]["backend"],
            "pdf_backend": chk["export"]["pdf"]["backend"],
            "selectable_texts": chk["svg_audit"]["selectable_text_count"],
        }

        # Test 2 (Mode B): Data-bound figure + data update redraw
        df_cfg = {
            "case_id": "selftest-case-01",
            "data_file": "dose_response.csv",
            "x_column": "Time_h",
            "y_column": "pERK_Rel",
            "category_column": "Treatment",
            "error_column": "SEM",
            "x_label": "Time",
            "x_unit": "h",
            "y_label": "Relative p-ERK1/2",
            "y_unit": "fold",
            "title": "p-ERK1/2 Kinetics Under MEK Inhibition",
            "chart_type": "line",
            "palette": "okabe_ito",
            "journal_preset": "nature_single",
            "output_stem": "perk_kinetics",
        }
        df_cfg_path = work_dir / "data_cfg.json"
        df_cfg_path.write_text(json.dumps(df_cfg, indent=2), encoding="utf-8")
        run_py("render_data_figure.py", ["--config", str(df_cfg_path), "--out-dir", str(out_dir), "--base-dir", str(in_dir)])
        map1 = json.loads((out_dir / "perk_kinetics_data_mapping.json").read_text(encoding="utf-8"))
        assert map1["parity_check"]["exact_parity"] is True
        assert map1["parity_check"]["data_categories_count"] == 2

        # Update CSV by adding a 3rd category and verify automatic redraw parity
        csv_v1.write_text(
            csv_v1.read_text(encoding="utf-8")
            + "0,Selumetinib 50nM,1.00,0.05\n2,Selumetinib 50nM,0.75,0.08\n6,Selumetinib 50nM,0.51,0.06\n",
            encoding="utf-8",
        )
        run_py("render_data_figure.py", ["--config", str(df_cfg_path), "--out-dir", str(out_dir), "--base-dir", str(in_dir)])
        map2 = json.loads((out_dir / "perk_kinetics_data_mapping.json").read_text(encoding="utf-8"))
        assert map2["parity_check"]["exact_parity"] is True
        assert map2["parity_check"]["data_categories_count"] == 3
        summary["tests"]["mode_b_data_figure_and_update"] = "PASS"

        # Test 3 (Mode C): Source-preserving SVG edit
        edit_ops = {
            "edit_version": "1.0",
            "source_svg": str(svg_path),
            "case_id": "selftest-case-01",
            "operations": [
                {
                    "op": "update_text",
                    "target_id": "node-label-tram",
                    "new_text": "Trametinib (GSK1120212)",
                    "auto_expand_box": True,
                    "reason": "Clarify canonical compound identifier from updated methods.",
                    "source_ref": {"file": "paper_excerpt.txt", "locator": "L3", "evidence": "Trametinib (10 nM)"},
                },
                {
                    "op": "replace_marker",
                    "target_id": "edge-e4",
                    "relation": "indirect_inhibits",
                    "reason": "Test non-destructive polarity-safe marker update.",
                    "source_ref": {"file": "paper_excerpt.txt", "locator": "L3", "evidence": "inhibits MEK1/2"},
                },
                {
                    "op": "sync_data_legend",
                    "data_file": str(csv_v1),
                    "category_column": "Treatment",
                    "palette": "okabe_ito",
                    "reason": "Sync treatment swatches with updated 3-group CSV table.",
                    "source_ref": {"file": "dose_response.csv", "locator": "Treatment col", "evidence": "3 unique treatments"},
                },
            ],
        }
        ops_path = work_dir / "edit_ops.json"
        ops_path.write_text(json.dumps(edit_ops, indent=2), encoding="utf-8")
        edited_svg = out_dir / "mechanism_edited.svg"
        run_py("edit_svg.py", ["--svg", str(svg_path), "--ops", str(ops_path), "--out-svg", str(edited_svg), "--out-changelog", str(out_dir / "edit_changelog.json")])
        chg = json.loads((out_dir / "edit_changelog.json").read_text(encoding="utf-8"))
        assert chg["operations_applied"] == 3
        assert chg["preservation_stats"]["untouched_elements_preserved_pct"] > 90.0
        edited_text = edited_svg.read_text(encoding="utf-8")
        assert "Trametinib (GSK1120212)" in edited_text
        assert "tee_bar" in edited_text
        assert "Selumetinib 50nM" in edited_text
        summary["tests"]["mode_c_source_preserving_edit"] = {
            "operations_applied": chg["operations_applied"],
            "preserved_pct": chg["preservation_stats"]["untouched_elements_preserved_pct"],
        }

        # Test 4: Failure-injection adversarial checks (all MUST fail validate_spec.py)
        # 4a: Missing source_ref
        bad_prov = copy.deepcopy(spec)
        del bad_prov["nodes"][0]["source_ref"]
        (work_dir / "bad_prov.json").write_text(json.dumps(bad_prov), encoding="utf-8")
        run_py("validate_spec.py", ["--spec", str(work_dir / "bad_prov.json")], expect_ok=False)

        # 4b: Negative relation forced to pointed arrow
        bad_pol = copy.deepcopy(spec)
        bad_pol["edges"][3]["style"] = {"marker_end": "arrow_filled"}
        (work_dir / "bad_pol.json").write_text(json.dumps(bad_pol), encoding="utf-8")
        run_py("validate_spec.py", ["--spec", str(work_dir / "bad_pol.json")], expect_ok=False)

        # 4c: Data-legend category mismatch
        bad_leg = copy.deepcopy(spec)
        bad_leg["data_binding"] = {
            "data_file": "dose_response.csv",
            "category_column": "Treatment",
            "legend_items": [{"category": "Vehicle", "label": "Vehicle", "color": "#0072B2"}],
        }
        (work_dir / "bad_leg.json").write_text(json.dumps(bad_leg), encoding="utf-8")
        run_py("validate_spec.py", ["--spec", str(work_dir / "bad_leg.json"), "--input-dir", str(in_dir)], expect_ok=False)

        # 4d: Unlabeled opposing polarities on identical edge pair
        bad_conflict = copy.deepcopy(spec)
        bad_conflict["edges"].append(
            {"id": "e_conflict", "source": "tram", "target": "mek", "relation": "activates", "source_ref": {"file": "paper_excerpt.txt", "locator": "L3", "evidence": "conflict test"}}
        )
        (work_dir / "bad_conflict.json").write_text(json.dumps(bad_conflict), encoding="utf-8")
        run_py("validate_spec.py", ["--spec", str(work_dir / "bad_conflict.json")], expect_ok=False)
        summary["tests"]["failure_injection_4_gates"] = "PASS (4/4 caught)"

        # Test 5: Dynamic output_contract assembly
        run_py(
            "build_result.py",
            [
                "--case-json", str(case_json),
                "--status", "completed",
                "--editable-source", str(svg_path),
                "--editable-source", str(edited_svg),
                "--export-file", str(out_dir / "mechanism.png"),
                "--export-file", str(out_dir / "mechanism.pdf"),
                "--spec-json", str(spec_path),
                "--validation-json", str(work_dir / "val.json"),
                "--provenance-json", str(out_dir / "provenance.json"),
                "--changelog-json", str(out_dir / "edit_changelog.json"),
                "--data-mapping-json", str(out_dir / "perk_kinetics_data_mapping.json"),
                "--export-check-json", str(out_dir / "export_check.json"),
                "--out", str(out_dir / "result.json"),
            ],
        )
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert res["contract_check"]["all_verified"] is True
        summary["tests"]["build_result_contract"] = "PASS"

    # Test 6: Submission package constraints
    pkg_check = verify_submission_constraints(SKILL_ROOT)
    summary["package_constraints"] = pkg_check
    assert pkg_check["ok"], f"Package constraints failed: {pkg_check}"

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
