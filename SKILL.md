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

- **Draw a schematic.** Use [the schematic ledger](references/schematic.md) and `scripts/diagram.py`. Keep editable text and vector shapes in named layers. Place complete names, conditions and values with their units. The renderer wraps node labels at spaces and reports the space needed for full text. If a label overflows, expand the node or separate the panel and check the actual PDF at the requested size. Preserve supported arrow directions, nesting and uncertainty. For figures that require exact existing geometry, use the native source with the same evidence IDs.
- **Edit existing artwork.** Work on a copy in its original native format. Use `scripts/svg_edit.py inspect` to locate the actual object ID, child path and text segment. Use `apply-verify` for an SVG edit with paired real PDF/PNG exports. Give each operation its source reference and, where the brief limits visual changes, supply the permitted rectangles from the original rendering. Reversing the edits must recover the original canonical XML. A pixel comparison with the same renderer separately checks visible changes, including changes that propagate through shared SVG elements. Use the native editor for text that requires coordinated span reflow, complex styles or non-SVG sources. See [the scoped edit commands](references/work-orders.md).
- **Plot actual values.** Use `scripts/chart.py` for bar, line and scatter figures from tidy CSV/TSV and [the verification recipes](references/work-orders.md) for case-specific plots. Retain the source table, row/column mapping, label order, units and interval type. Prefer data-driven marks and their derived key. Do not digitize from a picture when the original table is available or invent significance. Keep unsupplied values unresolved.

## Export, verify and deliver

1. Keep the editable source and produce the actual PDF/PNG. Use `scripts/artifact.py render` with the case's dimensions and any specific font or visible-text requirements. Automatic export tries the next renderer if the candidate document fails those checks. Open the result at the intended size and verify complete labels, markers, colors and source units. Treat text-width estimates and PDF extraction as diagnostics for visual review. Retain scientific details that have a traceable source, including when source typography differs.
2. Write a complete `/app/output/result.json` with the original contract keys and value types. Include inputs and versions, actual editable artifacts, source mappings with object IDs, requested versus applied changes, measured render checks and unresolved points. Mark missing inputs, ambiguity and execution errors distinctly. Reopen files and review all required scientific assertions from the source; format checks are insufficient to verify content.
3. [Quickstart and labeled example](README.md). Use installed Python packages and renderers where available. The Skill requires Python 3.9+; lxml and PyMuPDF are used for edits and rendering, Pillow for TIFF and image comparison, and Matplotlib for charts.
