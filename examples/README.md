# Minimal Worked Examples (Illustrative Only)

> **IMPORTANT**: Everything in `examples/` is a **synthetic illustrative example** designed purely to demonstrate the Skill's interfaces, command workflow, and output structure. None of these files are official hidden test cases, whiteboards, or pre-computed answers.

## Included Examples

1. **Mode A — Source-Bound Editable Biological Mechanism Schematic**
   - Input IR: `case_mechanism_spec.json` (EGF–EGFR–MAPK pathway with subcellular compartments, quantitative dose/time values, Trametinib inhibition T-bar, and DUSP6 negative feedback loop; every element carries a `source_ref`).
   - Illustrative editable SVG output: `case_mechanism_example.svg` (UTF-8 layered SVG with selectable `<text>` elements and embedded `data-source-*` attributes).
   - Run:
     ```bash
     python3 scripts/validate_spec.py --spec examples/case_mechanism_spec.json
     python3 scripts/render_schematic.py --spec examples/case_mechanism_spec.json \
       --out-svg /tmp/mech.svg --out-geometry /tmp/geom.json --out-provenance /tmp/prov.json
     python3 scripts/export_and_check.py --svg /tmp/mech.svg --geometry /tmp/geom.json \
       --out-png /tmp/mech.png --out-pdf /tmp/mech.pdf --preset nature_double --out-report /tmp/check.json
     ```

2. **Mode B — Source-Data-Bound Editable Chart & Redraw**
   - Input data table: `case_data_table.csv`
   - Mapping config: `case_data_config.json`
   - Run:
     ```bash
     python3 scripts/render_data_figure.py --config examples/case_data_config.json --out-dir /tmp/data_out --base-dir examples
     ```
   - Produces editable vector SVG (`svg.fonttype=none`), selectable-text PDF (`pdf.fonttype=42`), 300+ DPI PNG, and `perk_kinetics_data_mapping.json` verifying exact category-to-legend parity.

3. **Mode C — Non-Destructive Source-Preserving SVG Edit**
   - Patch specification: `case_edit_ops.json` (updates compound label with automatic box expansion, updates edge polarity marker safely, and syncs data legend from CSV).
   - Run:
     ```bash
     python3 scripts/edit_svg.py --svg examples/case_mechanism_example.svg \
       --ops examples/case_edit_ops.json --out-svg /tmp/mech_edited.svg --out-changelog /tmp/changelog.json
     ```

4. **Structured Output Contract Sample**
   - Illustrative output JSON: `case_result_example.json` (demonstrating honest `status`, `editable_sources`, `exports`, `provenance_and_changes`, `export_check`, and `uncertainties`).
