# Who can see which contacts

Proposal for Casey. This is not built yet.

Two smaller rules are already on. An internal login is tagged Employee. A portal login is not. A contact cannot be saved as both Retail and RVSB Dealer. Making an account a dealer removes Retail.

The Contacts menu now drops down to All contacts, Retail, Wholesale, Vendors, Employees, and Additional contacts. Wholesale is the RVSB Dealer tag. Those lists are the same for everyone until this proposal is turned on.

## The rule

Every internal user can browse every contact list, until someone adds a tag on that user.

Adding a tag limits which contact lists they see. It does not take away sales orders, purchase orders, invoices, bills, tickets, or deliveries. Those stay on the permissions Sales, Purchase, Accounting, Inventory, and Helpdesk already use.

Leave the field empty for accounting, admins, and anyone else who should keep every contact list. Empty means every contact. The first tag added is the limit.

The tags are the ones already on contacts: Retail, RVSB Dealer, Vendor, Employee, and RVSB Dealer - Additional Contact.

A vendor who also has Retail or RVSB Dealer shows on both the customer list and the vendor list. A user limited to either tag sees that account in the list that matches their tag.

## What stays open

A sales order, purchase order, invoice, bill, ticket, or delivery stays available under the access that app already gives. Opening it still shows the customer, the vendor, the addresses, and the chatter.

Clicking the customer on an order they can already open still opens that contact. They need the address and the phone to do the work. The limit is the Contacts directory, not the documents.

We will not hide the contact record itself. Hiding the record is what would block an order or a ticket because of who the customer is, or because a coworker commented.

## What the Contacts menu shows

| User | Tags on the user | Contacts menu | Orders, bills, and tickets |
| --- | --- | --- | --- |
| Accounting | None | Every list, including All contacts | Unchanged |
| Sales | Retail, RVSB Dealer | Retail, Wholesale, and the people and addresses under those companies | Whatever Sales and Helpdesk already allow |
| Purchasing | Vendor | Vendors, and the people and addresses under those companies | Whatever Purchase already allows |
| Helpdesk | Retail, RVSB Dealer | Same as sales, including people at a dealer | Whatever Helpdesk already allows |

For a limited user, All contacts means every contact they are allowed to browse. It does not mean the whole database.

A salesperson limited to Retail and RVSB Dealer does not get the vendor directory. A purchasing user limited to Vendor does not get the retail or dealer directory. Someone limited to RVSB Dealer sees that dealer company and the people under it, including a person tagged only as an additional contact.

## What we need confirmed before building this

The limit is the Contacts lists. Orders, bills, tickets, and deliveries keep the permissions they already have.

A user can still open a contact from a document they are allowed to open.

Adding a tag restricts which contact lists they browse. An empty field means every list.

We will not turn this on for all users at once.
