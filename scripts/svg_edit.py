#!/usr/bin/env python3
"""Apply scoped SVG edits and prove no unrelated XML changed."""

import argparse
from collections import Counter
from copy import deepcopy
import io
import json
from pathlib import Path
import re

from lxml import etree
from PIL import Image, ImageChops

from artifact import SVG, parser_for_svg, read_svg, sha, svg_inventory

STATIC_TAGS = {"g", "text", "tspan", "rect", "circle", "ellipse", "path", "line", "polyline", "polygon"}
ATTRIBUTE = re.compile(r"(?:\{[^{}\s]+\})?[A-Za-z_][\w.-]*\Z")
TEXT_TAGS = {f"{{{SVG}}}{tag}" for tag in ("text", "tspan", "title", "desc")}
INSPECT_TAGS = TEXT_TAGS | {f"{{{SVG}}}{tag}" for tag in STATIC_TAGS}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def child_path(node):
    path = []
    while node.getparent() is not None:
        parent = node.getparent()
        path.append(parent.index(node))
        node = parent
    return list(reversed(path))


def by_path(root, path):
    require(isinstance(path, list) and all(type(i) is int and i >= 0 for i in path),
            "Object path must be a list of nonnegative child indices")
    node = root
    for i in path:
        require(i < len(node), f"Object path is outside the SVG tree: {path}")
        node = node[i]
    require(isinstance(node.tag, str), f"Expected a named SVG object at {path}")
    return node


def find(root, locator):
    require(isinstance(locator, dict) and (("id" in locator) != ("path" in locator)),
            "Select an object by its exact ID or its inspected child path")
    if "path" in locator:
        return by_path(root, locator["path"])
    matches = root.xpath("//*[@id=$wanted]", wanted=locator["id"])
    require(len(matches) == 1, f"Expected one object with ID {locator['id']!r}, found {len(matches)}")
    return matches[0]


def edit_text(node, op):
    old, new = op["before"], op["after"]
    require(isinstance(old, str) and old and isinstance(new, str) and old != new,
            "Expected distinct old and new strings")
    tags = {f"{{{SVG}}}text", f"{{{SVG}}}tspan"}
    if "tag" in op:
        shown = f"{{{SVG}}}{op['tag']}"
        require(shown in TEXT_TAGS, "Text edit tag must be text, tspan, title or desc")
        tags = {shown}
    matches = []
    for part in node.iter():
        if isinstance(part.tag, str) and part.tag in tags:
            if part.text == old:
                matches.append(part)
    require(len(matches) == 1, f"Expected one exact SVG text segment, found {len(matches)}")
    match = matches[0]
    match.text = new
    undo = ("text", child_path(match), old, new)
    return undo, {"field": "text", "before": old, "after": new, "path": child_path(match)}


def safe_attribute(name, value):
    require(isinstance(name, str) and ATTRIBUTE.fullmatch(name), f"Invalid SVG attribute name {name!r}")
    local = name.rsplit("}", 1)[-1].lower()
    require(not local.startswith("on"), "Event-handler attributes are outside static figure editing")
    require(value is None or isinstance(value, str), "SVG attribute values must be strings or null")


def edit_attribute(node, op):
    name, old, new = op["name"], op["before"], op["after"]
    safe_attribute(name, new)
    require(old != new, "Attribute edit would make no change")
    require(node.get(name) == old, f"Expected {name} to be {old!r} on the selected object")
    if new is None:
        del node.attrib[name]
    else:
        node.set(name, new)
    return ("attribute", child_path(node), name, old, new), {
        "field": name, "before": old, "after": new, "path": child_path(node)}


def insert_element(node, op):
    tag = op["tag"]
    attributes = op.get("attributes", {})
    require(tag in STATIC_TAGS, f"Unsupported static element {tag!r}")
    require(node.tag in {f"{{{SVG}}}svg", f"{{{SVG}}}g", f"{{{SVG}}}text", f"{{{SVG}}}tspan"},
            "Choose a compatible target container")
    for name, value in attributes.items():
        safe_attribute(name, value)
        require(value is not None, "Inserted attributes need explicit string values")
    index = op.get("index", len(node))
    require(type(index) is int and 0 <= index <= len(node), "Invalid insertion position")
    inserted = etree.Element(f"{{{SVG}}}{tag}", attrib=attributes)
    inserted.text = op.get("text")
    node.insert(index, inserted)
    return ("insert", child_path(inserted), tag), {
        "inserted_tag": tag, "attributes": attributes, "text": inserted.text, "path": child_path(inserted)}


def remove_element(node, op):
    parent = node.getparent()
    require(parent is not None, "The SVG root cannot be removed")
    actual = node.tag.rsplit("}", 1)[-1]
    require(actual == op["expected_tag"], f"Target tag is {actual!r}, expected {op['expected_tag']!r}")
    location = child_path(node)
    restore = deepcopy(node)
    parent.remove(node)
    return ("remove", location, restore), {
        "removed_tag": actual, "object_id": node.get("id"), "path": location}


def restore(root, changes):
    for kind, loc, *data in reversed(changes):
        if kind == "remove":
            by_path(root, loc[:-1]).insert(loc[-1], deepcopy(data[0]))
            continue
        node = by_path(root, loc)
        if kind == "insert":
            require(node.tag == f"{{{SVG}}}{data[0]}", "Inserted element changed during serialization")
            node.getparent().remove(node)
        elif kind == "text":
            old, new = data
            require(node.text == new, "Text change did not survive serialization")
            node.text = old
        else:
            name, old, new = data
            require(node.get(name) == new, "Attribute change did not survive serialization")
            if old is None:
                del node.attrib[name]
            else:
                node.set(name, old)


def inventory(path):
    _, tree = read_svg(path)
    base = svg_inventory(path, tree)
    base["targets"] = [
        {"id": node.get("id"), "path": child_path(node), "line": node.sourceline,
         "tag": node.tag.rsplit("}", 1)[-1], "attributes": dict(node.attrib),
         "text": node.text if node.tag in TEXT_TAGS else None}
        for node in tree.getroot().iter()
        if isinstance(node.tag, str) and (
            node.get("id") or node.tag in INSPECT_TAGS
        )
    ]
    return base


def changed_refs(root):
    ids = Counter(node.get("id") for node in root.iter() if isinstance(node.tag, str) and node.get("id"))
    refs = set()
    for node in root.iter():
        if not isinstance(node.tag, str):
            continue
        for name, value in node.attrib.items():
            if name.rsplit("}", 1)[-1] == "href" and value.startswith("#"):
                refs.add(value[1:])
            refs.update(re.findall(r"url\(\s*['\"]?#([^)'\"\s]+)", value))
        if node.tag == f"{{{SVG}}}style" and node.text:
            refs.update(re.findall(r"url\(\s*['\"]?#([^)'\"\s]+)", node.text))
    return {ident for ident, count in ids.items() if count > 1}, refs-set(ids)


def apply(path, config, destination):
    raw, tree = read_svg(path)
    root = tree.getroot()
    original = etree.tostring(tree, method="c14n", with_comments=True)
    duplicates, unresolved = changed_refs(root)
    ops = config["operations"]
    require(isinstance(ops, list) and ops, "Provide at least one edit")
    actions = {"text": edit_text, "attribute": edit_attribute, "insert": insert_element, "remove": remove_element}
    inverses, edits = [], []
    for i, op in enumerate(ops, start=1):
        require(isinstance(op.get("source_locator"), str) and op["source_locator"].strip(),
                f"Edit {i} is missing the work-order or source locator")
        node = find(root, op["target"])
        inverse, applied = actions[op["op"]](node, op)
        inverses.append(inverse)
        edits.append({"index": i, "operation": op["op"], "target": op["target"],
                      "source_locator": op["source_locator"], **applied})
    changed, missing = changed_refs(root)
    require(not changed-duplicates, f"Edits created duplicate SVG IDs: {sorted(changed-duplicates)}")
    require(not missing-unresolved, f"Edits broke SVG fragment references: {sorted(missing-unresolved)}")
    output = etree.tostring(tree, encoding=tree.docinfo.encoding or "UTF-8",
                            xml_declaration=raw.lstrip(b"\xef\xbb\xbf").startswith(b"<?xml"),
                            standalone=tree.docinfo.standalone if re.search(rb"<\?xml[^>]*standalone", raw[:180]) else None)
    _, xml_parser = parser_for_svg()
    proof = etree.parse(io.BytesIO(output), xml_parser)
    restore(proof.getroot(), inverses)
    require(etree.tostring(proof, method="c14n", with_comments=True) == original,
            "Reversing verified edits did not recover the original SVG XML")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(output)
    return {"input": str(path), "input_sha256": sha(path), "edited_svg": str(destination),
            "edited_sha256": sha(destination), "edits": edits, "other_xml_changes": False,
            "verification": "After reversing the recorded changes, canonical SVG XML including comments matched."}


def compare(before, after, allowed):
    with Image.open(before) as a, Image.open(after) as b:
        require(a.size == b.size, "Compare previews at the same pixel dimensions")
        a, b = a.convert("RGB"), b.convert("RGB")
        diff = ImageChops.difference(a, b)
        box = diff.getbbox()
        matches = not allowed or not box or (allowed[0] <= box[0] and allowed[1] <= box[1]
                                            and allowed[2] >= box[2] and allowed[3] >= box[3])
        if allowed:
            require(matches, f"Changed pixels extend past approved review bounds: {box}")
        return {"before": str(before), "after": str(after), "pixel_size": list(a.size),
                "difference_box_px": list(box) if box else None, "requested_box_px": allowed,
                "changes_within_requested_box": matches if allowed else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    inspect = sub.add_parser("inspect")
    inspect.add_argument("source", type=Path)
    update = sub.add_parser("apply")
    update.add_argument("source", type=Path)
    update.add_argument("operations", type=Path)
    update.add_argument("destination", type=Path)
    compare_p = sub.add_parser("compare")
    compare_p.add_argument("before", type=Path)
    compare_p.add_argument("after", type=Path)
    compare_p.add_argument("--allowed", type=int, nargs=4, metavar=("X0", "Y0", "X1", "Y1"))
    for cmd in (inspect, update, compare_p):
        cmd.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    paths = [value.resolve() for value in vars(args).values() if isinstance(value, Path)]
    if len(set(paths)) != len(paths) or any(a.exists() and b.exists() and a.samefile(b)
                                            for i, a in enumerate(paths) for b in paths[i+1:]):
        parser.error("Use separate files for original, operations, outputs and reports")
    try:
        if args.command == "inspect":
            result = inventory(args.source)
        elif args.command == "apply":
            result = apply(args.source, json.loads(args.operations.read_text(encoding="utf-8-sig")), args.destination)
        else:
            result = compare(args.before, args.after, args.allowed)
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    except (ValueError, TypeError, KeyError, AttributeError, OSError, etree.Error) as error:
        parser.exit(1, f"svg-edit: {error}\n")


if __name__ == "__main__":
    main()
