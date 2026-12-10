# Figure work orders and verification

## Locate and preserve original artwork

```bash
python scripts/svg_edit.py inspect original.svg --report original-objects.json
python scripts/svg_edit.py apply-verify original.svg requested-edits.json revised.svg \
  --export-dir paired --dpi 300 --require-change --report edit-proof.json
```

An operation selects `target:{"id":"..." }` or `target:{"path":[...]}`, from the inspection report. Child paths count all children from zero, including comments. Apply multiple operations in actual edit order. Prefer stable IDs, because insertions can shift a later path. Each operation has the exact `source_locator` from the work order or source.

| Operation | Additional fields |
|---|---|
| `text` | `before` and `after` for one exact text run in the target or its SVG text descendants. The inspected `text` is the content before any child elements. Use `"segment":"tail"` on a `tspan` to change text immediately following that span within its parent text element. Target the actual span and keep the other runs and attributes. |
| `attribute` | `name`, `before`, `after`. Use JSON null for an absent field. Existing transforms or styles can be changed with exact prior values. Use Clark notation for namespaced attributes. |
| `insert` | A safe, static SVG `tag`, optional `attributes`, `text` and child `index`. Otherwise append to the selected container. |
| `remove` | `expected_tag`, which must match the selected object type. |

Use `--allowed X0 Y0 X1 Y1` once per approved region from the original rendering at the requested resolution. The origin is at the top-left, and right and bottom coordinates are excluded. Multiple rectangles cover only their actual union, including when the rectangles are far apart. Choose these regions from the brief and original figure. Use `--require-change` for a visible edit. A revision of metadata can have a zero-pixel delta.

The paired command writes `before.pdf`, `after.pdf`, their same-size PNGs, and an edit report that joins source hashes, exact edits, both render records and changed-pixel counts. A visual scope failure retains those diagnostics and returns a nonzero status. Inspect the SVG references and render output if an edit affects shared graphics or linked assets. When a case calls for its own export filenames, a wholly different canvas, or a different native application, use `svg_edit.py apply` for the structural edit and compare the actual native exports after producing them.

```bash
python scripts/svg_edit.py compare original.png revised.png --allowed 80 160 520 270 --report pixels.json
```

The reverse XML check measures which source fields changed. The rendered comparison measures visible change, including transparency. Review both exports for fonts, linked images, selector effects, meaningful arrow directions and correct labels. For raster-only material describe which pieces were reconstructed and what is still uncertain.

## Use actual data for charts

```bash
python scripts/chart.py data.csv chart.svg --kind line --x time --x-type number \
  --y result --series group --lower interval_low --upper interval_high \
  --title "Measured response" --xlabel "Time (s)" --ylabel "Response (source unit)" \
  --report chart-data.json
```

Use the supplied table or an exact extraction from the original worksheet/table with a recorded locator. Use `--tsv` for tabs. Check units, category order, signs and interval semantics. The helper tracks source hash, exact values, mark/series IDs, and data mappings. For special scales, complex panels or other chart types, use a native plotting script with the same source and row inventory. Explicitly record any allowed transform or aggregation. Render the chart, check what each mark encodes, and compare with the table. On update, regenerate from the updated table and review legend and coordinates again.

## Verify the real export

```bash
python scripts/artifact.py render diagram.svg deliver/diagram --dpi 300 \
  --expect-width-mm 177 --expect-text "Readout" --report deliver/export.json
```

Adjust size, DPI and formats to the actual work order. `--width-px` can replace a DPI request when exact pixel width is specified. If a TIFF is required use `--tiff path.tiff` and, for CMYK, the actual authorized print profile via `--cmyk-icc profile.icc`. The helper reports measured PDF points, millimetres, text/fonts, PNG/TIFF dimensions and checksums. Use `--expect-font` for a required PDF font family and `--require-embedded-fonts` when the work order requires embedding. The TIFF ICC conversion does not apply to the PDF/PNG; use a capable prepress exporter when those formats require a specified color space. For other requested exports such as EPS, use the installed native editor and open the output. Retain editable SVG and inspect the rendered preview with the actual fonts and image links.

Complete the case result using the exact fields in `output_contract`. Artifacts, values and locators should resolve to real files and reported elements. Record which exports and checks actually ran. Keep missing material, unresolved scientific meaning and software failure distinct.
