# `sci-diagram-forge` (v2) — Source-Bound Scientific Diagram Generation & XLink-Safe Editing Skill

`sci-diagram-forge` is a deterministic, tool-backed Agent Skill for **publication-grade scientific schematic generation (`editable_relationship_schematic`), 10-type source-data-bound figure redrawing, and non-destructive xlink-safe source-preserving SVG editing**.

Instead of asking an LLM to hallucinate biological entities, guess raw SVG coordinates, or emit uneditable bitmaps, `sci-diagram-forge` v2 enforces a verifiable end-to-end engineering pipeline:

```
Primary Source Files (PDF text & tables / CSV / XLSX / SVG / Office / Text)
   │
   ▼  [1] intake_inspect.py         (SHA-256 hashing, PDF text+tables, CSV anomaly flags, SVG DOM/colors, fonts)
   │
   ├──► Mode A: Editable Schematic  ──► diagram_spec.json ──► validate_spec.py (Live Corpus Grounding + Polarity Gate)
   │                                                           └──► render_schematic.py (Nested compartments, adaptive print scale)
   │
   ├──► Mode B: 10-Type Data Figure ──► data_config.json  ──► render_data_figure.py (Multi-panel SVG fonttype=none + DOM lineage)
   │
   └──► Mode C: XLink-Safe Editing  ──► edit_ops.json     ──► edit_svg.py (In-place schematic & chart SVG DOM patch + diff log)
   │
   ▼  [2] export_and_check.py       (Multi-backend SVG->PDF/PNG + 6-checkpoint automated publication QA)
   │
   ▼  [3] build_result.py           (Dynamic output_contract assembly, SHA-256 hashes & 6-checkpoint audit -> result.json)
```

---

## Key Capabilities & v2 Upgrades

1. **Evidence-First Intake & SHA-256 Fingerprinting (`scripts/intake_inspect.py`)**:
   - Computes SHA-256 hashes for every input file, extracts PDF full text **and structured PDF tables** (`pymupdf` → `pdfplumber` → `pdftotext` → `pypdf`, with scanned-PDF detection), detects tabular anomalies (missing values, mixed types, wide log-scale dynamic ranges), inspects existing SVG layers/texts/markers/hex colors, and auto-discovers installed Latin/CJK system fonts and export backends.
2. **Live Corpus Grounding & Hard Polarity Gate (`schemas/diagram_spec.schema.json`, `scripts/validate_spec.py`)**:
   - Every node, edge, compartment, quantitative value, unit, and annotation requires a `source_ref` (`file`, `locator`, `evidence`).
   - **Live Corpus Grounding (`--intake` / `--strict-grounding`)**: Cross-checks node entity labels and quantitative values directly against extracted primary source text to catch hallucinated gene names, concentrations, or units before rendering.
   - Enforces polarity-to-glyph invariants (`references/relation_grammar.json`): inhibition (`inhibits`, `represses`, `feedback_negative`, `indirect_inhibits`) MUST use a perpendicular blunt **T-bar** (`tee_bar`), activation uses pointed arrows, binding (`binds`) is strictly non-directional, and nested compartment `parent_id` references are checked for cycles.
3. **Deterministic Layered SVG Schematic Compiler (`scripts/render_schematic.py`)**:
   - Pure Python stdlib—zero brittle external layout dependencies.
   - Supports **true recursive nested compartments** (`parent_id`), double-bilayer `membrane` and double-dashed `nucleus` visual accents, subtle SVG `<filter id="card-shadow">` elevation, circular `step`/`badge` corner markers, quantitative `values` pill badges, perpendicular curve separation for parallel/reciprocal edges, and **adaptive print-scale typography & stroke convergence** so `effective_min_font_pt >= preset.min_font_pt` with zero print-scale warnings.
4. **10-Type Multi-Panel Source-Data Figure Engine (`scripts/render_data_figure.py`)**:
   - Supports both flat single-panel configs and multi-panel `panels[]` grids across **10 scientific chart types**: `bar`, `grouped_bar`, `stacked_bar`, `line`, `scatter`, `box`, `violin`, `heatmap`, `volcano`, and `dotplot`.
   - Generates `svg.fonttype = 'none'` (editable `<text>`), `pdf.fonttype = 42` (selectable TrueType), and ≥300 DPI PNG/EPS/TIFF, with jittered raw-point overlays (`show_points`), group sample sizes (`show_n`), explicit `error_definition`, source-grounded significance brackets, SHA-256 source hashing, and **xlink-safe `data-source-*` SVG DOM lineage injection**.
5. **Non-Destructive XLink-Safe SVG Editor (`scripts/edit_svg.py`)**:
   - Registers both SVG and `xlink` namespaces (`http://www.w3.org/1999/xlink`) so editing external Matplotlib/ggplot2 SVGs preserves `<use xlink:href>` scatter markers and `<image xlink:href>` heatmaps/colorbars intact.
   - Supports `update_text` (with `auto_expand_box`), `replace_text`, `replace_marker`, `replace_color`, `apply_journal_style`, `set_transparent_background`, `update_style`, `update_attr`, `move_element`, `resize_box`, `remove_element`, `add_*`, `sync_data_legend`, and `verify_legend_against_table`, emitting full before/after `edit_changelog.json`.
6. **6-Checkpoint Multi-Backend Export & Preflight QA (`scripts/export_and_check.py`)**:
   - Cascades across `inkscape` → `rsvg-convert` → `cairosvg` → headless `chromium`/`chrome`/`msedge` → `playwright` → `pymupdf` → `pdftoppm`.
   - Evaluates 6 structured checkpoints: (1) Entities & Grounding, (2) Polarity & Grammar, (3) Spatial Layout & Collisions, (4) Legend & Data Parity, (5) Editable Source & Lineage (including `xlink` integrity), and (6) Export & Journal Compliance (print font/stroke pt, effective DPI, non-blank PNG, selectable PDF text).

---

## Directory Structure

| Path | Role |
|---|---|
| `SKILL.md` | Agent-facing Skill manifest (YAML frontmatter + concise v2 workflow) |
| `README.md` | Full documentation, architecture, verified self-test results, boundaries |
| `schemas/diagram_spec.schema.json` | JSON Schema for Source-Bound Diagram IR (nested compartments, badges, values) |
| `schemas/edit_ops.schema.json` | JSON Schema for XLink-Safe Source-Preserving SVG Patch Ops |
| `references/relation_grammar.json` | Standardized node shapes, edge polarities, SVG markers, and invariants |
| `references/palettes.json` | Okabe-Ito (colorblind-safe), Nature NPG, Science AAAS, and Cell soft palettes |
| `references/journal_presets.json` | Print width (mm), DPI, font pt, stroke pt specs for Nature/Cell/Science/IEEE/Grant/Slide |
| `references/troubleshooting.md` | Recovery playbooks for missing sources, conflicts, scanned PDFs, fonts, renderers |
| `scripts/font_utils.py` | System font discovery (`fc-list`/Windows/Matplotlib) & Latin/CJK width/wrap metrics |
| `scripts/intake_inspect.py` | Evidence-first inspector (SHA-256, PDF text+tables, CSV anomalies, SVG DOM/colors) |
| `scripts/validate_spec.py` | Provenance, live corpus grounding, polarity-invariant, cycle & legend parity gate |
| `scripts/render_schematic.py` | Deterministic layered SVG schematic compiler (adaptive print scale, stdlib-only) |
| `scripts/edit_svg.py` | Non-destructive xlink-safe SVG DOM patcher & diff logger (schematics + charts) |
| `scripts/render_data_figure.py` | 10-type multi-panel data figure generator with SVG `data-source-*` DOM lineage |
| `scripts/export_and_check.py` | Multi-backend SVG→PDF/PNG exporter & 6-checkpoint automated preflight QA |
| `scripts/build_result.py` | Dynamic `/input/case.json` `output_contract` assembler & artifact verifier |
| `scripts/self_test.py` | Reproducible 8-part end-to-end & adversarial failure-injection verification suite |
| `examples/` | Clearly labeled synthetic illustrative inputs, editable SVG, and output sample |

---

## Quick Start & Self-Verification

Run the full automated v2 verification suite:

```bash
python3 scripts/self_test.py
```

### Verified Local Self-Test Summary (Synthetic v2 Suite)
- **0. Intake Inspection v2**: `5/5` files parsed and SHA-256 hashed cleanly (`PASS`).
- **1. Mode A (Nested Compartments + Step Badges + Adaptive Print Scale)**: `100.0%` provenance & `100.0%` live corpus grounding, **`verdict: PASS` (`6/6` checkpoints PASS, zero warnings)**, `effective_min_font_pt: 5.21pt` (≥ `5.0pt` Nature double-column min), `0` node overlaps, `0` polarity violations, exported vector PDF & high-DPI PNG.
- **2. Mode B (10-Type Multi-Panel Data Figure & Live CSV Update)**: Verified flat 2→3 category CSV update redraw (`exact_parity: true`) AND 2-panel `grouped_bar` (strip points + significance bracket) + `heatmap` with `17` SVG glyph groups stamped with `data-source-sha256` and intact `xlink:href`.
- **3. Mode C (XLink-Safe Source-Preserving Editing)**: Applied 4 ops on schematic SVG + 4 ops (`replace_text`, `replace_color`, `set_transparent_background`, `verify_legend_against_table`) on Matplotlib multi-panel heatmap SVG while preserving `<image xlink:href>` and `<use xlink:href>` with zero `ns1:href` corruption.
- **4. CJK Multi-Panel Schematic**: `verdict: PASS` (`needs_cjk: true`, `0` node overlaps).
- **5. Adversarial Failure-Injection Gates (`5/5 caught`)**: Deterministically rejects missing `source_ref`, negative polarity forced to arrow, CSV-to-legend mismatch, unlabeled opposing edges, and hallucinated gene/concentration (`FAKEGENE99` / `999 mM`) via `--strict-grounding`.
- **6–7. Contract Assembly & Harbor Package Audit**: `contract_check.all_verified == true`; `27/50` UTF-8 text files (`389 KB / 2 MB`), zero symlinks, zero binaries.

---

## Dependencies & Scope Boundaries

- **Core Pipeline (Mode A, Mode C, Intake, Validation, Result Assembly)**: Python `3.9+` stdlib only.
- **Mode B Data Figures**: `matplotlib`, `numpy` (optional `pandas`/`openpyxl` for `.xlsx`).
- **Export Backends (auto-cascaded)**: any ONE of `inkscape`, `rsvg-convert`, `cairosvg`, headless `chromium`/`chrome`/`msedge`, `playwright`, or `pymupdf` (`fitz`).
- **In Scope**: Scientific workflows, biological/chemical/physical mechanism schematics, hierarchical/modular architectures, source-data-bound publication plots, in-place SVG editing, and 6-checkpoint preflight QA.
- **Out of Scope**: Statistical hypothesis testing, artistic cover/poster illustration, and manuscript prose writing.
