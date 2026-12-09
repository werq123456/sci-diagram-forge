---
name: sci-diagram-forge
description: Source-bound scientific diagram generation, 10-type source-data figure redraw, and xlink-safe source-preserving SVG editing with live corpus grounding, polarity-grammar enforcement, nested compartment layout, adaptive print-scale typography, and 6-checkpoint automated preflight QA.
---

# Scientific Diagram Generation & Source-Preserving Editing (`sci-diagram-forge` v2)

Use this skill whenever tasked with generating, redrawing, or editing scientific schematics (`editable_relationship_schematic`), biological mechanism diagrams, experimental workflows, structural/hierarchical architectures, or source-data-bound figures while preserving editable vector sources, live corpus grounding, and publication export compliance.

## 0. Locate Skill Root & Non-Negotiable Rules

```bash
export SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
[ -d "$SKILL_DIR/scripts" ] || export SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
mkdir -p /app/work /app/output
```

### Hard Rules (Never Violate)
1. **Primary Files Are Ground Truth**: Read `/input/case.json`, `task.md`, `environment/resources.yaml`, and every attached primary file (PDF text & tables, CSV/TSV/XLSX, SVG, JSON, PPTX/DOCX) in full. **Never** infer or fabricate genes, proteins, concentrations, timepoints, units, `n` counts, p-values, or pathways from noisy metadata or domain guesses.
2. **Strict Polarity & Structural Grammar**:
   - Negative interactions (`inhibits`, `represses`, `blocks`, `feedback_negative`, `indirect_inhibits`) MUST use a **blunt T-bar** (`tee_bar`), never a pointed arrow.
   - Positive interactions (`activates`, `promotes`, `feedback_positive`, `indirect_activates`) MUST use a **pointed arrow**, never a T-bar.
   - Physical binding (`binds`) is **non-directional** (symmetric endpoints), never a single directional arrow.
   - Containment / subcellular localization / phase grouping MUST use **compartment enclosures** (including nested `parent_id` compartments, double-bilayer `membrane`, double-dashed `nucleus`), not flat sibling arrows.
3. **Live Corpus Grounding & 100% Provenance**: Every node, edge, compartment, quantitative value, unit, and legend item MUST carry a real `source_ref` (`file`, `locator`, `evidence`) AND pass live corpus grounding against `/app/work/intake_report.json`. Log missing or conflicting facts honestly in `uncertainties`.
4. **Always Deliver BOTH Editable Sources AND Rendered Previews**:
   - Editable vector source: layered `.svg` with semantic `<g>` groups and selectable `<text>` (never outlined paths), plus `diagram_spec.json` / `edit_ops.json` / `*_data_mapping.json`.
   - Rendered previews: real vector `.pdf` (selectable text) and `.png` (≥300 DPI) under `/app/output`.
   - If the workorder explicitly specifies Office (`.pptx`/`.docx`) or LaTeX/TikZ (`.tex`), keep native editable objects and export real `.pdf` + `.png` previews.
5. **Early-Save & QA Closure Discipline**: Produce a valid end-to-end editable `.svg`, `.pdf`, `.png`, and `/app/output/result.json` within your first ~15 turns, then iterate using the 6-checkpoint QA report until `verdict == "PASS"` so time/request limits never leave an incomplete `/app/output`.

---

## 1. Step-by-Step Execution Workflow

### Step 1 — Evidence-First Intake, SHA-256 Hashing & Environment Discovery

```bash
python3 "$SKILL_DIR/scripts/intake_inspect.py" \
  --input-dir /input \
  --out-json /app/work/intake_report.json \
  --out-md /app/work/intake_summary.md
```

Inspect `/app/work/intake_summary.md` and `/app/work/intake_report.json` immediately:
- Capture exact `case_id` and every required field in `output_contract` (`/input/case.json`).
- Read full extracted primary PDF text & extracted PDF tables (if >30k chars or scanned/image-only, read remaining pages via `fitz`/`pdftotext` or `pdftoppm` + `tesseract`).
- Record exact CSV/TSV/XLSX columns, unique categories, units, missing-value/log-span flags, and SHA-256 hashes.
- Record existing `.svg` layer IDs, `<text>` IDs, `<marker>` defs, and hex colors before any edit.
- **Resolve label conflicts via primary sources**: If metadata tags contradict primary paper text or tables, obey the primary source and log the discrepancy in `uncertainties`.

### Step 2 — Choose / Combine Execution Modes

| Input / Workorder Pattern | Mode | Primary Scripts | Key Deliverables |
|---|---|---|---|
| Primary paper/PDF/text/spec requesting a biological mechanism, `editable_relationship_schematic`, workflow, architecture, or multi-panel diagram | **Mode A: Source-Bound Schematic** | `validate_spec.py` + `render_schematic.py` | `diagram_spec.json`, layered `.svg` (adaptive print scale), `provenance.json`, `layout_geometry.json` |
| Actual CSV/TSV/XLSX/JSON table requesting a data-bound chart (single- or multi-panel) or data-updated redraw | **Mode B: 10-Type Data Figure** | `render_data_figure.py` | `.svg` (`fonttype=none` + `data-source-*`), `.pdf` (`fonttype=42`), `.png` (300+ DPI), `*_data_mapping.json` |
| Existing editable `.svg` (schematic OR Matplotlib/ggplot2 chart) + revision workorder / errata / table update requiring **source-preserving edit** | **Mode C: XLink-Safe In-Place Edit** | `edit_svg.py` | Patched `.svg` (>90% untouched XML preserved, `xlink:href` intact), `edit_changelog.json` |

---

### Mode A — Source-Bound Editable Relationship Schematic

1. **Author `/app/work/diagram_spec.json`** (`$SKILL_DIR/schemas/diagram_spec.schema.json`, `$SKILL_DIR/references/relation_grammar.json`):
   - Register every real file under `sources`.
   - Use `panels` (`A`, `B`, `C`) for multi-part figures and `compartments` (`kind`: `physical`, `membrane`, `nucleus`, `stage`, `module`; supports nested `parent_id` and `order`) for subcellular localization or phases.
   - Define each `node` with `id`, `label`, optional concise `subtitle`, semantic `role` (`gene`, `protein`, `complex`, `metabolite`, `receptor`, `process`, `decision`, `stimulus`, `data`, `outcome`, `apparatus`, `entity`), optional `step`/`badge` corner marker, `compartment_id`/`panel_id`, explicit `values` (`[{metric, value, unit, source_ref}]`), and mandatory `source_ref`.
   - Define each `edge` with `id`, `source`, `target`, canonical `relation` (`activates`, `inhibits`, `indirect_activates`, `indirect_inhibits`, `sequence`, `converts`, `modifies`, `binds`, `translocates`, `bidirectional`, `feedback_positive`, `feedback_negative`, `associates`), concise `label`, and mandatory `source_ref`. Parallel/reciprocal edges on the same pair auto-separate cleanly.
   - Pick `journal_preset` (`nature_double`, `nature_single`, `cell_full`, `science_double`, `ieee_double`, `grant_proposal`, `slide_16x9`).

2. **Run the Hard Scientific + Live Corpus Grounding Gate** (must NOT return `FAIL`):
   ```bash
   python3 "$SKILL_DIR/scripts/validate_spec.py" \
     --spec /app/work/diagram_spec.json \
     --input-dir /input \
     --intake /app/work/intake_report.json \
     --out /app/work/spec_validation.json
   ```
   Review `corpus_grounding_pct` and any flagged ungrounded entity/number warnings; fix every hallucinated or misspelled label/unit before compiling!

3. **Compile to Layered Editable SVG** (with adaptive print-scale typography convergence):
   ```bash
   python3 "$SKILL_DIR/scripts/render_schematic.py" \
     --spec /app/work/diagram_spec.json \
     --out-svg /app/output/diagram.svg \
     --out-geometry /app/work/layout_geometry.json \
     --out-provenance /app/output/provenance.json
   cp /app/work/diagram_spec.json /app/output/diagram_spec.json
   ```

---

### Mode B — 10-Type Multi-Panel Source-Data-Bound Figure Engine

1. **Author `/app/work/data_figure_config.json`**:
   - Supports flat single-panel config OR multi-panel `panels: [...]` with `layout: {rows, cols, width_ratios, height_ratios}`.
   - **10 chart types**: `bar`, `grouped_bar`, `stacked_bar`, `line`, `scatter`, `box`, `violin`, `heatmap`, `volcano`, `dotplot`.
   - Always bind exact `data_file` + real column names, explicit units (`x_unit`, `y_unit`, `colorbar_unit`), `error_mode` (`column`/`sd`/`sem`/`ci95`/`none`) + `error_definition` string, `show_points: true` on small-n bars/boxes, `show_n: true`, optional `filter` rows, and source-grounded `significance` brackets.
2. **Render Editable Vector SVG (with `data-source-*` DOM Lineage) + PDF + 300 DPI PNG**:
   ```bash
   python3 "$SKILL_DIR/scripts/render_data_figure.py" \
     --config /app/work/data_figure_config.json \
     --out-dir /app/output \
     --base-dir /input
   ```
3. Verify `parity_check.exact_parity == true` and `svg_lineage_injection.svg_groups_stamped > 0` in `/app/output/*_data_mapping.json`.

---

### Mode C — Non-Destructive XLink-Safe Source-Preserving SVG Edit

Works on BOTH semantic schematics and external Matplotlib/ggplot2/Inkscape SVGs (preserves `<use xlink:href>` and `<image xlink:href>` without namespace corruption):
1. Author `/app/work/edit_ops.json` (`$SKILL_DIR/schemas/edit_ops.schema.json`). Supported ops:
   - `update_text` (in-place label/unit fix with `auto_expand_box: true`) & `replace_text` (exact or substring replacement across chart labels)
   - `replace_marker` (fixes polarity, e.g., switching erroneous arrow to `inhibits` T-bar with SVG `<defs>` marker)
   - `replace_color` (`old_color` → `new_color` across attrs & inline CSS `style`)
   - `apply_journal_style` (`journal_preset` font stack update), `set_transparent_background`
   - `update_style`, `update_attr`, `move_element`, `resize_box`, `remove_element`, `add_text`/`add_annotation_text`/`add_rect`/`add_path`
   - `sync_data_legend` & `verify_legend_against_table` (table-to-legend parity enforcement)
   Every op MUST include `reason` and `source_ref`.
2. Apply patch & verify diff:
   ```bash
   python3 "$SKILL_DIR/scripts/edit_svg.py" \
     --svg /input/original.svg \
     --ops /app/work/edit_ops.json \
     --out-svg /app/output/diagram_edited.svg \
     --out-changelog /app/output/edit_changelog.json
   ```

---

### Step 3 — Multi-Format Export & 6-Checkpoint Publication QA

```bash
python3 "$SKILL_DIR/scripts/export_and_check.py" \
  --svg /app/output/diagram.svg \
  --geometry /app/work/layout_geometry.json \
  --validation /app/work/spec_validation.json \
  --out-png /app/output/diagram.png \
  --out-pdf /app/output/diagram.pdf \
  --preset nature_double \
  --dpi 300 \
  --out-report /app/output/export_check.json
```
(Pass `--data-mapping /app/output/*_data_mapping.json` for Mode B figures.)

Verify all **6 checkpoints** (`1_entities_and_grounding`, `2_polarity_and_grammar`, `3_spatial_layout_and_collisions`, `4_legend_and_data_parity`, `5_editable_source_and_lineage`, `6_export_and_journal_compliance`) reach `PASS`. If any warning/error appears in `actionable_fixes`, run 1–2 repair passes (`rank_gap`/`node_gap`/`route`/`journal_preset` or targeted `edit_svg.py` patch) and re-verify. Visually inspect the rendered `.png` if a vision viewer is available.

---

### Step 4 — Assemble & Verify `/app/output/result.json`

```bash
python3 "$SKILL_DIR/scripts/build_result.py" \
  --case-json /input/case.json \
  --status completed \
  --summary "Concise factual summary of generated/edited deliverables, corpus grounding, and 6-checkpoint QA." \
  --intake-json /app/work/intake_report.json \
  --editable-source /app/output/diagram.svg \
  --editable-source /app/output/diagram_spec.json \
  --export-file /app/output/diagram.pdf \
  --export-file /app/output/diagram.png \
  --spec-json /app/output/diagram_spec.json \
  --validation-json /app/work/spec_validation.json \
  --provenance-json /app/output/provenance.json \
  --export-check-json /app/output/export_check.json \
  --out /app/output/result.json
```

Pass `--extra-fields /app/work/extra_fields.json` for any custom `output_contract` keys, and verify `contract_check.all_verified == true`.

## 2. Exception & Edge-Case Playbook

Consult `$SKILL_DIR/references/troubleshooting.md` for full recovery commands:
- **Missing/contradictory primary data**: Never guess missing entities, concentrations, or stats; set `--status partial` and cite exact gaps/conflicts in `--uncertainty`.
- **Scanned PDF**: Render pages via `pdftoppm -png -r 300` + `tesseract` OCR (or inspect images directly) before authoring specs.
- **Missing CJK / journal fonts**: `font_utils.py` resolves installed fallbacks automatically; record substitutions in `uncertainties`.
- **Exporter fallback chain**: `inkscape` → `rsvg-convert` → `cairosvg` → headless `chromium`/`chrome`/`msedge` → `playwright` → `pymupdf` → `pdftoppm`. Report honest failure if no exporter can render a requested format.
