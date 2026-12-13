# Who can see which contacts

Proposal for Casey. This is not built yet.

Two smaller rules are already being turned on, separate from this proposal. An internal login is tagged Employee. A portal login is not. A contact cannot be saved as both Retail and RVSB Dealer. Making an account a dealer removes Retail.

## The rule

Every internal user can see every contact, until someone adds a tag on that user.

Adding a tag does not grant an extra list. It limits the user to contacts with the tags listed there. Leave the field empty for accounting, admins, and anyone else who should keep seeing everyone.

The tags are the ones already on contacts: Retail, RVSB Dealer, Vendor, Employee, and RVSB Dealer - Additional Contact.

A vendor who also has Retail or RVSB Dealer is a customer and a vendor. A user limited to Retail can see them. A user limited to Vendor can see them too.

## What they can still open

These stay visible even when the user is limited:

- Their own contact.
- Every coworker. An internal login is not hidden from another internal user. A comment from staff on a sales order, invoice, or ticket still opens.
- The people and addresses under a company they are allowed to see. If they can see a Retail company, they can see that company's invoice address, delivery address, and the people who work there.

A sales order, invoice, bill, or ticket is not hidden because of this. What changes is which contacts they can open and which names they can pick.

## What they cannot open

A contact outside those tags, and outside the exceptions above.

A salesperson limited to Retail and RVSB Dealer does not see a vendor that has only the Vendor tag. They do not get a list of employees as if those were customers. They still see coworkers, because coworkers are the exception, not because Employee is one of their tags.

A purchasing user limited to Vendor does not see retail or dealer accounts.

Someone limited to RVSB Dealer can see that dealer company and the people under it, including a person tagged only as RVSB Dealer - Additional Contact. They do not see a retail account.

## Examples

| User | Tags on the user | What they see |
| --- | --- | --- |
| Accounting | None | Every contact, as today |
| Sales | Retail, RVSB Dealer | Retail customers, dealer companies, and the people and addresses under those companies. Coworkers. Not a vendor-only account |
| Purchasing | Vendor | Vendors, and the people and addresses under those companies. Coworkers. Not customers |
| Helpdesk | Retail, RVSB Dealer | Same as sales, so a dealer and the people at that dealer can be the customer on a ticket |

## What we need confirmed before building this

Adding a tag restricts that user. It does not add a list on top of everyone.

Coworkers stay visible, so a staff comment does not block an order, an invoice, or a ticket.

People and addresses under an allowed company stay visible, so a delivery address with no tag of its own does not block the order.

Empty means see everyone. We will not turn this on for all users at once.
