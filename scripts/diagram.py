#!/usr/bin/env python3
"""Render an evidence-linked mechanism graph as a layered, editable SVG."""

import argparse
import json
import math
from pathlib import Path
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET

SVG = "http://www.w3.org/2000/svg"
INK = "http://www.inkscape.org/namespaces/inkscape"
ET.register_namespace("", SVG)
ET.register_namespace("inkscape", INK)
VERSION = "3.2.0"
FONT = "DejaVu Sans, Noto Sans, sans-serif"
ID = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*\Z")
COLOR = re.compile(r"#[a-fA-F0-9]{6}\Z")
NODE_STYLE = {
    "gene": ("#f3e8ff", "#743899", 4),
    "rna": ("#f3e8ff", "#743899", 22),
    "protein": ("#e7f1fb", "#28618c", 12),
    "complex": ("#e5f5f0", "#286c5c", 4),
    "receptor": ("#e4f5f5", "#18717a", 8),
    "ligand": ("#eef4df", "#587238", 24),
    "metabolite": ("#fff3df", "#966019", 24),
    "process": ("#f3f4f6", "#576576", 6),
    "phenotype": ("#fff0ee", "#aa4b3e", 8),
    "cell": ("#f6f1ec", "#826044", 24),
    "unknown": ("#ffffff", "#607186", 6),
}
# Label, stroke, end marker, dash pattern. Color is redundant with shape/style.
RELATIONS = {
    "sequence": ("Sequence", "#324b66", "arrow", ""),
    "activation": ("Activation", "#17684f", "arrow", ""),
    "inhibition": ("Inhibition", "#a13c4a", "bar", ""),
    "binding": ("Binding", "#375776", "none", ""),
    "association": ("Association", "#586577", "none", "4 4"),
    "phosphorylation": ("Phosphorylation", "#775294", "diamond", ""),
    "dephosphorylation": ("Dephosphorylation", "#775294", "diamond", "2 4"),
    "ubiquitination": ("Ubiquitination", "#865827", "diamond", "7 4"),
    "modification": ("Modification", "#775294", "diamond", "7 4"),
    "transport": ("Transport", "#287188", "open", "8 4"),
    "recruitment": ("Recruitment", "#375776", "open", ""),
    "conversion": ("Conversion", "#4c6279", "arrow", "10 3 2 3"),
    "unknown": ("Unresolved relationship", "#586577", "none", "2 5"),
}


def need(ok, message):
    if not ok:
        raise ValueError(message)


def number(value):
    return type(value) in (float, int) and math.isfinite(value)


def parts(value, length):
    return isinstance(value, list) and len(value) == length and all(map(number, value))


def indexed(items, field):
    result = {}
    for item in items:
        key = item["id"]
        need(isinstance(key, str) and ID.fullmatch(key), f"{field}: invalid ID {key!r}")
        need(key not in result, f"{field}: repeated ID {key}")
        result[key] = item
    return result


def xy_text_width(value, size):
    return sum(
        1.0 if unicodedata.east_asian_width(char) in {"W", "F"}
        else 0.36 if char in " .:,ilIj|!"
        else 0.86 if char in "MWmw"
        else 0.74 if char.isupper()
        else 0.61
        for char in value
    ) * size


def wrap_label(value, width, font_size):
    """Wrap at ordinary spaces while preserving complete words, units and explicit line breaks."""
    lines = []
    for paragraph in value.split("\n"):
        if xy_text_width(paragraph, font_size) <= width:
            lines.append(paragraph)
            continue
        current = ""
        # NBSP and narrow NBSP stay inside a single token, as used for a value and its unit.
        for token in re.findall(r"[^ \t]+", paragraph):
            candidate = f"{current} {token}" if current else token
            if current and xy_text_width(candidate, font_size) > width:
                lines.append(current)
                current = token
            else:
                current = candidate
        lines.append(current)
    return lines


def node_label(node, points_per_unit):
    width, height = node.get("size", [140, 48])
    value = node["label"]
    size = node.get("label_size", 16)
    available = max(0, width-22)
    lines = wrap_label(value, available, size)
    leading = size*19/16
    required_width = max(xy_text_width(line, size) for line in lines)+22
    required_height = len(lines)*leading+8
    return {"id": node["id"], "label": value, "visible_lines": lines,
            "font_size": size, "nominal_print_pt": round(size*points_per_unit, 2),
            "line_spacing": leading, "node_size": [width, height],
            "estimated_minimum_box": [math.ceil(required_width), math.ceil(required_height)],
            "fits_estimate": required_width <= width and required_height <= height}


def validate(spec):
    width, height = spec["canvas"]
    need(parts(spec["canvas"], 2) and min(width, height) > 0, "Invalid canvas")
    need(bool(spec["title"].strip()), "Diagram title is empty")
    sources = indexed(spec["sources"], "sources")
    nodes = indexed(spec["nodes"], "nodes")
    need("edges" in spec, "Provide the edges array, using [] for a diagram without connectors")
    edges = indexed(spec["edges"], "edges")
    zones = indexed(spec.get("compartments", []), "compartments")
    need(sources and nodes, "At least one source and one node are required")
    warnings = []
    if "print_width_mm" in spec:
        need(number(spec["print_width_mm"]) and spec["print_width_mm"] > 0,
             "print_width_mm must be a finite positive length")
    if "min_label_pt" in spec:
        need(number(spec["min_label_pt"]) and spec["min_label_pt"] > 0,
             "min_label_pt must be a finite positive size")
    for source in sources.values():
        for key in ("file", "locator"):
            need(isinstance(source.get(key), str) and source[key].strip(),
                 f"{source['id']}: missing source {key}")
    for item in (*nodes.values(), *edges.values(), *zones.values()):
        refs = item.get("evidence", [])
        need(isinstance(refs, list) and all(ref in sources for ref in refs),
             f"{item['id']}: evidence references must resolve")
        need(refs or item.get("uncertainty"), f"{item['id']}: add evidence or an uncertainty")
    created_zones = {}
    for zone in zones.values():
        need(isinstance(zone["label"], str), f"{zone['id']}: expected text label")
        need(parts(zone["box"], 4), f"{zone['id']}: invalid box")
        x, y, w, h = zone["box"]
        need(w > 0 and h > 0 and x >= 0 and y >= 0 and x+w <= width and y+h <= height,
             f"{zone['id']}: compartment is outside the canvas")
        need(COLOR.fullmatch(zone.get("fill", "#f4f7fa")), f"{zone['id']}: invalid fill")
        if zone.get("parent"):
            need(zone["parent"] in created_zones, f"{zone['id']}: declare the parent compartment first")
            px, py, pw, ph = created_zones[zone["parent"]]["box"]
            need(px <= x and py <= y and x+w <= px+pw and y+h <= py+ph,
                 f"{zone['id']}: child compartment is outside its parent")
        created_zones[zone["id"]] = zone
    for node in nodes.values():
        key = node["id"]
        need(node["kind"] in NODE_STYLE, f"{key}: unknown node kind {node['kind']!r}")
        need(isinstance(node["label"], str) and node["label"].strip(), f"{key}: empty label")
        if "label_size" in node:
            need(number(node["label_size"]) and node["label_size"] > 0,
                 f"{key}: label_size must be a finite positive size")
        need(parts(node["at"], 2) and parts(node.get("size", [140, 48]), 2),
             f"{key}: invalid position or size")
        x, y = node["at"]
        w, h = node.get("size", [140, 48])
        need(w > 0 and h > 0 and w/2 <= x <= width-w/2 and h/2 <= y <= height-h/2,
             f"{key}: node is outside the canvas")
        zone_id = node.get("compartment")
        if zone_id is not None:
            need(zone_id in zones, f"{key}: unknown compartment {zone_id!r}")
            zx, zy, zw, zh = zones[zone_id]["box"]
            if not (zx <= x <= zx+zw and zy <= y <= zy+zh):
                warnings.append(f"{key}: node center is outside its assigned compartment")
    for edge in edges.values():
        key = edge["id"]
        need(edge["from"] in nodes and edge["to"] in nodes, f"{key}: unknown endpoint")
        need(edge["relation"] in RELATIONS, f"{key}: unsupported relation")
        if "value" in edge:
            need(spec.get("edge_width"), f"{key}: value needs a declared width mapping")
        if edge["relation"] in {"unknown", "association"}:
            need(not edge.get("directed"), f"{key}: relationship does not imply direction")
        for point in edge.get("via", []):
            need(parts(point, 2) and 0 <= point[0] <= width and 0 <= point[1] <= height,
                 f"{key}: invalid or out-of-bounds waypoint")
        if "label_at" in edge:
            need(parts(edge["label_at"], 2), f"{key}: invalid label position")
        if edge["from"] == edge["to"]:
            need(len(edge.get("via", [])) >= 2, f"{key}: a self-loop needs two waypoints")
    scale = spec.get("edge_width")
    if scale:
        domain, stroke = scale["domain"], scale["range"]
        need(parts(domain, 2) and domain[0] < domain[1], "Invalid width domain")
        need(parts(stroke, 2) and 0 < stroke[0] < stroke[1], "Invalid width range")
        for edge in edges.values():
            if "value" in edge:
                value = edge["value"]
                need(number(value) and domain[0] <= value <= domain[1],
                     f"{edge['id']}: width value falls outside the declared domain")
    for i, a in enumerate(nodes.values()):
        ax, ay = a["at"]
        aw, ah = a.get("size", [140, 48])
        for b in list(nodes.values())[i+1:]:
            bx, by = b["at"]
            bw, bh = b.get("size", [140, 48])
            if abs(ax-bx) < (aw+bw)/2 and abs(ay-by) < (ah+bh)/2:
                warnings.append(f"{a['id']} / {b['id']}: overlapping node boxes")
    return sources, nodes, edges, zones, warnings


def svg(parent, tag, text=None, **attrs):
    node = ET.SubElement(parent, f"{{{SVG}}}{tag}", {
        key.replace("_", "-"): str(value) for key, value in attrs.items() if value is not None
    })
    node.text = text
    return node


def layer(root, label, key):
    element = svg(root, "g", id=f"layer-{key}")
    element.set(f"{{{INK}}}groupmode", "layer")
    element.set(f"{{{INK}}}label", label)
    return element


def evidence_layer(parent, prefix, obj):
    group = svg(parent, "g", id=f"{prefix}-{obj['id']}",
                data_evidence=" ".join(obj.get("evidence", [])))
    svg(group, "title", obj.get("label") or obj["id"])
    if obj.get("uncertainty"):
        svg(group, "desc", obj["uncertainty"])
    return group


def text(parent, x, y, label, size=16, color="#182b3a", anchor="start", **attrs):
    return svg(parent, "text", label, x=x, y=y, font_family=FONT, font_size=size,
               fill=color, text_anchor=anchor, **attrs)


def boundary(node, target):
    x, y = node["at"]
    w, h = node.get("size", [140, 48])
    dx, dy = target[0]-x, target[1]-y
    need(dx or dy, f"{node['id']}: zero-length route; supply a waypoint")
    scale = 1 / max(abs(dx)/(w/2), abs(dy)/(h/2))
    return x + dx*scale, y + dy*scale


def segment_hits_box(start, stop, node, margin=3):
    """Test interior intersections without counting a harmless border touch."""
    cx, cy = node["at"]
    w, h = node.get("size", [140, 48])
    left, right = cx-w/2+margin, cx+w/2-margin
    top, bottom = cy-h/2+margin, cy+h/2-margin
    first, last = 0.0, 1.0
    for origin, end, low, high in zip(start, stop, (left, top), (right, bottom)):
        step = end - origin
        if step == 0:
            if origin < low or origin > high:
                return False
        else:
            limits = sorted(((low-origin)/step, (high-origin)/step))
            first, last = max(first, limits[0]), min(last, limits[1])
    return first <= last


def points_attr(points):
    return " ".join(f"{x:g},{y:g}" for x, y in points)


def dash_path(points, pattern):
    lengths = [float(n) for n in pattern.split()]
    phase, remaining, active = 0, lengths[0], False
    result = []
    for a, b in zip(points, points[1:]):
        distance = math.dist(a, b)
        if distance == 0:
            continue
        dx, dy = (b[0]-a[0])/distance, (b[1]-a[1])/distance
        position = 0
        while distance-position > 1e-8:
            end = position+min(remaining, distance-position)
            if phase % 2 == 0:
                if not active:
                    result.append(f"M{a[0]+dx*position:g},{a[1]+dy*position:g}")
                result.append(f"L{a[0]+dx*end:g},{a[1]+dy*end:g}")
                active = True
            remaining -= end-position
            position = end
            if remaining <= 1e-8:
                phase = (phase+1) % len(lengths)
                remaining = lengths[phase]
                active = False
    return " ".join(result)


def line(parent, points, color, width, marker, dash):
    a, b = points[-2:]
    vx, vy = b[0]-a[0], b[1]-a[1]
    length = math.hypot(vx, vy)
    need(length, "Repeated final waypoint")
    ux, uy = vx/length, vy/length

    def offset(back, across):
        return b[0]-ux*back-uy*across, b[1]-uy*back+ux*across

    size = min(length*0.75, max(12, width*2.6))
    half = size*0.43
    gap = min(length*0.2, max(3.3, width*0.85))
    trim = gap + size if marker == "diamond" else gap if marker == "bar" else 0
    route = [*points[:-1], offset(trim, 0)]
    style = dict(fill="none", stroke=color, stroke_width=width, stroke_linecap="round",
                 stroke_linejoin="round")
    if dash:
        # Use explicit editable vector segments for converters that ignore dasharray.
        svg(parent, "path", d=dash_path(route, dash), data_dash_pattern=dash, **style)
    else:
        svg(parent, "polyline", points=points_attr(route), **style)
    if marker == "arrow":
        svg(parent, "polygon", points=points_attr([b, offset(size, half), offset(size, -half)]),
            fill=color)
    elif marker in {"bar", "open"}:
        marker_points = [offset(gap, half), offset(gap, -half)] if marker == "bar" else [
            offset(size, half), b, offset(size, -half)]
        svg(parent, "polyline", points=points_attr(marker_points), fill="none",
            stroke=color, stroke_width=max(width, 2.2), stroke_linejoin="round")
    elif marker == "diamond":
        tip = offset(gap, 0)
        svg(parent, "polyline", points=points_attr([
            tip, offset(gap+size/2, half), offset(gap+size, 0),
            offset(gap+size/2, -half), tip,
        ]), stroke=color, stroke_width=1.7, fill="#ffffff")


def render(spec, output):
    sources, nodes, edges, zones, warnings = validate(spec)
    w, h = spec["canvas"]
    print_width = spec.get("print_width_mm")
    dimensions = (str(w), str(h)) if print_width is None else (
        f"{print_width:g}mm", f"{print_width*h/w:g}mm")
    root = ET.Element(f"{{{SVG}}}svg", {
        "width": dimensions[0], "height": dimensions[1], "viewBox": f"0 0 {w} {h}", "role": "img",
        "aria-labelledby": "diagram-title",
    })
    svg(root, "title", spec["title"], id="diagram-title")
    svg(root, "metadata", f"scientific-diagram-forge {VERSION}")
    bg = layer(root, "Page and compartments", "compartments")
    svg(bg, "rect", x=0, y=0, width=w, height=h, fill="#ffffff")
    grouped = {}
    for zone in zones.values():
        x, y, zw, zh = zone["box"]
        group = evidence_layer(grouped[zone["parent"]] if zone.get("parent") else bg,
                               "compartment", zone)
        grouped[zone["id"]] = group
        svg(group, "rect", x=x, y=y, width=zw, height=zh, rx=zone.get("radius", 12),
            fill=zone.get("fill", "#f4f7fa"), stroke="#b7c6d1", stroke_width=1)
        text(group, x+16, y+25, zone["label"], 14, color="#36516a", font_weight=700)
    interactions = layer(root, "Interactions", "interactions")
    edge_labels = []
    scale = spec.get("edge_width")
    for edge in edges.values():
        source, target = nodes[edge["from"]], nodes[edge["to"]]
        inner = [tuple(p) for p in edge.get("via", [])]
        start = boundary(source, inner[0] if inner else target["at"])
        stop = boundary(target, inner[-1] if inner else source["at"])
        route = [start, *inner, stop]
        need(all(a != b for a, b in zip(route, route[1:])), f"{edge['id']}: repeated route point")
        for key, node in nodes.items():
            if key not in {edge["from"], edge["to"]} and any(
                segment_hits_box(a, b, node) for a, b in zip(route, route[1:])
            ):
                warnings.append(f"{edge['id']}: route crosses node {key}")
        _, color, marker, dash = RELATIONS[edge["relation"]]
        if edge["relation"] == "binding":
            marker = "arrow" if edge.get("directed") else "none"
        if edge.get("uncertainty"):
            dash = dash or "4 4"
        stroke = 2.2
        if scale and "value" in edge:
            lo, hi = scale["domain"]
            thin, thick = scale["range"]
            stroke = thin + (thick-thin)*(edge["value"]-lo)/(hi-lo)
        group = evidence_layer(interactions, "edge", edge)
        group.set("data-relation", edge["relation"])
        group.set("data-from", edge["from"])
        group.set("data-to", edge["to"])
        line(group, route, color, stroke, marker, dash)
        label = edge.get("label", "")
        if edge.get("uncertainty"):
            label = "? " + label if label else "?"
        if label:
            a, b = max(zip(route, route[1:]), key=lambda pair: math.dist(*pair))
            default_label = [(a[0]+b[0])/2, (a[1]+b[1])/2-12]
            edge_labels.append((edge, *edge.get("label_at", default_label), label, color))
    entities = layer(root, "Entities", "entities")
    point_scale = print_width/w*72/25.4 if print_width is not None else 0.75
    node_labels = []
    for node in nodes.values():
        x, y = node["at"]
        nw, nh = node.get("size", [140, 48])
        fill, border, radius = NODE_STYLE[node["kind"]]
        group = evidence_layer(entities, "node", node)
        group.set("data-kind", node["kind"])
        if node.get("compartment"):
            group.set("data-compartment", node["compartment"])
        svg(group, "rect", x=x-nw/2, y=y-nh/2, width=nw, height=nh, rx=radius,
            fill=fill, stroke=border, stroke_width=1.7,
            stroke_dasharray="4 3" if node.get("uncertainty") else None)
        if node["kind"] == "complex":
            svg(group, "rect", x=x-nw/2+4, y=y-nh/2+4, width=nw-8, height=nh-8, rx=radius,
                fill="none", stroke=border, stroke_width=0.7)
        placement = node_label(node, point_scale)
        node_labels.append(placement)
        lines, size = placement["visible_lines"], placement["font_size"]
        if not placement["fits_estimate"]:
            minimum_w, minimum_h = placement["estimated_minimum_box"]
            warnings.append(f"{node['id']}: full label needs about {minimum_w} × {minimum_h} canvas units "
                            f"at the current wrapping and size; inspect the render and adjust the box")
        if "min_label_pt" in spec and size*point_scale < spec["min_label_pt"]:
            warnings.append(f"{node['id']}: nominal label {placement['nominal_print_pt']:g} pt "
                            f"is below the requested {spec['min_label_pt']:g} pt; review output sizing")
        for i, label in enumerate(lines):
            text(group, x, y+5*size/16+(i-(len(lines)-1)/2)*placement["line_spacing"],
                 label, size=size, anchor="middle",
                 font_weight=600, font_style="italic" if node.get("italic") else None)
    labels = layer(root, "Labels and legend", "labels")
    text(labels, 30, 46, spec["title"], 28, font_weight=700, id="display-title")
    if spec.get("subtitle"):
        text(labels, 30, 72, spec["subtitle"], 14, color="#476078")
    for edge, x, y, label, color in edge_labels:
        half = xy_text_width(label, 13)/2 + 5
        if x-half < 0 or x+half > w or y-13 < 0 or y+5 > h:
            warnings.append(f"{edge['id']}: edge label may clip against the canvas")
        for key, item in nodes.items():
            nx, ny = item["at"]
            nw, nh = item.get("size", [140, 48])
            if abs(x-nx) < half+nw/2 and y+5 > ny-nh/2 and y-13 < ny+nh/2:
                warnings.append(f"{edge['id']}: edge label may mask node {key}")
        group = evidence_layer(labels, "label", edge)
        svg(group, "rect", x=x-half, y=y-13, width=2*half, height=18, rx=3,
            fill="#ffffff", opacity=0.96)
        text(group, x, y, label, 13, color, "middle")
    used_relations = {(e["relation"], bool(e.get("directed"))) for e in edges.values()}
    if spec.get("legend", True):
        x, y = spec.get("legend_at", [30, h-65])
        x0 = x
        text(labels, x, y, spec.get("legend_title", "Interaction key"), 14, font_weight=700)
        y += 24
        entries = []
        for key, (label, color, marker, dash) in RELATIONS.items():
            for relation, directed in sorted(used_relations):
                if relation != key:
                    continue
                if key == "binding":
                    marker = "arrow" if directed else "none"
                    label = "Directed binding" if directed else "Binding"
                entries.append((spec.get("relation_labels", {}).get(relation, label),
                                color, 2.2, marker, dash))
        if any(edge.get("uncertainty") and not RELATIONS[edge["relation"]][3] for edge in edges.values()):
            entries.append((spec.get("uncertainty_label", "Dashed on a solid relation: uncertain"),
                            "#586577", 2.2, "none", "4 4"))
        if scale and any("value" in edge for edge in edges.values()):
            for value, weight in zip(scale["domain"], scale["range"]):
                entries.append((f"{scale['label']} {value:g}", "#455a6c", weight, "none", ""))
        for label, color, weight, marker, dash in entries:
            extent = 66+xy_text_width(label, 13)
            if x+extent > w-24 and x > x0:
                x, y = x0, y+25
            line(labels, [(x, y-4), (x+32, y-4)], color, weight, marker, dash)
            text(labels, x+42, y, label, 13)
            x += extent
        if y > h-12:
            warnings.append("Legend exceeds the bottom margin; move it upward or enlarge the canvas")
    output.parent.mkdir(parents=True, exist_ok=True)
    ET.indent(root, space="  ")
    ET.ElementTree(root).write(output, encoding="utf-8", xml_declaration=True)
    return {
        "generator": f"diagram.py {VERSION}",
        "input_id": spec.get("input_id"),
        "canvas": {"viewbox_width": w, "viewbox_height": h,
                   "svg_width": dimensions[0], "svg_height": dimensions[1]},
        "sources": list(sources.values()),
        "elements": {
            "nodes": list(nodes.values()), "interactions": list(edges.values()),
            "compartments": list(zones.values()),
        },
        "edge_width": scale,
        "node_label_layout": node_labels,
        "layout_warnings": warnings,
        "source_svg": str(output),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("svg", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if len({p.resolve() for p in (args.spec, args.svg, args.report)}) != 3:
        parser.error("spec, SVG and report must be separate files")
    try:
        spec = json.loads(args.spec.read_text(encoding="utf-8-sig"))
        report = render(spec, args.svg)
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
        for warning in report["layout_warnings"]:
            print(f"warning: {warning}", file=sys.stderr)
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as error:
        parser.exit(1, f"diagram: {error}\n")


if __name__ == "__main__":
    main()
