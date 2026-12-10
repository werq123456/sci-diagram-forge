---
name: scientific-diagram-forge
description: Draw or edit source-grounded scientific schematics, relationship diagrams and data figures. Use for editable SVG, source-preserving figure changes, source-linked charts, or verified SVG, PDF, PNG and optional publication exports.
---

# Scientific Diagram Forge

Treat each relationship, value, scale and edit as a specific claim with a source. Deliver artwork the next researcher can open, check and modify.

## Identify the work order and sources

- In Harbor, read `/input/case.json`, the actual `task.md`, relevant supplied files and `environment/resources.yaml` when present. Use `/app/work` for transient work and `/app/output` for the final files. Resolve the Skill's files relative to `/skills/weekly-skill`. Read the exact `output_contract` and save a truthful provisional `result.json` with the original `case_id`. Use the case's required filenames, fields, artifact formats and dimensions.
- Inventory the figure panels, source and version of each, required edits, physical layout and quantitative encodings. Inspect the original PDF figure and legend as well as the text. `scripts/paper.py extract` indexes pages and `crop` records exact display-page coordinates. Verify key OCR values, symbols and units against the rendering. For sheets and tables, keep the exact selection, ordering, units and uncertainty definition. Use the actual paper and supplied data when a case label conflicts.
- Keep an evidence ledger for entities, relationships, direction or containment, every numeric mark and legend, and each requested change. Include the actual filename, version/checksum and precise locator, such as page and panel, figure caption, section, or sheet plus row/column. Preserve evidence strength, material/scientific entity distinctions and uncertainty. Mark missing relationships or values and do not infer factual details from the layout.

## Select the narrowest workflow that fits the request

- **Draw a schematic.** Use [the schematic ledger](references/schematic.md) and `scripts/diagram.py`. Author native text and vectors in named layers. Use distinct signs for cause, inhibition, uncertain association, sequence, transport and spatial containment. Keep label and compartment relationships faithful to the source, and use waypoints for feedback or crossing paths. Check warnings and compare arrow tips and bars, nesting, labels and legends with the original. For source artwork that needs exact specialized geometry or multi-panel details, use the native SVG directly and retain the same evidence IDs.
- **Edit existing artwork.** Work on a copy in its original native format. Use `scripts/svg_edit.py inspect` to locate the actual object ID, child path and text segment. Use `apply-verify` for an SVG edit with paired real PDF/PNG exports. Give each operation its source reference and, where the brief limits visual changes, supply the permitted rectangles from the original rendering. Reversing the edits must recover the original canonical XML. A pixel comparison with the same renderer separately checks visible changes, including changes that propagate through shared SVG elements. Use the native editor for text that requires coordinated span reflow, complex styles or non-SVG sources. See [the scoped edit commands](references/work-orders.md).
- **Plot actual values.** Use `scripts/chart.py` for bar, line and scatter figures from tidy CSV/TSV and [the verification recipes](references/work-orders.md) for case-specific plots. Retain the source table, row/column mapping, label order, units and interval type. Prefer data-driven marks and their derived key. Do not digitize from a picture when the original table is available or invent significance. Keep unsupplied values unresolved.

## Export, verify and deliver

1. Keep editable source, then render real SVG, PNG and PDF files as required. `scripts/artifact.py render` checks actual physical PDF size and renders PNG from that page. Use the work order's DPI, dimensions, color and font requirements. Export optional TIFF when requested and use the specified ICC profile for a CMYK TIFF. Open and inspect each output at intended size. Fix misplaced markers, unexpected crops, wrong fonts, clipped text and legend mismatches by correcting the source. Keep a valid native file if a renderer fails and record the exact failure.
2. Write a complete `/app/output/result.json` with the original contract keys and value types. Include inputs and versions, actual editable artifacts, source mappings with object IDs, requested versus applied changes, measured render checks and unresolved points. Mark missing inputs, ambiguity and execution errors distinctly. Reopen files and review all required scientific assertions from the source; format checks are insufficient to verify content.
3. [Quickstart and labeled example](README.md). Use installed Python packages and renderers where available. The Skill requires Python 3.9+; lxml and PyMuPDF are used for edits and rendering, Pillow for TIFF and image comparison, and Matplotlib for charts.
