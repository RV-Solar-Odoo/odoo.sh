"""Undo the address-block layout that the website editor saved into a page.

The first version of application_address.js / us_state_select.js changed the live form
without undoing it when the editor opened, so the editor saved the rearranged form. This
puts every field back as the editor built it: one field per row, its own label, no hints.
Run once from the 19.0.1.10.1 migration; safe to run again (a clean page is left as is).
"""
from lxml import etree

MARK = "o_int_addr"
OUR_PLACEHOLDERS = {"Street address", "Apt, suite, unit (optional)", "City", "ZIP"}
CELL_COLUMNS = {"col-7", "col-5", "col-sm-3", "col-sm-6"}
OUR_CLASSES = {
    "o_int_addr",
    "o_int_addr_first",
    "o_int_addr_line",
    "o_int_addr_cell",
    "o_int_addr_label_hidden",
    "o_int_addr_label_spacer",
    "int-places-field",
}
STREET_LABELS = {"street": "Street", "int_billing_street": "Billing Street"}
BLOCK_TITLES = {"Business Address", "Billing Address"}
STATE_SELECTS = {"int_state_id", "int_billing_state_id"}


def _classes(el):
    return (el.get("class") or "").split()


def _set_classes(el, classes):
    if classes:
        el.set("class", " ".join(classes))
    elif "class" in el.attrib:
        del el.attrib["class"]


def _has_class(el, name):
    return name in _classes(el)


def _field_wrapper(el):
    while el is not None and not _has_class(el, "s_website_form_field"):
        el = el.getparent()
    return el


def clean_arch(arch):
    """The arch with the saved layout removed, or None when there was nothing to clean."""
    if not arch or MARK not in arch and "int-places-" not in arch:
        return None
    root = etree.fromstring(arch.encode())

    # The City / State / ZIP row: put its fields back where the row was, in order.
    for row in root.xpath("//*[contains(concat(' ', normalize-space(@class), ' '), ' o_int_addr_row ')]"):
        parent = row.getparent()
        index = parent.index(row)
        fields = row.xpath(".//*[contains(concat(' ', normalize-space(@class), ' '), ' s_website_form_field ')]")
        fields = [field for field in fields if _field_wrapper(field.getparent()) is None or _field_wrapper(field.getparent()) is row]
        tail = row.tail
        parent.remove(row)
        for offset, field in enumerate(fields):
            field.getparent().remove(field)
            parent.insert(index + offset, field)
        if fields:
            fields[-1].tail = tail

    for el in root.iter(etree.Element):
        classes = _classes(el)
        if not classes:
            continue
        if "o_int_addr_cell" in classes:
            classes = [name for name in classes if name not in CELL_COLUMNS]
            for name in ("col-12", "mb-3"):
                if name not in classes:
                    classes.insert(classes.index("s_website_form_field") + 1 if "s_website_form_field" in classes else 0, name)
        if any(name in OUR_CLASSES for name in classes):
            _set_classes(el, [name for name in classes if name not in OUR_CLASSES])

    for el in root.iter(etree.Element):
        classes = _classes(el)
        if "int-places-note" in classes or "int-places-soft" in classes:
            el.getparent().remove(el)

    for input_el in root.xpath("//*[@name]"):
        name = input_el.get("name")
        if input_el.get("placeholder") in OUR_PLACEHOLDERS:
            del input_el.attrib["placeholder"]
        wrapper = _field_wrapper(input_el)
        label = wrapper.xpath(".//*[contains(concat(' ', normalize-space(@class), ' '), ' s_website_form_label_content ')]") if wrapper is not None else []
        label_text = (label[0].text or "").strip() if label else ""
        aria = input_el.get("aria-label")
        if aria and (aria == label_text or aria.endswith(", street")):
            del input_el.attrib["aria-label"]
        if name in STREET_LABELS:
            if input_el.get("autocomplete") == "off":
                del input_el.attrib["autocomplete"]
            if label and label_text in BLOCK_TITLES:
                label[0].text = STREET_LABELS[name]
        if name in STATE_SELECTS and input_el.tag == "select":
            for option in input_el.findall("option"):
                if not option.get("value"):
                    input_el.remove(option)

    return etree.tostring(root, encoding="unicode")


def clean_views(env):
    """Clean every view (website pages included) that has the saved layout. Returns the views changed."""
    View = env["ir.ui.view"].with_context(active_test=False)
    # Only website pages with a form: the My Addresses portal template has its own o_int_addr_* classes.
    views = View.search([
        ("arch_db", "ilike", "s_website_form"),
        "|", ("arch_db", "ilike", MARK), ("arch_db", "ilike", "int-places-"),
    ])
    changed = View
    for view in views:
        cleaned = clean_arch(view.arch_db)
        if cleaned and cleaned != view.arch_db:
            view.write({"arch_db": cleaned})
            changed |= view
    return changed
