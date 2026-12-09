#!/usr/bin/env python3
"""Inspect or edit SVG source and check real PDF and PNG exports."""

import argparse
from collections import Counter
import hashlib
import io
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import unquote, urlsplit

CSS_PIXEL_LENGTH = re.compile(r"([0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:px)?\Z")
STANDARD_SVG_DTD = re.compile(rb'''<!DOCTYPE\s+svg\s+PUBLIC\s+["']-//W3C//DTD SVG 1\.1//EN["']\s+["']https?://www\.w3\.org/Graphics/SVG/1\.1/DTD/svg11\.dtd["']\s*>''')

try:
    import pymupdf as fitz
except ImportError:
    try:
        import fitz
    except ImportError:
        fitz = None

SVG = "http://www.w3.org/2000/svg"
INK = "http://www.inkscape.org/namespaces/inkscape"
XLINK = "{http://www.w3.org/1999/xlink}href"
URLS = re.compile(r"url\(\s*['\"]?([^'\"\s)]+)", re.I)


def parser_for_svg():
    try:
        from lxml import etree
    except ImportError as error:
        raise ValueError("SVG inspection and source-preserving edits require lxml") from error
    return etree, etree.XMLParser(remove_blank_text=False, remove_comments=False,
                                  remove_pis=False, strip_cdata=False, resolve_entities=False,
                                  load_dtd=False, no_network=True)


def read_svg(path):
    etree, parser = parser_for_svg()
    raw = path.read_bytes()
    tree = etree.parse(io.BytesIO(raw), parser)
    if tree.getroot().tag != f"{{{SVG}}}svg":
        raise ValueError("Expected an SVG document")
    if tree.docinfo.doctype and not STANDARD_SVG_DTD.search(raw):
        raise ValueError("Custom SVG DTDs need a trusted native editing/export workflow")
    return raw, tree


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def svg_inventory(path, tree):
    root = tree.getroot()
    names = Counter()
    ids = []
    layers = []
    texts = []
    fonts = set()
    local = set()
    external = set()
    unresolved = set()
    internal_refs = set()
    active_content = []
    for e in root.iter():
        if not isinstance(e.tag, str):
            continue
        tag = e.tag.rsplit("}", 1)[-1]
        names[tag] += 1
        element_id = e.get("id")
        if element_id:
            ids.append(element_id)
        if e.get(f"{{{INK}}}groupmode") == "layer" or (tag == "g" and element_id):
            layers.append({"id": element_id, "label": e.get(f"{{{INK}}}label")})
        if tag in {"text", "tspan"}:
            text = "".join(e.itertext()).strip()
            if text:
                texts.append({"id": element_id, "text": text})
        if tag in {"script", "foreignObject"} or any(k.lower().startswith("on") for k in e.attrib):
            active_content.append(tag)
        if e.get("font-family"):
            fonts.add(e.get("font-family"))
        refs = [e.get("href") or e.get(XLINK)]
        refs.extend(ref for value in e.attrib.values() for ref in URLS.findall(value))
        if tag == "style" and e.text:
            refs.extend(URLS.findall(e.text))
            if "@import" in e.text:
                active_content.append("CSS @import")
        for ref in filter(None, refs):
            ref_parts = urlsplit(ref)
            if ref.startswith("#"):
                internal_refs.add(ref[1:])
            elif ref_parts.scheme == "data":
                continue
            elif ref_parts.scheme or ref_parts.netloc or ref.startswith(("/", "\\")):
                external.add(ref)
            else:
                target = path.parent / unquote(ref_parts.path)
                local.add(ref)
                if not target.is_file():
                    unresolved.add(ref)
    return {
        "path": str(path), "sha256": sha(path),
        "width": root.get("width"), "height": root.get("height"),
        "viewBox": root.get("viewBox"), "element_counts": dict(sorted(names.items())),
        "groups": layers, "text": texts, "declared_font_families": sorted(fonts),
        "local_assets": sorted(local), "unresolved_assets": sorted(unresolved),
        "external_assets": sorted(external), "active_content": sorted(set(active_content)),
        "unresolved_fragment_ids": sorted(internal_refs-set(ids)),
        "duplicate_ids": sorted(key for key, count in Counter(ids).items() if count > 1),
    }


def edit_text(path, destination, container_id, before, after):
    raw, tree = read_svg(path)
    root = tree.getroot()
    containers = root.xpath("//*[@id=$value]", value=container_id)
    if len(containers) != 1:
        raise ValueError(f"Expected exactly one element with ID {container_id!r}")
    nodes = [e for e in containers[0].iter() if isinstance(e.tag, str)
             and e.tag in {f"{{{SVG}}}text", f"{{{SVG}}}tspan"} and e.text == before]
    if len(nodes) != 1:
        raise ValueError(f"Expected one exact text segment under {container_id!r}; found {len(nodes)}")
    if before == after:
        raise ValueError("The requested edit would make no change")
    etree, parser = parser_for_svg()
    canonical = etree.tostring(root, method="c14n")
    nodes[0].text = after
    output = etree.tostring(tree, encoding=tree.docinfo.encoding or "UTF-8",
                            xml_declaration=raw.lstrip(b"\xef\xbb\xbf").startswith(b"<?xml"),
                            pretty_print=False)
    round_trip = etree.parse(io.BytesIO(output), parser)
    edited_container = round_trip.getroot().xpath("//*[@id=$value]", value=container_id)[0]
    edited_nodes = [e for e in edited_container.iter() if isinstance(e.tag, str)
                    and e.tag in {f"{{{SVG}}}text", f"{{{SVG}}}tspan"} and e.text == after]
    position = list(containers[0].iter()).index(nodes[0])
    edited_node = list(edited_container.iter())[position]
    if edited_node not in edited_nodes:
        raise ValueError("The serialized text change did not survive round trip")
    edited_node.text = before
    if etree.tostring(round_trip.getroot(), method="c14n") != canonical:
        raise ValueError("Unrelated SVG content changed during the edit")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(output)
    return {
        "source": str(path), "source_sha256": sha(path), "output": str(destination),
        "output_sha256": sha(destination), "svg_id": container_id, "old_text": before,
        "new_text": after, "other_xml_changes": False,
        "verification": "Canonical XML matched after reverting the requested text change.",
    }


def svg_for_pymupdf(source):
    etree, _ = parser_for_svg()
    _, tree = read_svg(source)
    root = tree.getroot()
    dimensions = [CSS_PIXEL_LENGTH.fullmatch((root.get(k) or "").strip()) for k in ("width", "height")]
    if all(dimensions):
        w, h = (float(match.group(1)) for match in dimensions)
        # PyMuPDF treats SVG CSS pixels as PDF points. Normalize physical size.
        if "viewBox" not in root.attrib:
            root.set("viewBox", f"0 0 {w:g} {h:g}")
        root.set("width", f"{w*0.75:g}pt")
        root.set("height", f"{h*0.75:g}pt")
    return etree.tostring(root, encoding="UTF-8")


def convert_pdf(source, target, selected):
    errors = []
    engines = [selected] if selected != "auto" else ["inkscape", "cairosvg", "pymupdf"]
    for engine in engines:
        try:
            if engine == "inkscape":
                executable = shutil.which("inkscape")
                if not executable:
                    raise ValueError("Inkscape is absent")
                job = subprocess.run([executable, str(source), "--export-type=pdf",
                                      f"--export-filename={target}"],
                                     capture_output=True, text=True, timeout=75)
                if job.returncode or not target.is_file():
                    raise ValueError(job.stderr.strip() or "Inkscape did not create a PDF")
                return engine, errors, job.stderr.strip()
            if engine == "cairosvg":
                import cairosvg
                cairosvg.svg2pdf(url=str(source), write_to=str(target), unsafe=False)
                return f"CairoSVG {cairosvg.__version__}", errors, ""
            if svg_inventory(source, read_svg(source)[1])["local_assets"]:
                raise ValueError("PyMuPDF fallback needs embedded, rather than linked, local SVG assets")
            with fitz.open(stream=svg_for_pymupdf(source), filetype="svg") as doc:
                target.write_bytes(doc.convert_to_pdf())
            return f"PyMuPDF {fitz.VersionBind}", errors, ""
        except (ImportError, OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
            errors.append(f"{engine}: {error}")
    raise ValueError("No working SVG conversion: " + " | ".join(errors))


def render(source, output, dpi, width_px, engine, required,
           expected_width=None, expected_height=None, required_fonts=(), require_embedding=False):
    if fitz is None:
        raise ValueError("Rendering needs PyMuPDF for PDF validation and PNG generation")
    _, tree = read_svg(source)
    inventory = svg_inventory(source, tree)
    if any(inventory[field] for field in ("active_content", "external_assets", "unresolved_assets")):
        raise ValueError("Resolve linked assets and isolate active content before offline export")
    output.parent.mkdir(parents=True, exist_ok=True)
    pdf_path = output.with_suffix(".pdf")
    png_path = output.with_suffix(".png")
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        temp_pdf = Path(directory) / "figure.pdf"
        temp_png = Path(directory) / "figure.png"
        renderer, skipped, notes = convert_pdf(source, temp_pdf, engine)
        with fitz.open(str(temp_pdf)) as document:
            if len(document) != 1:
                raise ValueError(f"Expected a one-page PDF, got {len(document)}")
            page = document[0]
            scale = width_px/page.rect.width if width_px else dpi/72
            if not math.isfinite(scale) or scale <= 0:
                raise ValueError("Invalid export scale")
            pixels = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            effective_dpi = round(scale*72)
            pixels.set_dpi(max(effective_dpi, 1), max(effective_dpi, 1))
            if not page.get_contents() or len(set(pixels.samples)) < 2:
                raise ValueError("Rendered page appears blank")
            pixels.save(str(temp_png))
            text_views = [" ".join(page.get_text(sort=sort).split()) for sort in (False, True)]
            text_views.extend(" ".join(block[4].split()) for block in page.get_text("blocks")
                              if block[6] == 0)
            extracted = text_views[0]
            phrase_checks = {phrase: any(" ".join(phrase.split()) in view for view in text_views)
                             for phrase in required}
            if not all(phrase_checks.values()):
                raise ValueError(f"Required PDF text not found: {[p for p in required if not phrase_checks[p]]}")
            pdf_sizes = [round(page.rect.width, 3), round(page.rect.height, 3)]
            size_mm = check_physical_size(pdf_sizes, expected_width, expected_height)
            page_fonts = page.get_fonts()
            fonts = sorted({font[3] for font in page_fonts})
            embedded_fonts = sorted({
                font[3] for font in page_fonts if font[0] and document.extract_font(font[0])[-1]
            })
            missing_fonts = [font for font in required_fonts if not any(
                font.casefold() in rendered.split("+")[-1].casefold() for rendered in fonts)]
            if missing_fonts:
                raise ValueError(f"Required PDF font family missing: {missing_fonts}; found {fonts}")
            if require_embedding and (not fonts or set(fonts)-set(embedded_fonts)):
                raise ValueError(f"Required embedded PDF fonts missing: {sorted(set(fonts)-set(embedded_fonts))}")
            image_count = len(page.get_images())
            paths_count = len(page.get_drawings())
        with fitz.open(str(temp_png)) as check:
            if check.page_count != 1:
                raise ValueError("PNG could not be reopened")
        temp_pdf.replace(pdf_path)
        temp_png.replace(png_path)
    return {
        "source": inventory,
        "renderer": renderer, "renderer_notes": notes, "unavailable_renderers": skipped,
        "pdf": {"path": str(pdf_path), "sha256": sha(pdf_path), "page_points": pdf_sizes, "size_mm": size_mm,
                "pages": 1, "fonts": fonts, "embedded_fonts": embedded_fonts,
                "image_count": image_count,
                "vector_paths": paths_count, "text_checks": phrase_checks,
                "text_extractable": bool(extracted)},
        "png": {"path": str(png_path), "sha256": sha(png_path),
                "pixel_size": [pixels.width, pixels.height], "dpi_metadata": effective_dpi,
                "color": "RGB", "alpha": False},
    }


def check_physical_size(page_points, expected_width, expected_height):
    measured = [value * 25.4/72 for value in page_points]
    for label, expected, actual in zip(("width", "height"), (expected_width, expected_height), measured):
        if expected is not None and (not math.isfinite(expected) or expected <= 0 or abs(expected-actual) > 0.15):
            raise ValueError(f"PDF {label} is {actual:.3f} mm, expected {expected:g} mm")
    return [round(x, 3) for x in measured]


def export_tiff(report, target, cmyk_icc):
    from PIL import Image, ImageCms

    if target.suffix.lower() not in {".tif", ".tiff"}:
        raise ValueError("TIFF output must end in .tif or .tiff")
    target.parent.mkdir(parents=True, exist_ok=True)
    dpi = report["png"]["dpi_metadata"]
    with Image.open(report["png"]["path"]) as original:
        converted = original.convert("RGB")
        options = {"dpi": (dpi, dpi), "compression": "tiff_lzw"}
        if cmyk_icc:
            profile = ImageCms.getOpenProfile(str(cmyk_icc))
            converted = ImageCms.profileToProfile(
                converted, ImageCms.createProfile("sRGB"), profile, outputMode="CMYK")
            options["icc_profile"] = cmyk_icc.read_bytes()
        converted.save(target, format="TIFF", **options)
    with Image.open(target) as check:
        require_dpi = all(abs(float(d)-dpi) < 0.5 for d in check.info.get("dpi", (0, 0)))
        if not require_dpi or list(check.size) != report["png"]["pixel_size"]:
            raise ValueError("Reopened TIFF does not match the checked preview geometry")
        report["tiff"] = {"path": str(target), "sha256": sha(target), "pixel_size": list(check.size),
                          "dpi": [float(v) for v in check.info["dpi"]], "color": check.mode,
                          "icc_profile_sha256": sha(cmyk_icc) if cmyk_icc else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command in ("inspect", "edit-text", "render"):
        sub = subparsers.add_parser(command)
        sub.add_argument("source", type=Path)
        sub.add_argument("--report", type=Path, required=True)
        if command == "edit-text":
            sub.add_argument("destination", type=Path)
            sub.add_argument("--id", required=True)
            sub.add_argument("--before", required=True)
            sub.add_argument("--after", required=True)
        if command == "render":
            sub.add_argument("output_stem", type=Path)
            sizes = sub.add_mutually_exclusive_group()
            sizes.add_argument("--dpi", type=int, default=180)
            sizes.add_argument("--width-px", type=int)
            sub.add_argument("--engine", choices=["auto", "inkscape", "cairosvg", "pymupdf"], default="auto")
            sub.add_argument("--expect-text", action="append", default=[])
            sub.add_argument("--expect-width-mm", type=float)
            sub.add_argument("--expect-height-mm", type=float)
            sub.add_argument("--expect-font", action="append", default=[], help="Require a family in the exported PDF")
            sub.add_argument("--require-embedded-fonts", action="store_true")
            sub.add_argument("--tiff", type=Path)
            sub.add_argument("--cmyk-icc", type=Path, help="Required target ICC profile for CMYK TIFF")
    args = parser.parse_args()
    paths = [args.source, args.report]
    if args.command == "edit-text":
        paths.append(args.destination)
    if args.command == "render":
        paths.extend([args.output_stem.with_suffix(".pdf"), args.output_stem.with_suffix(".png")])
        if args.tiff:
            paths.append(args.tiff)
        if args.cmyk_icc:
            paths.append(args.cmyk_icc)
            if not args.tiff:
                parser.error("--cmyk-icc applies to an explicitly requested TIFF")
    if len({path.resolve() for path in paths}) != len(paths):
        parser.error("Keep the source, output and report paths distinct")
    try:
        if args.command == "inspect":
            _, tree = read_svg(args.source)
            report = svg_inventory(args.source, tree)
        elif args.command == "edit-text":
            report = edit_text(args.source, args.destination, args.id, args.before, args.after)
        else:
            if args.dpi < 1 or (args.width_px is not None and args.width_px < 1):
                raise ValueError("DPI and pixel width must be positive")
            report = render(args.source, args.output_stem, args.dpi, args.width_px,
                            args.engine, args.expect_text, args.expect_width_mm, args.expect_height_mm,
                            args.expect_font, args.require_embedded_fonts)
            if args.tiff:
                export_tiff(report, args.tiff, args.cmyk_icc)
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    except (ValueError, TypeError, OSError, RuntimeError) as error:
        parser.exit(1, f"{args.command}: {error}\n")


if __name__ == "__main__":
    main()
