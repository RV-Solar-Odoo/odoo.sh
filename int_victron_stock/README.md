# Victron Stock

Shows our warehouse stock and Victron's E-Order stock on the shop, sells Victron's stock when ours runs out, and drafts a Victron RFQ for that shortfall. Victron's exact figure never reaches the browser; it shows as 20+ above 20.

## Victron proforma

Purchase → Orders → **Upload** takes a Victron proforma, order confirmation, invoice, packing list, or serial file, as a PDF, a photo, or a spreadsheet, in any layout. When an Anthropic API key is set (AI → Settings, `ai.anthropic_key`, or the website purchase-order key), Claude Sonnet 5.5 (`claude-sonnet-5-5`) reads the document and returns the document type, order, invoice and shipment numbers, terms, and one line per product (part number, description, quantity, price, amount, planned date, pallet, serials) as JSON, and the code maps that JSON onto the purchase order or receipt. Victron's usual layouts are recognised by their wording; any other file is shown to Claude to say what it is. The built-in PDF readers are used only when the key is empty or Claude cannot be reached. A serial file is never sent whole, because it contains private keys: Claude sees its first rows with long unbroken values (keys) blanked out and names the columns, and every row is read in Odoo. A proforma (the document they send for an order such as 8829674) or an invoice (article numbers and European amounts, such as invoice 26097879 for order 8829673) drafts a purchase order for the Victron vendor set under Inventory → Settings → Victron E-Order. Part numbers match the Victron SKU, or the internal reference when the Victron SKU is empty. Quantities, unit prices, and planned dates come from the PDF, not from the vendor price list. The Victron order number is the vendor reference. The PDF is attached to the draft. Lines whose part number is not a product here are left off and listed on the purchase order. Nothing is sent to Victron. Uploading the same order number again is refused, and the message names the purchase order that already has it. A packing list on that same button fills the open receipt for the matching purchase order. A file that is neither is still uploaded as a vendor bill.

## Victron shipment on a receipt

On an incoming receipt, **Upload Victron Shipment** reads the packing-list PDF and, when the PDF does not already list them, the serial CSV. The Purchase list **Upload** button does the same thing once that purchase order is confirmed. One packing list has a pallet and a quantity, with serials in the CSV. The other prints a serial number on each row, and that PDF is enough on its own. Uploading both combines them. Quantities come from the packing list. Serial-tracked products get one receipt line per serial number, with the VRM portal id and OpenPAYGO starting code stored on the serial when the CSV has them. A product that is only on the packing list keeps that quantity when the serial file lists other products. A part number that is not on the receipt shows in red. Change it to the purchase order's part number, or choose the receipt product under Receive as, and that line is received with its serials. Otherwise it is listed and skipped. The first upload on a receipt sets every other line to 0, so validating puts those on a backorder. Later packing lists and serial files add to that receipt, and lines already at 0 stay at 0 unless the new file includes them. The upload does not validate the receipt. The file's order number has to match the purchase order's vendor reference.

## Backorders

A storable product with Odoo's **Sell when Out-of-Stock** ticked (Sales tab) can be ordered beyond what we and Victron have. The rest is a backorder. With the box unticked the old rule stays: "Currently unavailable" once both stocks are empty.

- **Shop.** The second stock line reads "Backorder · no ETA yet" when neither side has any. On the product page, Add to Cart asks first when part of the quantity would be backordered. The combination info only says yes or no (`int_backorder`), never Victron's count. Cart lines say what ships now, what ships within 7–10 days, and what is on backorder.
- **Split.** `sale.order._int_backorder_plan()` fills each line from our free stock, then Victron's, and the rest is backorder. At the payment step `_int_backorder_split()` moves that quantity to its own line (`int_backorder`, name ends "Backorder") at the same price. Opening the cart or checkout merges it back (`_int_backorder_merge()`).
- **Confirmation.** Backorder lines get their own delivery: a follow-up transfer of the ship-now delivery, or the whole delivery when nothing else is on it. They go on one shared draft **backorder PO** per vendor and company (`purchase.order.int_backorder_po`, Backorders filter). The vendor is the product's first vendor, otherwise Victron for products with a Victron SKU. The PO is assigned to the Victron buyer (Casey) with a "Review backorder PO" to-do. These POs are never the Victron shortfall RFQs. A product with no vendor gets a note on the sales order instead.
- **Invoicing and credit.** An open backorder line has nothing to invoice and no amount to invoice, so it is not billed and does not count against the dealer's credit. **Release Backorder for Invoicing** on the sales order makes it invoiceable whatever the product's invoicing policy. Staff add backorder shipping and invoice. Nothing is emailed automatically.
- **Payment.** `_get_prepayment_required_amount()` and `_is_paid()` leave open backorder lines out, so a payment for the rest confirms the order. Automatic invoicing then bills the paid lines, not a down payment.
- **Cancelling.** `_int_backorder_cancel()` cancels the lines' moves, sets them to 0, and takes them off a draft backorder PO. A confirmed PO gets a note to review. Cancelling the whole sales order does the same for its backorder lines.

## Manual checks before production

- Products on **Replenish on Order (MTO)** or with reordering rules would raise their own POs beside the backorder PO (DISCOVERY D17).
- Each backorderable product needs a vendor on its Purchase tab, or a Victron SKU, for the backorder PO.

## Decisions made during build

- "Sell when Out-of-Stock" is the backorder switch, so no new product setting was added. It is on by default for new products.
- Combo items are never split; they ship when the combo is complete.
- Backorder lines keep the price shown at checkout (`price_unit` is written back after the split), so a smaller quantity doesn't move them to another price break.
