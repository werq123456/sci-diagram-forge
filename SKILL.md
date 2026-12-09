---
name: sci-diagram-forge
description: Source-bound scientific diagram generation, data-driven figure redraw, and source-preserving SVG editing with strict provenance traceability, biological/structural relation grammar enforcement, layered editable SVG/PDF/PNG export, and automated geometric/visual/journal preflight verification.
---

# Scientific Diagram Generation & Source-Preserving Editing (`sci-diagram-forge`)

Use this skill whenever tasked with generating, redrawing, or editing scientific schematics, biological mechanism diagrams, experimental workflows, structural/hierarchical architectures, or source-data-bound figures while preserving editable sources, strict provenance, and publication export compliance.

## 0. Locate Skill Root & Non-Negotiable Rules

Resolve `SKILL_DIR` dynamically (defaults to `/skills/weekly-skill` inside the evaluation container):

```bash
export SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
[ -d "$SKILL_DIR/scripts" ] || export SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
mkdir -p /app/work /app/output
```

### Hard Rules (Never Violate)
1. **Actual Files Are Ground Truth**: Always read `/input/case.json`, `task.md`, `environment/resources.yaml`, and every attached primary file (PDF, CSV/TSV/XLSX, SVG, JSON, PPTX/DOCX). **Never** infer or fabricate genes, proteins, concentrations, timepoints, units, `n` counts, or relationships from noisy metadata or domain labels.
2. **Strict Polarity & Structural Grammar**:
   - Negative interactions (`inhibits`, `represses`, `blocks`, `feedback_negative`) MUST render with a **blunt T-bar** (`tee_bar`), never a pointed arrow.
   - Positive interactions (`activates`, `promotes`, `feedback_positive`) MUST render with a **pointed arrow**, never a T-bar.
   - Physical binding (`binds`) is **non-directional** (symmetric endpoints), never a single directional arrow.
   - Containment / subcellular localization / phase grouping MUST use **compartment enclosures**, not flat sibling arrows.
3. **100% Source Traceability**: Every node, edge, compartment, numeric value, unit, and legend item must cite a real `source_ref` (`file`, `locator`, `evidence`). Missing or conflicting facts must be recorded honestly in `uncertainties`—never guessed.
4. **Always Deliver Both Editable Source AND Real Rendered Previews**:
   - Editable vector source: layered `.svg` with semantic `<g id="layer-...">` groups and selectable `<text>` elements (never converted to paths), plus its structured `diagram_spec.json` / `edit_ops.json` / `data_mapping.json`.
   - Rendered exports: real `.pdf` (vector, selectable text) and `.png` (≥300 DPI) previews under `/app/output`.
   - If the case explicitly specifies Office (`.pptx`/`.docx`) or LaTeX/TikZ (`.tex`), keep native editable text/shapes and render real `.pdf` + `.png` previews via `libreoffice` or `xelatex`/`pdflatex` + `pdftoppm`/`pymupdf`.
5. **Save Honest Deliverables Early & Refine Incrementally**: Within your first ~15–20 turns, produce a valid end-to-end editable SVG, rendered PNG/PDF, and `/app/output/result.json`. Then iterate on layout polish, label accuracy, and preflight checks so budget/time exhaustion never leaves an empty `/app/output`.

---

## 1. Step-by-Step Execution Workflow

### Step 1 — Evidence-First Intake & Environment Discovery
Run `intake_inspect.py` first to extract actual PDF text, tabular schemas/categories, existing SVG DOMs, installed fonts, and available rendering backends:

```bash
python3 "$SKILL_DIR/scripts/intake_inspect.py" \
  --input-dir /input \
  --out-json /app/work/intake_report.json \
  --out-md /app/work/intake_summary.md
```

Immediately inspect `/app/work/intake_summary.md` and `/app/work/intake_report.json`:
- Record exact `case_id` and every field required by `output_contract` in `/input/case.json`.
- Read full extracted text for primary PDFs/documents (if a PDF has >30k chars or is scanned/image-only, read remaining pages directly via `fitz`/`pdftotext` or run `pdftoppm` + `tesseract` OCR).
- Note exact column names, unique categories, units, and numeric bounds from every CSV/TSV/XLSX file.
- Note exact layer IDs, `<text>` IDs, `<marker>` definitions, and `viewBox` from any existing `.svg`.
- **Verify against labels**: If `case.json` metadata/tags disagree with the actual attached primary source (e.g., paper text or data table), follow the actual primary source and log the discrepancy in `uncertainties`.

### Step 2 — Choose Execution Mode (Can Combine Multiple Modes for Multi-Part Cases)

| Case Input Pattern | Mode to Run | Primary Script | Key Outputs |
|---|---|---|---|
| Primary paper/PDF/text/spec asking to create a mechanism, relationship schematic (`editable_relationship_schematic`), workflow, architecture, or multi-panel diagram | **Mode A: Source-Bound Schematic Compilation** | `validate_spec.py` + `render_schematic.py` | `diagram_spec.json`, layered `.svg`, `provenance.json`, `layout_geometry.json` |
| Actual CSV/TSV/XLSX/JSON source table asking for a data-bound chart/figure or data-updated redraw with strict legend parity | **Mode B: Source-Data-Bound Figure Engine** | `render_data_figure.py` | `.svg` (`fonttype=none`), `.pdf` (`fonttype=42`), `.png` (300+ DPI), `data_mapping.json` |
| Existing editable `.svg` (or XML/Office/LaTeX) + revision workorder / errata / updated data table requiring **source-preserving edit** | **Mode C: Non-Destructive Source-Preserving Edit** | `edit_svg.py` | Patched `.svg` (untouched layers preserved), `edit_changelog.json` |

---

### Mode A — Source-Bound Editable Schematic Generation

1. **Author `/app/work/diagram_spec.json`** conforming to `$SKILL_DIR/schemas/diagram_spec.schema.json` and `$SKILL_DIR/references/relation_grammar.json`:
   - Register every real file read under `sources`.
   - Define `panels` (for multi-panel `A`/`B`/`C` figures) and `compartments` (`kind`: `physical`, `membrane`, `nucleus`, `stage`, `module`, ordered by `order`) to encode spatial containment or sequential phases.
   - Define every `node` with `id`, `label`, optional concise `subtitle`, semantic `role` (`gene`, `protein`, `complex`, `metabolite`, `receptor`, `process`, `decision`, `stimulus`, `data`, `outcome`, `apparatus`, `entity`), optional `compartment_id`/`panel_id`, explicit `values` (`[{metric, value, unit, source_ref}]`), and mandatory `source_ref` (`{file, locator, evidence}`).
   - Define every `edge` with `id`, `source`, `target`, canonical `relation` (`activates`, `inhibits`, `indirect_activates`, `indirect_inhibits`, `sequence`, `converts`, `modifies`, `binds`, `translocates`, `bidirectional`, `feedback_positive`, `feedback_negative`, `associates`), concise `label` (e.g., `+P`, `10 uM`, `24 h`), and mandatory `source_ref`.
   - Select appropriate `journal_preset` from `$SKILL_DIR/references/journal_presets.json` (`nature_double`, `nature_single`, `cell_full`, `science_double`, `ieee_double`, `grant_proposal`, `slide_16x9`).

2. **Run the Hard Scientific & Provenance Validation Gate** (must NOT return `FAIL`):
   ```bash
   python3 "$SKILL_DIR/scripts/validate_spec.py" \
     --spec /app/work/diagram_spec.json \
     --input-dir /input \
     --out /app/work/spec_validation.json
   ```
   Fix every reported error (missing `source_ref`, dangling IDs, polarity contradictions, unresolved opposing edges, data-legend mismatch) before compiling.

3. **Compile to Layered Editable SVG**:
   ```bash
   python3 "$SKILL_DIR/scripts/render_schematic.py" \
     --spec /app/work/diagram_spec.json \
     --out-svg /app/output/diagram.svg \
     --out-geometry /app/work/layout_geometry.json \
     --out-provenance /app/output/provenance.json
   ```
   Copy `/app/work/diagram_spec.json` to `/app/output/diagram_spec.json` so downstream reviewers can edit and recompile deterministically.

---

### Mode B — Source-Data-Bound Editable Figure & Redraw

1. **Author `/app/work/data_figure_config.json`** referencing the real input data path (`data_file`), exact column names (`x_column`, `y_column`, optional `category_column`, `error_column`), true units (`x_unit`, `y_unit`), `chart_type` (`line`, `bar`, `grouped_bar`, `scatter`), `palette` (`okabe_ito`, `nature_npg`, `science_aaas`), `journal_preset`, and `output_stem`.
2. **Render Editable Vector SVG + PDF + 300 DPI PNG + Parity Ledger**:
   ```bash
   python3 "$SKILL_DIR/scripts/render_data_figure.py" \
     --config /app/work/data_figure_config.json \
     --out-dir /app/output \
     --base-dir /input
   ```
3. Confirm `parity_check.exact_parity == true` in `/app/output/*_data_mapping.json`. If the case tests data-update responsiveness, re-run the exact same script with the updated table and verify legend/axes update automatically without manual coordinate edits.

---

### Mode C — Non-Destructive Source-Preserving SVG Editing

When editing an existing `.svg` (either provided in `/input/` or refining your own generated SVG):
1. Inspect existing element IDs, layers, and text nodes in `/app/work/intake_report.json` (or parse the SVG DOM).
2. **Author `/app/work/edit_ops.json`** conforming to `$SKILL_DIR/schemas/edit_ops.schema.json`. Supported ops:
   - `update_text` (updates label/unit/value in-place; `auto_expand_box: true` automatically widens a parent `<rect>` if the new text would overflow)
   - `replace_marker` (fixes erroneous interaction polarity, e.g., switching an arrow to `inhibits` blunt T-bar, auto-injecting SVG 1.1 `<marker>` into `<defs>`)
   - `update_style` / `update_attr`, `move_element`, `resize_box`, `remove_element`, `add_text`, `add_rect`, `add_path`
   - `sync_data_legend` (re-syncs `<g id="layer-legend">` categories & colorblind-safe swatches directly from a CSV/TSV/JSON table)
   Every op MUST include `reason` and `source_ref` (`{file, locator, evidence}`).
3. **Apply Patch & Record Diff**:
   ```bash
   python3 "$SKILL_DIR/scripts/edit_svg.py" \
     --svg /input/original.svg \
     --ops /app/work/edit_ops.json \
     --out-svg /app/output/diagram_edited.svg \
     --out-changelog /app/output/edit_changelog.json
   ```
   Verify `errors == []` and high `untouched_elements_preserved_pct`. Never replace an editable source with a rasterized screenshot.

---

### Step 3 — Multi-Format Export & Automated Publication Preflight QA

Run `export_and_check.py` on every final `.svg` deliverable:

```bash
python3 "$SKILL_DIR/scripts/export_and_check.py" \
  --svg /app/output/diagram.svg \
  --geometry /app/work/layout_geometry.json \
  --out-png /app/output/diagram.png \
  --out-pdf /app/output/diagram.pdf \
  --preset nature_double \
  --dpi 300 \
  --out-report /app/output/export_check.json
```

Inspect `/app/output/export_check.json` carefully:
- **Must pass**: `verdict != "FAIL"`, `selectable_text_count > 0`, `polarity_violations == []`, `node_overlaps == []`, `clipped_items == []`, `png_audit.exists == true`, `png_audit.ink_coverage_pct > 0.2`.
- **Self-repair loop (max 2–3 passes)**: If any overlap, text overflow, border clipping, or low effective print font size is flagged in `actionable_fixes`:
  - For Mode A: adjust `layout.rank_gap`, `layout.node_gap`, `layout.max_node_width`, `layout.direction`, or explicit `rank`/`order`/`route` (`bypass_top`/`bypass_bottom`) in `diagram_spec.json`, re-compile, and re-check.
  - For Mode C: apply a targeted `move_element` / `resize_box` patch via `edit_svg.py` and re-check.
- If a multimodal vision viewer is available, also visually inspect the rendered `/app/output/*.png` for arrow clarity, hierarchy readability, and label legibility.

---

### Step 4 — Assemble & Verify `/app/output/result.json`

Run `build_result.py` to dynamically read `/input/case.json`'s `case_id` and `output_contract`, verify every declared artifact exists and is non-empty, and emit `/app/output/result.json`:

```bash
python3 "$SKILL_DIR/scripts/build_result.py" \
  --case-json /input/case.json \
  --status completed \
  --summary "Concise factual summary of generated/edited scientific diagram, sources grounded, and export checks." \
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

If `/input/case.json` defines custom `output_contract` fields beyond the standard ones, place them in `/app/work/extra_fields.json` and pass `--extra-fields /app/work/extra_fields.json`. Check that `contract_check.all_verified == true`.

---

## 2. Exception & Edge-Case Handling

Consult `$SKILL_DIR/references/troubleshooting.md` for full recovery commands. Key rules:
- **Missing or insufficient source material**: Never invent missing entities, concentrations, or p-values. Render only verified elements, mark missing slots transparently or omit them, set `--status partial`, and list exact gaps in `--uncertainty`.
- **Contradictory descriptions across sources**: Keep both claims ONLY if distinguishable by explicit condition labels (e.g., `cell line A` vs `cell line B`), otherwise flag the conflict in `uncertainties` and cite both exact locators.
- **Scanned / image-only PDF**: When `intake_inspect.py` warns `PDF appears scanned/image-only`, render pages with `pdftoppm -png -r 300` and run `tesseract` OCR (or inspect rendered page images directly) before extracting entities.
- **Missing requested fonts / CJK tofu risk**: `font_utils.py` queries `fc-list` and builds an installed fallback stack automatically; log any font substitution transparently in `uncertainties`.
- **SVG export backend failure**: `export_and_check.py` cascades across `inkscape` → `rsvg-convert` → `cairosvg` → headless `chromium`/`chrome`/`msedge` → `playwright` → `pymupdf` (`fitz`) → `pdftoppm`. If a target format still cannot be exported due to missing container software, report the exact failure honestly (never fabricate empty/corrupt files).
