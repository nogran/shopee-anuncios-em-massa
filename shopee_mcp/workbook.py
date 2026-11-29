"""The verified Shopee basic template: inspect, validate, and patch only data rows.

No workbook round-trip: all other ZIP members and the original sheet markup
outside the data insertion/dimension are retained, including seller metadata.
"""
import hashlib
import io
import json
import math
import posixpath
import re
import zipfile
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from .listings import Variant, parse_rows

NS = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CONTRACT = json.loads(Path(__file__).with_name("basic_template.json").read_text(encoding="utf-8"))
MAX_BYTES = 16 * 1024 * 1024
NUMBERS = {"K", "L", "N", "AA", "AB", "AC", "AD", "AF", "AO", "AW"}
INTEGERS = {"L", "N", "AF", "AW"}
TEXT_BOUNDS = {"B": (2, 120), "C": (10, 5000), "D": (1, 100), "E": (1, 100),
               "F": (1, 30), "G": (1, 30), "I": (1, 30), "J": (1, 30), "M": (1, 99)}
NUMBER_BOUNDS = {"K": (1, 100000), "L": (0, 10000000), "N": (0, 10000000000),
                 "AA": (0, 100000), "AB": (0, 10000000), "AC": (0, 10000000),
                 "AD": (0, 10000000)}
WARNINGS = [
    "Basic template only: category attributes must be completed in Seller Centre.",
    "Fiscal applicability, shipping eligibility and category preorder days require seller review.",
    "Image URLs are checked syntactically, not fetched or audited.",
    "Existing shop listings were not queried; duplicates are checked only within this batch.",
]


class WorkbookError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def xml(raw):
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise WorkbookError("INVALID_TEMPLATE", "XML declarations are not supported.")
    return ET.fromstring(raw)


def column_number(column):
    n = 0
    for letter in column:
        n = n * 26 + ord(letter) - 64
    return n


def text(cell, strings):
    if cell.get("t") == "inlineStr":
        return "".join(cell.find("s:is", NS).itertext())
    value = cell.findtext("s:v", "", NS)
    return strings[int(value)] if cell.get("t") == "s" else value


class BasicWorkbook:
    def __init__(self, raw: bytes):
        self.raw = raw
        try:
            self._read()
        except WorkbookError:
            raise
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, ET.ParseError,
                zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
            raise WorkbookError("INVALID_TEMPLATE", "Cannot read the Shopee basic XLSX template.") from exc

    def _read(self):
        if len(self.raw) > MAX_BYTES:
            raise WorkbookError("FILE_TOO_LARGE", "Template exceeds 16 MB.")
        with zipfile.ZipFile(io.BytesIO(self.raw)) as archive:
            entries = archive.infolist()
            if (len(entries) > 2000 or sum(i.file_size for i in entries) > 64 * 1024 * 1024
                    or len({i.filename for i in entries}) != len(entries)):
                raise WorkbookError("INVALID_TEMPLATE", "Unsupported XLSX archive size or duplicate members.")
            self.strings = ["".join(si.itertext()) for si in xml(archive.read("xl/sharedStrings.xml"))]
            relationships = {r.get("Id"): r for r in xml(archive.read("xl/_rels/workbook.xml.rels"))}
            sheets = {}
            for sheet in xml(archive.read("xl/workbook.xml")).findall("s:sheets/s:sheet", NS):
                rel = relationships[sheet.get(f"{{{REL}}}id")]
                target = rel.get("Target", "")
                part = posixpath.normpath(target.lstrip("/") if target.startswith("/") else "xl/" + target)
                if rel.get("TargetMode") == "External" or not part.startswith("xl/worksheets/"):
                    raise WorkbookError("INVALID_TEMPLATE", "Unsupported worksheet relationship.")
                sheets[sheet.get("name")] = part
            self.part = sheets["Modelo"]
            self.sheet_xml = archive.read(self.part).decode("utf-8")
            root = xml(self.sheet_xml.encode("utf-8"))
            self.cells = {c.get("r"): text(c, self.strings)
                          for c in root.findall("s:sheetData/s:row/s:c", NS)}
            if self.cells.get("A2") != "basic":
                raise WorkbookError("UNSUPPORTED_TEMPLATE", "Expected a Shopee basic template.")
            # Exact verified descriptors and instructions; never guess a changed layout.
            for field in CONTRACT["fields"]:
                for row, key in ((1, "descriptor"), (3, "name"), (4, "requirement"), (5, "help"), (6, "constraint")):
                    if self.cells.get(f'{field["column"]}{row}', "") != field[key]:
                        raise WorkbookError("UNSUPPORTED_TEMPLATE", "Template headers or rules differ from the verified basic layout.")
            self.fields = {f["column"]: f for f in CONTRACT["fields"] if f["column"] != "AY"}
            if {ref for ref in self.cells if re.fullmatch(r"[A-Z]+1", ref)} != {f'{f["column"]}1' for f in CONTRACT["fields"]}:
                raise WorkbookError("UNSUPPORTED_TEMPLATE", "Unexpected template columns.")
            self.populated = any(int(re.search(r"\d+$", ref)[0]) >= 7 and value for ref, value in self.cells.items())
            if root.findall(".//s:f", NS):
                raise WorkbookError("UNSUPPORTED_TEMPLATE", "Formula-bearing data templates are not supported.")
            self.styles = {}
            for col in root.findall("s:cols/s:col", NS):
                for index in range(int(col.get("min")), int(col.get("max")) + 1):
                    self.styles[index] = col.get("style", "0")
            self.options = {}
            self.last_row = CONTRACT["last_row"]
            cached_sheets = {}
            for validation in root.findall("s:dataValidations/s:dataValidation", NS):
                sqref = validation.get("sqref", "")
                match = re.fullmatch(r"([A-Z]+)(\d+):\1(\d+)", sqref)
                if not match:
                    raise WorkbookError("UNSUPPORTED_TEMPLATE", "Unsupported validation range.")
                column, first, last = match.groups()
                if int(first) < 7:
                    continue
                if validation.get("type") != "list":
                    continue
                formula = validation.findtext("s:formula1", "", NS)
                if formula.startswith('"') and formula.endswith('"'):
                    options = formula[1:-1].split(",")
                else:
                    ref = re.fullmatch(r"([^!]+)!\$([A-Z]+)\$(\d+):\$\2\$(\d+)", formula)
                    if not ref:
                        raise WorkbookError("UNSUPPORTED_TEMPLATE", "Unsupported option source.")
                    name, letter, start, end = ref.groups()
                    name = name.strip("'")
                    if name not in cached_sheets:
                        cached_sheets[name] = {c.get("r"): text(c, self.strings) for c in
                                              xml(archive.read(sheets[name])).findall("s:sheetData/s:row/s:c", NS)}
                    options = [cached_sheets[name].get(f"{letter}{r}", "") for r in range(int(start), int(end) + 1)]
                options = [value for value in options if value]
                if column in self.options and self.options[column] != options:
                    raise WorkbookError("UNSUPPORTED_TEMPLATE", "Options vary between data rows.")
                self.options[column] = options
        self.sha256 = hashlib.sha256(self.raw).hexdigest()

    def inspect(self):
        return {"sha256": self.sha256, "kind": "basic", "sheet": "Modelo", "first_row": 7,
                "last_row": self.last_row, "rows_per_batch": self.last_row - 6,
                "fields": list(self.fields.values()), "numeric_columns": sorted(NUMBERS, key=column_number),
                "options": self.options, "populated": self.populated, "warnings": WARNINGS}

    def validate(self, rows):
        errors = []

        def error(row, column, message):
            errors.append({"row": row, "column": column, "message": message})

        if not isinstance(rows, list) or not rows or len(rows) > self.last_row - 6:
            return {"ok": False, "errors": [{"row": None, "column": None,
                     "message": f"Pass 1 to {self.last_row - 6} variant rows."}], "warnings": WARNINGS}
        groups = defaultdict(list)
        skus, gtins, parents = set(), set(), {}
        for index, row in enumerate(rows, 1):
            if not isinstance(row, dict):
                error(index, None, "Expected a column/value object.")
                continue
            for column, value in row.items():
                if column not in self.fields:
                    error(index, column, "Unknown or read-only column.")
                    continue
                if value is None or value == "":
                    continue
                if column in NUMBERS:
                    if type(value) not in (int, float) or not math.isfinite(value):
                        error(index, column, "Expected a finite number, not text or boolean.")
                        continue
                    if column in INTEGERS and value != int(value):
                        error(index, column, "Expected a whole number.")
                    low, high = NUMBER_BOUNDS.get(column, (0, float("inf")))
                    if not low <= value <= high or (column == "AA" and value == 0):
                        error(index, column, "Number is outside the verified template limits.")
                elif not isinstance(value, str):
                    error(index, column, "Expected text; identifiers must retain leading zeroes.")
                    continue
                else:
                    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", value):
                        error(index, column, "Text contains characters invalid in XML.")
                    low, high = TEXT_BOUNDS.get(column, (1, 32767))
                    if not low <= len(value.strip()) <= high:
                        error(index, column, "Text length is outside the verified template limits.")
                    if column in {"H", "O", "R", "S", "T", "U", "V", "W", "X", "Y", "Z"}:
                        try:
                            url = urlsplit(value)
                            valid = url.scheme in ("http", "https") and url.hostname and not url.username and not re.search(r"\s", value)
                        except ValueError:
                            valid = False
                        if not valid:
                            error(index, column, "Expected an HTTP(S) image URL without credentials.")
                    if column == "P":
                        try:
                            Variant.valid_gtin(value)
                        except ValueError:
                            error(index, column, "Invalid GTIN or check digit.")
                    if column == "AG" and not re.fullmatch(r"[0-9]{8}", value):
                        error(index, column, "NCM must contain eight digits; no fiscal classification is inferred.")
                    if column == "A" and not re.fullmatch(r"[0-9]+", value):
                        error(index, column, "Provide a numeric category ID as text, or leave blank for Seller Centre.")
                if column in self.options and value not in self.options[column]:
                    error(index, column, "Value is not in the template's option list.")
            for column in ("B", "C", "K", "AA"):
                if row.get(column) is None or row.get(column) == "":
                    error(index, column, "Required by the template.")
            dimensions = [row.get(c) is not None and row.get(c) != "" for c in ("AB", "AC", "AD")]
            if any(dimensions) and not all(dimensions):
                error(index, "AB", "Provide all three dimensions or leave all blank.")
            if row.get("N") not in (None, "") and row.get("O") not in (None, ""):
                error(index, "O", "Choose a size chart template or image, not both.")
            for column, seen in (("M", skus), ("P", gtins)):
                value = row.get(column)
                if isinstance(value, str) and value:
                    key = value.zfill(14) if column == "P" else value.strip().casefold()
                    if key in seen:
                        error(index, column, "Duplicate identifier in batch.")
                    seen.add(key)
            if any(row.get(c) not in (None, "") for c in ("E", "F", "G", "H", "I", "J")):
                for column in ("E", "F", "G", "L"):
                    if row.get(column) in (None, ""):
                        error(index, column, "Required for a product with variations.")
                if any(row.get(c) not in (None, "") for c in ("I", "J")):
                    for column in ("I", "J"):
                        if row.get(column) in (None, ""):
                            error(index, column, "Both second-level name and option are required.")
            group = row.get("E")
            if isinstance(group, str) and group:
                groups[group.strip().casefold()].append((index, row))
            parent = row.get("D")
            if isinstance(parent, str) and parent:
                key = parent.strip().casefold()
                group_key = group.strip().casefold() if isinstance(group, str) and group else index
                if key in parents and parents[key] != group_key:
                    error(index, "D", "Parent SKU belongs to more than one product.")
                parents[key] = group_key
        if not errors:
            for group in groups.values():
                first = group[0][1]
                pairs, images = set(), {}
                prices = []
                two_levels = bool(first.get("I"))
                for index, row in group:
                    for column in ("A", "B", "C", "D", "F", "I"):
                        if row.get(column, "") != first.get(column, ""):
                            error(index, column, "Product fields and variation names must agree within a group.")
                    pair = (row.get("G", "").strip().casefold(), row.get("J", "").strip().casefold())
                    if pair in pairs:
                        error(index, "G", "Duplicate variation combination.")
                    pairs.add(pair)
                    if pair[0] in images and images[pair[0]] != row.get("H", ""):
                        error(index, "H", "A first-level option must use the same image in every row.")
                    images[pair[0]] = row.get("H", "")
                    prices.append(row["K"])
                if any(images.values()) and not all(images.values()):
                    error(group[0][0], "H", "Provide an image for every first-level option.")
                if len(group) > (50 if two_levels else 20):
                    error(group[0][0], "E", "Variation count exceeds the supplied template's instructions.")
                if max(prices) / min(prices) > 4:
                    error(group[0][0], "K", "Highest/lowest variation price ratio exceeds 4.")
        return {"ok": not errors, "errors": errors, "warnings": WARNINGS}

    def fill(self, rows):
        result = self.validate(rows)
        if not result["ok"]:
            return None, result
        if self.populated:
            raise WorkbookError("TEMPLATE_NOT_EMPTY", "Use an empty template; existing products will not be overwritten.")
        # Refuse even empty styled data rows until replacement support is tested.
        root = xml(self.sheet_xml.encode("utf-8"))
        if any(int(row.get("r")) >= 7 for row in root.findall("s:sheetData/s:row", NS)):
            raise WorkbookError("UNSUPPORTED_TEMPLATE", "Expected the verified empty template with six header rows.")
        chunks = []
        for number, row in enumerate(rows, 7):
            cells = []
            for column in sorted(row, key=column_number):
                value = row[column]
                if value is None or value == "":
                    continue
                style = self.styles.get(column_number(column), "0")
                ref = f"{column}{number}"
                if column in NUMBERS:
                    cells.append(f'<c r="{ref}" s="{style}"><v>{value}</v></c>')
                else:
                    cells.append(f'<c r="{ref}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{escape(value)}</t></is></c>')
            chunks.append(f'<row r="{number}">' + "".join(cells) + '</row>')
        if self.sheet_xml.count("</sheetData>") != 1:
            raise WorkbookError("UNSUPPORTED_TEMPLATE", "Cannot locate the template data insertion point.")
        updated = self.sheet_xml.replace("</sheetData>", "".join(chunks) + "</sheetData>", 1)
        updated, count = re.subn(r'<dimension\b[^>]*(?:/>|>\s*</dimension>)',
                                f'<dimension ref="A1:AY{len(rows) + 6}"/>', updated, count=1)
        if count != 1 or updated == self.sheet_xml:
            raise WorkbookError("UNSUPPORTED_TEMPLATE", "Cannot locate the template data insertion point.")
        output = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(self.raw)) as source, zipfile.ZipFile(output, "w") as dest:
            dest.comment = source.comment
            for entry in source.infolist():
                dest.writestr(entry, updated.encode("utf-8") if entry.filename == self.part else source.read(entry))
        return output.getvalue(), result


def workbook_rows(rows):
    """Map draft-v1 to the verified basic template; no inferred fiscal data."""
    batch, errors = parse_rows(rows)
    if batch is None:
        return None, {"ok": False, "errors": errors}
    output = []
    for listing in batch.rows:
        if len(listing.images) > 9:
            return None, {"ok": False, "errors": [{"row": None, "column": "images", "message": "Basic template supports cover plus eight images."}]}
        images = {color.name.casefold(): color.image for color in listing.colors}
        for variant in listing.variants:
            output.append({
                "A": listing.category_id, "B": listing.title, "C": listing.description,
                "D": listing.product_id, "E": listing.product_id, "F": "Cor", "G": variant.color,
                "H": images[variant.color.casefold()], "I": "Tamanho", "J": variant.size,
                "K": variant.price, "L": variant.stock, "M": variant.sku, "P": variant.gtin,
                **{chr(ord("R") + i): image for i, image in enumerate(listing.images)},
                "AA": listing.package.weight_kg, "AB": listing.package.length_cm,
                "AC": listing.package.width_cm, "AD": listing.package.height_cm,
            })
    return output, {"ok": True, "errors": [], "warnings": WARNINGS,
                    "unmapped_fields": ["attributes"], "ready_for_upload": False}
