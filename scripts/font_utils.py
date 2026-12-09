#!/usr/bin/env python3
"""Cross-platform font discovery, CJK-aware fallback resolution, and text metric utilities."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

CJK_RE = re.compile(r"[\u3000-\u303F\u3040-\u30FF\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF]")

LATIN_PREFERRED = [
    "Arial",
    "Helvetica",
    "Liberation Sans",
    "DejaVu Sans",
    "Noto Sans",
    "Nimbus Sans",
    "FreeSans",
    "Calibri",
    "Segoe UI",
]

CJK_PREFERRED = [
    "Noto Sans CJK SC",
    "Noto Sans SC",
    "Source Han Sans SC",
    "WenQuanYi Micro Hei",
    "WenQuanYi Zen Hei",
    "Droid Sans Fallback",
    "Microsoft YaHei",
    "SimHei",
    "PingFang SC",
    "Hiragino Sans GB",
]

NARROW_CHARS = set("ilI1jtfr.,:;!'|()[]{}` ")
WIDE_CHARS = set("WMmGOQ@#%&")


def has_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text or ""))


def discover_system_fonts() -> Dict[str, object]:
    """Discover installed system font families via fc-list (Linux/macOS) or Windows Fonts dir."""
    families: List[str] = []
    method = "none"

    fc_list = shutil.which("fc-list")
    if fc_list:
        try:
            proc = subprocess.run(
                [fc_list, ":", "family"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout:
                seen = set()
                for line in proc.stdout.splitlines():
                    for part in line.split(","):
                        name = part.strip()
                        if name and name not in seen:
                            seen.add(name)
                            families.append(name)
                method = "fc-list"
        except Exception:
            pass

    if not families and os.name == "nt":
        win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        if win_fonts.exists():
            # Map common Windows font filenames to canonical family names
            win_map = {
                "arial.ttf": "Arial",
                "arialbd.ttf": "Arial",
                "calibri.ttf": "Calibri",
                "segoeui.ttf": "Segoe UI",
                "times.ttf": "Times New Roman",
                "msyh.ttc": "Microsoft YaHei",
                "simhei.ttf": "SimHei",
                "simsun.ttc": "SimSun",
                "deng.ttf": "DengXian",
            }
            seen = set()
            for f in win_fonts.iterdir():
                mapped = win_map.get(f.name.lower())
                if mapped and mapped not in seen:
                    seen.add(mapped)
                    families.append(mapped)
            method = "windows-fonts-dir"

    # Also check matplotlib font manager if available as supplemental discovery
    if not families:
        try:
            from matplotlib import font_manager  # type: ignore

            seen = set()
            for fe in font_manager.fontManager.ttflist:
                if fe.name and fe.name not in seen:
                    seen.add(fe.name)
                    families.append(fe.name)
            method = "matplotlib-fontManager"
        except Exception:
            pass

    families_sorted = sorted(families)
    lower_map = {f.lower(): f for f in families_sorted}

    matched_latin = [lower_map[c.lower()] for c in LATIN_PREFERRED if c.lower() in lower_map]
    matched_cjk = [lower_map[c.lower()] for c in CJK_PREFERRED if c.lower() in lower_map]
    # Substring fallback for CJK families like "Noto Sans CJK SC Regular"
    if not matched_cjk:
        for fam in families_sorted:
            fl = fam.lower()
            if any(k in fl for k in ("cjk", "noto sans sc", "han sans", "wenquanyi", "yahei", "simhei", "pingfang", "heiti")):
                matched_cjk.append(fam)

    return {
        "method": method,
        "total_families": len(families_sorted),
        "latin_available": matched_latin,
        "cjk_available": matched_cjk[:10],
        "recommended_latin": matched_latin[0] if matched_latin else "DejaVu Sans",
        "recommended_cjk": matched_cjk[0] if matched_cjk else None,
        "families_sample": families_sorted[:30],
    }


def resolve_font_stack(
    need_cjk: bool = False,
    preferred: Optional[List[str]] = None,
    font_info: Optional[Dict[str, object]] = None,
) -> Tuple[str, Dict[str, object]]:
    """Build a safe CSS/SVG font-family stack grounded in installed system fonts."""
    info = font_info or discover_system_fonts()
    latin_avail: List[str] = list(info.get("latin_available", []))  # type: ignore[arg-type]
    cjk_avail: List[str] = list(info.get("cjk_available", []))  # type: ignore[arg-type]
    all_lower = {f.lower(): f for f in (latin_avail + cjk_avail)}

    stack: List[str] = []
    missing_requested: List[str] = []
    for cand in (preferred or []):
        if cand.lower() in all_lower:
            fam = all_lower[cand.lower()]
            if fam not in stack:
                stack.append(fam)
        else:
            missing_requested.append(cand)

    if need_cjk:
        for fam in cjk_avail[:2]:
            if fam not in stack:
                stack.append(fam)
        for fam in latin_avail[:2]:
            if fam not in stack:
                stack.append(fam)
        for fallback in ("Noto Sans CJK SC", "WenQuanYi Micro Hei", "Microsoft YaHei", "DejaVu Sans", "Arial"):
            if fallback not in stack:
                stack.append(fallback)
    else:
        for fam in latin_avail[:3]:
            if fam not in stack:
                stack.append(fam)
        for fallback in ("Liberation Sans", "DejaVu Sans", "Arial", "Helvetica"):
            if fallback not in stack:
                stack.append(fallback)

    stack.append("sans-serif")
    formatted = ", ".join(f"'{f}'" if " " in f else f for f in stack)

    meta = {
        "font_stack": formatted,
        "primary_family": stack[0],
        "need_cjk": need_cjk,
        "cjk_font_installed": bool(cjk_avail),
        "missing_requested_fonts": missing_requested,
        "discovery_method": info.get("method", "none"),
    }
    return formatted, meta


def estimate_text_width(text: str, font_size: float = 11.0, bold: bool = False) -> float:
    """Estimate rendered horizontal width in SVG px for mixed Latin/Greek/CJK text."""
    if not text:
        return 0.0
    total = 0.0
    for ch in text:
        code = ord(ch)
        if CJK_RE.match(ch) or code >= 0x2E80:
            total += 1.02
        elif ch in NARROW_CHARS:
            total += 0.34
        elif ch in WIDE_CHARS:
            total += 0.86
        elif ch.isupper():
            total += 0.68
        elif ch.isdigit():
            total += 0.58
        elif ch in "+-=/×÷±→←↑↓μµαβγδεκλσ":
            total += 0.64
        else:
            total += 0.54
    weight_factor = 1.07 if bold else 1.0
    return total * font_size * weight_factor


def wrap_text(
    text: str,
    max_width: float,
    font_size: float = 11.0,
    bold: bool = False,
    max_lines: int = 4,
) -> List[str]:
    """Wrap mixed Latin/CJK text cleanly without splitting Latin words unnecessarily."""
    if not text:
        return []
    raw_paragraphs = text.replace("\r\n", "\n").split("\n")
    lines: List[str] = []

    for para in raw_paragraphs:
        para = para.strip()
        if not para:
            continue
        if estimate_text_width(para, font_size, bold) <= max_width:
            lines.append(para)
            continue

        # Tokenize into Latin words, spaces, and individual CJK characters
        tokens = re.findall(r"[\u3000-\u303F\u3040-\u30FF\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF]|\S+|\s+", para)
        current = ""
        for tok in tokens:
            if tok.isspace() and not current:
                continue
            cand = current + tok
            if estimate_text_width(cand.strip(), font_size, bold) <= max_width:
                current = cand
            else:
                if current.strip():
                    lines.append(current.strip())
                    current = "" if tok.isspace() else tok
                else:
                    # Single token wider than max_width: split by character
                    buf = ""
                    for ch in tok:
                        if buf and estimate_text_width(buf + ch, font_size, bold) > max_width:
                            lines.append(buf)
                            buf = ch
                        else:
                            buf += ch
                    current = buf
        if current.strip():
            lines.append(current.strip())

    if len(lines) > max_lines:
        kept = lines[:max_lines]
        last = kept[-1]
        while len(last) > 3 and estimate_text_width(last + "...", font_size, bold) > max_width:
            last = last[:-1]
        kept[-1] = last.rstrip() + "..."
        return kept
    return lines


def main() -> int:
    info = discover_system_fonts()
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
