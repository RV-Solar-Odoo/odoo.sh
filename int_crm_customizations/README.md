# CRM Customizations

Dealer applications on the lead: tax exemption claims, the application's documents,
and Create Dealer Account.

## Documents tab (leads and opportunities)

- Files are grouped by label: Copy of Business License, Business Storefront + Interior, any labels
  staff add, then Other Attachments. The Tax Exemption Certificate is on the Tax Exemption tab instead.
- Each file: **View** (Odoo's built-in viewer, the same one the chatter uses), **Download**,
  **Change Label**, **Copy to Contact** (reviewed files, once the lead has a contact), and
  **Delete** (sales managers and administrators, after a confirmation).
- **Reviewed** saves as soon as it is ticked and shows who and when. Ticking, unticking,
  uploads, label changes and deletes are logged in the chatter.
- **Upload Document** takes one or more files and a label. Pick an existing label or type a new one.
- Every document is a normal attachment on the lead, so it also shows in the chatter's Files.
  Deleting it there has the same rule: managers and administrators only.

Below the files, for a lead linked to a customer:

- **Dealer Certificates**: the dealer's current certificates from My Portal → Documents (not replaced or rejected),
  with **View** and, while one waits for review, **Review**. Review opens the certificate in a dialog where staff
  fill in the state, number and dates and press Approve or Reject; the dialog closes after either.
- **Other Documents**: files the dealer added in My Portal and documents requested from this lead, with View,
  Send Again, Cancel and Mark Reviewed.
- Both come live from the customer's company contact for the lead's company, so every lead and opportunity of the
  dealer shows them, including documents uploaded before this was added. A lead with no customer shows only its own requests.
- A badge by the title shows the worst certificate status: Certificate Expired, Certificate Expiring, Certificate to
  Review, or Certificates Valid.

The contact form has the same lists and status badge on a **Dealer Documents** tab. It also shows on the dealer's
person contacts, and only appears when the dealer has documents.

### Upload alerts

When a dealer submits a certificate, uploads an Other Document (My Portal or upload link) or replaces an application
file, a note goes on the document, the dealer's lead/opportunity and the company contact, and a to-do goes on the
lead (the contact when there is no lead). The lead is the one the upload came from, else the dealer's newest open
opportunity, else newest open lead, else newest won one. The to-do goes to the first of: the lead's salesperson, the
contact's salesperson, the Certificate Reviewer in Settings, the sales team leader (the lead's team, else the
contact's). Approve, Reject, Mark Reviewed or ticking Reviewed closes it.

Website form uploads are filed under the label that matches the form field's name
(`LABEL_ALIASES` in `models/lead_document.py`). A field with no matching label gets a new label of its own name.
The Tax Exemption Certificate, from the bound field or the custom "Exemption Certificate" upload,
is moved from `x_tax_exemption_document` into a lead document when the lead is created, and shown on the Tax Exemption tab.

## Tax exemption

Everything about the exemption is on the **Tax Exemption** tab:

- **Claim:** Tax Exempt? (ticked by the applicant), the reason, and the certificate status (Missing / Not reviewed yet / Reviewed).
- **Certificate:** the file itself (a PDF or image preview, and a download), and **Upload a Certificate** to add or replace it.
- **Certificate Details** (optional): issuing state, number, issued and expires. They are copied onto the dealer's
  Sales Tax Exemption certificate in My Portal → Documents, so the dealer doesn't have to enter them.
- **Approve Exemption** (sales administrators and invoicing users) marks the certificate reviewed, grants the exemption
  (Tax Exempt and the "Wholesale — tax exempt" fiscal position on the contact, now or as soon as there is one), and
  approves the dealer's Sales Tax Exemption certificate, now or when Create Dealer Account makes it. It doesn't require
  a certificate: approved without one, the chatter note says so. With none, the contact keeps any certificate it has.
- **Revoke Exemption** takes Tax Exempt and that fiscal position off the contact.

On the dealer application, ticking Tax Exempt asks for a reason only. The certificate upload is
optional there (an uploaded one must be a PDF, JPG, PNG or BMP); a lead sent without it shows
the certificate as Missing until staff add it.

## Create Dealer Account

Shown on leads and opportunities until it has been used, then replaced by a **Dealer Account Created** badge and
**Send Account Email Again**. On a lead it also converts it to an opportunity in the first (unfolded) stage, so a dealer
application has one button forward: Odoo's Convert to Opportunity is hidden on applications until the account exists
(older applications approved before this keep it). Applications are marked `int_is_dealer_application` by the website
form (it is the only lead form with the State dropdown); the 19.0.1.13.0 migration marked existing ones.

Copies reviewed documents to the dealer's company contact (its Files), named
"Label – file name", once each. Unreviewed files are listed in the chatter note as skipped.

Sets the company contact's payment terms, Net 10th by default (`int_account_customizations.payment_term_net_10th`,
due the 10th of the month after the invoice). Clearing the field leaves the contact's terms as they are. With terms
and a credit limit, the dealer can use Place Order on Account at checkout (SPEC decision 37).

## Dealer application: notification

The sales team's new-lead email for an application says who applied, instead of only that a lead
was created. It lists the company, contact, email, phone, website, business and billing addresses,
industry, type of business, license and resale numbers, social links, tax exemption, uploaded files,
comments, and any other answer such as "If Other, please describe". Studio fields are included when
this database has them. The same note is on the lead. A contact-form lead is unchanged.

## Dealer application: accounts

- Visitors who aren't signed in see "Already have an account with us? Sign in first" above the application form,
  with a Sign In button that comes back to the form (`dealer_application_account.js`).
- The application form goes to `/dealer-application/thank-you` instead of the editor's success page (set by the same
  script and undone before the editor opens). It thanks them and, for someone not signed in, offers **Create Your Account**
  (Odoo's sign-up, with the application's name and email filled in) or **Sign In** when that email already has a login.
  The account is a normal retail login. Create Dealer Account finds it by email and turns on dealer pricing.
  The lead comes from the session, set when the form is sent. Needs Free sign up (Settings → Website → Customer Account).

## Dealer application: address and social links

The website editor's field list for the dealer application (a Create an Opportunity form) now offers:

- **Business address**: the lead's own Street, Street2, City and ZIP, plus **State**, a dropdown of the 50 US
  states and DC that is saved into the lead's own State. Country can be left off the form: it is set to the US
  whenever a state is chosen or an address is given.
- **Billing Address Is Different** and the Billing Street, Street 2, City, State (the same US dropdown), ZIP
  and Country fields.
- On the live page, each address shows as one block: the Street label becomes "Business Address" (or "Billing
  Address"), Apt/suite sits under it, and City, State and ZIP share a row (stacked on phones), with hints inside
  the boxes. The fields stay ordinary form fields, so place them anywhere in the editor; the editor itself still
  shows them one per row. Leave the Country fields off.
- Google address suggestions (int_website_customizations, the Google Places key in Settings → Website) work on
  both streets and fill City, State and ZIP. When Google can't confirm an address, a note under the street says
  so, with "Use this address" when Google has a correction. It never stops the form being sent. In the editor, set each billing field to be visible only when the box is set. Billing values are dropped
  if the box is unticked.
- **Facebook, Instagram, TikTok, LinkedIn** (optional boxes) and **Website**.

On the lead, billing and social links are on the **Application** tab. When the lead is converted, or Create
Dealer Account makes a new contact, the company gets the business address and the person sits under it; the
billing address becomes an **Invoice** address under the company. Linking an existing contact fills its address
only if it has none, and the lead keeps the address the dealer typed. Social links stay on the lead.

## My Portal → Documents (`/my/documents`)

A Documents tile for dealer logins (a dealer pricelist, see `_int_is_dealer_contact`). Every role can view
and download. Permissions come from the table in Contacts Customizations: `view_documents` (all roles),
`manage_certificates` (Owner, Accountant) and `manage_logo` (Owner). Files are served by
`/my/documents/file/<kind>/<id>` only when they belong to the logged-in dealer; anything else is a 404.
Uploads: PDF, JPG, PNG or BMP up to 20 MB, checked by extension and content.

- **Certificates** (`int.dealer.certificate`) show as three panels: Business License, Resale Certificate and
  Sales Tax Exemption (`PANEL_TYPES`). Each lists one certificate per issuing state with its preview, status,
  number and dates, and has its own upload form when empty ("+ Add Another State" once it has one). Added or
  replaced from the portal, a certificate is Pending Review, with an activity for the dealer's salesperson (or the
  Certificate Reviewer in Settings). A replaced certificate stays valid until staff **Approve** the new one, then
  it becomes Replaced. **Reject** needs a note, which is emailed to the dealer's Owner and Accountant logins.
  Staff find them under CRM → Sales → Dealer Certificates and on the contact's Certificates button. Approving a
  tax or resale certificate for a tax-exempt contact also refreshes the contact's Tax Exemption Certificate file;
  exemption itself stays a staff decision. Older certificates of type Other are listed under Other Documents.
- **From the application:** Create Dealer Account (`crm.lead._int_documents_to_certificates`) copies the newest
  Business License and Tax Exemption Certificate uploads into the panels as **Needs Details** (`lead_document_id`
  points back at the upload), with the business address's state and the license number typed on the application
  (Studio field `x_studio_business_license_number`, read only when it exists). The dealer adds the number and
  dates with Save Details and it becomes Pending Review. Staff may approve or reject either status. Skipped when
  the dealer already has that type. The empty Resale panel shows the application's resale number
  (`x_studio_resale_certificate_number`) and fills it into the form.
- **Other Documents** (`int.dealer.document`): the dealer uploads anything else with a short description; staff
  get a to-do and a note on the contact, and find them under CRM → Sales → Dealer Documents and on the contact's
  Documents button (Mark Reviewed). Saving a new one there **without a file** is a request: the Owner and
  Accountant logins get an email (template "Dealer Document: Requested") and the request shows at the top of
  Other Documents with an Upload button. A file staff upload themselves is Reviewed.
- **Request Document** (button on the lead/opportunity form, `crm.lead.action_int_request_document`): the
  salesperson names what they need and adds an optional note. An approved dealer with an active portal login
  (`int.dealer.document._int_is_portal_dealer`) gets it in Other Documents as above (channel My Portal). Anyone
  else gets an emailed private link, `/dealer-documents/upload/<id>/<token>` (channel Upload Link): no sign-in,
  one upload, valid 30 days (`LINK_DAYS`). The file is filed on the lead's Documents tab under a label named after
  the request (`_int_for_form_field`, so "Business License" reuses that label). Send Request Again issues a new
  link; Cancel Request closes it. Requests show under the lead's Documents tab, with Send Again, Cancel and Mark
  Reviewed; marking a link upload reviewed also marks its lead document reviewed.
- **Application Documents** are read live from the Documents tab of the dealer's leads (leads whose contact
  belongs to the dealer, for the website's company), shown as tiles: a preview, the label it was uploaded under,
  the file name, View, Download and Replace. Files that became certificates are left out. **Replace** adds a new,
  unreviewed document on the same lead under the same label (`int_replaces_id`), with a chatter note and a review
  activity for the lead's salesperson.
- **Previews:** images are served small (`?thumb=1`, 480 px); PDFs are drawn by
  `static/src/interactions/document_preview.js` with Odoo's own pdf.js (`/web/static/lib/pdfjs`); anything else,
  or a PDF that can't be read, shows a file icon.
- **Reminders** (daily job "Dealer Certificates: Reminders and Expiry"): an email at each threshold in
  Settings (60, 30 and 7 days by default), once each, then Expired the day after the expiration date,
  with an email to the dealer and an activity for staff. Ordering isn't blocked (SPEC decision 16).
- **Company Logo** is the company contact's image (`image_1920`), shown read-only here. The owner changes it on Customer Quotes → Quote Settings (`int_sale_customizations`), where it is used; the upload still runs through `res.partner._int_portal_set_logo`.
  PNG, JPG or WebP up to 5 MB; no SVG.
- **Dealer Agreement** shows the newest file under the **Dealer Agreement** label on the dealer's leads,
  and "Not signed yet" until there is one. When the Sign template exists, filing the signed PDF under
  that label is all it needs.

## Settings and manual steps

- CRM → Settings → **Dealer Documents**: Certificate Reviewer and Certificate Reminders (per company).

- CRM → Configuration → **Document Labels** (sales managers): rename, reorder, or hide labels.
  The four starting labels keep working after a rename because the code finds them by `code`.
- The fiscal position "Wholesale — tax exempt" must exist for Approve Exemption.

## Decisions made during build

- A dealer application lead is named "Dealer Application - <company name>" (the name the website form sends, plus the company name the applicant typed), so applications can be told apart in the pipeline. Leads made before this keep their name.
- Business address on file locked for dealers (SPEC decision 75), 2026-12-08: Odoo 19 copies a contact's address up to its company and to the company's other contacts (`res.partner._fields_sync`), so the lock covers the company contact and its contacts of type Contact. It is enforced in `res.partner.write` for portal logins (portal code runs sudo as the portal user, so the check uses `env.user.share`), which also covers the checkout address form; the forms show the fields read-only. Selects use Odoo's own `pe-none` look rather than `disabled`, because disabled fields aren't posted. An incomplete address (no street, city or country) isn't locked, so it can be filled in. Requests are a model of their own (`int.address.change.request`) so Apply can copy exactly what the dealer typed; routing reuses `_int_document_reviewer`. Ian chose the to-do over a Help & Feedback ticket and left the one-click Apply to us.

- Odoo's Documents tile hidden on My Portal (SPEC decision 74), 2026-12-08: the Documents app adds its own "Documents" tile for any portal user who owns or is shared a document (a dealer login became the owner of a sales order PDF in testing). Customers use our Documents page, so `static/src/scss/documents.scss` hides any My Portal tile that links to a documents page other than `/my/documents`, or is titled Documents. CSS rather than a template change because the Documents app is Enterprise and its template could not be read here; if its tile ever looks different, nothing is hidden rather than ours.

- 2026-11-18: documents are `int.lead.document` rows that point at plain lead attachments.
  The Documents tab and Files therefore show the same files. See SPEC.md decision 36.
- 2026-11-18: files the website form posted before this update are filed as Other Attachments.
  Odoo did not record which upload field they came from. Certificates already approved are marked Reviewed.
- 2026-11-25: a pending replacement may sit beside the current certificate, so the limit is one current
  and one pending certificate per dealer, type and state (SPEC decision 40). Other is not limited.
- 2026-11-25: no backfill of certificate records for existing dealers. Their application files already
  show under Application Documents. Superseded 2026-12-02: the 19.0.1.11.0 migration maps the business license
  and exemption certificate of dealers who have a login (SPEC decision 58).
- 2026-11-27: Create Dealer Account on a lead with no contact now creates the company and the person, as
  converting the lead does, instead of one bare contact with only a name and email.
- 2026-11-27: State is a typed box, not Odoo's State field, which would list every state in the world.
- 2026-11-28: replaced the typed State boxes with US-only dropdowns (Ian). They are links to Odoo's state
  records with a fixed 50-states-and-DC domain, so the website editor fills a dropdown; a selection field would
  show as 51 radio buttons. A small script sorts them by name, drops the "(US)" suffix and adds a blank
  "Choose a state". The business dropdown is a form-only field moved into the lead's State on submit, as
  Odoo's own State is filled from the visitor's location by website_crm.
- 2026-11-28: the application's addresses show as blocks (Ian), laid out by a script on the live page rather
  than a custom form snippet, so the editor keeps managing the fields. The Google address check on website
  forms only warns, after the visitor leaves the address, and never blocks the send (Ian: the address isn't
  required). Checkout and My Account still block an address Google can't confirm.
- 2026-11-29: the first version of the layout did not undo itself when the website editor opened, so the editor
  saved the rearranged form (City got the street hint, State and ZIP sat in a leftover row). The scripts now undo
  every change when they stop, which the website does before editing; the 19.0.1.10.1 migration
  (models/application_form_cleanup.py) strips the saved layout from website form pages. The layout follows the
  form's label position (beside or above the boxes). Classes are o_int_appaddr_*, apart from the portal's
  o_int_addr_*.
- 2026-12-01: The exemption certificate is no longer required to send the dealer application with Tax Exempt ticked. Staff collect it when they need it; Grant Tax Exemption doesn't require it either (SPEC decision 57).
- 2026-12-02: one panel per certificate type instead of the Add Certificate type dropdown (Ian). The
  application's business license and exemption certificate are copied (not moved) into the panels so the lead
  keeps its files, and they leave the Application Documents list so they don't show twice. "Other" moved to a
  separate Other Documents area with staff requests (SPEC decision 58).
- 2026-12-02: Request Document lives on the lead/opportunity, where staff review applications (Ian). The route is
  decided by whether the contact can use My Portal → Documents (approved dealer with a login), not by whether they
  have a login: a retail or pending login can't see that page. Everyone else gets a private 30-day link, and the
  file goes on the lead so it is with the rest of the application (SPEC decision 59). The token is only readable
  by administrators. The request email template is recreated by the 19.0.1.12.0 pre-migration because it sits in
  a noupdate block.
- 2026-12-03: Dealer onboarding in one pass (SPEC decision 61). Create Dealer Account converts the lead to an opportunity
  in the first stage, rather than a separate step. The tax exemption, its certificate and its approval are all on the Tax
  Exemption tab; approving it there also approves the dealer's My Portal certificate with any details staff entered,
  so the dealer has nothing to fill in. The application's thank-you page offers an account; the account isn't created
  automatically on submit, so spam applications don't make logins.
- 2026-12-07: dealer documents are reviewed on the lead/opportunity (SPEC decision 72). The lists are computed from the
  customer's company contact rather than linked to a lead, so existing documents show without a migration, and all
  of the dealer's leads show them. Alerts go to one lead only (the newest open opportunity), so nobody gets duplicate
  to-dos. The to-do id is stored on the document (`int_review_activity_id`) so review closes exactly that one; Odoo 19
  archives finished to-dos, so archived ones are skipped. To-dos made on certificates before this still close on review.
  The 19.0.1.14.0 migration gives a to-do to certificates in Pending Review, Other Documents marked New and unreviewed
  replacement files that had none (no chatter notes). The sales team leader is the last fallback until reviewers are set.
