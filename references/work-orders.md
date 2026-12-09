# Figure work orders and verification

## Locate and preserve original artwork

```bash
python scripts/svg_edit.py inspect original.svg --report original-objects.json
python scripts/svg_edit.py apply original.svg requested-edits.json revised.svg --report edit-proof.json
```

An operation selects `target:{"id":"..." }` or `target:{"path":[...]}`, from the inspection report. Child paths count all children from zero, including comments. Apply multiple operations in actual edit order. Prefer stable IDs, because insertions can shift a later path. Each operation has the exact `source_locator` from the work order or source.

| Operation | Additional fields |
|---|---|
| `text` | `before` and `after` for one exact text run in the target or its SVG text descendants. |
| `attribute` | `name`, `before`, `after`. Use JSON null for an absent field. Existing transforms or styles can be changed with exact prior values. Use Clark notation for namespaced attributes. |
| `insert` | A safe, static SVG `tag`, optional `attributes`, `text` and child `index`. Otherwise append to the selected container. |
| `remove` | `expected_tag`, which must match the selected object type. |

When the supplied source has text split across multiple nodes or external native objects, edit the exact objects using the native editor. Then run a before-and-after render at the same DPI. Check that the requested delta is visible and unrelated parts were preserved. This comparison reports actual changed pixels. An optional approved rectangle detects differences beyond that visible area.

```bash
python scripts/svg_edit.py compare original.png revised.png --report pixels.json
```

Matching XML after reversing operations is evidence of structural preservation. It does not guarantee rendering fidelity, especially for fonts, linked images, stylesheet selectors or unsupported SVG features. Reopen both exports and check the appearance. For raster-only material describe which pieces were reconstructed and what is still uncertain.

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
