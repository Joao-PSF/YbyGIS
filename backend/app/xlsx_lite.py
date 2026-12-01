"""Minimal .xlsx reader (standard library only: zipfile + XML) for official spreadsheets such as SINISA. Reads cell
values of every sheet as rows of strings/numbers; no formulas, styles or dates conversion (callers interpret them)."""

import re
import zipfile
from xml.etree import ElementTree as ET

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}


def col_index(ref: str) -> int:
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def sheets(path: str) -> dict[str, str]:
    """Sheet name -> path inside the zip."""
    with zipfile.ZipFile(path) as z:
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        target = {r.get("Id"): r.get("Target") for r in rels}
        out = {}
        for s in wb.find("m:sheets", NS):
            t = target[s.get(f"{{{NS['r']}}}id")].lstrip("/")
            out[s.get("name")] = t if t.startswith("xl/") else f"xl/{t}"
        return out


def rows(path: str, sheet: str, max_rows: int | None = None, keep=None):
    """Yield the rows of one sheet as lists (None for empty cells). `keep(row)` filters rows while streaming."""
    with zipfile.ZipFile(path) as z:
        strings = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS):
                strings.append("".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")))
        name = sheets(path)[sheet]
        n = 0
        with z.open(name) as f:
            for _, el in ET.iterparse(f):
                if el.tag != f"{{{NS['m']}}}row":
                    continue
                vals: list = []
                for c in el.findall("m:c", NS):
                    i = col_index(c.get("r"))
                    while len(vals) < i:
                        vals.append(None)
                    v, t = c.find("m:v", NS), c.get("t")
                    if t == "s" and v is not None:
                        x = strings[int(v.text)]
                    elif t == "inlineStr":
                        x = "".join(tt.text or "" for tt in c.iter(f"{{{NS['m']}}}t"))
                    elif v is not None:
                        try:
                            x = float(v.text)
                            x = int(x) if x.is_integer() else x
                        except ValueError:
                            x = v.text
                    else:
                        x = None
                    vals.append(x)
                el.clear()
                if keep is None or keep(vals):
                    yield vals
                n += 1
                if max_rows and n >= max_rows:
                    return
