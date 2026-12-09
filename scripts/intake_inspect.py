#!/usr/bin/env python3
"""Evidence-first intake inspector for scientific diagram cases.

Reads /input/case.json, task.md, environment/resources.yaml, and extracts REAL content
from attached PDFs, CSV/TSV/XLSX tables, JSON/YAML specs, existing SVG/XML sources,
and Office documents without assuming facts from domain labels.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
from font_utils import discover_system_fonts  # noqa: E402


def probe_environment() -> Dict[str, Any]:
    """Detect available CLI and Python tools in the runtime container."""
    cli_tools = [
        "inkscape",
        "rsvg-convert",
        "chromium",
        "chromium-browser",
        "google-chrome",
        "libreoffice",
        "soffice",
        "pdftotext",
        "pdftoppm",
        "pdfinfo",
        "tesseract",
        "xelatex",
        "pdflatex",
        "gs",
        "fc-list",
        "dot",
    ]
    py_mods = [
        "matplotlib",
        "numpy",
        "pandas",
        "scipy",
        "PIL",
        "cairosvg",
        "fitz",
        "pdfplumber",
        "pypdf",
        "openpyxl",
        "lxml",
        "playwright",
        "yaml",
        "jsonschema",
        "pptx",
        "docx",
    ]
    return {
        "python_version": sys.version.split()[0],
        "cli": {t: shutil.which(t) for t in cli_tools},
        "python_packages": {m: (importlib.util.find_spec(m) is not None) for m in py_mods},
        "fonts": discover_system_fonts(),
    }


def extract_pdf(path: Path, max_chars: int = 30000) -> Dict[str, Any]:
    """Extract real text and page counts from a PDF using best available tool."""
    info: Dict[str, Any] = {
        "kind": "pdf",
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "extractor": None,
        "pages": 0,
        "page_texts": [],
        "truncated": False,
        "warnings": [],
    }
    # 1. Try PyMuPDF (fitz)
    if importlib.util.find_spec("fitz") is not None:
        try:
            import fitz  # type: ignore

            doc = fitz.open(str(path))
            info["extractor"] = "pymupdf"
            info["pages"] = len(doc)
            total = 0
            for idx, page in enumerate(doc, start=1):
                txt = (page.get_text("text") or "").strip()
                if total + len(txt) > max_chars:
                    txt = txt[: max(0, max_chars - total)]
                    info["truncated"] = True
                info["page_texts"].append({"page": idx, "chars": len(txt), "text": txt})
                total += len(txt)
                if info["truncated"]:
                    break
            doc.close()
            if sum(p["chars"] for p in info["page_texts"]) < 40 and info["pages"] > 0:
                info["warnings"].append("PDF appears scanned/image-only; consider OCR via pdftoppm + tesseract.")
            return info
        except Exception as exc:
            info["warnings"].append(f"pymupdf failed: {exc}")

    # 2. Try pdftotext CLI
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        try:
            proc = subprocess.run(
                [pdftotext, "-layout", str(path), "-"],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if proc.returncode == 0:
                info["extractor"] = "pdftotext"
                raw_pages = proc.stdout.split("\x0c")
                pages = [p.strip() for p in raw_pages if p.strip()]
                info["pages"] = len(pages)
                total = 0
                for idx, txt in enumerate(pages, start=1):
                    if total + len(txt) > max_chars:
                        txt = txt[: max(0, max_chars - total)]
                        info["truncated"] = True
                    info["page_texts"].append({"page": idx, "chars": len(txt), "text": txt})
                    total += len(txt)
                    if info["truncated"]:
                        break
                if not pages:
                    info["warnings"].append("pdftotext extracted empty text; PDF may be scanned/image-only.")
                return info
        except Exception as exc:
            info["warnings"].append(f"pdftotext failed: {exc}")

    # 3. Try pdfplumber or pypdf
    for mod_name in ("pdfplumber", "pypdf"):
        if importlib.util.find_spec(mod_name) is not None:
            try:
                if mod_name == "pdfplumber":
                    import pdfplumber  # type: ignore

                    with pdfplumber.open(str(path)) as pdf:
                        info["extractor"] = "pdfplumber"
                        info["pages"] = len(pdf.pages)
                        total = 0
                        for idx, page in enumerate(pdf.pages, start=1):
                            txt = (page.extract_text() or "").strip()
                            if total + len(txt) > max_chars:
                                txt = txt[: max(0, max_chars - total)]
                                info["truncated"] = True
                            info["page_texts"].append({"page": idx, "chars": len(txt), "text": txt})
                            total += len(txt)
                            if info["truncated"]:
                                break
                        return info
                else:
                    from pypdf import PdfReader  # type: ignore

                    reader = PdfReader(str(path))
                    info["extractor"] = "pypdf"
                    info["pages"] = len(reader.pages)
                    total = 0
                    for idx, page in enumerate(reader.pages, start=1):
                        txt = (page.extract_text() or "").strip()
                        if total + len(txt) > max_chars:
                            txt = txt[: max(0, max_chars - total)]
                            info["truncated"] = True
                        info["page_texts"].append({"page": idx, "chars": len(txt), "text": txt})
                        total += len(txt)
                        if info["truncated"]:
                            break
                    return info
            except Exception as exc:
                info["warnings"].append(f"{mod_name} failed: {exc}")

    info["warnings"].append("No PDF text extractor succeeded.")
    return info


def extract_tabular(path: Path) -> Dict[str, Any]:
    """Inspect CSV/TSV/XLSX tables: exact columns, row counts, category values, numeric stats."""
    ext = path.suffix.lower()
    result: Dict[str, Any] = {"kind": "table", "path": str(path), "format": ext.lstrip("."), "sheets": [], "warnings": []}

    def summarize_rows(name: str, headers: List[str], rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        col_stats: Dict[str, Any] = {}
        for col in headers:
            vals = [r.get(col, "") for r in rows]
            non_empty = [v for v in vals if v is not None and str(v).strip() != ""]
            nums: List[float] = []
            for v in non_empty:
                try:
                    nums.append(float(str(v).replace(",", "").strip()))
                except ValueError:
                    pass
            if non_empty and len(nums) == len(non_empty):
                col_stats[col] = {
                    "type": "numeric",
                    "count": len(nums),
                    "min": min(nums),
                    "max": max(nums),
                    "mean": round(sum(nums) / len(nums), 6),
                }
            else:
                uniq = sorted({str(v).strip() for v in non_empty})
                col_stats[col] = {
                    "type": "categorical",
                    "count": len(non_empty),
                    "unique_count": len(uniq),
                    "unique_values": uniq[:30],
                }
        return {
            "sheet": name,
            "columns": headers,
            "row_count": len(rows),
            "column_stats": col_stats,
            "sample_rows": rows[:10],
        }

    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as f:
                sample = f.read(4096)
                f.seek(0)
                if ext == ".csv":
                    try:
                        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
                        delim = dialect.delimiter
                    except csv.Error:
                        delim = ","
                reader = csv.DictReader(f, delimiter=delim)
                headers = list(reader.fieldnames or [])
                rows = list(reader)
            result["sheets"].append(summarize_rows("default", headers, rows))
        except Exception as exc:
            result["warnings"].append(f"CSV parse failed: {exc}")
        return result

    if ext in (".xlsx", ".xlsm", ".xls"):
        if importlib.util.find_spec("openpyxl") is not None and ext != ".xls":
            try:
                import openpyxl  # type: ignore

                wb = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
                for sheet_name in wb.sheetnames:
                    ws = wb[sheet_name]
                    all_rows = list(ws.iter_rows(values_only=True))
                    if not all_rows:
                        continue
                    headers = [str(c).strip() if c is not None else f"col_{i}" for i, c in enumerate(all_rows[0])]
                    dict_rows = []
                    for r in all_rows[1:]:
                        if all(v is None for v in r):
                            continue
                        dict_rows.append({headers[i]: (r[i] if i < len(r) else None) for i in range(len(headers))})
                    result["sheets"].append(summarize_rows(sheet_name, headers, dict_rows))
                wb.close()
                return result
            except Exception as exc:
                result["warnings"].append(f"openpyxl failed: {exc}")
        if importlib.util.find_spec("pandas") is not None:
            try:
                import pandas as pd  # type: ignore

                xls = pd.ExcelFile(str(path))
                for sheet_name in xls.sheet_names:
                    df = xls.parse(sheet_name)
                    headers = [str(c) for c in df.columns]
                    dict_rows = df.fillna("").to_dict(orient="records")
                    result["sheets"].append(summarize_rows(sheet_name, headers, dict_rows))
                return result
            except Exception as exc:
                result["warnings"].append(f"pandas Excel parse failed: {exc}")
        result["warnings"].append("Neither openpyxl nor pandas available to read Excel file.")
    return result


def extract_svg_dom(path: Path) -> Dict[str, Any]:
    """Inspect an existing SVG file for source-preserving editing."""
    info: Dict[str, Any] = {
        "kind": "svg",
        "path": str(path),
        "viewBox": None,
        "width": None,
        "height": None,
        "layers": [],
        "markers": [],
        "text_elements": [],
        "element_counts": {},
        "fonts_referenced": [],
        "warnings": [],
    }
    try:
        tree = ET.parse(str(path))
        root = tree.getroot()
        info["viewBox"] = root.attrib.get("viewBox")
        info["width"] = root.attrib.get("width")
        info["height"] = root.attrib.get("height")
        counts: Dict[str, int] = {}
        fonts = set()

        for elem in root.iter():
            tag = elem.tag.split("}")[-1]
            counts[tag] = counts.get(tag, 0) + 1
            ff = elem.attrib.get("font-family")
            if ff:
                fonts.add(ff)
            style = elem.attrib.get("style", "")
            m = re.search(r"font-family\s*:\s*([^;]+)", style)
            if m:
                fonts.add(m.group(1).strip())
            if tag == "g" and elem.attrib.get("id"):
                info["layers"].append({"id": elem.attrib["id"], "child_count": len(list(elem))})
            elif tag == "marker" and elem.attrib.get("id"):
                info["markers"].append(elem.attrib["id"])
            elif tag == "text":
                full_text = "".join(elem.itertext()).strip()
                info["text_elements"].append(
                    {
                        "id": elem.attrib.get("id"),
                        "x": elem.attrib.get("x"),
                        "y": elem.attrib.get("y"),
                        "text": full_text,
                    }
                )
        info["element_counts"] = counts
        info["fonts_referenced"] = sorted(fonts)
        if not info["text_elements"]:
            info["warnings"].append("SVG contains 0 <text> elements (text may have been converted to paths).")
    except Exception as exc:
        info["warnings"].append(f"SVG XML parse failed: {exc}")
    return info


def extract_office_zip(path: Path) -> Dict[str, Any]:
    """Extract text from PPTX or DOCX using pure stdlib zipfile + XML parsing."""
    ext = path.suffix.lower()
    info: Dict[str, Any] = {"kind": ext.lstrip("."), "path": str(path), "sections": [], "warnings": []}
    try:
        with zipfile.ZipFile(str(path), "r") as zf:
            names = sorted(zf.namelist())
            targets = [n for n in names if n.startswith("ppt/slides/slide") and n.endswith(".xml")] if ext == ".pptx" else [
                n for n in names if n == "word/document.xml"
            ]
            for t in targets:
                xml_bytes = zf.read(t)
                root = ET.fromstring(xml_bytes)
                texts = [e.text.strip() for e in root.iter() if e.tag.endswith("}t") and e.text and e.text.strip()]
                info["sections"].append({"part": t, "text": " ".join(texts)})
    except Exception as exc:
        info["warnings"].append(f"Office archive parse failed: {exc}")
    return info


def extract_text_file(path: Path, max_chars: int = 20000) -> Dict[str, Any]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    truncated = len(raw) > max_chars
    content = raw[:max_chars]
    info: Dict[str, Any] = {
        "kind": path.suffix.lower().lstrip(".") or "text",
        "path": str(path),
        "chars": len(raw),
        "truncated": truncated,
        "preview": content,
    }
    if path.suffix.lower() == ".json":
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                info["top_level_keys"] = list(parsed.keys())
        except Exception as exc:
            info["json_error"] = str(exc)
    return info


def inspect_case(input_dir: Path, resources_yaml: Optional[Path] = None) -> Dict[str, Any]:
    """Inventory and inspect all input files and detect case requirements."""
    report: Dict[str, Any] = {
        "input_dir": str(input_dir),
        "case_id": None,
        "case_json": None,
        "output_contract": None,
        "task_md_excerpt": None,
        "resources_yaml_text": None,
        "files": [],
        "detected_modes": [],
        "environment": probe_environment(),
        "warnings": [],
    }

    if not input_dir.exists():
        report["warnings"].append(f"Input directory does not exist: {input_dir}")
        return report

    case_json_path = input_dir / "case.json"
    if case_json_path.exists():
        try:
            cj = json.loads(case_json_path.read_text(encoding="utf-8-sig"))
            report["case_json"] = cj
            report["case_id"] = cj.get("case_id") or cj.get("id")
            report["output_contract"] = cj.get("output_contract")
        except Exception as exc:
            report["warnings"].append(f"Failed to parse case.json: {exc}")

    for candidate in (input_dir / "task.md", Path("/input/task.md"), Path("task.md")):
        if candidate.exists():
            report["task_md_excerpt"] = candidate.read_text(encoding="utf-8", errors="replace")[:8000]
            break

    res_candidates = [resources_yaml] if resources_yaml else [
        Path("environment/resources.yaml"),
        Path("/environment/resources.yaml"),
        input_dir / "resources.yaml",
    ]
    for rc in res_candidates:
        if rc and rc.exists():
            report["resources_yaml_text"] = rc.read_text(encoding="utf-8", errors="replace")[:8000]
            break

    has_svg = False
    has_table = False
    has_pdf = False
    for fpath in sorted(p for p in input_dir.rglob("*") if p.is_file()):
        rel = fpath.relative_to(input_dir).as_posix()
        ext = fpath.suffix.lower()
        entry: Dict[str, Any] = {"relative_path": rel, "size_bytes": fpath.stat().st_size, "ext": ext}
        if ext == ".pdf":
            has_pdf = True
            entry["extracted"] = extract_pdf(fpath)
        elif ext in (".csv", ".tsv", ".xlsx", ".xlsm", ".xls"):
            has_table = True
            entry["extracted"] = extract_tabular(fpath)
        elif ext == ".svg":
            has_svg = True
            entry["extracted"] = extract_svg_dom(fpath)
        elif ext in (".pptx", ".docx"):
            entry["extracted"] = extract_office_zip(fpath)
        elif ext in (".json", ".yaml", ".yml", ".md", ".txt", ".xml", ".drawio", ".py", ".tex"):
            entry["extracted"] = extract_text_file(fpath)
        else:
            entry["extracted"] = {"kind": "binary_or_other", "note": "Inspect with domain-specific tool if required."}
        report["files"].append(entry)

    if has_svg:
        report["detected_modes"].append("source_preserving_edit")
    if has_table:
        report["detected_modes"].append("data_bound_figure")
    if has_pdf or not report["detected_modes"]:
        report["detected_modes"].append("editable_relationship_schematic")

    return report


def write_markdown_summary(report: Dict[str, Any], out_md: Path) -> None:
    lines = [
        f"# Intake Inspection Summary (`{report.get('case_id') or 'unknown'}`)",
        "",
        f"- **Input directory**: `{report['input_dir']}`",
        f"- **Detected workflow modes**: `{', '.join(report.get('detected_modes', []))}`",
        f"- **Total files found**: {len(report.get('files', []))}",
        "",
        "## Input Files",
    ]
    for f in report.get("files", []):
        ext_info = f.get("extracted", {})
        kind = ext_info.get("kind", f["ext"])
        detail = ""
        if kind == "pdf":
            detail = f"pages={ext_info.get('pages')}, extractor={ext_info.get('extractor')}"
        elif kind == "table":
            sheets = ext_info.get("sheets", [])
            if sheets:
                detail = f"sheets={len(sheets)}, cols={sheets[0].get('columns')}, rows={sheets[0].get('row_count')}"
        elif kind == "svg":
            detail = f"viewBox={ext_info.get('viewBox')}, layers={len(ext_info.get('layers', []))}, texts={len(ext_info.get('text_elements', []))}"
        lines.append(f"- `{f['relative_path']}` ({f['size_bytes']} B, {kind}) {detail}")

    env = report.get("environment", {})
    avail_cli = [k for k, v in env.get("cli", {}).items() if v]
    avail_py = [k for k, v in env.get("python_packages", {}).items() if v]
    fonts = env.get("fonts", {})
    lines += [
        "",
        "## Runtime Capabilities",
        f"- **Python**: `{env.get('python_version')}`",
        f"- **Available CLI tools**: `{', '.join(avail_cli) or 'none'}`",
        f"- **Available Python libs**: `{', '.join(avail_py) or 'stdlib only'}`",
        f"- **Recommended fonts**: Latin=`{fonts.get('recommended_latin')}`, CJK=`{fonts.get('recommended_cjk')}`",
    ]
    if report.get("warnings"):
        lines += ["", "## Warnings"] + [f"- {w}" for w in report["warnings"]]
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description="Inspect scientific diagram case inputs and runtime environment.")
    ap.add_argument("--input-dir", default="/input", help="Directory containing case.json and source materials.")
    ap.add_argument("--resources-yaml", default=None, help="Optional path to environment/resources.yaml.")
    ap.add_argument("--out-json", default="/app/work/intake_report.json", help="Output JSON report path.")
    ap.add_argument("--out-md", default="/app/work/intake_summary.md", help="Output Markdown summary path.")
    args = ap.parse_args()

    res_path = Path(args.resources_yaml) if args.resources_yaml else None
    report = inspect_case(Path(args.input_dir), res_path)

    out_json = Path(args.out_json)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    out_md = Path(args.out_md)
    out_md.parent.mkdir(parents=True, exist_ok=True)
    write_markdown_summary(report, out_md)

    print(
        json.dumps(
            {
                "status": "ok",
                "case_id": report.get("case_id"),
                "files_count": len(report.get("files", [])),
                "detected_modes": report.get("detected_modes"),
                "out_json": str(out_json),
                "out_md": str(out_md),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
