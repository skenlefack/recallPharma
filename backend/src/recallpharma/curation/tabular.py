"""Lecture d'un tableau CSV ou XLSX en lignes (en-tête → texte), sans dépendance : un XLSX est une archive zip de
XML (première feuille, chaînes partagées). Les formules ne sont pas recalculées : la valeur enregistrée est lue."""

from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import date, timedelta
from xml.etree import ElementTree as ET

_NS = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_EXCEL_EPOCH = date(1899, 12, 30)
# Formats de date intégrés d'Excel (14 à 22) : une date y est un nombre de jours.
_DATE_FORMATS = frozenset(range(14, 23))
MAX_BYTES = 5 * 1024 * 1024


class TableError(ValueError):
    pass


Table = tuple[list[str], list[dict[str, str]]]


def read_table(filename: str, content: bytes) -> Table:
    if len(content) > MAX_BYTES:
        raise TableError("Fichier de plus de 5 Mo")
    if content[:2] == b"PK" or filename.lower().endswith(".xlsx"):
        return _xlsx(content)
    return _csv(content)


def _csv(content: bytes) -> Table:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            text = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:  # pragma: no cover - cp1252 décode presque tout
        raise TableError("Encodage illisible : enregistrer le fichier en UTF-8")
    first = text.split("\n", 1)[0]
    delimiter = max(";,\t", key=first.count)  # Excel en français exporte avec « ; »
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = [r for r in reader]
    if not rows:
        raise TableError("Fichier vide")
    headers = [h.strip() for h in rows[0]]
    return headers, [_record(headers, r) for r in rows[1:]]


def _record(headers: list[str], values: list[str]) -> dict[str, str]:
    return {h: (values[i] if i < len(values) else "") for i, h in enumerate(headers) if h}


def _col(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref)
    n = 0
    for ch in letters.group(0) if letters else "A":
        n = n * 26 + ord(ch) - 64
    return n - 1


def _xlsx(content: bytes) -> Table:
    try:
        z = zipfile.ZipFile(io.BytesIO(content))
        shared = _shared_strings(z)
        date_styles = _date_styles(z)
        sheet = ET.fromstring(z.read(_first_sheet(z)))
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as e:
        raise TableError("Classeur XLSX illisible") from e
    grid: list[list[str]] = []
    for row in sheet.iterfind(".//s:sheetData/s:row", _NS):
        cells: list[str] = []
        for c in row.iterfind("s:c", _NS):
            i = _col(c.get("r", "A"))
            cells.extend([""] * (i + 1 - len(cells)))
            cells[i] = _cell(c, shared, date_styles)
        grid.append(cells)
    if not grid:
        raise TableError("Feuille vide")
    headers = [h.strip() for h in grid[0]]
    return headers, [_record(headers, r) for r in grid[1:]]


def _first_sheet(z: zipfile.ZipFile) -> str:
    workbook = ET.fromstring(z.read("xl/workbook.xml"))
    first = workbook.find(".//s:sheets/s:sheet", _NS)
    rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    if first is not None:
        for rel in rels:
            if rel.get("Id") == first.get(_REL):
                target = rel.get("Target", "")
                return target.lstrip("/") if target.startswith("/") else f"xl/{target}"
    return "xl/worksheets/sheet1.xml"


def _shared_strings(z: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in z.namelist():
        return []
    root = ET.fromstring(z.read("xl/sharedStrings.xml"))
    return ["".join(t.text or "" for t in si.iterfind(".//s:t", _NS)) for si in root.iterfind("s:si", _NS)]


def _date_styles(z: zipfile.ZipFile) -> frozenset[int]:
    """Indices de style (attribut `s` des cellules) dont le format est une date."""
    if "xl/styles.xml" not in z.namelist():
        return frozenset()
    root = ET.fromstring(z.read("xl/styles.xml"))
    custom = {
        int(f.get("numFmtId", "0"))
        for f in root.iterfind(".//s:numFmts/s:numFmt", _NS)
        if re.search(r"[dy]", re.sub(r'"[^"]*"|\[[^]]*\]', "", f.get("formatCode", "")), re.IGNORECASE)
    }
    xfs = root.find("s:cellXfs", _NS)
    out: set[int] = set()
    for i, xf in enumerate(xfs if xfs is not None else []):
        fmt = int(xf.get("numFmtId", "0"))
        if fmt in _DATE_FORMATS or fmt in custom:
            out.add(i)
    return frozenset(out)


def _cell(c: ET.Element, shared: list[str], date_styles: frozenset[int]) -> str:
    kind = c.get("t")
    if kind == "inlineStr":
        return "".join(t.text or "" for t in c.iterfind(".//s:t", _NS)).strip()
    v = c.find("s:v", _NS)
    raw = (v.text or "") if v is not None else ""
    if kind == "s" and raw:
        return shared[int(raw)].strip()
    if kind in ("str", "b", "e") or not raw:
        return raw.strip()
    if int(c.get("s", "0")) in date_styles:
        return (_EXCEL_EPOCH + timedelta(days=int(float(raw)))).isoformat()
    number = float(raw)
    return str(int(number)) if number.is_integer() else raw
