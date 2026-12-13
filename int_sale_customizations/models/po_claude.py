"""Ask Claude Sonnet to read a dealer's purchase order into JSON.

This file does not import Odoo. The sale order model sends the file and then
matches the JSON against the catalog. Dealers send purchase orders in every
layout, as PDFs, photos, and spreadsheets, so the reader uses Sonnet.
"""

import json

MODEL = "claude-sonnet-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2026-10-21"
MAX_TOKENS = 16000
TIMEOUT = 180

IMAGE_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}

INSTRUCTION = (
    "Read this purchase order from one of our dealers. It can be in any layout: their own PO, a quote, "
    "an order form, a photo, or a spreadsheet. Return the buyer's PO number and one line per product they are ordering, "
    "on every page. "
    "sku is the supplier or manufacturer part number on that line. "
    "qty is how many they ordered, or null when no quantity is printed. "
    "description is the product name on that line. "
    "Skip shipping, freight, tax, discounts, totals, and notes. "
    "Do not turn a document number, a date, a voltage, or a price into a line. "
    "Do not invent products."
)

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["po_number", "lines"],
    "properties": {
        "po_number": {"type": "string"},
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["sku", "qty", "description"],
                "properties": {
                    "sku": {"type": "string"},
                    "description": {"type": "string"},
                    "qty": {"anyOf": [{"type": "number"}, {"type": "null"}]},
                },
            },
        },
    },
}


class PoReadError(Exception):
    """Claude did not return a purchase order. The caller uses another reader."""


def build_body(blocks):
    """A Messages API body. The file blocks come before the instruction."""
    content = list(blocks or [])
    content.append({"type": "text", "text": INSTRUCTION})
    return {
        "model": MODEL,
        "max_tokens": MAX_TOKENS,
        "messages": [{"role": "user", "content": content}],
        "output_config": {
            "effort": "medium",
            "format": {"type": "json_schema", "schema": SCHEMA},
        },
        "fallbacks": "default",
    }


def file_blocks(raw, filename):
    """A PDF or photo as one content block, or an empty list for anything else."""
    extension = _extension(filename)
    encoded = _b64(raw)
    if not encoded:
        return []
    if extension == ".pdf":
        return [{
            "type": "document",
            "source": {
                "type": "base64",
                "media_type": "application/pdf",
                "data": encoded,
            },
        }]
    media_type = IMAGE_TYPES.get(extension)
    if not media_type:
        return []
    return [{
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": media_type,
            "data": encoded,
        },
    }]


def text_blocks(text):
    """Spreadsheet cells as text. The model does not read an .xlsx file itself."""
    text = (text or "").strip()
    if not text:
        return []
    return [{"type": "text", "text": "Purchase order spreadsheet:\n%s" % text[:80000]}]


def parse_purchase_order(payload):
    """``{"po_number", "lines": [{"sku", "qty", "description"}]}`` from a message."""
    if not isinstance(payload, dict):
        raise PoReadError("empty")
    if payload.get("stop_reason") == "max_tokens":
        raise PoReadError("cut off")
    if payload.get("stop_reason") == "refusal":
        raise PoReadError("refused")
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
        raise PoReadError("not json") from exc
    if not isinstance(data, dict):
        raise PoReadError("not json")
    lines = []
    for item in data.get("lines") or []:
        if not isinstance(item, dict):
            continue
        sku = str(item.get("sku") or "").strip()[:80]
        description = str(item.get("description") or "").strip()[:240]
        if not sku and not description:
            continue
        lines.append({
            "sku": sku,
            "qty": _qty(item.get("qty")),
            "description": description,
        })
        if len(lines) >= 500:
            break
    return {
        "po_number": str(data.get("po_number") or "").strip()[:80],
        "lines": lines,
    }


def read_purchase_order(blocks, api_key, poster=None):
    """Send the blocks and return the purchase order JSON."""
    if not blocks or not api_key:
        raise PoReadError("missing")
    post = poster or _post
    payload = post(api_key, build_body(blocks))
    return parse_purchase_order(payload)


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
        raise PoReadError("unreachable") from exc
    if response.status_code >= 400:
        raise PoReadError("status %s" % response.status_code)
    try:
        return response.json()
    except ValueError as exc:
        raise PoReadError("not json") from exc


def _extension(filename):
    name = str(filename or "").lower().rsplit("/", 1)[-1]
    if "." not in name:
        return ""
    return "." + name.rsplit(".", 1)[-1]


def _b64(raw):
    if not raw:
        return ""
    import base64
    return base64.b64encode(raw).decode("ascii")


def _qty(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    text = str(value).strip()
    if not text:
        return None
    return text
