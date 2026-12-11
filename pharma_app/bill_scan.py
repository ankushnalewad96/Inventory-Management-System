"""
Read a supplier's bill with AI (New Purchase > "Upload bill").

The shop uploads a photo or PDF of the bill. It is sent to Claude
(Anthropic's AI) which returns the supplier, bill number, date and every
item line as structured data. The New Purchase page then matches the
supplier and items to the shop's own suppliers and products and fills
the form. Nothing is saved here: the user checks the form and saves.

Settings (environment variables on the server):
    ANTHROPIC_API_KEY   required; from https://console.anthropic.com
    BILL_SCAN_MODEL     optional; default "claude-sonnet-5-5"

Only Python's standard library is used to call the API.
"""

import base64
import json
import logging
import os
import re
import urllib.error
import urllib.request

logger = logging.getLogger(__name__)


def _(text):
    """Marks a user-facing message for translation (translated in the view)."""
    return text

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"
DEFAULT_MODEL = "claude-sonnet-5-5"

MAX_BYTES = 10 * 1024 * 1024  # 10 MB per bill
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
PDF_TYPE = "application/pdf"

TOOL_NAME = "record_purchase_bill"

# What the AI must return. Unknown values are null, never guessed.
BILL_SCHEMA = {
    "type": "object",
    "properties": {
        "is_bill": {
            "type": "boolean",
            "description": "False if the image is not a purchase bill / invoice or is unreadable.",
        },
        "supplier_name": {"type": ["string", "null"], "description": "Seller / supplier business name."},
        "supplier_gstin": {"type": ["string", "null"], "description": "Seller's 15-character GSTIN, if printed."},
        "bill_number": {"type": ["string", "null"], "description": "Invoice / bill number exactly as printed."},
        "bill_date": {"type": ["string", "null"], "description": "Invoice date as YYYY-MM-DD."},
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Product name as printed, including strength/pack (e.g. 'Dolo 650 Tab 15s')."},
                    "batch": {"type": ["string", "null"]},
                    "expiry": {"type": ["string", "null"], "description": "Expiry month as YYYY-MM (e.g. '03/27' -> '2027-03')."},
                    "mrp": {"type": ["number", "null"], "description": "MRP per unit."},
                    "quantity": {"type": ["number", "null"], "description": "Billed (paid) quantity."},
                    "free_quantity": {"type": ["number", "null"], "description": "Free / scheme quantity, 0 if none."},
                    "unit": {"type": ["string", "null"], "description": "Pack or unit as printed (e.g. 'Strip', 'Box', 'Pcs', 'Kg')."},
                    "rate": {"type": ["number", "null"], "description": "Price per unit BEFORE GST, before discount."},
                    "discount_percent": {"type": ["number", "null"]},
                    "gst_percent": {"type": ["number", "null"], "description": "Total GST % for the line (CGST + SGST, or IGST)."},
                    "amount": {"type": ["number", "null"], "description": "Line amount as printed."},
                },
                "required": ["name"],
            },
        },
        "total_amount": {"type": ["number", "null"], "description": "Grand total of the bill."},
        "notes": {"type": ["string", "null"], "description": "Anything the shop should double-check (blurred lines, unclear numbers)."},
    },
    "required": ["is_bill", "items"],
}

PROMPT = (
    "This is a supplier's purchase bill (tax invoice) received by a small shop in India, "
    "often a pharmacy, grocery or hardware store. Read it and call the "
    f"{TOOL_NAME} tool with what is printed.\n"
    "Rules:\n"
    "- One entry per product line, in the order printed. Skip totals, tax summary and subtotal rows.\n"
    "- rate = price per unit before GST and before discount. If only a GST-inclusive rate is printed, "
    "remove the GST to get it.\n"
    "- gst_percent = total GST of the line (CGST% + SGST%, or IGST%).\n"
    "- quantity = billed quantity; free / scheme quantity goes in free_quantity.\n"
    "- Expiry like '03/27', 'MAR-27' or '3/2027' -> '2027-03'. Dates -> YYYY-MM-DD.\n"
    "- Copy names, batch and bill numbers exactly. Use null for anything not printed or unreadable; "
    "never invent values. Mention doubtful readings in notes.\n"
    "- If the image is not a bill, set is_bill to false and return no items."
)


class BillScanError(Exception):
    """A problem to show to the user (message is user-facing)."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def is_configured():
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())


def detect_type(data, declared=""):
    """Media type from the file's first bytes (do not trust the upload's label)."""

    if data.startswith(b"%PDF"):
        return PDF_TYPE
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return ""


def build_request(data, media_type, model):
    encoded = base64.standard_b64encode(data).decode("ascii")
    block_type = "document" if media_type == PDF_TYPE else "image"
    return {
        "model": model,
        "max_tokens": 8000,
        "tools": [{
            "name": TOOL_NAME,
            "description": "Record the contents of a purchase bill.",
            "input_schema": BILL_SCHEMA,
        }],
        "tool_choice": {"type": "tool", "name": TOOL_NAME},
        "messages": [{
            "role": "user",
            "content": [
                {"type": block_type, "source": {"type": "base64", "media_type": media_type, "data": encoded}},
                {"type": "text", "text": PROMPT},
            ],
        }],
    }


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return round(float(value), 4)
    text = re.sub(r"[^0-9.\-]", "", str(value))
    try:
        return round(float(text), 4) if text not in ("", ".", "-") else None
    except ValueError:
        return None


def _text(value, limit=200):
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text[:limit] or None


def _month(value):
    """'2027-03', '2027-03-31', '03/27', '3/2027' -> '2027-03' (else None)."""

    text = (value or "").strip() if isinstance(value, str) else ""
    m = re.fullmatch(r"(\d{4})-(\d{1,2})(?:-\d{1,2})?", text)
    if m:
        year, month = int(m.group(1)), int(m.group(2))
    else:
        m = re.fullmatch(r"(\d{1,2})\s*[/\-.]\s*(\d{2}|\d{4})", text)
        if not m:
            return None
        month, year = int(m.group(1)), int(m.group(2))
        if year < 100:
            year += 2000
    if not (1 <= month <= 12 and 2000 <= year <= 2100):
        return None
    return f"{year:04d}-{month:02d}"


def _date(value):
    text = (value or "").strip() if isinstance(value, str) else ""
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", text)
    if not m:
        return None
    year, month, day = (int(x) for x in m.groups())
    if not (2000 <= year <= 2100 and 1 <= month <= 12 and 1 <= day <= 31):
        return None
    return text


def clean_result(raw):
    """Keep only expected fields, in expected shapes."""

    if not isinstance(raw, dict):
        raise BillScanError(_("The AI reply could not be read. Please try again."), status=502)

    items = []
    for line in raw.get("items") or []:
        if not isinstance(line, dict):
            continue
        name = _text(line.get("name"))
        if not name:
            continue
        items.append({
            "name": name,
            "batch": _text(line.get("batch"), 100),
            "expiry": _month(line.get("expiry")),
            "mrp": _number(line.get("mrp")),
            "quantity": _number(line.get("quantity")),
            "free_quantity": _number(line.get("free_quantity")) or 0,
            "unit": _text(line.get("unit"), 30),
            "rate": _number(line.get("rate")),
            "discount_percent": _number(line.get("discount_percent")),
            "gst_percent": _number(line.get("gst_percent")),
            "amount": _number(line.get("amount")),
        })
        if len(items) >= 200:
            break

    return {
        "is_bill": bool(raw.get("is_bill", True)) and bool(items),
        "supplier_name": _text(raw.get("supplier_name")),
        "supplier_gstin": _text(raw.get("supplier_gstin"), 15),
        "bill_number": _text(raw.get("bill_number"), 100),
        "bill_date": _date(raw.get("bill_date")),
        "items": items,
        "total_amount": _number(raw.get("total_amount")),
        "notes": _text(raw.get("notes"), 500),
    }


def call_api(payload, api_key, timeout=90):
    request = urllib.request.Request(
        API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "x-api-key": api_key,
            "anthropic-version": API_VERSION,
            "content-type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:500]
        logger.warning("Bill scan API error %s: %s", exc.code, detail)
        if exc.code in (401, 403):
            raise BillScanError(_("AI bill reading is not set up correctly (API key rejected). Please tell the admin."), status=503)
        if exc.code == 429 or exc.code >= 500:
            raise BillScanError(_("The AI service is busy. Please try again in a minute."), status=503)
        raise BillScanError(_("The AI could not read this file. Try a clearer photo or a PDF."), status=502)
    except (urllib.error.URLError, TimeoutError) as exc:
        logger.warning("Bill scan connection problem: %s", exc)
        raise BillScanError(_("Could not reach the AI service. Please try again."), status=503)


def extract_from_reply(reply):
    for block in reply.get("content") or []:
        if block.get("type") == "tool_use" and block.get("name") == TOOL_NAME:
            return block.get("input")
    raise BillScanError(_("The AI reply could not be read. Please try again."), status=502)


def scan_bill(data):
    """Bill file bytes -> cleaned dict. Raises BillScanError."""

    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        raise BillScanError(_("AI bill reading is not set up yet. Ask the admin to add the AI key."), status=503)
    if not data:
        raise BillScanError(_("Please choose a photo or PDF of the bill."))
    if len(data) > MAX_BYTES:
        raise BillScanError(_("The file is too large (max 10 MB). Take a photo instead, or use a smaller PDF."))

    media_type = detect_type(data)
    if not media_type:
        raise BillScanError(_("Please upload a photo (JPG or PNG) or a PDF of the bill."))

    model = os.environ.get("BILL_SCAN_MODEL", "").strip() or DEFAULT_MODEL
    reply = call_api(build_request(data, media_type, model), api_key)
    return clean_result(extract_from_reply(reply))
