"""Read a Victron packing list and the serial file that comes with a shipment."""

import csv
import io
import re

PRODUCT_LINE = re.compile(r"^(?P<prefix>[A-Z]{2,4})\s*(?P<digits>\d{6,})\s+(?P<rest>.+)$")
SKU_ONLY = re.compile(r"^(?P<prefix>[A-Z]{2,4})\s*(?P<digits>\d{6,})$")
PALLET_QTY = re.compile(
    r"^(?P<name>.*?)\s+Pallet:\s*(?P<pallet>\d+)\s+(?P<qty>\d+(?:\.\d+)?)\s+Each\b"
)
# One row per unit: description, optional serial, quantity, Each, weight.
# Weight may be ".45" or "1.00".
SERIAL_QTY = re.compile(
    r"^(?P<body>.*\S)\s+(?P<qty>\d+(?:\.\d+)?)\s+Each\s+(?P<kg>\.?\d+(?:\.\d+)?)\s*$"
)
# "Ref. Number 8829673/26097879", or the same pair on its own line when the
# PDF reader splits the label from the value.
REF_NUMBER = re.compile(r"(?<!\d)(\d{5,})\s*/\s*(\d{5,})(?!\d)")
SHIPPED_VIA = re.compile(r"Shipped Via\s+([A-Za-z0-9][A-Za-z0-9 ._-]*?)(?:\s+Vendor\b|$)")
TOTAL_LINE = re.compile(r"^(\d+\.\d{2})(?:\s+\d+\.\d{2})+$")
# Qty and weight on their own line, as in "31 25.80". Not an order number
# such as "1153971 7", which some PDF readers split off the header.
COUNT_TOTAL = re.compile(r"^(\d{1,4}(?:\.\d+)?)\s+(\.?\d{1,4}(?:\.\d+)?)$")
FILE_REF = re.compile(r"(\d{5,})_(\d{5,})")


class VictronReceiptError(ValueError):
    """The packing list or serial file is not one we can put on a receipt."""


def _sku(prefix, digits):
    return f"{prefix}{digits}"


def _qty(value):
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return text or "0"


def _looks_like_serial(token):
    """Victron serials are a capital letter, then letters and digits, with no spaces."""
    return bool(re.fullmatch(r"[A-Z][A-Z0-9]{7,}", token or "") and re.search(r"\d", token))


def _read_product_rest(rest, sku):
    """A pallet line, or a line that prints the serial number beside the quantity."""
    pallet = PALLET_QTY.match(rest)
    if pallet:
        return {
            "name": pallet.group("name").strip() or sku,
            "qty": float(pallet.group("qty")),
            "pallet": pallet.group("pallet"),
            "serials": [],
        }
    serial_line = SERIAL_QTY.match(rest)
    if not serial_line:
        return None
    body = serial_line.group("body").strip()
    name, serials = body, []
    parts = body.rsplit(" ", 1)
    if len(parts) == 2 and _looks_like_serial(parts[1]):
        name = parts[0].strip()
        serials = [parts[1]]
    return {
        "name": name or sku,
        "qty": float(serial_line.group("qty")),
        "pallet": "",
        "serials": serials,
    }


def _aggregate_packing_lines(lines):
    """One row per part number. Repeated serial rows add up."""
    grouped = {}
    order = []
    seen = {}
    for line in lines:
        for serial in line["serials"]:
            previous = seen.get(serial.upper())
            if previous == line["sku"]:
                raise VictronReceiptError(f"Serial {serial} is listed twice for {line['sku']}.")
            if previous:
                raise VictronReceiptError(
                    f"Serial {serial} is listed for both {previous} and {line['sku']}."
                )
            seen[serial.upper()] = line["sku"]
        current = grouped.get(line["sku"])
        if current is None:
            grouped[line["sku"]] = {
                "sku": line["sku"],
                "name": line["name"],
                "qty": line["qty"],
                "pallet": line["pallet"],
                "serials": list(line["serials"]),
            }
            order.append(line["sku"])
            continue
        current["qty"] += line["qty"]
        current["serials"].extend(line["serials"])
        if not current["pallet"] and line["pallet"]:
            current["pallet"] = line["pallet"]
    return [grouped[sku] for sku in order]


def _serials_from_lines(lines):
    rows = []
    for line in lines:
        for serial in line.get("serials") or []:
            rows.append({
                "sku": line["sku"],
                "serial": serial,
                "vrm": "",
                "starting_code": "",
                "payg_hmac": "",
                "openpaygo_key": "",
            })
    by_sku = {}
    for row in rows:
        by_sku.setdefault(row["sku"], []).append(row)
    return {"lines": rows, "by_sku": by_sku}


def merge_victron_serials(first, second):
    """Combine a serial CSV with serials printed on the packing list.

    The same serial is kept once. A row that has the VRM id fills one that does not.
    """
    if not first or not first.get("lines"):
        return second
    if not second or not second.get("lines"):
        return first
    lines = [dict(row) for row in first["lines"]]
    index = {(row["sku"], row["serial"].upper()): row for row in lines}
    owners = {}
    for row in lines:
        owners.setdefault(row["serial"].upper(), row["sku"])
    for row in second["lines"]:
        key = (row["sku"], row["serial"].upper())
        owner = owners.get(row["serial"].upper())
        if owner and owner != row["sku"]:
            raise VictronReceiptError(
                f"Serial {row['serial']} is listed for both {owner} and {row['sku']}."
            )
        existing = index.get(key)
        if existing:
            for field in ("vrm", "starting_code", "payg_hmac", "openpaygo_key"):
                if not existing.get(field) and row.get(field):
                    existing[field] = row[field]
            continue
        copied = dict(row)
        lines.append(copied)
        index[key] = copied
        owners[row["serial"].upper()] = row["sku"]
    by_sku = {}
    for row in lines:
        by_sku.setdefault(row["sku"], []).append(row)
    return {"lines": lines, "by_sku": by_sku}


def parse_victron_packing_list(text):
    """Return the shipment header and one row per part number.

    Victron prints two packing lists. One has a pallet and a quantity, and the
    serials come in a separate file. The other prints a serial number on each row.
    """
    order_number = ""
    shipment_number = ""
    shipped_via = ""
    lines = []
    stated_total = None
    pending_sku = ""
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
        sku_only = SKU_ONLY.match(line)
        if sku_only:
            pending_sku = _sku(sku_only.group("prefix"), sku_only.group("digits"))
            continue
        if line.upper().startswith("SKU#"):
            continue
        product = PRODUCT_LINE.match(line)
        if product:
            sku = _sku(product.group("prefix"), product.group("digits"))
            parsed = _read_product_rest(product.group("rest").strip(), sku)
            if not parsed:
                raise VictronReceiptError(f"Could not read the quantity for {sku}.")
            if parsed["qty"] <= 0:
                pending_sku = ""
                continue
            parsed["sku"] = sku
            lines.append(parsed)
            pending_sku = ""
            continue
        if pending_sku:
            parsed = _read_product_rest(line, pending_sku)
            if parsed and parsed["qty"] > 0:
                parsed["sku"] = pending_sku
                lines.append(parsed)
                pending_sku = ""
                continue
        if not lines:
            continue
        total = TOTAL_LINE.match(line)
        if total:
            stated_total = float(total.group(1))
            continue
        count_total = COUNT_TOTAL.match(line)
        if count_total and stated_total is None:
            stated_total = float(count_total.group(1))
    if not order_number:
        raise VictronReceiptError("This packing list has no Victron order number.")
    if not lines:
        raise VictronReceiptError("This packing list has no products.")
    parsed_total = sum(line["qty"] for line in lines)
    if stated_total is not None and abs(parsed_total - stated_total) > 0.001:
        raise VictronReceiptError(
            f"The packing list lines add up to {_qty(parsed_total)} but the printed total is {_qty(stated_total)}."
        )
    combined = _aggregate_packing_lines(lines)
    return {
        "order_number": order_number,
        "shipment_number": shipment_number,
        "shipped_via": shipped_via,
        "total": parsed_total,
        "lines": combined,
        "serials": _serials_from_lines(combined),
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
