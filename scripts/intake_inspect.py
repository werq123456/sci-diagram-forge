#!/usr/bin/env python3
"""Evidence-first intake inspector (v2) for scientific diagram & chart cases.

Reads /input/case.json, task.md, environment/resources.yaml, hashes every source file
(SHA-256), extracts real PDF text & tables (detecting scanned PDFs), profiles CSV/TSV/XLSX
tables (missing values, scale spans, entity variants), inspects existing SVG DOMs & Office
documents, and probes available fonts and rendering backends.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import math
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


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def probe_environment() -> Dict[str, Any]:
    cli_tools = [
        "inkscape", "rsvg-convert", "chromium", "chromium-browser", "google-chrome",
        "libreoffice", "soffice", "pdftotext", "pdftoppm", "pdfinfo",
        "tesseract", "xelatex", "pdflatex", "gs", "fc-list", "dot",
    ]
    py_mods = [
        "matplotlib", "numpy", "pandas", "scipy", "PIL", "cairosvg",
        "fitz", "pdfplumber", "pypdf", "openpyxl", "lxml", "playwright",
        "yaml", "jsonschema", "pptx", "docx",
    ]
    return {
        "python_version": sys.version.split()[0],
        "cli": {t: shutil.which(t) for t in cli_tools},
        "python_packages": {m: (importlib.util.find_spec(m) is not None) for m in py_mods},
        "fonts": discover_system_fonts(),
    }


def extract_pdf(path: Path, max_chars: int = 45000) -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "kind": "pdf",
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "extractor": None,
        "pages": 0,
        "page_texts": [],
        "tables_preview": [],
        "truncated": False,
        "warnings": [],
    }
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
                # Extract tables if PyMuPDF supports find_tables
                if hasattr(page, "find_tables") and len(info["tables_preview"]) < 6:
                    try:
                        tf = page.find_tables()
                        for tb in (tf.tables if tf else [])[:2]:
                            rows = tb.extract()
                            if rows:
                                info["tables_preview"].append({"page": idx, "rows": rows[:10]})
                    except Exception:
                        pass
                if info["truncated"]:
                    break
            doc.close()
            if sum(p["chars"] for p in info["page_texts"]) < 40 and info["pages"] > 0:
                info["warnings"].append("PDF appears scanned/image-only; run pdftoppm + tesseract OCR.")
            return info
        except Exception as exc:
            info["warnings"].append(f"pymupdf failed: {exc}")

    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        try:
            proc = subprocess.run([pdftotext, "-layout", str(path), "-"], capture_output=True, text=True, timeout=30, check=False)
            if proc.returncode == 0:
                info["extractor"] = "pdftotext"
                pages = [p.strip() for p in proc.stdout.split("\x0c") if p.strip()]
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
                    info["warnings"].append("pdftotext returned empty text; PDF may be scanned/image-only.")
                return info
        except Exception as exc:
            info["warnings"].append(f"pdftotext failed: {exc}")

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
                            if len(info["tables_preview"]) < 6:
                                for tb in (page.extract_tables() or [])[:2]:
                                    if tb:
                                        info["tables_preview"].append({"page": idx, "rows": tb[:10]})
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
    ext = path.suffix.lower()
    result: Dict[str, Any] = {"kind": "table", "path": str(path), "format": ext.lstrip("."), "sheets": [], "warnings": []}

    def summarize_rows(name: str, headers: List[str], rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        col_stats: Dict[str, Any] = {}
        anomalies: List[str] = []
        for col in headers:
            vals = [r.get(col, "") for r in rows]
            missing_rows = []
            non_empty = []
            for ridx, v in enumerate(vals, start=2):
                s = "" if v is None else str(v).strip()
                if not s or s.lower() in ("na", "n/a", "nan", "null", "none"):
                    missing_rows.append(ridx)
                else:
                    non_empty.append((ridx, s))
            nums = []
            non_nums = []
            for ridx, s in non_empty:
                try:
                    fv = float(s.replace(",", ""))
                    if not (math.isnan(fv) or math.isinf(fv)):
                        nums.append((ridx, fv))
                    else:
                        non_nums.append((ridx, s))
                except ValueError:
                    non_nums.append((ridx, s))
            if nums and len(nums) >= max(1, int(0.8 * len(non_empty))):
                vs = sorted(v for _, v in nums)
                pos = [v for v in vs if v > 0]
                span = round(max(pos) / min(pos), 2) if (len(pos) >= 2 and min(pos) > 0) else None
                if non_nums:
                    anomalies.append(f"Column '{col}' has mixed non-numeric values: {non_nums[:5]}")
                if missing_rows:
                    anomalies.append(f"Column '{col}' has {len(missing_rows)} missing value(s) at rows {missing_rows[:8]}")
                if span and span >= 1000:
                    anomalies.append(f"Column '{col}' spans {span}x across positive values; consider log scale.")
                col_stats[col] = {
                    "type": "numeric",
                    "count": len(vs),
                    "missing_count": len(missing_rows),
                    "min": vs[0],
                    "max": vs[-1],
                    "mean": round(sum(vs) / len(vs), 6),
                    "positive_span_ratio": span,
                }
            else:
                counts: Dict[str, int] = {}
                for _, s in non_empty:
                    counts[s] = counts.get(s, 0) + 1
                col_stats[col] = {
                    "type": "categorical",
                    "count": len(non_empty),
                    "missing_count": len(missing_rows),
                    "unique_count": len(counts),
                    "unique_values": sorted(counts.keys())[:30],
                    "value_counts": dict(list(counts.items())[:25]),
                }
        return {
            "sheet": name,
            "columns": headers,
            "row_count": len(rows),
            "column_stats": col_stats,
            "anomalies": anomalies,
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
                        delim = csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter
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
                    dict_rows = [
                        {headers[i]: (r[i] if i < len(r) else None) for i in range(len(headers))}
                        for r in all_rows[1:]
                        if any(v is not None for v in r)
                    ]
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
                    dict_rows = df.where(df.notna(), None).to_dict(orient="records")
                    result["sheets"].append(summarize_rows(sheet_name, headers, dict_rows))
                return result
            except Exception as exc:
                result["warnings"].append(f"pandas Excel parse failed: {exc}")
        result["warnings"].append("Neither openpyxl nor pandas available to read Excel file.")
    return result


def extract_svg_dom(path: Path) -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "kind": "svg",
        "path": str(path),
        "viewBox": None,
        "width": None,
        "height": None,
        "layers": [],
        "markers": [],
        "colors": [],
        "text_elements": [],
        "element_counts": {},
        "fonts_referenced": [],
        "warnings": [],
    }
    try:
        root = ET.parse(str(path)).getroot()
        info["viewBox"] = root.attrib.get("viewBox")
        info["width"] = root.attrib.get("width")
        info["height"] = root.attrib.get("height")
        counts: Dict[str, int] = {}
        fonts = set()
        colors = set()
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
            for attr in ("fill", "stroke"):
                v = elem.attrib.get(attr, "")
                if v.startswith("#"):
                    colors.add(v.upper())
            for hx in re.findall(r"#[0-9a-fA-F]{6}", style):
                colors.add(hx.upper())
            if tag == "g" and elem.attrib.get("id"):
                info["layers"].append({"id": elem.attrib["id"], "child_count": len(list(elem))})
            elif tag == "marker" and elem.attrib.get("id"):
                info["markers"].append(elem.attrib["id"])
            elif tag == "text":
                full_text = "".join(elem.itertext()).strip()
                if full_text:
                    info["text_elements"].append(
                        {"id": elem.attrib.get("id"), "x": elem.attrib.get("x"), "y": elem.attrib.get("y"), "text": full_text}
                    )
        info["element_counts"] = counts
        info["fonts_referenced"] = sorted(fonts)
        info["colors"] = sorted(colors)[:30]
        if not info["text_elements"]:
            info["warnings"].append("SVG contains 0 <text> elements (text may have been converted to paths).")
    except Exception as exc:
        info["warnings"].append(f"SVG XML parse failed: {exc}")
    return info


def extract_office_zip(path: Path) -> Dict[str, Any]:
    ext = path.suffix.lower()
    info: Dict[str, Any] = {"kind": ext.lstrip("."), "path": str(path), "sections": [], "warnings": []}
    try:
        with zipfile.ZipFile(str(path), "r") as zf:
            names = sorted(zf.namelist())
            targets = [n for n in names if n.startswith("ppt/slides/slide") and n.endswith(".xml")] if ext == ".pptx" else [
                n for n in names if n == "word/document.xml"
            ]
            for t in targets:
                root = ET.fromstring(zf.read(t))
                texts = [e.text.strip() for e in root.iter() if e.tag.endswith("}t") and e.text and e.text.strip()]
                info["sections"].append({"part": t, "text": " ".join(texts)})
    except Exception as exc:
        info["warnings"].append(f"Office archive parse failed: {exc}")
    return info


def extract_text_file(path: Path, max_chars: int = 25000) -> Dict[str, Any]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    info: Dict[str, Any] = {
        "kind": path.suffix.lower().lstrip(".") or "text",
        "path": str(path),
        "chars": len(raw),
        "truncated": len(raw) > max_chars,
        "preview": raw[:max_chars],
    }
    if path.suffix.lower() == ".json":
        try:
            parsed = json.loads(raw.lstrip("\ufeff"))
            if isinstance(parsed, dict):
                info["top_level_keys"] = list(parsed.keys())
        except Exception as exc:
            info["json_error"] = str(exc)
    return info


def inspect_case(input_dir: Path, resources_yaml: Optional[Path] = None) -> Dict[str, Any]:
    report: Dict[str, Any] = {
        "input_dir": str(input_dir),
        "case_id": None,
        "case_json": None,
        "output_contract": None,
        "task_md_excerpt": None,
        "resources_yaml_text": None,
        "source_hashes": {},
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
        Path("environment/resources.yaml"), Path("/environment/resources.yaml"), input_dir / "resources.yaml",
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
        fhash = sha256_file(fpath)
        report["source_hashes"][rel] = {"sha256": fhash, "size_bytes": fpath.stat().st_size}
        entry: Dict[str, Any] = {"relative_path": rel, "size_bytes": fpath.stat().st_size, "sha256": fhash, "ext": ext}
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
            entry["extracted"] = {"kind": "binary_or_other"}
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
        "## Input Files & SHA-256 Versions",
    ]
    for f in report.get("files", []):
        ext_info = f.get("extracted", {})
        kind = ext_info.get("kind", f["ext"])
        detail = f"sha256=`{f.get('sha256', '')[:12]}...`"
        if kind == "pdf":
            detail += f", pages={ext_info.get('pages')}, tables={len(ext_info.get('tables_preview', []))}, extractor={ext_info.get('extractor')}"
        elif kind == "table" and ext_info.get("sheets"):
            s0 = ext_info["sheets"][0]
            detail += f", cols={s0.get('columns')}, rows={s0.get('row_count')}"
        elif kind == "svg":
            detail += f", viewBox={ext_info.get('viewBox')}, layers={len(ext_info.get('layers', []))}, texts={len(ext_info.get('text_elements', []))}"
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
    ap = argparse.ArgumentParser(description="Inspect scientific diagram case inputs, hashes, and runtime environment.")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--resources-yaml", default=None)
    ap.add_argument("--out-json", default="/app/work/intake_report.json")
    ap.add_argument("--out-md", default="/app/work/intake_summary.md")
    args = ap.parse_args()

    res_path = Path(args.resources_yaml) if args.resources_yaml else None
    report = inspect_case(Path(args.input_dir), res_path)

    out_json = Path(args.out_json)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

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
