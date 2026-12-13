"""Claude reads Victron documents and returns them as JSON.

This file does not import Odoo. One request reads a proforma, order
confirmation, invoice, or packing list in any layout, as a PDF, a photo, or
spreadsheet text, and says which kind of document it is. The Python code only
maps that JSON onto the purchase order or receipt.

A serial number file carries private keys, so it is never sent whole. Claude
sees its first rows with long unbroken values blanked out and says which column holds
what; Python then reads every row with that column map.
"""

import base64
import hashlib
import json
import re
from collections import OrderedDict
from datetime import date, datetime

MODEL = "claude-sonnet-5-5"
API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2026-10-21"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_TOKENS = 32000
TIMEOUT = 240

IMAGE_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}
SHEET_TYPES = {".csv", ".xlsx"}

PURCHASE_TYPES = {"proforma", "order_confirmation", "invoice"}

SYSTEM = """You read documents that Victron Energy sends to RV Solar & Battery, a US dealer, and return what is in them as JSON. The documents come in many layouts: proforma invoices, order confirmations, commercial invoices, packing lists and packing slips, delivery notes, and lists of serial numbers, as PDFs, scans, photos, or spreadsheets. Read the document the way a careful purchasing clerk would, whatever its layout.

document_type:
- proforma: a proforma invoice or quotation for an order, sent before payment.
- order_confirmation: Victron confirming an order, with prices.
- invoice: a commercial or final invoice for goods.
- packing_list: a packing list, packing slip, or delivery note for a shipment.
- serial_list: a list of serial numbers by part number.
- other: anything that is not from Victron Energy, such as another company's bill or quote.

Fields:
- order_number: Victron's sales order number (the "Order Nbr", "Order nr", or the first number of a reference like 8829674/26098528). Digits only. Not the buyer's PO number, the customer number, or the invoice number.
- invoice_number: the invoice number, or "" when there is none.
- shipment_number: the shipment or packing list number (the second number of a reference like 8829674/26098528), or "".
- document_date: the order, invoice, or ship date of the document.
- your_order: the buyer's own PO number or reference, or "". Ignore placeholders such as "Your ref.".
- payment_terms, ship_terms (an Incoterm such as DDP), shipped_via (the carrier): as printed, or "".
- currency: the ISO code, such as USD.
- total: for a purchase document, the total amount to be paid, including any order fee; not a page subtotal such as "Transport", and not a customs value. For a packing list, the total number of units printed under the quantity column. null when none is printed.
- lines: one entry per product line, in the order printed, on every page. Product lines wrap onto two rows; read them as one line.
  - nbr: the printed line number, or null.
  - sku: the Victron part number (article number), such as ASS030530250, BPP900450130, or SCC110020160R. Remove spaces inside it. Not the customs tariff code, and not a warehouse SKU# printed under it.
  - name: the product description, without the country of origin, customs code, or pallet number.
  - qty: units ordered or shipped. On a packing list this is never a weight, volume, or pallet number.
  - unit_price and amount: the price each and the line total, or null when the document has no prices.
  - planned_date: the line's planned, expected, or ship date, or "" when the line has none.
  - pallet: the pallet number printed on the line, or "".
  - serials: the serial numbers printed for that product on this document, or []. When the same part number is printed on several rows, one per serial, return one line for it with the total quantity and all its serials.
- Write every date as YYYY-MM-DD. Victron's US documents print dates as month/day/year: 12/02/26 is 2026-12-02.
- Write plain numbers. European formatting such as 1.960,00 is 1960 and a price of 13,000 is 13.
- An order fee, order cost, or "Ordercosts" charge is its own line with sku ORDER, qty 1, and the fee as unit_price and amount.
- Leave out freight shown only as a subtotal, tax, bank details, totals, and notes.
- Copy part numbers and serial numbers exactly. Never guess or invent a line, a number, or a serial. When a value is not on the document, use "" or null."""

SERIAL_COLUMNS_SYSTEM = """You look at the first rows of a spreadsheet that Victron Energy sends with a shipment and say which column holds what. Columns are numbered from 0. Values longer than 20 characters without spaces have been replaced by a placeholder; they are private keys and you do not need them.

document_type: serial_list when the rows list serial numbers by part number; packing_list, proforma, order_confirmation, or invoice when the sheet is one of those documents instead; other for anything else.

header_row: the row number (from 0) that holds the column titles, or -1 when there is none.
For each field give the column number, or -1 when the sheet has no such column:
- sku: the Victron part number, such as BPP900451100.
- serial: the serial number, such as HQ2637ZQEPU.
- vrm: the VRM Portal ID.
- starting_code: the OpenPAYGO starting code.
- payg_hmac: the PAYG-HMAC private key.
- openpaygo_key: the OpenPAYGO private key.
order_number and shipment_number: Victron's order and shipment numbers when the sheet or its file name shows them, or ""."""

CLASSIFY_SYSTEM = """Say what kind of document this is. proforma: a Victron Energy proforma invoice or quotation. order_confirmation: a Victron Energy order confirmation. invoice: a Victron Energy commercial invoice. packing_list: a Victron Energy packing list, packing slip, or delivery note. serial_list: a Victron Energy list of serial numbers. other: anything else, including any document from a company other than Victron Energy."""

CLASSIFY_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["document_type"],
    "properties": {
        "document_type": {
            "type": "string",
            "enum": ["proforma", "order_confirmation", "invoice", "packing_list", "serial_list", "other"],
        },
    },
}

_NULLABLE_NUMBER = {"anyOf": [{"type": "number"}, {"type": "null"}]}

DOCUMENT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "document_type", "order_number", "invoice_number", "shipment_number",
        "document_date", "your_order", "payment_terms", "ship_terms",
        "shipped_via", "currency", "total", "lines",
    ],
    "properties": {
        "document_type": {
            "type": "string",
            "enum": ["proforma", "order_confirmation", "invoice", "packing_list", "serial_list", "other"],
        },
        "order_number": {"type": "string"},
        "invoice_number": {"type": "string"},
        "shipment_number": {"type": "string"},
        "document_date": {"type": "string"},
        "your_order": {"type": "string"},
        "payment_terms": {"type": "string"},
        "ship_terms": {"type": "string"},
        "shipped_via": {"type": "string"},
        "currency": {"type": "string"},
        "total": _NULLABLE_NUMBER,
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "nbr", "sku", "name", "qty", "unit_price", "amount",
                    "planned_date", "pallet", "serials",
                ],
                "properties": {
                    "nbr": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
                    "sku": {"type": "string"},
                    "name": {"type": "string"},
                    "qty": {"type": "number"},
                    "unit_price": _NULLABLE_NUMBER,
                    "amount": _NULLABLE_NUMBER,
                    "planned_date": {"type": "string"},
                    "pallet": {"type": "string"},
                    "serials": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
    },
}

_COLUMN = {"type": "integer"}
SERIAL_COLUMNS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "document_type", "header_row", "sku", "serial", "vrm", "starting_code",
        "payg_hmac", "openpaygo_key", "order_number", "shipment_number",
    ],
    "properties": {
        "document_type": {
            "type": "string",
            "enum": ["serial_list", "packing_list", "proforma", "order_confirmation", "invoice", "other"],
        },
        "header_row": _COLUMN,
        "sku": _COLUMN,
        "serial": _COLUMN,
        "vrm": _COLUMN,
        "starting_code": _COLUMN,
        "payg_hmac": _COLUMN,
        "openpaygo_key": _COLUMN,
        "order_number": {"type": "string"},
        "shipment_number": {"type": "string"},
    },
}

_CACHE = OrderedDict()
_CACHE_SIZE = 32


class VictronReadError(Exception):
    """Claude did not return a document. The caller uses the built-in reader."""


# ---------------------------------------------------------------------------
# Requests


def content_blocks(raw, filename, sheet_text=""):
    """The document as content blocks: a PDF, a photo, or spreadsheet text."""
    raw = bytes(raw or b"")
    extension = _extension(filename)
    if raw.startswith(b"%PDF"):
        return [{"type": "document", "source": {
            "type": "base64", "media_type": "application/pdf",
            "data": base64.b64encode(raw).decode("ascii"),
        }}]
    media_type = _image_type(raw) or IMAGE_TYPES.get(extension)
    if media_type and raw:
        return [{"type": "image", "source": {
            "type": "base64", "media_type": media_type,
            "data": base64.b64encode(raw).decode("ascii"),
        }}]
    if sheet_text:
        return [{"type": "text", "text": "Spreadsheet %s:\n%s" % (filename or "", sheet_text)}]
    return []


def build_body(blocks, system, schema, instruction, effort="medium", max_tokens=MAX_TOKENS):
    return {
        "model": MODEL,
        "max_tokens": max_tokens,
        "system": system,
        "messages": [{"role": "user", "content": list(blocks) + [{"type": "text", "text": instruction}]}],
        "output_config": {
            "effort": effort,
            "format": {"type": "json_schema", "schema": schema},
        },
        "fallbacks": "default",
    }


def classify_victron_document(raw, filename, api_key, poster=None):
    """The document type only: a short request for a file the keyword check did not recognise."""
    if not api_key:
        raise VictronReadError("missing")
    blocks = content_blocks(raw, filename)
    if not blocks:
        raise VictronReadError("not a document Claude can read")
    payload = (poster or _post)(api_key, build_body(
        blocks, CLASSIFY_SYSTEM, CLASSIFY_SCHEMA, "What kind of document is this?",
        effort="low", max_tokens=4000,
    ))
    return _json_object(payload)


def read_victron_document(raw, filename, api_key, sheet_text="", poster=None):
    """The document's JSON, as ``DOCUMENT_SCHEMA`` describes it.

    The same file is read once per server process: classifying an upload and
    then previewing it does not send it twice.
    """
    if not api_key:
        raise VictronReadError("missing")
    blocks = content_blocks(raw, filename, sheet_text)
    if not blocks:
        raise VictronReadError("not a document Claude can read")
    digest = hashlib.sha256(bytes(raw or b"") + sheet_text.encode("utf-8")).hexdigest()
    if poster is None and digest in _CACHE:
        _CACHE.move_to_end(digest)
        return _CACHE[digest]
    instruction = "Read this document%s." % (" (%s)" % filename if filename else "")
    payload = (poster or _post)(api_key, build_body(blocks, SYSTEM, DOCUMENT_SCHEMA, instruction))
    document = _json_object(payload)
    if poster is None:
        _CACHE[digest] = document
        while len(_CACHE) > _CACHE_SIZE:
            _CACHE.popitem(last=False)
    return document


def read_serial_columns(rows, filename, api_key, poster=None):
    """Which column holds what in a serial spreadsheet. Long values never leave Odoo."""
    if not api_key:
        raise VictronReadError("missing")
    preview = "\n".join(
        "row %s: %s" % (index, json.dumps([_mask(cell) for cell in row]))
        for index, row in enumerate(rows[:8])
    )
    if not preview:
        raise VictronReadError("empty")
    blocks = [{"type": "text", "text": "File name: %s\n%s" % (filename or "", preview)}]
    payload = (poster or _post)(
        api_key,
        build_body(blocks, SERIAL_COLUMNS_SYSTEM, SERIAL_COLUMNS_SCHEMA, "Which column holds what?",
                   effort="low", max_tokens=4000),
    )
    return _json_object(payload)


# ---------------------------------------------------------------------------
# JSON to the shapes the purchase order and receipt use


def document_kind(document):
    """``proforma``, ``packing``, ``serials``, or None, as the upload routing names them."""
    kind = (document or {}).get("document_type")
    if kind in PURCHASE_TYPES:
        return "proforma"
    if kind == "packing_list":
        return "packing"
    if kind == "serial_list":
        return "serials"
    return None


def order_from_document(document):
    """A purchase document in the shape of the built-in proforma reader."""
    order_number = _digits(document.get("order_number"))
    if not order_number:
        raise VictronReadError("no order number")
    order_date = _date(document.get("document_date"))
    lines = []
    for index, item in enumerate(document.get("lines") or [], start=1):
        if not isinstance(item, dict):
            continue
        sku = _sku(item.get("sku"))
        qty = _number(item.get("qty"))
        if not sku or not qty:
            continue
        price = _number(item.get("unit_price"))
        amount = _number(item.get("amount"))
        if price is None and amount is not None:
            price = amount / qty
        if price is None:
            price = 0.0
        if amount is None:
            amount = round(qty * price, 2)
        lines.append({
            "nbr": item.get("nbr") if isinstance(item.get("nbr"), int) and item.get("nbr") > 0 else index,
            "sku": sku,
            "name": str(item.get("name") or "").strip()[:240] or ("Ordercosts" if sku == "ORDER" else sku),
            "qty": qty,
            "price": float(price),
            "amount": float(amount),
            "date": _date(item.get("planned_date")) or order_date or date.today(),
        })
    if not lines:
        raise VictronReadError("no lines")
    total = _number(document.get("total"))
    return {
        "order_number": order_number,
        "order_date": order_date or date.today(),
        "payment_terms": str(document.get("payment_terms") or "").strip()[:120],
        "ship_terms": str(document.get("ship_terms") or "").strip()[:40],
        "currency": (str(document.get("currency") or "").strip().upper() or "USD")[:3],
        "total": total if total is not None else round(sum(line["amount"] for line in lines), 2),
        "lines": lines,
        "document": "invoice" if document.get("document_type") == "invoice" else "proforma",
        "invoice_number": _digits(document.get("invoice_number")),
        "your_order": str(document.get("your_order") or "").strip()[:80],
    }


def packing_from_document(document):
    """A packing list in the shape of the built-in packing reader."""
    order_number = _digits(document.get("order_number"))
    if not order_number:
        raise VictronReadError("no order number")
    grouped = OrderedDict()
    seen_serials = set()
    for item in document.get("lines") or []:
        if not isinstance(item, dict):
            continue
        sku = _sku(item.get("sku"))
        qty = _number(item.get("qty"))
        if not sku or not qty:
            continue
        line = grouped.get(sku)
        if line is None:
            line = grouped[sku] = {
                "sku": sku,
                "name": str(item.get("name") or "").strip()[:240] or sku,
                "qty": 0.0,
                "pallet": str(item.get("pallet") or "").strip()[:40],
                "serials": [],
            }
        line["qty"] += qty
        if not line["pallet"]:
            line["pallet"] = str(item.get("pallet") or "").strip()[:40]
        for serial in item.get("serials") or []:
            token = str(serial or "").strip().upper()[:40]
            if token and token != "ENCRYPTED" and token not in seen_serials:
                seen_serials.add(token)
                line["serials"].append(token)
    lines = list(grouped.values())
    if not lines:
        raise VictronReadError("no lines")
    rows = []
    by_sku = {}
    for line in lines:
        by_sku[line["sku"]] = []
        for serial in line["serials"]:
            row = {"sku": line["sku"], "serial": serial, "vrm": "", "starting_code": "",
                   "payg_hmac": "", "openpaygo_key": ""}
            by_sku[line["sku"]].append(row)
            rows.append(row)
    return {
        "order_number": order_number,
        "shipment_number": _digits(document.get("shipment_number")),
        "shipped_via": str(document.get("shipped_via") or "").strip()[:80],
        "total": float(sum(line["qty"] for line in lines)),
        "lines": lines,
        "serials": {"lines": rows, "by_sku": by_sku},
    }


def serials_from_columns(rows, columns):
    """Every row of a serial spreadsheet, read with Claude's column map."""
    def cell(row, name):
        index = columns.get(name)
        if not isinstance(index, int) or index < 0 or index >= len(row):
            return ""
        return str(row[index] if row[index] is not None else "").strip()

    if not isinstance(columns.get("serial"), int) or columns["serial"] < 0:
        raise VictronReadError("no serial column")
    if not isinstance(columns.get("sku"), int) or columns["sku"] < 0:
        raise VictronReadError("no part number column")
    start = columns.get("header_row", -1)
    start = start + 1 if isinstance(start, int) and start >= 0 else 0
    lines = []
    by_sku = {}
    seen = set()
    for row in rows[start:]:
        sku = _sku(cell(row, "sku"))
        serial = cell(row, "serial").upper()[:40]
        if not sku or not serial or serial in seen:
            continue
        seen.add(serial)
        item = {
            "sku": sku,
            "serial": serial,
            "vrm": cell(row, "vrm")[:40],
            "starting_code": _secret(cell(row, "starting_code")),
            "payg_hmac": _secret(cell(row, "payg_hmac")),
            "openpaygo_key": _secret(cell(row, "openpaygo_key")),
        }
        lines.append(item)
        by_sku.setdefault(sku, []).append(item)
    if not lines:
        raise VictronReadError("no serials")
    return {"lines": lines, "by_sku": by_sku}


# ---------------------------------------------------------------------------
# Helpers


def _post(api_key, body):
    import requests
    try:
        response = requests.post(
            API_URL,
            headers={
                "x-api-key": api_key,
                "anthropic-version": API_VERSION,
                "anthropic-beta": FALLBACK_BETA,
                "content-type": "application/json",
            },
            json=body,
            timeout=TIMEOUT,
        )
    except requests.exceptions.RequestException as exc:
        raise VictronReadError("unreachable") from exc
    if response.status_code >= 400:
        raise VictronReadError("status %s: %s" % (response.status_code, response.text[:300]))
    try:
        return response.json()
    except ValueError as exc:
        raise VictronReadError("not json") from exc


def _json_object(payload):
    if not isinstance(payload, dict):
        raise VictronReadError("empty")
    stop = payload.get("stop_reason")
    if stop == "max_tokens":
        raise VictronReadError("cut off")
    if stop == "refusal":
        raise VictronReadError("refused")
    raw = "".join(
        block["text"] for block in payload.get("content") or []
        if isinstance(block, dict) and block.get("type") == "text" and block.get("text")
    ).strip()
    try:
        data = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise VictronReadError("not json") from exc
    if not isinstance(data, dict):
        raise VictronReadError("not json")
    return data


def _extension(filename):
    name = str(filename or "").lower().rsplit("/", 1)[-1]
    return "." + name.rsplit(".", 1)[-1] if "." in name else ""


def _image_type(raw):
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw.startswith(b"\x89PNG"):
        return "image/png"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    if raw.startswith(b"GIF8"):
        return "image/gif"
    return None


def is_image(raw, filename=""):
    return bool(_image_type(bytes(raw or b"")) or IMAGE_TYPES.get(_extension(filename)))


def mimetype_for(raw, filename=""):
    raw = bytes(raw or b"")
    if raw.startswith(b"%PDF"):
        return "application/pdf"
    return _image_type(raw) or IMAGE_TYPES.get(_extension(filename)) or "application/octet-stream"


def _mask(value):
    """A long unbroken value, such as a private key, is replaced. Column titles have spaces and stay."""
    text = "" if value is None else str(value).strip()
    return "<%s-character value>" % len(text) if len(text) > 20 and not re.search(r"\s", text) else text


def _secret(value):
    value = (value or "").strip()
    return "" if not value or value.lower() == "encrypted" else value


def _sku(value):
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())[:40]


def _digits(value):
    found = re.findall(r"(?<!\d)(\d{5,})(?!\d)", str(value or ""))
    return found[0] if found else ""


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(" ", "")
    if not text:
        return None
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif text.count(",") == 1:
        whole, fraction = text.split(",")
        text = whole + "." + fraction if whole.isdigit() and fraction.isdigit() and len(fraction) in (2, 3) else text.replace(",", "")
    try:
        return float(text)
    except ValueError:
        return None


def _date(value):
    text = str(value or "").strip()
    if not text:
        return None
    for pattern, fmt in (
        (r"(\d{4}-\d{1,2}-\d{1,2})", "%Y-%m-%d"),
        (r"(?<!\d)(\d{1,2}/\d{1,2}/\d{4})(?!\d)", "%m/%d/%Y"),
        (r"(?<!\d)(\d{1,2}/\d{1,2}/\d{2})(?!\d)", "%m/%d/%y"),
    ):
        found = re.search(pattern, text)
        if not found:
            continue
        try:
            return datetime.strptime(found.group(1), fmt).date()
        except ValueError:
            continue
    return None
