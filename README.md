# Scientific Diagram Forge

An Agent Skill for drawing source-linked schematics, plotting supplied data, and making verified local edits to SVG. Each diagram has named editable layers and an evidence map. The edit tool checks that the recorded operations account for the XML changes and can compare actual before-and-after PDF and PNG exports under the same renderer.

## Run

Open [SKILL.md](SKILL.md) with the work order and the original files. In Harbor the inputs are under `/input`, the Skill under `/skills/weekly-skill` and final outputs under `/app/output`. In a standalone checkout use Python 3.9+ and `python -m pip install -r requirements.txt`. Inkscape or CairoSVG can provide an alternative SVG rendering path. Review the font families against the actual case's text.

### Synthetic example

[Brief](examples/input.md) · [Diagram ledger](examples/diagram.json) · [Editable sample SVG](examples/example.svg) · [Exact edit request](examples/edit.json)

```bash
python scripts/diagram.py examples/diagram.json out/demo.svg --report out/evidence.json
python scripts/svg_edit.py apply-verify out/demo.svg examples/edit.json out/revised.svg \
  --export-dir out/paired --dpi 300 --expect-width-mm 177 \
  --expect-text "Signal readout" --allowed 1195 528 1480 605 \
  --require-change --report out/edit-proof.json
```

The material is fictional. In the local PyMuPDF 1.27.2.3 run, the revised 177 mm-wide PDF contained the expected label, and all 2,568 changed preview pixels were inside the approved label area. A separate local check changed one shared SVG marker whose two uses were on opposite sides of the figure. The structural edit succeeded and the visual check identified 1,200 changed pixels in the second, unapproved area.

The node renderer wraps complete labels without changing the data. In a synthetic 20-node calibration panel at 183 mm, the previous one-line layout had no complete labels inside the node boxes. The revised layout kept all 20 inside their boxes, including signed values and units, in both PyMuPDF and a Linux librsvg/Cairo export. Both PDFs used native text and vector shapes.

A runnable numeric fixture is [examples/demo-table.csv](examples/demo-table.csv). See [the schematic ledger](references/schematic.md) and [work-order recipes](references/work-orders.md) for chart, edit and export commands. The tools run offline. Version 3.2.0. The diagram, chart and PDF utility routines reuse the companion scientific Skills' tested code, bundled locally with the current scripts.
