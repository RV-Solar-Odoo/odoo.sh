# Contacts Customizations

Sales sends a dealer a portal account email from the contact. On the opportunity, CRM Customizations opens a wizard first so the same email also sets the pricelist and the RVSB Dealer tag.

## Send account setup email

On a contact, **Send account setup email**:

- No portal login yet: create one and email the standard create-password link.
- A login exists but they have never signed in: email that link again.
- They already signed in, including after creating an account at checkout: email them to sign in with that same login. No second account is created.
- The email already belongs to a different contact: do not create a second login. The note names that contact so the dealer pricelist goes on it.

Retail guests still create an account from the order confirmation page. That is `rvsb_checkout_account`, and this button does not change it.

The button is limited to sales users. An internal user's email is refused.

## Portal role and sales rep

**Portal role** is on the contact, under Sales. Owner and Accountant can see credit, invoices, payments, and store credit. Buyer can order and cannot see those. Viewer can see orders and tracking. Existing contacts stay Owner. The owner manages logins at My Portal → Users. The last owner cannot be demoted or disabled. Changing a role signs that person out.

My addresses has three tabs: My Business Locations, My Billing Addresses, and Customer Addresses (drop-ship), each with a count. A business location can be moved to Customer Addresses from its card; customer addresses have no move link (change it in the address form). The open tab is kept in the address (`?tab=`), and adding or editing an address returns to that tab. Add Address on Customer Addresses starts the form as a customer address. Each card lists the address with tags (Business or Customer, Commercial or Residential, Loading dock, Forklift) styled like the shop's product tags; checkout cards show the same tags. A residential address clears the dock and forklift. The company address stays a business location. Viewers and accountants can look, and cannot edit.

**Your Sales Rep** is at the top of My Portal. It uses the salesperson on the company contact, so an extra login sees the same person. Email and phone are links. The card is hidden when no salesperson is set. Phone uses `work_phone` when that field exists, otherwise phone, otherwise mobile.

## Resend Invite (My Portal → Users)

- Shown only for logins that are enabled and have never signed in (Status "Invited").
- Emails that login's own contact the create-password link again. It never re-enables a disabled login.
- After sending, the button reads **Invite Sent** for 10 minutes (`INT_INVITE_COOLDOWN` in `models/res_users.py`), then returns to **Resend Invite**. Under the status, "Sent …" / "Last sent …" shows the time from `res.users.int_invite_sent_at`, which every create-password email sets, including the first invite.
- The page shows "We sent the invite to … again." Each resend is logged on the dealer company's chatter.

## Contact tags

Retail, RVSB Dealer, Vendor, and Employee are ordinary contact tags. RVSB Dealer is the wholesale list. It is added when a dealer application is approved, not when the lead is created and not when a name is typed on the wholesale list. Retail, Vendor, and RVSB Dealer on a person are copied onto the company contact. The customer and vendor lists follow the tag. Adding Retail or RVSB Dealer sets customer rank to 1 when it is still 0, and Vendor does the same for supplier rank. A higher rank is left alone, and removing a tag does not clear the rank, but that contact leaves the list until the tag is back. A vendor is not a customer until the account also has Retail or RVSB Dealer. A contact cannot be both Retail and RVSB Dealer. Making the account a dealer removes Retail. An internal login is tagged Employee on that contact. A portal login is not. Employee does not change either rank.

The Contacts menu drops down to All contacts, Retail, Wholesale, Vendors, Employees, and Additional contacts. Wholesale is the RVSB Dealer tag. All contacts still opens on everyone. The same lists are in the search bar.

Tags is required on a person or company. An invoice, delivery, or other address is not. People at a retail or vendor company get that tag. People at an RVSB Dealer get RVSB Dealer - Additional Contact instead, and they do not keep RVSB Dealer or Retail. The company keeps RVSB Dealer, so the account is the one on a wholesale order. A lead converted to a customer, a customer created from a helpdesk ticket, a sales order, or a posted customer invoice is tagged Retail unless the company is already an RVSB Dealer. A purchase order or vendor bill tags Vendor. Adding RVSB Dealer removes Retail. An additional contact stays in Contacts and can be the customer on a helpdesk ticket. They are left off sales orders, invoices, purchase orders, and the Customers and Vendors lists.

### Decisions made during build

- 2026-11-18: the sent state comes from the server, not only the browser, so it survives a reload and shows for every owner. A 10-minute cooldown stops repeat emails. See SPEC.md decision 35.
