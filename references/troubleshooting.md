# Troubleshooting & Exception Handling Playbook

This guide documents concrete failure modes encountered during scientific diagram generation, editing, and publication export, along with deterministic recovery steps.

## 1. Missing or Insufficient Source Material
- **Symptom**: Task asks for quantitative values (e.g., concentration, timepoint, sample size `n`, fold-change) or intermediate pathway steps not present in `/input/` files.
- **Rule**: Never fabricate values from domain memory or generic textbook pathways.
- **Recovery**:
  1. Re-verify all files in `/input/` (including supplementary sheets in `.xlsx`, figure captions in `.pdf`, and footnotes).
  2. Include only source-grounded entities and values in `diagram_spec.json`.
  3. Record each missing item in `diagram_spec.json["uncertainties"]` (with `severity: "warning"` or `"blocking"`).
  4. If a required deliverable component cannot be completed from the provided files, pass `--status partial` to `build_result.py` and explain the exact limitation.

## 2. Misleading Metadata or Wrong Domain Labels
- **Symptom**: `case.json` tags or filenames suggest one topic, but the attached primary PDF or data CSV actually describes a different biological system or dataset.
- **Recovery**:
  1. Always treat the actual attached primary source files (PDF text, CSV/XLSX tables, original SVG) as ground truth.
  2. Log the label-vs-source discrepancy in `uncertainties`.
  3. Base all node labels, units, and relationships exclusively on the verified primary files.

## 3. Contradictory Relationships or Numbers in Sources
- **Symptom**: `validate_spec.py` fails with `Contradictory relations between 'A' -> 'B'` (e.g., one paragraph says activation and another says inhibition).
- **Recovery**:
  1. Check whether the two sources describe different experimental conditions (dose, tissue, mutant vs wild-type, timepoint).
  2. If condition-dependent, add concise differentiating `label` text to each edge (e.g., `"Low dose (1 uM)"` vs `"High dose (50 uM)"`) and cite both locators.
  3. If genuinely contradictory with no resolution, document the conflict explicitly in `uncertainties` and mark the uncertain edge with `confidence: "uncertain"` and dashed putative styling (`indirect_activates` / `indirect_inhibits`).

## 4. Scanned or Image-Only PDF Input
- **Symptom**: `intake_inspect.py` reports `pages > 0` but `chars < 40` and warns `PDF appears scanned/image-only`.
- **Recovery**:
  ```bash
  mkdir -p /app/work/pdf_pages
  pdftoppm -png -r 300 /input/paper.pdf /app/work/pdf_pages/page
  for img in /app/work/pdf_pages/page-*.png; do
    tesseract "$img" "${img%.png}" --psm 6 || true
  done
  ```
  If neither `tesseract` nor a vision inspection tool can recover legible text, mark `status: partial` and document the OCR limitation honestly.

## 5. Data Table vs. Legend Mismatch
- **Symptom**: `validate_spec.py` fails with `Data-legend mismatch` or an edited diagram's legend still displays outdated categories/colors after the CSV/XLSX table changed.
- **Recovery**:
  - For chart/data figures: re-run `render_data_figure.py` pointing directly to the updated data table so categories, counts, units, and colors regenerate programmatically with `exact_parity: true`.
  - For existing SVG schematics: apply a `sync_data_legend` operation via `edit_svg.py` targeting the updated CSV/TSV/JSON file.

## 6. Missing Fonts or CJK Glyph Substitution ("Tofu" Boxes)
- **Symptom**: Target journal requests `Arial` or `Helvetica` (unavailable on Linux) or diagram contains Chinese/CJK labels while only Latin fonts are configured.
- **Recovery**:
  1. Run `python3 "$SKILL_DIR/scripts/font_utils.py"` to inspect installed font families via `fc-list`.
  2. `render_schematic.py` and `render_data_figure.py` automatically map unavailable journal fonts to installed metric-compatible equivalents (`Liberation Sans`, `DejaVu Sans`) and prepend installed CJK fonts (`Noto Sans CJK SC`, `WenQuanYi Micro Hei`) whenever CJK text is detected.
  3. If `export_check.json` reports `needs_cjk: true` and `cjk_font_available: false`, explicitly record this container font limitation in `uncertainties` and verify whether English/bilingual labels are permitted by the case prompt.

## 7. Layout Overlaps, Text Overflow, or Canvas Clipping
- **Symptom**: `export_and_check.py` flags `node_overlaps`, `text_overflows`, `edge_label_overlaps`, or `border_clipping_detected`.
- **Recovery**:
  - **Node/edge crowding**: Increase `layout.rank_gap` (e.g., `90`) and `layout.node_gap` (e.g., `36`), switch `layout.direction` (`LR` ↔ `TB`), or set explicit `route: "bypass_top"` / `"bypass_bottom"` on crossing edges.
  - **Long labels overflowing box**: Reduce `layout.max_node_width` to trigger clean multi-line wrapping in `render_schematic.py`, or run `edit_svg.py` with `update_text` (`auto_expand_box: true`) / `resize_box`.
  - **Tiny print font size**: Switch from `nature_single` (89 mm) to `nature_double` (183 mm) or simplify verbose subtitles into a structured legend/caption.

## 8. Renderer / Export Backend Failures
- **Symptom**: One SVG converter (e.g., `cairosvg` or `inkscape`) is not installed or fails on markers/fonts.
- **Recovery**:
  - `export_and_check.py` automatically cascades: `inkscape` → `rsvg-convert` → `cairosvg` → headless `chromium`/`chrome`/`msedge` → `playwright` → `pymupdf (fitz)` → `pdftoppm`.
  - For Office files (`.pptx`/`.docx`):
    ```bash
    libreoffice --headless --convert-to pdf --outdir /app/output /app/output/diagram.pptx
    pdftoppm -png -r 300 /app/output/diagram.pdf /app/output/diagram_preview
    ```
  - For LaTeX/TikZ files (`.tex`):
    ```bash
    xelatex -interaction=nonstopmode -output-directory=/app/work /app/output/diagram.tex
    cp /app/work/diagram.pdf /app/output/diagram.pdf
    pdftoppm -png -singlefile -r 300 /app/output/diagram.pdf /app/output/diagram
    ```
