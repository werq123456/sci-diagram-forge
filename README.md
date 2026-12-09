# Scientific Diagram Forge

An Agent Skill for drawing source-linked schematics, plotting supplied data, and making verified local edits to SVG. Each diagram has named editable layers and an evidence map. The SVG edit tool proves that the recorded operations account for the XML changes. The export tool uses an actual SVG renderer and generates PNG from the checked PDF.

## Run

Open [SKILL.md](SKILL.md) with the work order and the original files. In Harbor the inputs are under `/input`, the Skill under `/skills/weekly-skill` and final outputs under `/app/output`. In a standalone checkout use Python 3.9+ and `python -m pip install -r requirements.txt`. Inkscape or CairoSVG can provide an alternative SVG rendering path. Review the font families against the actual case's text.

### Synthetic example

[Brief](examples/input.md) · [Diagram ledger](examples/diagram.json) · [Editable sample SVG](examples/example.svg) · [Exact edit request](examples/edit.json)

```bash
python scripts/diagram.py examples/diagram.json out/demo.svg --report out/evidence.json
python scripts/artifact.py render out/demo.svg out/demo --dpi 300 \
  --expect-width-mm 177 --expect-text "Readout" --report out/export.json
python scripts/svg_edit.py apply out/demo.svg examples/edit.json out/revised.svg --report out/edit-proof.json
python scripts/artifact.py render out/revised.svg out/revised --dpi 300 \
  --expect-text "Signal readout" --report out/revised-export.json
```

The sample materials are fictional. A runnable numeric fixture is [examples/demo-table.csv](examples/demo-table.csv). See [the schematic ledger](references/schematic.md) and [work-order recipes](references/work-orders.md) for chart, edit and export commands. Content requiring more complex native geometry or typography may need a compatible editor. The scripts run offline. Version 3.0.0. The diagram, chart and PDF utility routines reuse the companion scientific Skills' tested code, bundled locally with the current scripts.
