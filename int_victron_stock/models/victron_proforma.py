"""Read a Victron proforma invoice into order lines.

Victron's PDF is a proforma, not a spreadsheet. Each product row is a line
number, a quantity, a part number, a description, a unit price, a planned
date, and an amount. Descriptions wrap onto the next line. Page headers,
the bank block, and the running Transport figure are not products.
"""

import io
import re
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

LINE_START = re.compile(
    r"^(?P<nbr>\d+)\s+(?P<qty>\d+\.\d+)\s+(?P<sku>[A-Z][A-Z0-9]{2,})\b\s*(?P<rest>.*)$"
)
PRICE_TAIL = re.compile(
    r"(?P<price>\d+\.\d{3})\s+(?P<planned>\d{2}/\d{2}/\d{2})\s+(?P<amount>[\d,]+\.\d{2})\s+USD\s*$"
)
# Victron prints "Order Nbr. : 8829674". A text extractor sometimes drops the colon.
ORDER_NUMBER = re.compile(r"Order Nbr\.\s*:?\s*(\d+)")
ORDER_DATE = re.compile(r"Order Date\s*:?\s*(\d{2}/\d{2}/\d{2})")
PAYMENT_TERMS = re.compile(r"Payment Terms\s*:?\s*(.+)$")
SHIP_TERMS = re.compile(r"Ship Terms\s*:?\s*([A-Za-z0-9]+)")
AMOUNT = re.compile(r"[\d,]+\.\d{2}")
BARE_AMOUNT = re.compile(r"^[\d,]+\.\d{2}$")

# Repeated on every page, and the bank block under the grid. None of these
# are product descriptions, including when a wrapped description crosses a page.
HEADER_PREFIXES = (
    "proforma",
    "invoice address",
    "delivery address",
    "payment terms",
    "customer nbr",
    "order nbr",
    "order date",
    "po nbr",
    "your vat",
    "our vat",
    "your ref",
    "price planned",
    "nbr.",
    "nbr ",
    "bank:",
    "account number",
    "aba",
    "swift:",
    "for the benefit",
    "pagnr",
    "rv solar",
    "united states",
    "phone:",
    "fax:",
    "www.",
    "victron energy",
    "hurricane",
    "thomaston",
    "335 s",
    "c/o ",
    "t +",
    "-- ",
    "total for goods",
    "total amount",
)


class VictronProformaError(ValueError):
    """The PDF is not a Victron proforma we can turn into a purchase order."""


def _money(value):
    return Decimal(str(value).replace(",", "")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _us_date(value):
    month, day, year = (int(part) for part in value.split("/"))
    if year < 100:
        year += 2000
    return date(year, month, day)


def _is_noise(line):
    lowered = line.lower()
    if lowered in {"transport", "usd", ":"}:
        return True
    if set(line) <= set("=-_ "):
        return True
    if lowered.startswith("each for"):
        return True
    if BARE_AMOUNT.match(line):
        return True
    if re.fullmatch(r"(?:[\d,]+\.\d{2}|USD|\s)+", line, re.IGNORECASE):
        return True
    return lowered.startswith(HEADER_PREFIXES)


def _line_amount(qty, price):
    return (Decimal(str(qty)) * Decimal(str(price))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


# Commercial invoice (invoice 26097879): "5 ASS030530250 … 65,00 13,000 65,00 1 USD".
# Thousands are dots and the decimal mark is a comma. Price each has 3 decimals.
EU_AMOUNT = re.compile(r"(?<!\d)(?:\d{1,3}(?:\.\d{3})+|\d+),\d{2}(?!\d)")
# Some PDF readers glue the quantity to the part number: "5ASS030530250".
COMMERCIAL_LINE = re.compile(
    r"^(?P<qty>\d+)\s*(?P<sku>[A-Z][A-Z0-9]{2,})\s+(?P<body>.*?)\s+"
    r"(?P<amount>\d{1,3}(?:\.\d{3})*,\d{2}|\d+,\d{2})\s+"
    r"(?P<price>\d{1,3}(?:\.\d{3})*,\d{3}|\d+,\d{3})\s+"
    r"(?P<customs>\d{1,3}(?:\.\d{3})*,\d{2}|\d+,\d{2})\s+"
    r"(?P<nbr>\d+)\s+USD$"
)
COMMERCIAL_START = re.compile(r"^\d+\s*[A-Z][A-Z0-9]{2,}\b")
HS_CODE = re.compile(r"\d{4}(?:\.\d{2})+(?:-\d+)?$")
ORIGIN = (
    "china", "india", "malaysia", "netherlands", "the netherlands", "vietnam",
    "hungary", "romania", "taiwan", "poland", "thailand", "indonesia", "turkey",
    "usa", "united states", "czech republic", "czechia", "south africa",
    "hong kong", "germany", "italy", "france", "spain", "mexico", "canada",
)
INCOTERMS = ("DDP", "DAP", "EXW", "FCA", "FOB", "CIF", "CPT", "CIP")


def _eu_decimal(value):
    return Decimal(str(value).replace(".", "").replace(",", "."))


def _commercial_description(body):
    text = " ".join(body.split())
    found = HS_CODE.search(text)
    if found and found.start() > 0:
        text = text[:found.start()].strip()
    lowered = text.lower()
    for country in sorted(ORIGIN, key=len, reverse=True):
        if lowered.endswith(country):
            text = text[: -len(country)].strip(" ,")
            break
    return text


def _commercial_item(match, planned):
    qty = float(match.group("qty"))
    price = _eu_decimal(match.group("price"))
    amount = _eu_decimal(match.group("amount"))
    customs = _eu_decimal(match.group("customs"))
    expected = _line_amount(qty, price)
    if expected not in (amount, customs):
        raise VictronProformaError(
            f"Line {match.group('nbr')} ({match.group('sku')}) does not add up: "
            f"{qty} × {price} is not {amount}."
        )
    return {
        "nbr": int(match.group("nbr")),
        "qty": qty,
        "sku": match.group("sku"),
        "name": _commercial_description(match.group("body")) or match.group("sku"),
        "price": float(price),
        "date": planned,
        "amount": float(expected),
    }


def _is_commercial_invoice(text):
    lowered = (text or "").lower()
    if "order nbr" in lowered:
        return False
    return "articlenumber" in lowered or "article number" in lowered


def _parse_commercial_invoice(text):
    """A Victron commercial invoice, returned in the same shape as a proforma."""
    order_number = ""
    # Keep the value on the same line. A plain-text extract puts the label and
    # the number on different lines, and the number is also in "Order 8829673".
    labeled = re.search(r"Order[ \t]+nr\.?[ \t]*:?[ \t]*(\d{5,})", text, re.IGNORECASE)
    bare = re.search(r"(?<![\w])Order[ \t]+(\d{5,})\b", text)
    pair = re.search(r"(?<!\d)(\d{5,})\s*[-/]\s*(\d{5,})(?!\d)", text)
    found_orders = []
    for found in (labeled, bare):
        if found:
            found_orders.append(found.group(1))
    if pair:
        found_orders.append(pair.group(1))
    found_orders = list(dict.fromkeys(found_orders))
    if len(set(found_orders)) > 1:
        raise VictronProformaError(
            "This invoice has more than one Victron order number (%s)."
            % ", ".join(found_orders)
        )
    if found_orders:
        order_number = found_orders[0]
    invoice_number = ""
    invoice = re.search(r"Invoice[ \t]*nr\.?[ \t]*:?[ \t]*(\d{5,})", text, re.IGNORECASE)
    if not invoice:
        invoice = re.search(r"Invoice(\d{5,})", text, re.IGNORECASE)
    if invoice:
        invoice_number = invoice.group(1)
    elif pair:
        invoice_number = pair.group(2)
    order_date = None
    dated = re.search(r"Invoice date[ \t]*:?[ \t]*(20\d{2}-\d{2}-\d{2})", text, re.IGNORECASE)
    if not dated:
        # "2026-12-08122829" is the date glued to the customer number.
        dated = re.search(r"(20\d{2}-\d{2}-\d{2})", text)
    if dated:
        year, month, day = (int(part) for part in dated.group(1).split("-"))
        order_date = date(year, month, day)
    payment = re.search(r"\d+\s*%\s*Prepayment", text, re.IGNORECASE)
    payment_terms = payment.group(0) if payment else ""
    payment_terms = re.sub(r"\s+", " ", payment_terms).strip()
    ship = re.search(r"Del\.?[ \t]*conditions[ \t]*:?[ \t]*([A-Z]{2,5})\b", text, re.IGNORECASE)
    ship_terms = ship.group(1).upper() if ship else ""
    if not ship_terms:
        for term in INCOTERMS:
            if re.search(rf"(?m)^(?:.*:\s*)?{term}$", text):
                ship_terms = term
                break
    your_order = ""
    yours = re.search(
        r"Your order nr\s*\.?[ \t]*:?[ \t]*([A-Za-z0-9][A-Za-z0-9._-]*)",
        text,
        re.IGNORECASE,
    )
    if yours:
        your_order = yours.group(1)
    planned = order_date or date.today()
    lines = []
    pending = ""
    for raw in (text or "").splitlines():
        line = " ".join(raw.split())
        if not line:
            continue
        candidate = f"{pending} {line}".strip() if pending else line
        match = COMMERCIAL_LINE.match(candidate)
        if match:
            lines.append(_commercial_item(match, planned))
            pending = ""
            continue
        if pending or COMMERCIAL_START.match(line):
            pending = candidate
            if pending.endswith("USD"):
                raise VictronProformaError(
                    f"Could not read a product line ({pending[:80]})."
                )
            continue
    if pending:
        raise VictronProformaError("A product line is missing its price. The PDF may be cut off.")
    if not order_number:
        raise VictronProformaError("This PDF has no Victron order number.")
    if not lines:
        raise VictronProformaError("This PDF has no product lines.")
    numbers = [line["nbr"] for line in lines]
    if sorted(numbers) != list(range(1, len(lines) + 1)):
        raise VictronProformaError("A line number is missing, so this invoice was not read in full.")
    lines.sort(key=lambda line: line["nbr"])
    goods = sum((_money(line["amount"]) for line in lines), Decimal("0.00"))
    printed = {_eu_decimal(amount).quantize(Decimal("0.01")) for amount in EU_AMOUNT.findall(text or "")}
    if goods not in printed:
        raise VictronProformaError(
            f"The lines add up to {goods} but that total is not on the invoice."
        )
    charge = re.search(
        r"Ordercosts\s+(\d{1,3}(?:\.\d{3})*,\d{2}|\d+,\d{2})",
        text or "",
        re.IGNORECASE,
    )
    if charge:
        fee = _eu_decimal(charge.group(1)).quantize(Decimal("0.01"))
        payable = (goods + fee).quantize(Decimal("0.01"))
        if payable not in printed:
            raise VictronProformaError(
                f"The lines plus the order fee add up to {payable} but that total is not on the invoice."
            )
        lines.append({
            "nbr": len(lines) + 1,
            "qty": 1.0,
            "sku": "ORDER",
            "name": "Ordercosts",
            "price": float(fee),
            "date": planned,
            "amount": float(fee),
        })
        goods = payable
    return {
        "order_number": order_number,
        "order_date": order_date,
        "payment_terms": payment_terms,
        "ship_terms": ship_terms,
        "currency": "USD",
        "total": float(goods),
        "lines": lines,
        "document": "invoice",
        "invoice_number": invoice_number,
        "your_order": your_order,
    }


def parse_victron_proforma(text):
    """Return the order header and one dict per product row.

    A commercial invoice (article numbers and European amounts) is read here
    too, in the same shape. Raises VictronProformaError when the rows do not
    add up to the printed total, so a scrambled PDF is not turned into a PO.
    """
    if _is_commercial_invoice(text):
        return _parse_commercial_invoice(text)
    order_number = ""
    order_date = None
    payment_terms = ""
    ship_terms = ""
    stated_total = None
    lines = []
    pending = None
    # A wrapped description is the line after its price, until the next product.
    expect_wrap = False
    expect_total = False

    def finish(item, tail, extra=""):
        description = " ".join(part for part in item["description"] if part).strip()
        if extra:
            description = f"{description} {extra}".strip()
        qty = item["qty"]
        price = Decimal(tail.group("price"))
        amount = _money(tail.group("amount"))
        if _line_amount(qty, price) != amount:
            raise VictronProformaError(
                f"Line {item['nbr']} ({item['sku']}) does not add up: "
                f"{qty} × {price} is not {amount}."
            )
        lines.append({
            "nbr": item["nbr"],
            "qty": qty,
            "sku": item["sku"],
            "name": description or item["sku"],
            "price": float(price),
            "date": _us_date(tail.group("planned")),
            "amount": float(amount),
        })

    for raw in (text or "").splitlines():
        line = " ".join(raw.split())
        if not line:
            continue
        if not order_number:
            found = ORDER_NUMBER.search(line)
            if found:
                order_number = found.group(1)
        if order_date is None:
            found = ORDER_DATE.search(line)
            if found:
                order_date = _us_date(found.group(1))
        if not payment_terms:
            found = PAYMENT_TERMS.search(line)
            if found:
                payment_terms = found.group(1).strip(" :")
        if not ship_terms:
            found = SHIP_TERMS.search(line)
            if found:
                ship_terms = found.group(1).strip()
        if stated_total is None and "TOTAL AMOUNT" in line.upper():
            amounts = AMOUNT.findall(line.split("TOTAL AMOUNT", 1)[-1])
            if amounts:
                stated_total = _money(amounts[-1])
            else:
                expect_total = True
            expect_wrap = False
            continue
        if expect_total and stated_total is None:
            amounts = AMOUNT.findall(line)
            if amounts:
                stated_total = _money(amounts[-1])
                expect_total = False
                expect_wrap = False
                continue

        if pending:
            tail = PRICE_TAIL.search(line)
            if tail:
                extra = line[:tail.start()].strip()
                finish(pending, tail, extra)
                pending = None
                expect_wrap = True
                continue
            if not _is_noise(line):
                pending["description"].append(line)
            continue

        start = LINE_START.match(line)
        if not start:
            # The price is on the product row. The rest of a wrapped description
            # follows it, until the next product or the page footer.
            if expect_wrap and lines and not _is_noise(line):
                lines[-1]["name"] = f"{lines[-1]['name']} {line}".strip()
            else:
                expect_wrap = False
            continue
        rest = start.group("rest").strip()
        item = {
            "nbr": int(start.group("nbr")),
            "qty": float(start.group("qty")),
            "sku": start.group("sku"),
            "description": [],
        }
        tail = PRICE_TAIL.search(rest) if rest else None
        if tail:
            item["description"].append(rest[:tail.start()].strip())
            finish(item, tail)
            expect_wrap = True
        else:
            if rest:
                item["description"].append(rest)
            pending = item
            expect_wrap = False

    if pending:
        raise VictronProformaError(
            f"Line {pending['nbr']} ({pending['sku']}) has no price. The PDF may be missing a page."
        )
    if not order_number:
        raise VictronProformaError("This PDF has no Victron order number.")
    if not lines:
        raise VictronProformaError("This PDF has no product lines.")
    parsed_total = sum(_money(line["amount"]) for line in lines)
    if stated_total is not None and parsed_total != stated_total:
        raise VictronProformaError(
            f"The lines add up to {parsed_total} but the proforma total is {stated_total}."
        )
    numbers = [line["nbr"] for line in lines]
    if numbers != list(range(1, len(lines) + 1)):
        raise VictronProformaError("A line number is missing, so this proforma was not read in full.")
    return {
        "order_number": order_number,
        "order_date": order_date,
        "payment_terms": payment_terms,
        "ship_terms": ship_terms,
        "currency": "USD",
        "total": float(parsed_total),
        "lines": lines,
    }


def _join_positioned(snippets):
    """One visual row per baseline, left to right. Same idea as the dealer PO reader."""
    items = []
    for x, y, text in snippets:
        text = " ".join(str(text or "").split())
        if text:
            items.append((float(x), float(y), text))
    if not items:
        return ""
    items.sort(key=lambda item: (-item[1], item[0]))
    rows = []
    for x, y, text in items:
        if rows and abs(y - rows[-1][0]) <= 3.0:
            rows[-1][1].append((x, text))
        else:
            rows.append([y, [(x, text)]])
    lines = []
    for _y, parts in rows:
        parts.sort()
        lines.append(" ".join(part for _x, part in parts))
    return "\n".join(lines)


def proforma_text_from_pdf(raw):
    """Text of a Victron proforma PDF, one visual row per line."""
    try:
        from pypdf import PdfReader
    except ImportError:
        try:
            from PyPDF2 import PdfReader
        except ImportError as exc:
            raise VictronProformaError("A PDF reader is not available.") from exc
    try:
        document = PdfReader(io.BytesIO(raw))
    except Exception as exc:
        raise VictronProformaError("This file is not a PDF we can read.") from exc
    pages = []
    for page in document.pages:
        snippets = []

        def visitor(text, cm, tm, font_dict, font_size, found=snippets):
            if not text or not str(text).strip():
                return
            try:
                a, b, c, d, e, f = cm
                x = a * tm[4] + c * tm[5] + e
                y = b * tm[4] + d * tm[5] + f
            except (TypeError, ValueError, IndexError):
                return
            found.append((x, y, text))

        try:
            page.extract_text(visitor_text=visitor)
        except Exception:
            snippets = []
        ys = {round(y, 1) for _x, y, _text in snippets}
        if len(snippets) > 3 and len(ys) >= 2:
            pages.append(_join_positioned(snippets))
            continue
        try:
            pages.append(page.extract_text() or "")
        except Exception:
            pages.append("")
    return "\n".join(pages)
