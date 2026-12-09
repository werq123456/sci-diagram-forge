#!/usr/bin/env python3
"""End-to-end self-test & failure-injection verification suite for sci-diagram-forge v2.

Tests:
  0. Intake Inspection v2: SHA-256 source hashing, tabular anomaly probing, case.json contract.
  1. Mode A (v2): Biological pathway schematic with nested compartment (parent_id), step badges,
     parallel reciprocal edges, live corpus grounding (--intake --strict-grounding), adaptive
     print-scale typography convergence -> strict verdict == PASS (6/6 checkpoints PASS!).
  2. Mode B (v2): Flat single-panel live CSV update parity + multi-panel (grouped_bar with
     show_points & significance + heatmap with colorbar) + SVG data-source-* lineage injection.
  3. Mode C (v2): XLink-safe source-preserving edit on BOTH schematic SVG AND Matplotlib
     multi-panel heatmap SVG (verifying <image xlink:href> & <use xlink:href> survive intact!).
  4. CJK Multi-Panel Diagram: Verifies CJK font fallback, wrapping, zero overlaps, and export.
  5. Failure Injection (5/5 gates): Missing source_ref, polarity-marker contradiction,
     data-legend mismatch, opposing-edge conflict, AND hallucinated entity/value caught by
     live corpus grounding (--strict-grounding).
  6. Dynamic Result Contract Assembly (v2): SHA-256 hashes, corpus_grounding_pct, 6-checkpoint audit.
  7. Submission Package Constraints: <=50 UTF-8 text files, <=500KB/file, <=2MB total, no symlinks.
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

    with tempfile.TemporaryDirectory(prefix="sci_diagram_selftest_v2_") as td:
        tmp = Path(td)
        in_dir = tmp / "input"
        work_dir = tmp / "work"
        out_dir = tmp / "output"
        in_dir.mkdir()
        work_dir.mkdir()
        out_dir.mkdir()

        # Synthetic primary biological text + two CSV tables
        (in_dir / "paper_excerpt.txt").write_text(
            "Figure 3 primary text: EGF (20 ng/mL) binds EGFR at the plasma membrane, activating RAS-RAF-MEK-ERK "
            "signaling in cytosol. Active p-ERK1/2 translocates to the nucleus to induce CCND1 transcription (6 h) "
            "at chromatin target loci. Trametinib (10 nM) directly inhibits MEK1/2. Nuclear DUSP6 mediates negative "
            "feedback inhibiting p-ERK1/2.\n",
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
        csv_rep = in_dir / "replicates.csv"
        csv_rep.write_text(
            "Condition,Group,Viability_pct\n"
            "24h,Vehicle,98.2\n24h,Vehicle,101.4\n24h,Vehicle,99.5\n"
            "24h,Trametinib,64.1\n24h,Trametinib,61.8\n24h,Trametinib,66.0\n"
            "48h,Vehicle,97.6\n48h,Vehicle,100.8\n48h,Vehicle,98.9\n"
            "48h,Trametinib,42.3\n48h,Trametinib,39.7\n48h,Trametinib,44.1\n",
            encoding="utf-8",
        )
        csv_heat = in_dir / "gene_zscores.csv"
        csv_heat.write_text(
            "Gene,Veh_24h,Tram_24h,Tram_48h\n"
            "CCND1,1.82,-0.75,-1.64\n"
            "DUSP6,1.45,-1.12,-1.95\n"
            "MYC,1.21,-0.54,-1.30\n"
            "CDKN1B,-1.10,0.88,1.72\n",
            encoding="utf-8",
        )
        case_json = in_dir / "case.json"
        case_json.write_text(
            json.dumps(
                {
                    "case_id": "selftest-v2-case-01",
                    "title": "Synthetic MAPK Nested Schematic, Multi-Panel Charts & XLink-Safe Editing",
                    "output_contract": {
                        "required": ["case_id", "status", "editable_sources", "exports", "provenance_and_changes", "uncertainties"]
                    },
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        # Test 0: Intake Inspection v2 (SHA-256 hashes + schema + anomaly check)
        intake_path = work_dir / "intake.json"
        run_py("intake_inspect.py", ["--input-dir", str(in_dir), "--out-json", str(intake_path), "--out-md", str(work_dir / "intake.md")])
        intake = json.loads(intake_path.read_text(encoding="utf-8"))
        assert intake["case_id"] == "selftest-v2-case-01"
        assert len(intake["files"]) == 5
        assert len(intake.get("source_hashes", {})) == 5
        summary["tests"]["0_intake_inspect_v2"] = {"status": "PASS", "files": len(intake["files"]), "sha256_hashed": len(intake["source_hashes"])}

        # Test 1 (Mode A v2): Nested compartment + step badges + parallel reciprocal edges + live corpus grounding + adaptive print scale
        spec = {
            "spec_version": "1.0",
            "case_id": "selftest-v2-case-01",
            "title": "EGF-EGFR-MAPK Signaling & Trametinib Inhibition",
            "subtitle": "Nested nuclear chromatin sub-compartment, workflow badges, and adaptive print-scale typography",
            "diagram_type": "mechanism",
            "journal_preset": "nature_double",
            "layout": {"mode": "swimlane", "direction": "LR", "rank_gap": 68, "node_gap": 26},
            "sources": [{"source_id": "S1", "path": "paper_excerpt.txt", "type": "text"}],
            "compartments": [
                {"id": "c_extra", "label": "Extracellular", "kind": "physical", "order": 0, "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "EGF (20 ng/mL)"}},
                {"id": "c_mem", "label": "Plasma Membrane", "kind": "membrane", "order": 1, "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "binds EGFR at the plasma membrane"}},
                {"id": "c_cyto", "label": "Cytosol", "kind": "physical", "order": 2, "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "RAS-RAF-MEK-ERK signaling in cytosol"}},
                {"id": "c_nuc", "label": "Nucleus", "kind": "nucleus", "order": 3, "source_ref": {"file": "paper_excerpt.txt", "locator": "L2", "evidence": "translocates to the nucleus to induce CCND1"}},
                {"id": "c_chrom", "label": "Chromatin Loci", "kind": "module", "parent_id": "c_nuc", "order": 0, "source_ref": {"file": "paper_excerpt.txt", "locator": "L3", "evidence": "induce CCND1 transcription (6 h) at chromatin target loci"}},
            ],
            "nodes": [
                {"id": "egf", "label": "EGF", "role": "stimulus", "step": 1, "compartment_id": "c_extra", "values": [{"metric": "Dose", "value": 20, "unit": "ng/mL"}], "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "EGF (20 ng/mL)"}},
                {"id": "egfr", "label": "EGFR", "subtitle": "RTK dimer", "role": "receptor", "step": 2, "compartment_id": "c_mem", "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "binds EGFR at the plasma membrane"}},
                {"id": "ras_raf", "label": "RAS / RAF", "role": "complex", "compartment_id": "c_cyto", "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "activating RAS-RAF-MEK-ERK"}},
                {"id": "mek", "label": "MEK1/2", "role": "protein", "compartment_id": "c_cyto", "source_ref": {"file": "paper_excerpt.txt", "locator": "L3", "evidence": "inhibits MEK1/2"}},
                {"id": "tram", "label": "Trametinib", "role": "stimulus", "compartment_id": "c_cyto", "values": [{"metric": "Conc", "value": 10, "unit": "nM"}], "source_ref": {"file": "paper_excerpt.txt", "locator": "L3", "evidence": "Trametinib (10 nM)"}},
                {"id": "erk", "label": "p-ERK1/2", "role": "protein", "badge": "P", "compartment_id": "c_cyto", "source_ref": {"file": "paper_excerpt.txt", "locator": "L2", "evidence": "Active p-ERK1/2"}},
                {"id": "ccnd1", "label": "CCND1", "subtitle": "Transcription", "role": "gene", "compartment_id": "c_chrom", "values": [{"metric": "Peak", "value": 6, "unit": "h"}], "source_ref": {"file": "paper_excerpt.txt", "locator": "L2", "evidence": "induce CCND1 transcription (6 h)"}},
                {"id": "dusp6", "label": "DUSP6", "subtitle": "Phosphatase", "role": "protein", "compartment_id": "c_nuc", "source_ref": {"file": "paper_excerpt.txt", "locator": "L3", "evidence": "Nuclear DUSP6 mediates negative feedback"}},
            ],
            "edges": [
                {"id": "e1", "source": "egf", "target": "egfr", "relation": "binds", "label": "Ligand binding", "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "EGF binds EGFR"}},
                {"id": "e2", "source": "egfr", "target": "ras_raf", "relation": "activates", "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "activating RAS-RAF"}},
                {"id": "e3", "source": "ras_raf", "target": "mek", "relation": "modifies", "label": "+P", "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "RAS-RAF-MEK"}},
                {"id": "e4", "source": "tram", "target": "mek", "relation": "inhibits", "label": "10 nM", "source_ref": {"file": "paper_excerpt.txt", "locator": "L3", "evidence": "Trametinib (10 nM) directly inhibits MEK1/2"}},
                {"id": "e5", "source": "mek", "target": "erk", "relation": "modifies", "label": "+P", "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "MEK-ERK"}},
                {"id": "e6", "source": "erk", "target": "ccnd1", "relation": "translocates", "label": "Nuclear import", "source_ref": {"file": "paper_excerpt.txt", "locator": "L2", "evidence": "Active p-ERK1/2 translocates to the nucleus"}},
                {"id": "e7", "source": "erk", "target": "dusp6", "relation": "activates", "source_ref": {"file": "paper_excerpt.txt", "locator": "L3", "evidence": "DUSP6 negative feedback"}},
                {"id": "e8", "source": "dusp6", "target": "erk", "relation": "feedback_negative", "label": "Dephosphorylation", "source_ref": {"file": "paper_excerpt.txt", "locator": "L3", "evidence": "Nuclear DUSP6 mediates negative feedback inhibiting p-ERK1/2"}},
            ],
        }
        spec_path = work_dir / "diagram_spec.json"
        spec_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")

        val_path = work_dir / "val.json"
        run_py("validate_spec.py", ["--spec", str(spec_path), "--input-dir", str(in_dir), "--intake", str(intake_path), "--strict-grounding", "--out", str(val_path)])
        val_res = json.loads(val_path.read_text(encoding="utf-8"))
        assert val_res["verdict"] == "PASS", f"Expected PASS, got {val_res}"
        assert val_res["stats"]["provenance_coverage_pct"] == 100.0
        assert val_res["stats"]["corpus_grounding_pct"] == 100.0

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
                "--validation", str(val_path),
                "--out-png", str(out_dir / "mechanism.png"),
                "--out-pdf", str(out_dir / "mechanism.pdf"),
                "--preset", "nature_double",
                "--out-report", str(out_dir / "export_check.json"),
            ],
        )
        chk = json.loads((out_dir / "export_check.json").read_text(encoding="utf-8"))
        assert chk["verdict"] == "PASS", f"Expected strict PASS (zero warnings!), got {chk['verdict']}: errors={chk['errors']} warnings={chk['warnings']}"
        assert chk["checkpoints_passed"] == 6, f"Expected 6/6 checkpoints PASS, got {chk['checkpoints']}"
        assert chk["svg_audit"]["node_overlaps"] == []
        assert chk["svg_audit"]["polarity_violations"] == []
        summary["tests"]["1_mode_a_nested_and_print_scale"] = {
            "verdict": chk["verdict"],
            "checkpoints": f"{chk['checkpoints_passed']}/{chk['checkpoints_total']}",
            "effective_min_font_pt": chk["svg_audit"]["print_scale_at_preset_width_mm"]["effective_min_font_pt"],
            "corpus_grounding_pct": val_res["stats"]["corpus_grounding_pct"],
            "png_backend": chk["export"]["png"]["backend"],
            "pdf_backend": chk["export"]["pdf"]["backend"],
        }

        # Test 2 (Mode B v2): Backward-compatible flat redraw + v2 multi-panel (grouped_bar + heatmap) with SVG lineage
        df_cfg = {
            "case_id": "selftest-v2-case-01",
            "data_file": "dose_response.csv",
            "x_column": "Time_h",
            "y_column": "pERK_Rel",
            "category_column": "Treatment",
            "error_column": "SEM",
            "error_definition": "Mean ± SEM",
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

        csv_v1.write_text(
            csv_v1.read_text(encoding="utf-8")
            + "0,Selumetinib 50nM,1.00,0.05\n2,Selumetinib 50nM,0.75,0.08\n6,Selumetinib 50nM,0.51,0.06\n",
            encoding="utf-8",
        )
        run_py("render_data_figure.py", ["--config", str(df_cfg_path), "--out-dir", str(out_dir), "--base-dir", str(in_dir)])
        map2 = json.loads((out_dir / "perk_kinetics_data_mapping.json").read_text(encoding="utf-8"))
        assert map2["parity_check"]["exact_parity"] is True
        assert map2["parity_check"]["data_categories_count"] == 3

        # Multi-panel (Panel A: grouped_bar + strip points + sig bracket; Panel B: Z-score heatmap)
        mp_cfg = {
            "case_id": "selftest-v2-case-01",
            "title": "Trametinib Viability & Downstream MAPK Gene Expression",
            "journal_preset": "nature_double",
            "palette": "okabe_ito",
            "layout": {"rows": 1, "cols": 2, "width_ratios": [1.1, 1.0]},
            "output_stem": "multipanel_data",
            "panels": [
                {
                    "panel_id": "panel_viab",
                    "panel_label": "A",
                    "title": "Cell Viability Across Timepoints",
                    "data_file": "replicates.csv",
                    "chart_type": "grouped_bar",
                    "x_column": "Condition",
                    "y_column": "Viability_pct",
                    "category_column": "Group",
                    "error_mode": "sd",
                    "error_definition": "Mean ± SD (n=3)",
                    "show_points": True,
                    "x_label": "Treatment Duration",
                    "y_label": "Cell Viability",
                    "y_unit": "%",
                    "significance": [
                        {"x_group": "48h", "group_a": "Vehicle", "group_b": "Trametinib", "label": "***", "p_value": 0.0004}
                    ],
                },
                {
                    "panel_id": "panel_heat",
                    "panel_label": "B",
                    "title": "Target Gene Z-Score Matrix",
                    "data_file": "gene_zscores.csv",
                    "chart_type": "heatmap",
                    "row_label_column": "Gene",
                    "value_columns": ["Veh_24h", "Tram_24h", "Tram_48h"],
                    "colorbar_label": "Expression Z-score",
                    "center_zero": True,
                },
            ],
        }
        mp_cfg_path = work_dir / "mp_cfg.json"
        mp_cfg_path.write_text(json.dumps(mp_cfg, indent=2), encoding="utf-8")
        run_py("render_data_figure.py", ["--config", str(mp_cfg_path), "--out-dir", str(out_dir), "--base-dir", str(in_dir)])
        mp_map = json.loads((out_dir / "multipanel_data_data_mapping.json").read_text(encoding="utf-8"))
        mp_svg_txt = (out_dir / "multipanel_data.svg").read_text(encoding="utf-8")
        assert mp_map["svg_lineage_injection"]["svg_groups_stamped"] > 0
        assert "data-source-sha256" in mp_svg_txt
        assert "ns1:href" not in mp_svg_txt and "ns0:href" not in mp_svg_txt
        summary["tests"]["2_mode_b_10type_multipanel_and_lineage"] = {
            "status": "PASS",
            "live_csv_update": "2->3 categories exact_parity=true",
            "multipanel_glyphs_stamped": mp_map["svg_lineage_injection"]["svg_groups_stamped"],
        }

        # Test 3 (Mode C v2): XLink-safe edit on BOTH schematic SVG AND Matplotlib multi-panel heatmap SVG
        edit_ops = {
            "edit_version": "2.0",
            "source_svg": str(svg_path),
            "case_id": "selftest-v2-case-01",
            "operations": [
                {
                    "op": "update_text",
                    "target_id": "node-label-tram",
                    "new_text": "Trametinib (GSK1120212)",
                    "auto_expand_box": True,
                    "reason": "Clarify canonical compound identifier.",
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
                    "reason": "Sync treatment swatches with updated 3-group CSV.",
                    "source_ref": {"file": "dose_response.csv", "locator": "Treatment col", "evidence": "3 unique treatments"},
                },
                {
                    "op": "apply_journal_style",
                    "journal_preset": "cell_full",
                    "reason": "Switch schematic typography preset to Cell.",
                    "source_ref": {"file": "case.json", "locator": "style", "evidence": "journal style update"},
                },
            ],
        }
        ops_path = work_dir / "edit_ops.json"
        ops_path.write_text(json.dumps(edit_ops, indent=2), encoding="utf-8")
        edited_svg = out_dir / "mechanism_edited.svg"
        run_py("edit_svg.py", ["--svg", str(svg_path), "--ops", str(ops_path), "--out-svg", str(edited_svg), "--out-changelog", str(out_dir / "edit_changelog.json")])
        chg = json.loads((out_dir / "edit_changelog.json").read_text(encoding="utf-8"))
        assert chg["operations_applied"] == 4
        assert chg["xlink_namespace_registered"] is True
        edited_text = edited_svg.read_text(encoding="utf-8")
        assert "Trametinib (GSK1120212)" in edited_text and "tee_bar" in edited_text and "Selumetinib 50nM" in edited_text

        # Now edit Matplotlib multi-panel heatmap SVG and verify xlink:href survives 100%!
        chart_ops = {
            "edit_version": "2.0",
            "source_svg": str(out_dir / "multipanel_data.svg"),
            "case_id": "selftest-v2-case-01",
            "operations": [
                {
                    "op": "replace_text",
                    "match_text": "Target Gene Z-Score Matrix",
                    "new_text": "MAPK Target Z-Score Matrix (n=3)",
                    "reason": "Annotate sample size in panel B title.",
                    "source_ref": {"file": "gene_zscores.csv", "locator": "header", "evidence": "3 conditions"},
                },
                {
                    "op": "replace_color",
                    "old_color": "#0072B2",
                    "new_color": "#3C5488",
                    "reason": "Switch Vehicle bar color to Nature NPG navy.",
                    "source_ref": {"file": "replicates.csv", "locator": "Group=Vehicle", "evidence": "NPG remap"},
                },
                {
                    "op": "set_transparent_background",
                    "transparent": True,
                    "reason": "Prepare transparent slide export.",
                    "source_ref": {"file": "case.json", "locator": "export", "evidence": "transparent bg"},
                },
                {
                    "op": "verify_legend_against_table",
                    "data_file": str(csv_rep),
                    "category_column": "Group",
                    "reason": "Confirm all CSV groups remain present in edited SVG.",
                    "source_ref": {"file": "replicates.csv", "locator": "Group col", "evidence": "Vehicle, Trametinib"},
                },
            ],
        }
        chart_ops_path = work_dir / "chart_ops.json"
        chart_ops_path.write_text(json.dumps(chart_ops, indent=2), encoding="utf-8")
        edited_chart_svg = out_dir / "multipanel_data_edited.svg"
        run_py("edit_svg.py", ["--svg", str(out_dir / "multipanel_data.svg"), "--ops", str(chart_ops_path), "--out-svg", str(edited_chart_svg), "--out-changelog", str(out_dir / "chart_edit_changelog.json")])
        edited_chart_txt = edited_chart_svg.read_text(encoding="utf-8")
        assert "MAPK Target Z-Score Matrix (n=3)" in edited_chart_txt
        assert "xlink:href=" in edited_chart_txt
        assert "ns1:href=" not in edited_chart_txt and "ns0:href=" not in edited_chart_txt
        assert "<image" in edited_chart_txt
        summary["tests"]["3_mode_c_xlink_safe_editing"] = {
            "schematic_ops_applied": chg["operations_applied"],
            "chart_svg_xlink_preserved": True,
            "chart_heatmap_image_preserved": True,
        }

        # Test 4: CJK Multi-Panel Schematic
        cjk_spec = {
            "spec_version": "1.0",
            "case_id": "selftest-v2-cjk",
            "title": "细胞信号转导与反馈调控机制示意图",
            "diagram_type": "multi_panel",
            "journal_preset": "grant_proposal",
            "layout": {"mode": "multi_panel", "direction": "LR"},
            "sources": [{"source_id": "S1", "path": "paper_excerpt.txt", "type": "text"}],
            "panels": [
                {"id": "pA", "label": "A", "title": "上游激活通路", "row": 0, "col": 0, "direction": "LR"},
                {"id": "pB", "label": "B", "title": "负反馈抑制环路", "row": 0, "col": 1, "direction": "TB"},
            ],
            "nodes": [
                {"id": "c1", "label": "表皮生长因子 EGF", "role": "stimulus", "panel_id": "pA", "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "EGF"}},
                {"id": "c2", "label": "受体 EGFR", "role": "receptor", "panel_id": "pA", "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "EGFR"}},
                {"id": "c3", "label": "磷酸化 ERK1/2", "role": "protein", "panel_id": "pB", "source_ref": {"file": "paper_excerpt.txt", "locator": "L2", "evidence": "p-ERK1/2"}},
                {"id": "c4", "label": "磷酸酶 DUSP6", "role": "protein", "panel_id": "pB", "source_ref": {"file": "paper_excerpt.txt", "locator": "L3", "evidence": "DUSP6"}},
            ],
            "edges": [
                {"id": "ce1", "source": "c1", "target": "c2", "relation": "binds", "label": "结合", "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "EGF binds EGFR"}},
                {"id": "ce2", "source": "c3", "target": "c4", "relation": "activates", "label": "诱导表达", "source_ref": {"file": "paper_excerpt.txt", "locator": "L3", "evidence": "DUSP6"}},
                {"id": "ce3", "source": "c4", "target": "c3", "relation": "feedback_negative", "label": "去磷酸化", "source_ref": {"file": "paper_excerpt.txt", "locator": "L3", "evidence": "DUSP6 inhibits p-ERK1/2"}},
            ],
        }
        cjk_spec_p = work_dir / "cjk_spec.json"
        cjk_spec_p.write_text(json.dumps(cjk_spec, ensure_ascii=False, indent=2), encoding="utf-8")
        run_py("render_schematic.py", ["--spec", str(cjk_spec_p), "--out-svg", str(out_dir / "cjk.svg"), "--out-geometry", str(work_dir / "cjk_geom.json")])
        run_py("export_and_check.py", ["--svg", str(out_dir / "cjk.svg"), "--geometry", str(work_dir / "cjk_geom.json"), "--out-png", str(out_dir / "cjk.png"), "--preset", "grant_proposal", "--out-report", str(out_dir / "cjk_check.json")])
        cjk_chk = json.loads((out_dir / "cjk_check.json").read_text(encoding="utf-8"))
        assert cjk_chk["verdict"] != "FAIL"
        assert cjk_chk["svg_audit"]["node_overlaps"] == []
        summary["tests"]["4_cjk_multipanel_schematic"] = {"verdict": cjk_chk["verdict"], "needs_cjk": cjk_chk["svg_audit"]["needs_cjk"]}

        # Test 5: 5 Adversarial Failure-Injection Gates (all MUST FAIL validate_spec.py)
        # 5a: Missing source_ref
        bad_prov = copy.deepcopy(spec)
        del bad_prov["nodes"][0]["source_ref"]
        (work_dir / "bad_prov.json").write_text(json.dumps(bad_prov), encoding="utf-8")
        run_py("validate_spec.py", ["--spec", str(work_dir / "bad_prov.json")], expect_ok=False)

        # 5b: Negative relation forced to pointed arrow
        bad_pol = copy.deepcopy(spec)
        bad_pol["edges"][3]["style"] = {"marker_end": "arrow_filled"}
        (work_dir / "bad_pol.json").write_text(json.dumps(bad_pol), encoding="utf-8")
        run_py("validate_spec.py", ["--spec", str(work_dir / "bad_pol.json")], expect_ok=False)

        # 5c: Data-legend category mismatch
        bad_leg = copy.deepcopy(spec)
        bad_leg["data_binding"] = {
            "data_file": "dose_response.csv",
            "category_column": "Treatment",
            "legend_items": [{"category": "Vehicle", "label": "Vehicle", "color": "#0072B2"}],
        }
        (work_dir / "bad_leg.json").write_text(json.dumps(bad_leg), encoding="utf-8")
        run_py("validate_spec.py", ["--spec", str(work_dir / "bad_leg.json"), "--input-dir", str(in_dir)], expect_ok=False)

        # 5d: Unlabeled opposing polarities on identical pair
        bad_conflict = copy.deepcopy(spec)
        bad_conflict["edges"].append(
            {"id": "e_conflict", "source": "tram", "target": "mek", "relation": "activates", "source_ref": {"file": "paper_excerpt.txt", "locator": "L3", "evidence": "conflict test"}}
        )
        (work_dir / "bad_conflict.json").write_text(json.dumps(bad_conflict), encoding="utf-8")
        run_py("validate_spec.py", ["--spec", str(work_dir / "bad_conflict.json")], expect_ok=False)

        # 5e: Hallucinated gene & concentration caught by live corpus grounding!
        bad_halluc = copy.deepcopy(spec)
        bad_halluc["nodes"].append(
            {
                "id": "fake_g",
                "label": "FAKEGENE99",
                "role": "gene",
                "compartment_id": "c_nuc",
                "values": [{"metric": "Dose", "value": 999, "unit": "mM"}],
                "source_ref": {"file": "paper_excerpt.txt", "locator": "L1", "evidence": "invented"},
            }
        )
        (work_dir / "bad_halluc.json").write_text(json.dumps(bad_halluc), encoding="utf-8")
        run_py("validate_spec.py", ["--spec", str(work_dir / "bad_halluc.json"), "--input-dir", str(in_dir), "--intake", str(intake_path), "--strict-grounding"], expect_ok=False)
        summary["tests"]["5_failure_injection_5_gates"] = "PASS (5/5 caught including live corpus hallucination)"

        # Test 6: Dynamic output_contract assembly v2
        run_py(
            "build_result.py",
            [
                "--case-json", str(case_json),
                "--status", "completed",
                "--intake-json", str(intake_path),
                "--editable-source", str(svg_path),
                "--editable-source", str(edited_svg),
                "--export-file", str(out_dir / "mechanism.png"),
                "--export-file", str(out_dir / "mechanism.pdf"),
                "--spec-json", str(spec_path),
                "--validation-json", str(val_path),
                "--provenance-json", str(out_dir / "provenance.json"),
                "--changelog-json", str(out_dir / "edit_changelog.json"),
                "--data-mapping-json", str(out_dir / "multipanel_data_data_mapping.json"),
                "--export-check-json", str(out_dir / "export_check.json"),
                "--out", str(out_dir / "result.json"),
            ],
        )
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert res["contract_check"]["all_verified"] is True
        assert res["provenance_and_changes"]["corpus_grounding_pct"] == 100.0
        assert res["export_check"]["checkpoints_passed"] == 6
        assert len(res["source_hashes"]) >= 5
        summary["tests"]["6_build_result_v2_contract"] = "PASS"

    # Test 7: Harbor package constraints
    pkg_check = verify_submission_constraints(SKILL_ROOT)
    summary["package_constraints"] = pkg_check
    assert pkg_check["ok"], f"Package constraints failed: {pkg_check}"

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
