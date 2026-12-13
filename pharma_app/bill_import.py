"""
Read a supplier's bill without AI (New Purchase > "Upload Bill"). Free to run.

Four ways in, one result (the same shape as bill_scan.py, so the page fills
the form the same way):

1. Excel / CSV file exported by the supplier's billing software.
2. PDF bill made by billing software (has real text): words and their
   positions are read and the item table is rebuilt.
3. E-invoice QR code (photo or inside the PDF): exact supplier GSTIN, bill
   number, date, total and item count.
4. Photo: the shop's phone reads the text (Tesseract.js, free, on the
   device) and sends the words with their positions; they are parsed here
   like a PDF.

The item table is found by its header row ("Product", "Qty", "Batch",
"MRP", "Rate"...). Columns with unusual names can be matched by hand once;
the page remembers that per shop (BillImportMemory).
"""

import base64
import csv
import io
import json
import re
from datetime import date, datetime
from decimal import Decimal

# ---------------------------------------------------------------------------
# Column names seen on Indian bills (lowercase, dots removed).
# ---------------------------------------------------------------------------

FIELDS = (
    "name", "pack", "hsn", "batch", "expiry", "quantity", "free_quantity",
    "mrp", "rate", "discount_percent", "gst_percent", "cgst_percent",
    "sgst_percent", "igst_percent", "amount", "skip",
)

SYNONYMS = {
    "name": ["product name", "product", "item name", "item description", "item desc", "item", "description",
             "particulars", "particular", "name of product", "name of item", "product description", "medicine",
             "goods", "description of goods", "drug name"],
    "pack": ["pack", "packing", "pack size", "pkg", "uom", "unit", "units of measure", "size"],
    "hsn": ["hsn", "hsn code", "hsn/sac", "hsn sac", "hsncode"],
    "batch": ["batch no", "batch", "batch number", "b no", "bno", "lot", "lot no"],
    "expiry": ["expiry", "expiry date", "exp", "exp date", "expdt", "exp dt", "use before", "best before"],
    "quantity": ["qty", "quantity", "qnty", "billed qty", "sale qty", "nos",
                 # how photo / scan readers often misread "Qty"
                 "aty", "oty", "0ty", "gty", "qly", "qtv", "qiy", "qty."],
    "free_quantity": ["free", "free qty", "fqty", "f qty", "sch", "scheme", "sch qty", "bonus", "fq", "free goods"],
    "mrp": ["mrp", "m r p", "mrp rs", "list price"],
    "rate": ["rate", "ptr", "pur rate", "purchase rate", "unit price", "price", "net rate", "rate rs", "cost", "pts", "s rate"],
    "discount_percent": ["disc%", "disc", "discount", "disc %", "dis%", "cd%", "cd", "dis", "discount%"],
    "gst_percent": ["gst%", "gst", "gst %", "tax%", "tax", "gst rate", "tax rate", "tax %"],
    "cgst_percent": ["cgst%", "cgst", "cgst %", "cgst rate"],
    "sgst_percent": ["sgst%", "sgst", "sgst %", "sgst rate", "utgst%"],
    "igst_percent": ["igst%", "igst", "igst %", "igst rate"],
    "amount": ["amount", "amt", "net amount", "net amt", "total", "value", "taxable amount", "taxable amt", "taxable value",
               "line total", "gross amount", "amount rs"],
    "skip": ["sr", "sr no", "s no", "sno", "sl no", "slno", "#", "no", "mfg", "mfr", "company", "co", "manufacturer"],
}

REQUIRED = ("name", "quantity")

STOP_WORDS = re.compile(
    r"\b(grand total|sub ?total|total amount|net amount|net payable|taxable value|amount in words|rupees|"
    r"round(?:ed)? ?off|gst summary|tax summary|bill amount|invoice value|total)\b",
    re.I,
)

GSTIN = re.compile(r"\b(\d{2}[A-Z]{5}\d{4}[A-Z][0-9A-Z]Z[0-9A-Z])\b")
BILL_NO = re.compile(r"\b(?:invoice|inv|bill|voucher)\s*(?:no|number|num|#)\s*\.?\s*[:\-]?\s*([A-Z0-9][A-Z0-9/\-\.]{1,30})", re.I)
DATE_LABEL = re.compile(
    r"\b(?:invoice|inv|bill)?\s*date(?:d)?\s*[:\-]?\s*"
    r"(\d{1,2}\s*[/\-.]\s*\d{1,2}\s*[/\-.]\s*\d{2,4}|\d{1,2}[\s\-/]*[A-Za-z]{3,9}[\s\-/,]*\d{2,4}|\d{4}-\d{2}-\d{2})",
    re.I,
)
TOTAL = re.compile(
    r"\b(grand total|g\.\s?total|net amount|net payable|invoice value|total amount|bill amount|net total)(?:\b|(?<=\.))\s*[:\-]?\s*(?:rs\.?|inr|₹)?\s*([\d,]+(?:\.\d+)?)",
    re.I,
)
NOT_A_NAME = re.compile(
    r"(invoice|gstin|gst no|phone|ph:|mobile|email|original|duplicate|triplicate|bill to|ship to|buyer|"
    r"cash memo|credit memo|estimate|page \d|d\.?l\.? no|date|state code|www\.|@)",
    re.I,
)

MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


class ImportProblem(Exception):
    """A problem to show to the user. `code` lets the page react (e.g. "scanned_pdf")."""

    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _(text):
    """Marks a user-facing message for translation (translated in the view)."""
    return text


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def norm_header(text):
    text = str(text or "").lower().replace("\n", " ")
    text = re.sub(r"[.’'`()\[\]:]", " ", text)
    text = re.sub(r"\s*%\s*", "% ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text.replace("% ", "%").strip()


def field_for(header_text):
    """Best field for a column header ('' if unknown). Longest matching name wins."""

    text = norm_header(header_text)
    if not text:
        return ""
    best, best_len = "", 0
    for field, names in SYNONYMS.items():
        for name in names:
            if text == name or text.startswith(name + " ") or text.startswith(name + "%") or (
                    len(name) >= 4 and text.endswith(" " + name)):
                if len(name) > best_len:
                    best, best_len = field, len(name)
    return best


def name_key(text):
    """Product name as printed on a bill -> key for remembering it ('DOLO-650 TAB 15'S' -> 'dolo650tab15s')."""

    text = str(text or "").lower()
    # photo misreads next to digits: "pan4o" -> "pan40", "s00mg" -> "500mg" (but "15s" stays)
    for _round in range(3):   # "so0mg": o -> 0 first, then s -> 5
        text = re.sub(r"(?<=\d)[oil]|[oil](?=\d)|s(?=\d)", lambda m: {"o": "0", "i": "1", "l": "1", "s": "5"}[m.group(0)], text)
    return re.sub(r"[^a-z0-9\u0900-\u097f]+", "", text)[:255]


def header_signature(cells):
    """Same columns in the same order -> same signature (to remember a matching)."""
    return "|".join(norm_header(c) for c in cells)[:255]


def to_number(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        return round(float(value), 4)
    text = str(value).strip()
    if not text:
        return None
    # OCR: letters that look like digits inside numbers
    if re.search(r"\d", text):
        text = text.translate(str.maketrans({"O": "0", "o": "0", "l": "1", "I": "1", "S": "5"}))
        text = re.sub(r"(?<=\d),(?=\d{2}(?!\d))(?!.*[.,]\d)", ".", text)   # 384,00 -> 384.00
        text = text.replace(",", "")
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    return round(float(match.group(0)), 4) if match else None


def to_month(value):
    """Expiry -> 'YYYY-MM': '03/27', '3/2027', 'MAR-27', 'Mar 2027', '2027-03', dates."""

    if isinstance(value, (datetime, date)):
        return f"{value.year:04d}-{value.month:02d}"
    text = str(value or "").strip().lower()
    text = re.sub(r"(?<=\d)[oil]|[oil](?=\d)", lambda m: "0" if m.group(0) == "o" else "1", text)   # o3/27 -> 03/27
    text = text.strip(" .-/'")
    if not text:
        return None
    if not re.fullmatch(r"[0-9a-z/\-. ']+", text):
        # messy OCR text: use the first date-looking part ("«01/2812" -> "01/28")
        found = (re.search(r"\d{1,2}\s*[/\-.]\s*(?:20)?\d{2}(?!\d)", text)
                 or re.search(r"\d{1,2}\s*[/\-.]\s*\d{2}", text)
                 or re.search(r"[a-z]{3}\s*[-/.' ]?\s*\d{2,4}", text))
        if not found:
            return None
        text = found.group(0)
    if re.fullmatch(r"\d{1,2}[/\-.]\d{3,4}", text) and not re.fullmatch(r"\d{1,2}[/\-.](?:19|20)\d{2}", text):
        text = text[:-2] if len(text.split("/")[-1].split("-")[-1]) == 4 else text   # "01/2812" -> "01/28"
    m5 = re.fullmatch(r"(\d{2})[71|](\d{2})", text)                              # slash read as 7 / 1: "11726"
    if m5 and 1 <= int(m5.group(1)) <= 12:
        text = f"{m5.group(1)}/{m5.group(2)}"
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})(?:[-/.]\d{1,2})?(?:\s.*)?", text)
    if m:
        year, month = int(m.group(1)), int(m.group(2))
    else:
        m = re.fullmatch(r"(?:\d{1,2}[-/.])?(\d{1,2})\s*[-/.]\s*(\d{2}|\d{4})", text)
        if m:
            month, year = int(m.group(1)), int(m.group(2))
        else:
            m = re.fullmatch(r"([a-z]{3})[a-z]*\s*[-/.' ]?\s*(\d{2}|\d{4})", text)
            if not m or m.group(1) not in MONTHS:
                m4 = re.fullmatch(r"(\d{2})(\d{2})", text)          # OCR dropped the slash: 0327
                if not m4:
                    return None
                month, year = int(m4.group(1)), int(m4.group(2))
            else:
                month, year = MONTHS[m.group(1)], int(m.group(2))
    if year < 100:
        year += 2000
    if not (1 <= month <= 12 and 2000 <= year <= 2100):
        return None
    return f"{year:04d}-{month:02d}"


def to_date(text):
    """Bill date -> 'YYYY-MM-DD' (Indian day-first)."""

    text = str(text or "").strip()
    if not text:
        return None
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", text)
    if m:
        y, mo, d = (int(x) for x in m.groups())
    else:
        m = re.fullmatch(r"(\d{1,2})\s*[/\-.]\s*(\d{1,2})\s*[/\-.]\s*(\d{2,4})", text)
        if m:
            d, mo, y = (int(x) for x in m.groups())
        else:
            m = re.fullmatch(r"(\d{1,2})[\s\-/]*([A-Za-z]{3})[A-Za-z]*[\s\-/,]*(\d{2,4})", text)
            if not m or m.group(2).lower() not in MONTHS:
                return None
            d, mo, y = int(m.group(1)), MONTHS[m.group(2).lower()], int(m.group(3))
    if y < 100:
        y += 2000
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def clean_text(value, limit=200):
    text = re.sub(r"\s+", " ", str(value if value is not None else "")).strip()
    return text[:limit] or None


# ---------------------------------------------------------------------------
# Header row -> records -> items
# ---------------------------------------------------------------------------

def score_header(cells):
    fields = {field_for(c) for c in cells} - {"", "skip"}
    return len(fields) + (2 if {"name", "quantity"} <= fields else 0)


def find_header_index(rows, limit=60):
    best, best_score = None, 0
    for i, cells in enumerate(rows[:limit]):
        score = score_header(cells)
        if score > best_score:
            best, best_score = i, score
    return best if best_score >= 3 else None


def columns_for(header_cells, mapping=None):
    """[(index, header text, field)] using a remembered / chosen mapping first."""

    columns = []
    for index, text in enumerate(header_cells):
        field = ""
        if mapping and str(index) in mapping:
            field = mapping[str(index)] if mapping[str(index)] in FIELDS else ""
        elif not mapping:
            field = field_for(text)
        columns.append({"index": index, "text": clean_text(text, 60) or "", "field": field})
    # one column per field (the first wins), except skip
    seen = set()
    for col in columns:
        if col["field"] and col["field"] != "skip":
            if col["field"] in seen:
                col["field"] = ""
            seen.add(col["field"])
    return columns


# "RS93" (MRP written in the product name, as Marg bills do) as the photo reader
# may give it: "RS93", "R593", "RSS3", "$93", "S93".
NAME_MRP_TAIL = re.compile(r"^\s*R\s*[S5$]{1,2}\s*\.?\s*[\dOoSIl]", re.I)            # "RS93", "R593"
LOOSE_MRP_TAIL = re.compile(r"^\s*[S$]{1,2}\s*[\dOoIl]{1,4}\s*$")                   # "S93", "$93" (no decimals)
NAME_MRP = re.compile(r"\bR[S5$]\.?\s*(\d{1,5}(?:\.\d{1,2})?)(?![\d.])", re.I)
# Pack size written in the name: "DAIRYMILK 56PC", "ZANDU SYRUP 6PC-RS5", "SOAP 4 PCS".
PACK_SIZE = re.compile(r"(?<![\d.])(\d{1,4})\s*(?:PC|PCS|PIECES?|NOS|N)\b", re.I)
CHARGE_LINE = re.compile(
    r"^\s*(?:packing|packaging|forwarding|freight|transport(?:ation)?|cartage|courier|delivery|handling|"
    r"loading|unloading|hamali)(?:\s*(?:&|and|/|\+)\s*[a-z]+)?\s*(?:charges?|chgs?\.?|exp(?:enses?)?\.?)?\s*$", re.I)
QTY_UNIT = re.compile(r"^\s*[\d.,]+\s*([A-Za-z]{1,6})\.?\s*$")
SERIAL = re.compile(r"^(?:\d{1,3}[.)]?\s+(?=\S)|[\dSsIilOo|]{1,3}\)\s*)")


def _writes_mrp_in_names(rows, by_field):
    """
    True when this bill writes the MRP in the product names ("... RS93"), as many
    Marg / Busy bills do: most item rows show "RS<number>" in the name or the
    MRP cell, and almost no MRP cell holds a plain price ("93.00").
    """

    if "mrp" not in by_field or "name" not in by_field:
        return False
    tails = plain = item_rows = 0
    for cells in rows:
        name = str(cells[by_field["name"]] if by_field["name"] < len(cells) else "")
        mrp_cell = str(cells[by_field["mrp"]] if by_field["mrp"] < len(cells) else "")
        if not re.search(r"[A-Za-z]{2}", name):
            continue
        item_rows += 1
        if NAME_MRP.search(name) or NAME_MRP_TAIL.match(mrp_cell):
            tails += 1
        elif re.fullmatch(r"\s*\d[\d,]*\.\d{1,2}\s*", mrp_cell):
            plain += 1
    # Most lines say so, and the MRP column holds (almost) no real prices.
    return tails >= 2 and tails >= 0.3 * item_rows and plain * 2 <= tails


def _name_tail(text):
    """'R593' / '$93' / 'S93' (the end of the product name) -> 'RS93'."""

    rest = re.sub(r"^\s*(?:R\s*[S5$]{1,2}|[S$]{1,2})\s*\.?\s*", "", text, flags=re.I)
    rest = rest.translate(str.maketrans({"O": "0", "o": "0", "S": "5", "I": "1", "l": "1"}))
    return "RS" + rest.strip()


def records_from_rows(rows, columns):
    """Data rows (lists of cell values) -> dicts by field, until a totals row."""

    by_field = {c["field"]: c["index"] for c in columns if c["field"] and c["field"] != "skip"}
    name_mrp_bill = _writes_mrp_in_names(rows, by_field)
    records = []
    for cells in rows:
        cells = list(cells)
        # The end of a long product name ("... RS93") often falls under the MRP
        # heading: it belongs to the name (the MRP is read from it later).
        if "name" in by_field and "mrp" in by_field and by_field["mrp"] < len(cells):
            mrp_cell = str(cells[by_field["mrp"]] or "")
            tail = NAME_MRP_TAIL.match(mrp_cell) or (name_mrp_bill and LOOSE_MRP_TAIL.match(mrp_cell))
            if mrp_cell and tail and by_field["name"] < len(cells):
                cells[by_field["name"]] = f"{cells[by_field['name']] or ''} {_name_tail(mrp_cell)}".strip()
                cells[by_field["mrp"]] = ""
        get = lambda f: cells[by_field[f]] if f in by_field and by_field[f] < len(cells) else None
        name = clean_text(get("name"))
        row_text = " ".join(str(c) for c in cells if c not in (None, ""))
        if not row_text.strip():
            continue
        qty = to_number(get("quantity"))
        if STOP_WORDS.search(row_text) and (qty is None or (name and STOP_WORDS.match(name))):
            break
        record = {f: get(f) for f in by_field}
        has_numbers = any(to_number(get(f)) for f in ("quantity", "rate", "amount", "mrp"))
        if name and not has_numbers and records:
            # product name wrapped onto the next line: joined below
            records[-1].setdefault("_wraps", []).append(name)
            continue
        records.append(record)
    _join_wrapped_names(records)
    return records


def _join_wrapped_names(records):
    """
    Put names that run over two lines back together. Some billing programs
    (Marg...) cut a long name at a fixed width, even inside a number:
    "ZANDU SYRUP PACK 3" + "6PC-RS5" is "PACK 36PC". The width is learnt from
    this bill (several cut lines of exactly the same length); a number cut at
    that width is joined without a space. "...RS1" + "85" is RS185 on any bill.
    """

    def length(text):   # without the serial number ("1) ", "10) ")
        return len(SERIAL.sub("", str(text or "").strip()))

    cut_lengths = [length(r.get("name")) for r in records if r.get("_wraps")]
    common = max(set(cut_lengths), key=cut_lengths.count) if cut_lengths else None
    width = common if common and cut_lengths.count(common) >= 2 and common >= 10 else None
    for record in records:
        wraps = record.pop("_wraps", None)
        if not wraps:
            continue
        name = str(record.get("name") or "").strip()
        for part in wraps:
            hard_cut = width is not None and length(name) == width
            if re.search(r"\bR[S5$]\s*\d*$", name, re.I) and re.match(r"\d", part):
                name = name + part                       # "RS1" + "85"
            elif hard_cut and re.search(r"\d$", name) and re.match(r"\d", part):
                name = name + part                       # "PACK 3" + "6PC" cut inside a number
            else:
                name = f"{name} {part}".strip()
        record["name"] = name


def repair_numbers(item):
    """Fix common reading errors using qty x rate = amount (dropped decimal point etc.)."""

    qty, rate, amount = item.get("quantity"), item.get("rate"), item.get("amount")
    disc = item.get("discount_percent") or 0
    factor = 1 - disc / 100 if 0 <= disc < 100 else 1

    def close(a, b):
        return a is not None and b is not None and abs(a - b) <= max(1.0, abs(b) * 0.02)

    if qty and rate and amount and not close(qty * rate * factor, amount) and not close(qty * rate, amount):
        if close(qty * rate / 100 * factor, amount) or close(qty * rate / 100, amount):
            item["rate"] = rate = round(rate / 100, 2)
        elif close(qty * rate * factor, amount / 100):
            item["amount"] = amount = round(amount / 100, 2)
    if qty and rate and amount and not close(qty * (item.get("rate") or rate) * factor, amount):
        guess = amount / ((item.get("rate") or rate) * factor)
        if guess >= 1 and abs(guess - round(guess)) < 0.02:
            item["quantity"] = qty = float(round(guess))          # quantity misread, amount / rate agrees
    if not qty and rate and amount:
        guess = amount / (rate * factor)
        if guess > 0 and abs(guess - round(guess)) < 0.02:
            item["quantity"] = float(round(guess))
    if qty and amount and not rate:
        item["rate"] = round(amount / (qty * factor), 2)
    mrp = item.get("mrp")
    if mrp and item.get("rate") and mrp > item["rate"] * 20 and mrp / 100 >= item["rate"] * 0.8:
        item["mrp"] = round(mrp / 100, 2)                      # "3360" read for 33.60
    gst = item.get("gst_percent")
    if gst is not None and gst not in (0, 0.25, 3, 5, 12, 18, 28, 40) and gst / 100 in (0.25, 3, 5, 12, 18, 28, 40):
        item["gst_percent"] = gst / 100
    return item


def _unit_from_qty(value):
    """'6 PC' / '40PC' / '3 BX' in the quantity column -> 'PC' / 'BX'."""

    m = QTY_UNIT.match(str(value or ""))
    return m.group(1).upper() if m else None


def choose_mrp(column_mrp, name, rate):
    """
    MRP from the MRP column, as before. When the product name also carries an
    MRP ("... RS93", as Marg / Busy bills write it) and the column value is
    missing or clearly not an MRP (below the purchase rate, or a misread like
    593 for 93), the name's MRP is used. The name's MRP is only trusted when it
    fits the rate (not below it, not more than 6 times it: a per-piece MRP on a
    per-box rate is left out).
    """

    found = NAME_MRP.findall(name or "")
    from_name = to_number(found[-1]) if found else None
    if from_name is not None and rate and not (rate * 0.9 <= from_name <= rate * 6):
        from_name = None
    if from_name is None or column_mrp == from_name:
        return column_mrp
    if column_mrp is None or (rate and column_mrp < rate * 0.9) or column_mrp > from_name * 3:
        return from_name
    return column_mrp


def clean_batch(value):
    """OCR noise around batch codes: '+= DL2401' -> 'DL2401'."""

    text = clean_text(value, 100)
    if not text:
        return None
    tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9\-/]*[A-Za-z0-9]", text)
    tokens = [t for t in tokens if re.search(r"\d", t) and not re.fullmatch(r"\d{1,2}[/\-]\d{2,4}", t)]
    return tokens[0].upper() if tokens else None


def items_from_records(records):
    items = []
    for rec in records:
        name = clean_text(rec.get("name"))
        if not name or not re.search(r"[A-Za-zऀ-ॿ]{2}", name):
            continue
        name = SERIAL.sub("", name)                                  # leading serial no. ("12)", "S)", "ii)")
        gst = to_number(rec.get("gst_percent"))
        if gst is None:
            parts = [to_number(rec.get(f)) for f in ("cgst_percent", "sgst_percent")]
            if all(p is not None for p in parts):
                gst = parts[0] + parts[1]
            elif to_number(rec.get("igst_percent")) is not None:
                gst = to_number(rec.get("igst_percent"))
        item = {
            "name": name,
            "batch": clean_batch(rec.get("batch")),
            "expiry": to_month(rec.get("expiry")) or to_month(rec.get("batch")),
            "mrp": to_number(rec.get("mrp")),
            "quantity": to_number(rec.get("quantity")),
            "free_quantity": to_number(rec.get("free_quantity")) or 0,
            "unit": clean_text(rec.get("pack"), 30) or _unit_from_qty(rec.get("quantity")),
            "rate": to_number(rec.get("rate")),
            "discount_percent": to_number(rec.get("discount_percent")),
            "gst_percent": gst,
            "amount": to_number(rec.get("amount")),
            "hsn": clean_text(rec.get("hsn"), 12),
        }
        repair_numbers(item)
        item["mrp"] = choose_mrp(item["mrp"], name, item["rate"])
        # For "bought in boxes, sold by the piece": the pack size and the MRP in
        # the name (often per piece, so not used as the line's MRP above).
        sizes = [int(n) for n in PACK_SIZE.findall(name) if 2 <= int(n) <= 1000]
        item["pack_size"] = sizes[-1] if sizes else None
        found = NAME_MRP.findall(name)
        item["name_mrp"] = to_number(found[-1]) if found else None
        if not (item["quantity"] or item["amount"]):
            continue
        items.append(item)
        if len(items) >= 300:
            break
    return items


# ---------------------------------------------------------------------------
# Bill details (number, date, supplier, total) from the text around the table
# ---------------------------------------------------------------------------

def _fix_gstin(raw):
    """15 characters read by OCR -> valid-looking GSTIN or None (fixes 0/O, 1/I, 5/S, 2/Z mix-ups)."""

    if len(raw) != 15:
        return None
    to_digit = str.maketrans({"O": "0", "D": "0", "I": "1", "L": "1", "S": "5", "B": "8", "Z": "2", "G": "6"})
    to_letter = str.maketrans({"0": "O", "1": "I", "5": "S", "8": "B", "2": "Z", "6": "G"})
    fixed = (raw[0:2].translate(to_digit) + raw[2:7].translate(to_letter) + raw[7:11].translate(to_digit)
             + raw[11].translate(to_letter) + raw[12] + "Z" + raw[14])
    return fixed if GSTIN.fullmatch(fixed) else None


def _gstins_after_labels(upper):
    found = []
    for m in re.finditer(r"GST\s*(?:IN|NO|NUMBER)?\s*[:.\-]?\s*([A-Z0-9 ]{15,22})", upper):
        raw = re.sub(r"[^A-Z0-9]", "", m.group(1))[:15]
        fixed = _fix_gstin(raw)
        if fixed:
            found.append(fixed)
    return found


def details_from_lines(lines, own_gstins=()):
    text = "\n".join(lines)
    upper = text.upper()
    own = {g.upper() for g in own_gstins if g}
    gstins = [g for g in GSTIN.findall(upper) + _gstins_after_labels(upper) if g not in own]

    bill_number = None
    m = BILL_NO.search(text)
    if m:
        bill_number = m.group(1).strip(" .-")
        bill_number = re.sub(r"(?<=[A-Za-z])[Q@](?=\d)", "0", bill_number)
    bill_date = None
    for m in DATE_LABEL.finditer(text):
        bill_date = to_date(re.sub(r"\s+", "", m.group(1)) if re.match(r"\d", m.group(1)) else m.group(1))
        if bill_date:
            break
    total = None
    for m in TOTAL.finditer(text):
        total = to_number(m.group(2)) or total

    supplier = None
    for line in lines[:8]:
        candidate = clean_text(line)
        if not candidate or NOT_A_NAME.search(candidate):
            continue
        words = re.findall(r"[A-Za-z]{2,}", candidate)
        if len(words) >= 2 and not re.match(r"^(tax|retail|gst)\s+invoice$", candidate, re.I):
            supplier = re.split(r"\s{3,}|\s+(?:gstin|ph|phone)\b", candidate, flags=re.I)[0][:120]
            break

    return {
        "supplier_name": supplier,
        "supplier_gstin": gstins[0] if gstins else None,
        "bill_number": bill_number,
        "bill_date": bill_date,
        "total_amount": total,
    }


# ---------------------------------------------------------------------------
# E-invoice / UPI QR code
# ---------------------------------------------------------------------------

def details_from_qr_text(text):
    """Signed e-invoice QR (a JWT) or UPI QR -> bill details. None if not useful."""

    text = (text or "").strip()
    if not text:
        return None
    parts = text.split(".")
    if len(parts) == 3:
        try:
            padded = parts[1] + "=" * (-len(parts[1]) % 4)
            payload = json.loads(base64.urlsafe_b64decode(padded.encode()).decode("utf-8"))
            data = payload.get("data", payload)
            if isinstance(data, str):
                data = json.loads(data)
            return {
                "source": "einvoice",
                "supplier_gstin": clean_text(data.get("SellerGstin"), 15),
                "buyer_gstin": clean_text(data.get("BuyerGstin"), 15),
                "bill_number": clean_text(data.get("DocNo"), 100),
                "bill_date": to_date(data.get("DocDt")),
                "total_amount": to_number(data.get("TotInvVal")),
                "item_count": int(to_number(data.get("ItemCnt")) or 0) or None,
                "main_hsn": clean_text(data.get("MainHsnCode"), 12),
                "irn": clean_text(data.get("Irn"), 80),
            }
        except (ValueError, TypeError, AttributeError, UnicodeDecodeError):
            pass
    if text.lower().startswith("upi://pay"):
        from urllib.parse import parse_qs, urlsplit
        query = parse_qs(urlsplit(text).query)
        name = clean_text((query.get("pn") or [None])[0], 120)
        amount = to_number((query.get("am") or [None])[0])
        if name or amount:
            return {"source": "upi", "supplier_name": name, "total_amount": amount}
    return None


def _decode_qr_texts(picture, detectors):
    """All QR texts OpenCV can read in one picture, plus corner points of QRs it found but could not read."""

    import cv2
    texts, unread = [], []
    for detector in detectors:
        try:
            ok, found, points, _ = detector.detectAndDecodeMulti(picture)
        except cv2.error:
            continue
        if not ok:
            continue
        for index, text in enumerate(found):
            if text:
                texts.append(text)
            elif points is not None and index < len(points):
                unread.append(points[index])
        if texts:
            break
    return texts, unread


def _flatten_qr(picture, corners, size=900):
    """Straighten a tilted / angled QR from its 4 corners and enlarge it."""

    import cv2
    import numpy as np
    quad = np.asarray(corners, dtype=np.float32).reshape(4, 2)
    margin = size * 0.08
    target = np.float32([[margin, margin], [size - margin, margin], [size - margin, size - margin], [margin, size - margin]])
    flat = cv2.warpPerspective(picture, cv2.getPerspectiveTransform(quad, target), (size, size),
                               flags=cv2.INTER_CUBIC, borderValue=255)
    sharp = cv2.addWeighted(flat, 1.6, cv2.GaussianBlur(flat, (0, 0), 2), -0.6, 0)
    return [flat, sharp, cv2.threshold(sharp, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]]


def read_qr_from_image(image):
    """OpenCV image (numpy) -> details from the first useful QR, or None."""

    try:
        import cv2
    except ImportError:
        return None
    if image is None:
        return None
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    h, w = gray.shape[:2]
    attempts = [gray]
    if max(h, w) > 2600:
        scale = 2400 / max(h, w)
        attempts.append(cv2.resize(gray, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA))
    if max(h, w) < 2200:
        attempts.append(cv2.resize(gray, (w * 2, h * 2), interpolation=cv2.INTER_CUBIC))
    detectors = [cv2.QRCodeDetector()]
    if hasattr(cv2, "QRCodeDetectorAruco"):
        detectors.append(cv2.QRCodeDetectorAruco())

    for picture in attempts:
        texts, unread = _decode_qr_texts(picture, detectors)
        # Found but unreadable (tilted / angled photo): straighten and try again.
        for corners in unread[:3]:
            for flat in _flatten_qr(picture, corners):
                more, _ = _decode_qr_texts(flat, detectors)
                texts.extend(more)
                if more:
                    break
        for text in texts:
            found = details_from_qr_text(text)
            if found:
                return found
    return None


def image_from_bytes(data):
    try:
        import cv2
        import numpy as np
    except ImportError:
        return None
    array = np.frombuffer(data, dtype=np.uint8)
    return cv2.imdecode(array, cv2.IMREAD_COLOR)


# ---------------------------------------------------------------------------
# Words with positions (PDF text or phone OCR) -> table rows
# ---------------------------------------------------------------------------

def group_lines(words):
    """Words -> lines. Uses the reader's own line ids when given (phone OCR follows tilted rows)."""

    if words and all(w.get("line") is not None for w in words):
        lines = {}
        for w in words:
            lines.setdefault(w["line"], []).append(w)
        result = list(lines.values())
    else:
        result = []
        for w in sorted(words, key=lambda w: (w["top"], w["x0"])):
            mid = (w["top"] + w["bottom"]) / 2
            for line in result:
                ref = line[-1]
                height = max(ref["bottom"] - ref["top"], 1)
                if abs(mid - (ref["top"] + ref["bottom"]) / 2) < height * 0.55:
                    line.append(w)
                    break
            else:
                result.append([w])
    for line in result:
        line.sort(key=lambda w: w["x0"])
    result.sort(key=lambda line: min(w["top"] for w in line))
    return result


def header_cells_from_line(line):
    """Join words that belong to one header ('Batch' 'No.' -> 'Batch No.')."""

    cells = []
    for w in line:
        height = max(w["bottom"] - w["top"], 1)
        if cells and w["x0"] - cells[-1]["x1"] < height * 0.45:
            joined = cells[-1]["text"] + " " + w["text"]
            # keep apart two separate known headers written close together
            if field_for(cells[-1]["text"]) and field_for(w["text"]) and field_for(joined) in ("", field_for(cells[-1]["text"])):
                cells.append({"text": w["text"], "x0": w["x0"], "x1": w["x1"]})
                continue
            cells[-1]["text"] = joined
            cells[-1]["x1"] = w["x1"]
        else:
            cells.append({"text": w["text"], "x0": w["x0"], "x1": w["x1"]})
    return cells


def table_from_words(words):
    """Words -> (header cells, data rows as lists of cell text, text lines above, all text lines)."""

    lines = group_lines(words)
    text_lines = [" ".join(w["text"] for w in line) for line in lines]
    best, best_score, best_cells = None, 0, None
    for i, line in enumerate(lines):
        cells = header_cells_from_line(line)
        score = score_header([c["text"] for c in cells])
        if score > best_score:
            best, best_score, best_cells = i, score, cells
    if best is None or best_score < 3:
        return None, [], text_lines, text_lines

    cells = best_cells
    # Column edges: half-way between neighbouring headers.
    edges = []
    for a, b in zip(cells, cells[1:]):
        edges.append((a["x1"] + b["x0"]) / 2)

    def column_of(word):
        centre = (word["x0"] + word["x1"]) / 2
        for index, edge in enumerate(edges):
            if centre < edge:
                return index
        return len(cells) - 1

    rows = []
    for line in lines[best + 1:]:
        row = [""] * len(cells)
        for w in line:
            index = column_of(w)
            row[index] = (row[index] + " " + w["text"]).strip()
        rows.append(row)
    return [c["text"] for c in cells], rows, text_lines[:best], text_lines


# ---------------------------------------------------------------------------
# File readers
# ---------------------------------------------------------------------------

def rows_from_spreadsheet(data, filename):
    name = (filename or "").lower()
    if data[:4] == b"PK\x03\x04" or name.endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        sheet = workbook.worksheets[0]
        rows = [list(r) for r in sheet.iter_rows(values_only=True)]
        workbook.close()
        return rows
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" or name.endswith(".xls"):
        import xlrd
        book = xlrd.open_workbook(file_contents=data)
        sheet = book.sheet_by_index(0)
        rows = []
        for r in range(sheet.nrows):
            row = []
            for c in range(sheet.ncols):
                cell = sheet.cell(r, c)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    row.append(xlrd.xldate.xldate_as_datetime(cell.value, book.datemode))
                else:
                    row.append(cell.value)
            rows.append(row)
        return rows
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return [row for row in csv.reader(io.StringIO(text), dialect)]


def _cell_text(value):
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return "" if value is None else str(value)


def words_from_pdf(data, max_pages=5):
    """PDF -> (words with page offsets, rendered page images for QR, has_text)."""

    import pdfplumber
    words, images, offset = [], [], 0.0
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages[:max_pages]:
            for w in page.extract_words(keep_blank_chars=False, use_text_flow=False, x_tolerance=1.5):
                words.append({"text": w["text"], "x0": w["x0"], "x1": w["x1"],
                              "top": w["top"] + offset, "bottom": w["bottom"] + offset})
            if len(images) < 2:
                try:
                    images.append(page.to_image(resolution=200).original)
                except Exception:   # noqa: BLE001 - QR is only a bonus
                    pass
            offset += float(page.height) + 50
    return words, images


def pil_to_cv(image):
    try:
        import cv2
        import numpy as np
    except ImportError:
        return None
    return cv2.cvtColor(np.array(image.convert("RGB")), cv2.COLOR_RGB2BGR)


# ---------------------------------------------------------------------------
# One entry point
# ---------------------------------------------------------------------------

def detect_kind(data, filename=""):
    name = (filename or "").lower()
    if data.startswith(b"%PDF"):
        return "pdf"
    if data[:4] == b"PK\x03\x04" or data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" or name.endswith((".xlsx", ".xls", ".xlsm")):
        return "sheet"
    if data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n" or data[:4] == b"RIFF":
        return "image"
    if name.endswith((".csv", ".txt", ".tsv")) or (data[:2000].count(b",") + data[:2000].count(b";") + data[:2000].count(b"\t")) > 5:
        return "sheet"
    return ""


def finish(header, rows, lines_above, all_lines, mapping=None, own_gstins=(), source=""):
    """Common last step: columns -> records -> items + bill details."""

    if header is None:
        raise ImportProblem(_("No item table was found on this bill. Check that the column names (Product, Qty...) are visible."))
    columns = columns_for(header, mapping)
    fields = {c["field"] for c in columns}
    signature = header_signature(header)
    preview = [[_cell_text(c) for c in row] for row in rows if any(_cell_text(c).strip() for c in row)][:5]
    result = {
        "source": source,
        "signature": signature,
        "columns": columns,
        "preview": preview,
        "needs_mapping": not all(f in fields for f in REQUIRED),
        "items": [],
    }
    details = details_from_lines(lines_above, own_gstins)
    everything = details_from_lines(all_lines, own_gstins)
    for key in ("supplier_gstin", "bill_number", "bill_date", "total_amount"):
        if not details[key]:
            details[key] = everything[key]
    result.update(details)
    if not result["needs_mapping"]:
        items = items_from_records(records_from_rows(rows, columns))
        # Packing / freight / transport lines are charges on the bill, not products.
        charges = [i for i in items if CHARGE_LINE.search(i["name"]) and not i.get("batch")]
        result["items"] = [i for i in items if i not in charges]
        result["charges"] = round(sum(i["amount"] or (i["rate"] or 0) * (i["quantity"] or 1) for i in charges), 2)
        result["charge_names"] = [i["name"] for i in charges]
    return result


def import_bill(data, filename="", ocr_words=None, mapping=None, own_gstins=()):
    """
    File bytes (and, for photos, the words the phone read) -> bill dict.
    mapping: {"<column index>": "<field>"} chosen by the user / remembered.
    """

    if not data and not ocr_words:
        raise ImportProblem(_("Please choose the bill file or photo."))

    kind = "image" if ocr_words is not None and (not data or detect_kind(data, filename) in ("image", "")) else detect_kind(data, filename)
    qr = None

    if kind == "sheet":
        rows = rows_from_spreadsheet(data, filename)
        rows = [[c for c in r] for r in rows]
        text_rows = [[_cell_text(c) for c in r] for r in rows]
        index = find_header_index(text_rows)
        if index is None:
            first = next((i for i, r in enumerate(text_rows) if any(c.strip() for c in r)), None)
            if first is None:
                raise ImportProblem(_("This file is empty."))
            index = first
        header = text_rows[index]
        lines_above = [" ".join(c for c in r if c.strip()) for r in text_rows[:index]]
        all_lines = lines_above + [" ".join(c for c in r if c.strip()) for r in text_rows[index:]]
        result = finish(header, rows[index + 1:], lines_above, all_lines, mapping, own_gstins, "sheet")

    elif kind == "pdf":
        words, images = words_from_pdf(data)
        for image in images:
            qr = read_qr_from_image(pil_to_cv(image))
            if qr:
                break
        if len(words) < 15:
            if qr:
                # Scanned PDF with an e-invoice QR: the QR gives the totals; the page then
                # reads the items from the picture on the phone (scanned=True).
                result = {"source": "pdf", "items": [], "columns": [], "preview": [], "needs_mapping": False, "scanned": True,
                          "supplier_name": None, "supplier_gstin": None, "bill_number": None, "bill_date": None, "total_amount": None}
            else:
                # The page turns the PDF pages into a picture and reads it on the phone.
                raise ImportProblem(_("This PDF is a scanned picture, so its text cannot be read here. Take a photo of the bill instead."),
                                    code="scanned_pdf")
        else:
            header, rows, above, all_lines = table_from_words(words)
            result = finish(header, rows, above, all_lines, mapping, own_gstins, "pdf")

    elif kind == "image":
        if data:
            qr = read_qr_from_image(image_from_bytes(data))
        words = []
        for w in ocr_words or []:
            try:
                words.append({"text": str(w["text"])[:80], "x0": float(w["x0"]), "x1": float(w["x1"]),
                              "top": float(w["y0"]), "bottom": float(w["y1"]),
                              "line": w.get("line")})
            except (KeyError, TypeError, ValueError):
                continue
        words = [w for w in words if w["text"].strip()][:5000]
        header, rows, above, all_lines = table_from_words(words) if words else (None, [], [], [])
        if header is None and qr:
            result = {"source": "photo", "items": [], "columns": [], "preview": [], "needs_mapping": False,
                      "supplier_name": None, "supplier_gstin": None, "bill_number": None, "bill_date": None, "total_amount": None}
        elif header is None and not words:
            raise ImportProblem(_("The text on the photo could not be read. Use a clear, straight photo in good light."))
        else:
            result = finish(header, rows, above, all_lines, mapping, own_gstins, "photo")
    else:
        raise ImportProblem(_("Please upload an Excel or CSV file, a PDF, or a photo of the bill."))

    if qr:
        result["qr"] = qr
        for key in ("supplier_gstin", "bill_number", "bill_date", "total_amount"):
            if qr.get(key):
                result[key] = qr[key]
        if qr.get("supplier_name") and not result.get("supplier_name"):
            result["supplier_name"] = qr["supplier_name"]
        if qr.get("item_count"):
            result["expected_items"] = qr["item_count"]

    result["is_bill"] = bool(result.get("items")) or bool(qr) or result.get("needs_mapping")
    result.setdefault("notes", None)
    return result
