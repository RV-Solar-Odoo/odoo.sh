"""Read a Victron packing list and the serial file that comes with a shipment."""

import csv
import io
import re

PRODUCT_LINE = re.compile(r"^(?P<prefix>[A-Z]{2,4})\s*(?P<digits>\d{6,})\s+(?P<rest>.+)$")
PALLET_QTY = re.compile(
    r"^(?P<name>.*?)\s+Pallet:\s*(?P<pallet>\d+)\s+(?P<qty>\d+(?:\.\d+)?)\s+Each\b"
)
REF_NUMBER = re.compile(r"Ref\.\s*Number\s+(\d+)\s*/\s*(\d+)")
SHIPPED_VIA = re.compile(r"Shipped Via\s+([A-Za-z0-9][A-Za-z0-9 ._-]*?)(?:\s+Vendor\b|$)")
TOTAL_LINE = re.compile(r"^(\d+\.\d{2})(?:\s+\d+\.\d{2})+$")
FILE_REF = re.compile(r"(\d{5,})_(\d{5,})")


class VictronReceiptError(ValueError):
    """The packing list or serial file is not one we can put on a receipt."""


def _sku(prefix, digits):
    return f"{prefix}{digits}"


def parse_victron_packing_list(text):
    """Return the shipment header and one row per product on the packing list."""
    order_number = ""
    shipment_number = ""
    shipped_via = ""
    lines = []
    stated_total = None
    for raw in (text or "").splitlines():
        line = " ".join(raw.split())
        if not line:
            continue
        if not order_number:
            found = REF_NUMBER.search(line)
            if found:
                order_number = found.group(1)
                shipment_number = found.group(2)
        if not shipped_via:
            found = SHIPPED_VIA.search(line)
            if found:
                shipped_via = found.group(1).strip()
        product = PRODUCT_LINE.match(line)
        if product:
            pallet = PALLET_QTY.match(product.group("rest").strip())
            if not pallet:
                raise VictronReceiptError(
                    f"Could not read the quantity for {product.group('prefix')}{product.group('digits')}."
                )
            qty = float(pallet.group("qty"))
            if qty <= 0:
                continue
            lines.append({
                "sku": _sku(product.group("prefix"), product.group("digits")),
                "name": pallet.group("name").strip() or _sku(product.group("prefix"), product.group("digits")),
                "qty": qty,
                "pallet": pallet.group("pallet"),
            })
            continue
        total = TOTAL_LINE.match(line)
        if total and lines:
            stated_total = float(total.group(1))
    if not order_number:
        raise VictronReceiptError("This packing list has no Victron order number.")
    if not lines:
        raise VictronReceiptError("This packing list has no products.")
    parsed_total = sum(line["qty"] for line in lines)
    if stated_total is not None and abs(parsed_total - stated_total) > 0.001:
        raise VictronReceiptError(
            f"The packing list lines add up to {parsed_total:g} but the printed total is {stated_total:g}."
        )
    return {
        "order_number": order_number,
        "shipment_number": shipment_number,
        "shipped_via": shipped_via,
        "total": parsed_total,
        "lines": lines,
    }


def _clean_secret(value):
    """Victron prints ``encrypted`` when it is not sending the actual key."""
    value = (value or "").strip()
    if not value or value.lower() == "encrypted":
        return ""
    return value


def parse_victron_serials(text):
    """Return one row per serial number in Victron's serial CSV."""
    text = (text or "").lstrip("\ufeff").strip()
    if not text:
        raise VictronReceiptError("The serial file is empty.")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise VictronReceiptError("This serial file has no header row.")
    fields = {}
    for name in reader.fieldnames:
        if name and name.strip():
            fields[name.strip().lower()] = name

    def column(*options):
        for option in options:
            if option in fields:
                return fields[option]
        return None

    part_col = column("part number", "partnumber", "sku")
    serial_col = column("serial number", "serial", "serialnumber")
    if not part_col or not serial_col:
        raise VictronReceiptError("The serial file needs Part number and Serial number columns.")
    vrm_col = column("vrm portal id", "vrm")
    hmac_col = column("payg-hmac private key", "payg hmac private key")
    key_col = column("openpaygo private key")
    code_col = column("openpaygo starting code", "openpaygo start code")
    lines = []
    seen = set()
    for row in reader:
        sku = re.sub(r"\s+", "", (row.get(part_col) or "")).upper()
        serial = (row.get(serial_col) or "").strip()
        if not sku and not serial:
            continue
        if not sku or not serial:
            raise VictronReceiptError("A serial row is missing a part number or a serial number.")
        key = (sku, serial.upper())
        if key in seen:
            raise VictronReceiptError(f"Serial {serial} is listed twice for {sku}.")
        seen.add(key)
        lines.append({
            "sku": sku,
            "serial": serial,
            "vrm": (row.get(vrm_col) or "").strip() if vrm_col else "",
            "starting_code": _clean_secret(row.get(code_col) if code_col else ""),
            "payg_hmac": _clean_secret(row.get(hmac_col) if hmac_col else ""),
            "openpaygo_key": _clean_secret(row.get(key_col) if key_col else ""),
        })
    if not lines:
        raise VictronReceiptError("This serial file has no serial numbers.")
    by_sku = {}
    for line in lines:
        by_sku.setdefault(line["sku"], []).append(line)
    return {"lines": lines, "by_sku": by_sku}


def order_number_from_filename(filename):
    """``serials_8829674_26098528.csv`` carries the Victron order and shipment."""
    found = FILE_REF.search(filename or "")
    if not found:
        return "", ""
    return found.group(1), found.group(2)
