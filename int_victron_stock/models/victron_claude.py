"""Ask Claude to read a Victron purchase document or packing list into JSON.

This file does not import Odoo. The purchase order sends the PDF and then
uses the same fields the built-in reader produces. The serial CSV is not sent
here: it contains private keys.
"""

import json
import re
from datetime import date, datetime

MODEL = "claude-haiku-5-5"
API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2026-10-21"
MAX_TOKENS = 16000
TIMEOUT = 90

ORDER_INSTRUCTION = (
    "Read this Victron purchase document. It may be a proforma or a commercial invoice. "
    "Return Victron's order number, the invoice number when there is one, the document date, "
    "payment terms, delivery terms, the buyer's reference, and one line per product. "
    "sku is the article or part number. qty is the quantity. price is the unit price. "
    "amount is the line total. Use plain numbers: 1.960,00 means 1960 and a unit price of 13,000 means 13. "
    "name is the product description, without the country of origin or the customs code. "
    "Include an order fee or order cost as the last line with sku ORDER, qty 1, and that fee as price and amount. "
    "Do not invent lines. Do not include bank details, tax, or the grand total as a product."
)

PACKING_INSTRUCTION = (
    "Read this Victron packing list. Return the order number and the shipment number "
    "from the reference (8829674/26098528 means order 8829674 and shipment 26098528), "
    "who it shipped with, and one line per part number. "
    "qty is how many units shipped, not a weight. "
    "serials are the serial numbers printed on that product, or an empty list. "
    "A product with only a quantity, such as a cable, still gets its quantity and no serials. "
    "Do not invent serials. Do not turn a pallet number, a weight, or the printed total into a product."
)

_LINE = {
    "type": "object",
    "additionalProperties": False,
    "required": ["nbr", "sku", "name", "qty", "price", "amount"],
    "properties": {
        "nbr": {"type": "integer"},
        "sku": {"type": "string"},
        "name": {"type": "string"},
        "qty": {"type": "number"},
        "price": {"type": "number"},
        "amount": {"type": "number"},
    },
}

ORDER_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["order_number", "invoice_number", "order_date", "payment_terms", "ship_terms", "your_order", "lines"],
    "properties": {
        "order_number": {"type": "string"},
        "invoice_number": {"type": "string"},
        "order_date": {"type": "string"},
        "payment_terms": {"type": "string"},
        "ship_terms": {"type": "string"},
        "your_order": {"type": "string"},
        "lines": {"type": "array", "items": _LINE},
    },
}

PACKING_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["order_number", "shipment_number", "shipped_via", "lines"],
    "properties": {
        "order_number": {"type": "string"},
        "shipment_number": {"type": "string"},
        "shipped_via": {"type": "string"},
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["sku", "name", "qty", "pallet", "serials"],
                "properties": {
                    "sku": {"type": "string"},
                    "name": {"type": "string"},
                    "qty": {"type": "number"},
                    "pallet": {"type": "string"},
                    "serials": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
    },
}


class VictronReadError(Exception):
    """Claude did not return a document. The caller uses the built-in reader."""


def file_block(raw, filename):
    """The PDF as one document block."""
    name = str(filename or "").lower()
    if not raw or not (bytes(raw).startswith(b"%PDF") or name.endswith(".pdf")):
        return None
    if not bytes(raw).startswith(b"%PDF"):
        return None
    import base64
    return {
        "type": "document",
        "source": {
            "type": "base64",
            "media_type": "application/pdf",
            "data": base64.b64encode(raw).decode("ascii"),
        },
    }


def build_body(raw, filename, instruction, schema):
    block = file_block(raw, filename)
    if not block:
        raise VictronReadError("not a pdf")
    return {
        "model": MODEL,
        "max_tokens": MAX_TOKENS,
        "messages": [{"role": "user", "content": [block, {"type": "text", "text": instruction}]}],
        "output_config": {
            "effort": "medium",
            "format": {"type": "json_schema", "schema": schema},
        },
    }


def read_victron_order(raw, filename, api_key, poster=None):
    """The purchase document in the same shape as the built-in proforma reader."""
    payload = _send(raw, filename, api_key, ORDER_INSTRUCTION, ORDER_SCHEMA, poster)
    return order_from_payload(payload)


def read_victron_packing(raw, filename, api_key, poster=None):
    """The packing list in the same shape as the built-in packing reader."""
    payload = _send(raw, filename, api_key, PACKING_INSTRUCTION, PACKING_SCHEMA, poster)
    return packing_from_payload(payload)


def order_from_payload(payload):
    data = _json_object(payload)
    lines = []
    for item in data.get("lines") or []:
        if not isinstance(item, dict):
            continue
        sku = _sku(item.get("sku"))
        qty = _number(item.get("qty"))
        price = _number(item.get("price"))
        amount = _number(item.get("amount"))
        if not sku or qty is None:
            continue
        if price is None and amount is not None and qty:
            price = amount / qty
        if price is None:
            continue
        if amount is None:
            amount = round(qty * price, 2)
        name = str(item.get("name") or sku).strip()[:240]
        if sku == "ORDER" and name.lower() in {"order", "sku"}:
            name = "Ordercosts"
        lines.append({
            "nbr": int(item.get("nbr") or 0),
            "sku": sku,
            "name": name or sku,
            "qty": qty,
            "price": float(price),
            "amount": float(amount),
        })
        if len(lines) >= 500:
            break
    if not lines:
        raise VictronReadError("no lines")
    for index, line in enumerate(lines, start=1):
        if line["nbr"] <= 0:
            line["nbr"] = index
    order_date = _date(data.get("order_date")) or date.today()
    for line in lines:
        line["date"] = order_date
    order_number = _digits(data.get("order_number"))
    if not order_number:
        raise VictronReadError("no order number")
    total = round(sum(line["amount"] for line in lines), 2)
    document = "invoice" if str(data.get("invoice_number") or "").strip() else "proforma"
    return {
        "order_number": order_number,
        "order_date": order_date,
        "payment_terms": str(data.get("payment_terms") or "").strip()[:120],
        "ship_terms": str(data.get("ship_terms") or "").strip()[:40],
        "currency": "USD",
        "total": total,
        "lines": lines,
        "document": document,
        "invoice_number": _digits(data.get("invoice_number")),
        "your_order": str(data.get("your_order") or "").strip()[:80],
    }


def packing_from_payload(payload):
    data = _json_object(payload)
    lines = []
    seen = set()
    for item in data.get("lines") or []:
        if not isinstance(item, dict):
            continue
        sku = _sku(item.get("sku"))
        qty = _number(item.get("qty"))
        if not sku or qty is None or sku in seen:
            continue
        serials = []
        for serial in item.get("serials") or []:
            token = str(serial or "").strip().upper()
            if token and token not in serials and token not in {"ENCRYPTED"}:
                serials.append(token[:40])
        lines.append({
            "sku": sku,
            "name": str(item.get("name") or sku).strip()[:240] or sku,
            "qty": qty,
            "pallet": str(item.get("pallet") or "").strip()[:40],
            "serials": serials,
        })
        seen.add(sku)
        if len(lines) >= 500:
            break
    if not lines:
        raise VictronReadError("no lines")
    order_number = _digits(data.get("order_number"))
    if not order_number:
        raise VictronReadError("no order number")
    serial_rows = []
    by_sku = {}
    for line in lines:
        rows = []
        for serial in line["serials"]:
            row = {
                "sku": line["sku"],
                "serial": serial,
                "vrm": "",
                "starting_code": "",
                "payg_hmac": "",
                "openpaygo_key": "",
            }
            rows.append(row)
            serial_rows.append(row)
        by_sku[line["sku"]] = rows
    return {
        "order_number": order_number,
        "shipment_number": _digits(data.get("shipment_number")),
        "shipped_via": str(data.get("shipped_via") or "").strip()[:80],
        "total": float(sum(line["qty"] for line in lines)),
        "lines": lines,
        "serials": {"lines": serial_rows, "by_sku": by_sku},
    }


def _send(raw, filename, api_key, instruction, schema, poster):
    if not api_key:
        raise VictronReadError("missing")
    post = poster or _post
    return post(api_key, build_body(raw, filename, instruction, schema))


def _post(api_key, body):
    import requests
    try:
        response = requests.post(
            API_URL,
            headers={
                "x-api-key": api_key,
                "anthropic-version": API_VERSION,
                "content-type": "application/json",
            },
            json=body,
            timeout=TIMEOUT,
        )
    except requests.exceptions.RequestException as exc:
        raise VictronReadError("unreachable") from exc
    if response.status_code >= 400:
        raise VictronReadError("status %s" % response.status_code)
    try:
        return response.json()
    except ValueError as exc:
        raise VictronReadError("not json") from exc


def _json_object(payload):
    if not isinstance(payload, dict):
        raise VictronReadError("empty")
    if payload.get("stop_reason") == "max_tokens":
        raise VictronReadError("cut off")
    texts = []
    for block in payload.get("content") or []:
        if isinstance(block, dict) and block.get("type") == "text" and block.get("text"):
            texts.append(block["text"])
    raw = "".join(texts).strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.lower().startswith("json"):
            raw = raw[4:]
        raw = raw.strip()
    try:
        data = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise VictronReadError("not json") from exc
    if not isinstance(data, dict):
        raise VictronReadError("not json")
    return data


def _sku(value):
    text = re.sub(r"\s+", "", str(value or "").upper())
    text = re.sub(r"[^A-Z0-9]", "", text)
    return text[:40]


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
        if whole.isdigit() and fraction.isdigit() and len(fraction) in (2, 3):
            text = whole + "." + fraction
        else:
            text = text.replace(",", "")
    try:
        return float(text)
    except ValueError:
        return None


def _date(value):
    text = str(value or "").strip()
    if not text:
        return None
    for pattern, fmt in (
        (r"(\d{4}-\d{2}-\d{2})", "%Y-%m-%d"),
        (r"(\d{2}/\d{2}/\d{4})", "%m/%d/%Y"),
        (r"(\d{2}/\d{2}/\d{2})", "%m/%d/%y"),
    ):
        found = re.search(pattern, text)
        if not found:
            continue
        try:
            parsed = datetime.strptime(found.group(1), fmt).date()
        except ValueError:
            continue
        if fmt == "%m/%d/%y" and parsed.year < 100:
            parsed = parsed.replace(year=parsed.year + 2000)
        return parsed
    return None
