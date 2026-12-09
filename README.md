# `sci-diagram-forge` — Source-Bound Scientific Diagram Generation & Source-Preserving Editing Skill

`sci-diagram-forge` is a deterministic, tool-backed Agent Skill designed for **publication-grade scientific schematic generation, source-data-bound figure redrawing, and non-destructive source-preserving SVG editing**.

Instead of asking an LLM to hallucinate biological pathways, guess raw SVG coordinates, or emit uneditable raster bitmaps, `sci-diagram-forge` enforces a verifiable end-to-end engineering pipeline:

```
Primary Source Files (PDF / CSV / XLSX / SVG / Office / Text)
   │
   ▼  [1] intake_inspect.py         (Read real files; never trust metadata labels; probe tools & fonts)
   │
   ├──► Mode A: Editable Schematic  ──► diagram_spec.json ──► validate_spec.py (Hard Gate)
   │                                                           └──► render_schematic.py (Layered SVG)
   │
   ├──► Mode B: Data-Bound Figure   ──► data_config.json  ──► render_data_figure.py (SVG fonttype=none / PDF 42 / PNG)
   │
   └──► Mode C: Source-Preserving   ──► edit_ops.json     ──► edit_svg.py (In-place DOM patch + diff changelog)
   │
   ▼  [2] export_and_check.py       (Multi-backend SVG->PDF/PNG + geometry/overlap/overflow/DPI/PDF-text QA)
   │
   ▼  [3] build_result.py           (Dynamic output_contract assembly & artifact verification -> result.json)
```

---

## Key Capabilities & Methodological Innovations

1. **Evidence-First Intake (`scripts/intake_inspect.py`)**:
   - Extracts real text from PDFs (`pymupdf` → `pdftotext` → `pdfplumber` → `pypdf`, plus scanned-PDF OCR detection), exact schemas/categories/numeric ranges from CSV/TSV/XLSX tables, full layer/text/marker DOM trees from existing SVGs, and slide/document text from PPTX/DOCX via pure Python stdlib.
   - Auto-discovers installed system fonts (`fc-list` / Windows Fonts / Matplotlib) and rendering backends.
2. **Source-Bound Diagram IR & Hard Scientific Gate (`schemas/diagram_spec.schema.json`, `scripts/validate_spec.py`)**:
   - Every node, edge, compartment, numeric value, unit, and annotation requires a `source_ref` (`file`, `locator`, `evidence`).
   - Enforces polarity-to-glyph invariants from `references/relation_grammar.json`: negative regulation (`inhibits`, `represses`, `feedback_negative`) MUST use a perpendicular blunt **T-bar** (`tee_bar`) and never a pointed arrow; physical binding (`binds`) is strictly non-directional; containment uses compartment enclosures.
   - Detects unresolved opposing relations on identical node pairs and verifies 100% category-to-legend parity against actual CSV/TSV/JSON data tables.
3. **Deterministic Layered SVG Compiler (`scripts/render_schematic.py`)**:
   - Pure Python stdlib—zero brittle external layout dependencies.
   - Supports `hierarchical` (`LR`/`TB`), compartment-grouped `swimlane` (e.g., Extracellular → Plasma Membrane → Cytosol → Nucleus), `multi_panel` (`A`/`B`/`C`), and `explicit` layouts.
   - Accurate mixed Latin/Greek/CJK text width estimation & multi-line wrapping (`scripts/font_utils.py`) to prevent box overflow.
   - Port-distributed edge anchors, obstacle-avoiding perimeter bypass gutters for long-span and feedback loops, SVG 1.1-compatible per-color `<marker>` definitions, auto-synced legend reflecting only active roles/relations, and embedded `data-source-*` provenance attributes on every semantic `<g>`.
4. **Non-Destructive Source-Preserving SVG Editor (`scripts/edit_svg.py`)**:
   - Patches existing SVGs in-place via declarative JSON operations (`update_text`, `replace_marker`, `update_style`, `update_attr`, `move_element`, `resize_box`, `remove_element`, `add_*`, `sync_data_legend`).
   - Preserves untouched layers, IDs, coordinates, and styles (>95% XML preservation in tests), automatically expands parent `<rect>` boxes to prevent label overflow after text edits, and outputs a full before/after `edit_changelog.json`.
5. **Source-Data-Bound Editable Figure Engine (`scripts/render_data_figure.py`)**:
   - Generates `bar`, `grouped_bar`, `line`, and `scatter` figures directly from real CSV/TSV/XLSX/JSON files with `svg.fonttype = 'none'` (editable `<text>`) and `pdf.fonttype = 42` (selectable TrueType PDF text).
   - Colorblind-safe Okabe-Ito / NPG / AAAS palettes, automatic title wrapping, and programmatic `data_mapping.json` parity checks. Updating the data table and re-running updates axes, curves, and legends synchronously.
6. **Closed-Loop Multi-Backend Export & Preflight QA (`scripts/export_and_check.py`)**:
   - Auto-cascades across `inkscape` → `rsvg-convert` → `cairosvg` → headless `chromium`/`chrome`/`msedge` → `playwright` → `pymupdf` → `pdftoppm`.
   - Performs four objective audits: SVG editability & polarity-marker DOM check, bounding-box node/edge-label collision & text-overflow detection, rendered PNG pixel/DPI/blank/border-clipping inspection, and PDF selectable-text + journal print-scale compliance check (`references/journal_presets.json`).

---

## Directory Structure

| Path | Role |
|---|---|
| `SKILL.md` | Agent-facing Skill manifest (YAML frontmatter + concise execution workflow) |
| `README.md` | Full documentation, installation, CLI usage, verification evidence, boundaries |
| `schemas/diagram_spec.schema.json` | JSON Schema for Source-Bound Diagram IR |
| `schemas/edit_ops.schema.json` | JSON Schema for Source-Preserving SVG Patch Ops |
| `references/relation_grammar.json` | Standardized node shapes, edge polarities, SVG markers, and invariants |
| `references/palettes.json` | Okabe-Ito (colorblind-safe), Nature NPG, Science AAAS, and Cell soft palettes |
| `references/journal_presets.json` | Print width (mm), DPI, font pt, stroke pt specs for Nature/Cell/Science/IEEE/Grant/Slide |
| `references/troubleshooting.md` | Recovery playbooks for missing sources, conflicts, scanned PDFs, fonts, and renderers |
| `scripts/font_utils.py` | System font discovery (`fc-list`/Windows/Matplotlib) & Latin/CJK width/wrap metrics |
| `scripts/intake_inspect.py` | Evidence-first inspector for PDF, CSV/TSV/XLSX, SVG, JSON, PPTX/DOCX |
| `scripts/validate_spec.py` | Provenance, polarity-invariant, contradiction, and data-legend parity gate |
| `scripts/render_schematic.py` | Deterministic layered SVG schematic compiler (stdlib-only) |
| `scripts/edit_svg.py` | Non-destructive source-preserving SVG DOM patcher & diff logger (stdlib-only) |
| `scripts/render_data_figure.py` | Source-data-bound editable chart generator (Matplotlib vector text + parity check) |
| `scripts/export_and_check.py` | Multi-backend SVG→PDF/PNG exporter & automated geometric/visual/journal QA |
| `scripts/build_result.py` | Dynamic `/input/case.json` `output_contract` assembler & artifact verifier |
| `scripts/self_test.py` | Reproducible end-to-end & failure-injection verification suite |
| `examples/` | Clearly labeled synthetic illustrative inputs, editable SVG, and output sample |

---

## Dependencies & Environment Requirements

- **Core Pipeline (Mode A, Mode C, Intake, Validation, Result Assembly)**: Python `3.9+` standard library only (zero mandatory third-party packages).
- **Data-Bound Charts (Mode B)**: `matplotlib`, `numpy` (and optional `pandas`/`openpyxl` for `.xlsx`).
- **PDF / Visual Export & Inspection (auto-detected with graceful fallbacks)**:
  - PDF extraction: `pymupdf` (`fitz`), `pdftotext`, `pdfplumber`, or `pypdf` (plus `pdftoppm` + `tesseract` for scanned PDFs).
  - SVG → PDF/PNG export: any ONE of `inkscape`, `rsvg-convert`, `cairosvg`, headless `chromium`/`google-chrome`/`msedge`, `playwright`, or `pymupdf` (`fitz`).
  - Pixel visual audit: `Pillow` (`PIL`) + `numpy` (falls back to pure-Python PNG header DPI check if absent).
  - Font discovery: `fc-list` (Linux/macOS; install `fonts-liberation`, `fonts-dejavu-core`, `fonts-noto-cjk` for full Latin + CJK coverage).

---

## Quick Start & Self-Verification

Run the full automated self-test suite (exercises Mode A, Mode B + live CSV update redraw, Mode C source-preserving edit, 4 adversarial failure-injection gates, dynamic contract assembly, and Harbor UTF-8/size/file-count compliance):

```bash
python3 scripts/self_test.py
```

### Verified Local Self-Test Summary (Synthetic Suite)
- **Intake Inspection**: Parsed text, CSV schema/categories, and `case.json` contract cleanly (`PASS`).
- **Mode A (Biological Mechanism Schematic)**: 100% provenance coverage (20/20 elements grounded), `0` polarity violations, `0` node overlaps, `0` edge-label overlaps, `0` text overflows, `44` selectable SVG `<text>` nodes, exported `391.1 DPI` PNG (`border_clipping=false`) and vector PDF (`854` selectable chars).
- **Mode B (Data-Bound Redraw)**: Verified exact 2-arm → 3-arm CSV update triggers automatic redraw with `exact_parity: true` and editable `svg.fonttype='none'` / `pdf.fonttype=42`.
- **Mode C (Source-Preserving Edit)**: Applied 3 in-place operations (`update_text` with auto-box expansion, `replace_marker`, `sync_data_legend`) while preserving **97.83%** of untouched XML elements.
- **Failure-Injection Gates (`4/4 caught`)**: Confirmed `validate_spec.py` deterministically rejects (1) missing `source_ref`, (2) negative polarity forced to pointed arrow, (3) CSV-to-legend category mismatch, and (4) unlabeled opposing edges on the same pair.

---

## Scope Boundaries & Limitations

- **In Scope**: Scientific workflows, biological/chemical/physical mechanism schematics, hierarchical/modular architectures, source-data-bound publication plots, in-place SVG editing, and publication preflight checks.
- **Out of Scope**: Statistical hypothesis testing / model selection, artistic cover/poster illustration, and manuscript prose writing.
- **Known Limits**: Very dense graphs (>35 nodes in a single flat panel) should be split into `panels` (`A`/`B`/`C`) for print legibility; scanned image-only PDFs require OCR (`tesseract`) or visual inspection; rasterizing CJK labels on Linux containers requires an installed CJK font (`Noto Sans CJK SC` or `WenQuanYi Micro Hei`), otherwise `export_and_check.py` explicitly logs a warning.
