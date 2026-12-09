# Evidence-linked schematic ledger

Run `python scripts/diagram.py specification.json figure.svg --report evidence.json`. The renderer places supplied objects and emits the same evidence-linked SVG groups on repeat runs. See [the synthetic ink-flow example](../examples/diagram.json).

| Field | Meaning |
|---|---|
| `input_id`, `title`, `subtitle` | Identity and visible heading. |
| `canvas:[width,height]` | Coordinate units of the viewBox. Optional `print_width_mm` sets actual SVG width in millimetres while retaining the aspect ratio. |
| `sources` | `[{id,file,locator,version?,notes?}]`. Use case-specific locators and actual source identities. |
| `compartments` | `[{id,label,box:[x,y,w,h],parent?,fill?,evidence:[…]}]`. Put parents before children and keep each child inside its parent's bounds. The nesting is editable in SVG. |
| `nodes` | `[{id,label,kind,at:[x,y],size:[w,h]?,compartment?,evidence:[…],uncertainty?}]`. Labels can use Unicode and explicit line breaks. Keep actual relationships in the supplied geometry. |
| `edges` | `[{id,from,to,relation,evidence:[…],via?,label?,label_at?,directed?,uncertainty?,value?}]`. Waypoints and label positions are absolute viewBox coordinates. Edge direction is source to target. A stated but uncertain link carries a visible question mark. |
| `edge_width` | Optional `{label,domain:[min,max],range:[thin,thick]}`. Supply a source for the value and make the unit/domain explicit. The scale is linear and its key uses the same stroke widths. |
| `legend_at`, `legend_title`, `relation_labels` | Explicit key placement and wording where useful. Legend samples are derived from rendered relations. |

Entity kinds `gene`, `rna`, `protein`, `complex`, `receptor`, `ligand`, `metabolite`, `process`, `phenotype`, `cell` and `unknown` are graphic defaults. Use `process` or `unknown` for an item outside that vocabulary, with its actual scientific label. Frame positioning can express physical containment without a link. For biological figures do not equate a gene with its product, a state with an entity, or a cell type with a compartment.

| Edge | Glyph |
|---|---|
| `sequence` | Solid directional arrow for stated process order. |
| `activation` | Solid arrow. Use only for a supported effect. |
| `inhibition` | Terminal bar. |
| `binding` | Neutral link unless the source explicitly supports directed binding. |
| `association` | Dashed neutral link. |
| `phosphorylation`, `dephosphorylation`, `ubiquitination`, `modification` | Diamond terminator with relation-specific stroke and optional precise label. |
| `transport` | Dashed open arrow. |
| `recruitment` | Solid open arrow. |
| `conversion` | Dash-dot arrow for a documented state conversion. |
| `unknown` | Dotted neutral link. |

Nodes, edges and regions use `node-ID`, `edge-ID` and `compartment-ID` with `data-evidence`. Material records remain in the JSON report along with warnings. Before export fix overlaps and explicitly show supported forks, feedback and containment. The diagram does not interpret the supplied data or infer missing edges.
