#!/usr/bin/env python3
"""Plot source table rows as editable vector SVG with row-level provenance."""

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import re

COLORS = ("#216a91", "#ad593b", "#337a57", "#78538d", "#a37829", "#42526a")
MARKERS = ("o", "s", "^", "D", "v", "P")


def finite(value):
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ValueError(f"Non-finite value {value!r}")
    return parsed


def load_rows(path, args):
    rows = []
    seen = set()
    omitted = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t" if args.tsv else ",")
        names = reader.fieldnames or []
        fields = {args.x, args.y, args.series, args.lower, args.upper} - {None}
        if len(names) != len(set(names)):
            raise ValueError("Two table columns have the same header")
        if fields - set(names):
            raise ValueError(f"Missing table columns {sorted(fields-set(names))}")
        for row in reader:
            index = reader.line_num
            if None in row:
                raise ValueError(f"Extra values in source row ending at line {index}")
            if not all(row[key] and row[key].strip() for key in fields):
                if args.skip_missing:
                    omitted.append(index)
                    continue
                raise ValueError(f"Blank source field in row ending at line {index}")
            x = row[args.x].strip()
            x = x if args.x_type == "category" else finite(x)
            y = finite(row[args.y])
            series = row[args.series].strip() if args.series else None
            key = (series, x)
            if key in seen and args.kind != "scatter":
                raise ValueError(f"Repeated series/x at line {index}; choose the supported aggregation from the workorder or use scatter")
            seen.add(key)
            record = {"line": index, "series": series, "x": x, "y": y}
            if args.lower:
                lo, hi = finite(row[args.lower]), finite(row[args.upper])
                if lo > y or hi < y:
                    raise ValueError(f"Bounds do not bracket the value in row ending at line {index}")
                record.update({"lower": lo, "upper": hi})
            rows.append(record)
    if not rows:
        raise ValueError("No data rows")
    return rows, omitted


def draw(rows, args, plt):
    fig, ax = plt.subplots(figsize=tuple(args.inches), layout="constrained")
    categories = list(dict.fromkeys(row["x"] for row in rows))
    groups = list(dict.fromkeys(row["series"] for row in rows))
    if len(groups) > len(COLORS):
        raise ValueError("Split the work into labeled panels or choose a larger intentional palette")
    for index, group in enumerate(groups):
        records = [r for r in rows if r["series"] == group]
        if args.kind == "line":
            records.sort(key=lambda r: (categories.index(r["x"]) if args.x_type == "category" else r["x"]))
        x = [categories.index(r["x"]) if args.x_type == "category" else r["x"] for r in records]
        y = [r["y"] for r in records]
        error = [[r["y"]-r["lower"] for r in records], [r["upper"]-r["y"] for r in records]] if args.lower else None
        color = COLORS[index]
        if args.kind == "bar":
            slots = len(groups)
            width = 0.79 / slots
            pos = [v+width*(index-(slots-1)/2) for v in x]
            bars = ax.bar(pos, y, width*0.92, yerr=error, capsize=4, color=color,
                          edgecolor="#172438", linewidth=0.7, label=group)
            for bar, row in zip(bars, records):
                row["svg_id"] = f"row-{row['line']}"
                bar.set_gid(row["svg_id"])
        else:
            line, *_ = ax.errorbar(x, y, yerr=error, color=color, marker=MARKERS[index],
                                   linestyle="-" if args.kind == "line" else "none",
                                   capsize=4, label=group, linewidth=1.6, markersize=5)
            line.set_gid(f"series-{index+1}")
    if args.x_type == "category":
        ax.set_xticks(range(len(categories)), categories, rotation=args.rotation,
                      ha="right" if args.rotation else "center")
    ax.set(xlabel=args.xlabel, ylabel=args.ylabel)
    ax.set_title(args.title, loc="left", pad=14, fontweight="bold")
    ax.grid(axis="y", color="#dce4eb", linewidth=0.7)
    ax.set_axisbelow(True)
    ax.spines[["top", "right"]].set_visible(False)
    if args.kind == "bar":
        low, high = ax.get_ylim()
        ax.set_ylim(min(0, low), max(0, high))
    if args.series:
        ax.legend(frameon=False)
    styles = [{"series": group, "color": COLORS[i],
               "marker": None if args.kind == "bar" else MARKERS[i],
               "series_svg_id": None if args.kind == "bar" else f"series-{i+1}"}
              for i, group in enumerate(groups)]
    return fig, styles


def svg_longhand_fonts(path):
    """Make Matplotlib's inline text fonts readable in simpler SVG renderers."""
    shorthand = re.compile(r"\bfont:\s*(?:(700|bold)\s+)?([\d.]+px)\s+'DejaVu Sans'")
    def longhand(match):
        weight, size = match.groups()
        return f"font-family: DejaVu Sans, sans-serif; font-size: {size}; font-weight: {weight or 400}"
    path.write_text(shorthand.sub(longhand, path.read_text(encoding="utf-8")), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("svg", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--kind", choices=["bar", "line", "scatter"], required=True)
    parser.add_argument("--x", required=True)
    parser.add_argument("--y", required=True)
    parser.add_argument("--x-type", choices=["number", "category"], required=True)
    parser.add_argument("--series")
    parser.add_argument("--lower", help="Column containing the lower endpoint of a source interval")
    parser.add_argument("--upper", help="Column containing the upper endpoint of a source interval")
    parser.add_argument("--title", required=True)
    parser.add_argument("--xlabel", required=True)
    parser.add_argument("--ylabel", required=True)
    parser.add_argument("--rotation", type=int, default=0)
    parser.add_argument("--inches", type=float, nargs=2, default=(7.2, 4.6))
    parser.add_argument("--tsv", action="store_true")
    parser.add_argument("--skip-missing", action="store_true", help="Omit blank rows and report their line numbers")
    args = parser.parse_args()
    if bool(args.lower) != bool(args.upper):
        parser.error("Bounds require both --lower and --upper")
    if args.kind == "bar" and args.x_type != "category":
        parser.error("Bar layout uses discrete categories; choose --x-type category")
    if len({p.resolve() for p in (args.source, args.svg, args.report)}) != 3:
        parser.error("Keep the input, SVG and report paths distinct")
    if not all(math.isfinite(v) and v > 0 for v in args.inches):
        parser.error("Figure dimensions must be finite and positive")
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        matplotlib.rcParams.update({"svg.fonttype": "none", "svg.hashsalt": "scientific-diagram-forge",
                                    "font.family": "DejaVu Sans", "axes.labelcolor": "#182b3a",
                                    "xtick.color": "#182b3a", "ytick.color": "#182b3a"})
        rows, missing = load_rows(args.source, args)
        figure, styles = draw(rows, args, plt)
        args.svg.parent.mkdir(parents=True, exist_ok=True)
        figure.savefig(args.svg, format="svg", metadata={"Date": None})
        plt.close(figure)
        svg_longhand_fonts(args.svg)
        report = {
            "source": str(args.source), "sha256": hashlib.sha256(args.source.read_bytes()).hexdigest(),
            "csv_delimiter": "\\t" if args.tsv else ",", "plot_kind": args.kind, "x_type": args.x_type,
            "columns": {name: getattr(args, name) for name in ("x", "y", "series", "lower", "upper")},
            "axis_labels": {"x": args.xlabel, "y": args.ylabel},
            "row_locator": "One-based source line at end of each CSV record",
            "rows": rows, "series_styles": styles, "omitted_missing_lines": missing,
            "matplotlib_version": matplotlib.__version__,
        }
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
    except (ImportError, OSError, ValueError) as error:
        parser.exit(1, f"chart: {error}\n")


if __name__ == "__main__":
    main()
