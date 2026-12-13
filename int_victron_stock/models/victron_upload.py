"""Tell a Victron proforma from a packing list, including one that prints serials."""

import re

from .victron_proforma import (
    VictronProformaError,
    parse_victron_proforma,
    proforma_text_from_pdf,
)
from .victron_receipt import (
    VictronReceiptError,
    parse_victron_packing_list,
    parse_victron_serials,
)

ORDER_TOKEN = re.compile(r"(?<!\d)(\d{5,})(?!\d)")


def classify_victron_file(raw, filename=""):
    """``proforma``, ``packing``, ``serials``, or None when this is some other file.

    A file that looks like a Victron document but cannot be read raises, so it is
    not turned into a vendor bill by mistake.
    """
    raw = raw or b""
    filename = filename or ""
    if raw.startswith(b"%PDF"):
        try:
            text = proforma_text_from_pdf(raw)
        except VictronProformaError:
            return None
        lowered = text.lower()
        if "order nbr" in lowered or "articlenumber" in lowered or "article number" in lowered:
            # A layout the built-in reader cannot parse is still a Victron purchase
            # document. Claude reads the PDF in the wizard.
            try:
                parse_victron_proforma(text)
            except VictronProformaError:
                pass
            return "proforma"
        if "packing slip" in lowered or ("ref. number" in lowered and "shipped via" in lowered):
            try:
                parse_victron_packing_list(text)
            except VictronReceiptError:
                pass
            return "packing"
        return None
    if not filename.lower().endswith(".csv") and b"," not in raw[:800]:
        return None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    lowered = text.lower()
    if "part number" in lowered and "serial number" in lowered:
        parse_victron_serials(text)
        return "serials"
    return None


def order_number_in_ref(partner_ref, order_number):
    """The vendor reference is that Victron order, not a longer number that contains it."""
    if not partner_ref or not order_number:
        return False
    return order_number in ORDER_TOKEN.findall(partner_ref)
