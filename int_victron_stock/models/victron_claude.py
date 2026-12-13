"""Ask Claude to read a Victron purchase document or packing list into JSON.

This file does not import Odoo. The purchase order sends the PDF and then
uses the same fields the built-in reader produces. The serial CSV is not sent
here: it contains private keys.
"""

import json
import re
from datetime import date, datetime

from .victron_receipt import VictronReceiptError, _aggregate_packing_lines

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
    "nbr is the line number printed on that line. "
    "name is the product description, without the country of origin or the customs code. "
    "planned_date is the date in that line's Planned for column, or an empty string when the line has none. "
    "Write every date as YYYY-MM-DD. Dates like 12/15/26 on a proforma are month/day/year. "
    "Include an order fee or order cost as the last line with sku ORDER, qty 1, and that fee as price and amount. "
    "printed_total is the total amount to be paid printed at the end of the document, including the order fee. "
    "It is not a page subtotal such as Transport, and not the customs value. "
    "Return every line on every page. "
    "Do not invent lines. Do not include bank details, tax, or the grand total as a product."
)

PACKING_INSTRUCTION = (
    "Read this Victron packing list. Return the order number and the shipment number "
    "from the reference (8829674/26098528 means order 8829674 and shipment 26098528), "
    "who it shipped with, and one line per part number. "
    "When a part number is printed on several rows, add the rows together into one line. "
    "qty is how many units shipped, not a weight. "
    "serials are the serial numbers printed on that product, or an empty list. "
    "A product with only a quantity, such as a cable, still gets its quantity and no serials. "
    "printed_total is the total quantity printed under the quantity column, or 0 when none is printed. "
    "Do not invent serials. Do not turn a pallet number, a weight, or the printed total into a product."
)

_LINE = {
    "type": "object",
    "additionalProperties": False,
    "required": ["nbr", "sku", "name", "qty", "price", "amount", "planned_date"],
    "properties": {
        "nbr": {"type": "integer"},
        "sku": {"type": "string"},
        "name": {"type": "string"},
        "qty": {"type": "number"},
        "price": {"type": "number"},
        "amount": {"type": "number"},
        "planned_date": {"type": "string"},
    },
}

ORDER_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "order_number", "invoice_number", "order_date", "payment_terms",
        "ship_terms", "your_order", "printed_total", "lines",
    ],
    "properties": {
        "order_number": {"type": "string"},
        "printed_total": {"type": "number"},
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
    "required": ["order_number", "shipment_number", "shipped_via", "printed_total", "lines"],
    "properties": {
        "order_number": {"type": "string"},
        "printed_total": {"type": "number"},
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
        if abs(round(qty * price, 2) - amount) > 0.011:
            raise VictronReadError("line %s does not add up" % sku)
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
            "planned": _date(item.get("planned_date")),
        })
        if len(lines) >= 500:
            break
    if not lines:
        raise VictronReadError("no lines")
    _check_line_numbers(lines)
    order_date = _date(data.get("order_date")) or date.today()
    for line in lines:
        line["date"] = line.pop("planned") or order_date
    order_number = _digits(data.get("order_number"))
    if not order_number:
        raise VictronReadError("no order number")
    total = round(sum(line["amount"] for line in lines), 2)
    printed = _number(data.get("printed_total"))
    if printed and abs(printed - total) > 0.005:
        raise VictronReadError("lines add up to %s, printed total is %s" % (total, printed))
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
    for item in data.get("lines") or []:
        if not isinstance(item, dict):
            continue
        sku = _sku(item.get("sku"))
        qty = _number(item.get("qty"))
        if not sku or qty is None or qty <= 0:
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
        if len(lines) >= 500:
            break
    if not lines:
        raise VictronReadError("no lines")
    try:
        lines = _aggregate_packing_lines(lines)
    except VictronReceiptError as exc:
        raise VictronReadError(str(exc)) from exc
    for line in lines:
        if len(line["serials"]) > line["qty"]:
            raise VictronReadError("%s has more serials than units" % line["sku"])
    units = sum(line["qty"] for line in lines)
    printed = _number(data.get("printed_total"))
    if printed and abs(printed - units) > 0.001:
        raise VictronReadError("units add up to %s, printed total is %s" % (units, printed))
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
        "total": float(units),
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


def _check_line_numbers(lines):
    """Product lines are numbered 1..n with none missing. The order fee goes last."""
    products = [line for line in lines if line["sku"] != "ORDER"]
    numbers = sorted(line["nbr"] for line in products)
    if any(number <= 0 for number in numbers):
        for index, line in enumerate(products, start=1):
            line["nbr"] = index
    elif numbers != list(range(1, len(products) + 1)):
        raise VictronReadError("a line number is missing")
    lines.sort(key=lambda line: (line["sku"] == "ORDER", line["nbr"]))
    last = max((line["nbr"] for line in products), default=0)
    for line in lines:
        if line["sku"] == "ORDER" and line["nbr"] <= last:
            last += 1
            line["nbr"] = last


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
        (r"(?<!\d)(\d{1,2}/\d{1,2}/\d{4})(?!\d)", "%m/%d/%Y"),
        (r"(?<!\d)(\d{1,2}/\d{1,2}/\d{2})(?!\d)", "%m/%d/%y"),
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
