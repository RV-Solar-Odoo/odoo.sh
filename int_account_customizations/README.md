# Accounting Customizations

Sales tax threshold emails, the credit card on My Portal, dealer payment terms, and the My Portal invoice list (statuses and Pay Selected).

## Dealer payment terms

- **Net 10th** (`payment_term_net_10th`, noupdate): due the 10th of the month after the invoice date. Create Dealer Account sets it by default. Change a dealer's terms on the contact's Sales & Purchase tab.
- `res.partner._int_terms_status(company, amount, show_figures)` decides whether a customer can place an order on account. It needs all of these: terms other than Immediate, credit limits on for the company, a credit limit above 0, no overdue posted invoice, and available credit at least `amount`. Available credit is the limit less open receivables and confirmed, uninvoiced orders: the same figures as the My Portal credit card. Open backorders aren't counted because they have nothing to invoice until released. The reason text only shows the available amount when `show_figures` is set, for roles that can see credit.

- **Contact warning.** A contact with its own credit limit and no customer payment terms for the current company shows a warning at the top of its form (`int_terms_warning`), because checkout won't offer Pay on Account. The Purchase "Payment Terms" field has the same label but is for vendor bills.

## My Portal invoices

- **Statuses** (`account.move._int_portal_status`, `_int_portal_status_domain`): Overdue after the due date; Due Now when the due date is this calendar month (Net 10th: the 1st to the 10th); Unpaid when it's due later; Credit for an open credit note; Paid when fully paid or In Payment. The list sorts in that order, oldest due date first (Paid newest first), and the Filter By dropdown has All plus each status. Odoo's own `?filterby=overdue_invoices` link from the My Portal tile lands on Overdue.
- **Pay Selected.** Users who can pay (Owner, Buyer, Accountant) get a tick box on each open invoice and a Pay Selected button with the running total (`static/src/interactions/batch_pay.js`). `/my/invoices/pay` shows the invoices, their balances and the total, then Odoo's card form. `/my/invoices/pay/transaction/<ids>` rechecks the selection and the amount before charging and creates one transaction linked to every invoice; Odoo's `account_payment` reconciles the payment against each invoice in full. Only the dealer's own (commercial partner) posted, open invoices on the website's company are accepted. No partial or custom amounts.
- **Credit and terms card** (SPEC decision 70). When the credit card is hidden only because the dealer has no credit limit (company uses credit limits; Owner, Accountant or Buyer of an approved dealer; never staff), My Portal and the invoice list show "Interested in credit and terms?" instead: progress toward an account open 90 days (days since the dealer's company contact was created) and 10 confirmed orders on this company (quotations and cancelled orders don't count), then "Contact your sales rep to apply." The thresholds are `CREDIT_INTEREST_DAYS` and `CREDIT_INTEREST_ORDERS` in `models/res_users.py`; meeting them changes nothing by itself. `res.users._int_portal_credit_interest()`.
- **Roles.** Buyers see and pay invoices and see credit and store credit (SPEC decision 62); the invoice record rules allow Owner, Buyer and Accountant.

## Decisions made during build

- Payment reminder emails (SPEC decision 77) are four email templates in code; staff create the follow-up levels by hand, because levels belong to one company and creating them in code would mean picking a company by ID. Each email finds its own invoices (posted, unpaid, due today or earlier, on the current company), total and links instead of relying on what Odoo's follow-up passes in, since the Enterprise follow-up source wasn't available to check. Net 10th is matched by its XML ID, `int_account_customizations.payment_term_net_10th`.
- Due Now is "due this calendar month" rather than a fixed number of days, so Net 10th invoices turn Due Now on the 1st and Overdue on the 11th, matching the planned 1st-of-month statement (SPEC decision 62).
- Pay Selected uses Odoo's multi-invoice transaction (the same one as its own Pay Overdue page) instead of custom reconciliation. The amount is always the sum of the balances, recomputed on the server.
- An order over the available credit is paid by card. A temporary override is parked until after go-live (SPEC Section 11).

- Net 10th late fee and due-date reminder (SPEC decision 79): Net 10th only (matched by XML ID); one late-fee invoice per customer per month for the balance past due, never charging a late fee again, nothing under $1, credit notes not subtracted. The fee is due right away, so an unpaid fee keeps ordering on account closed. Turning the setting on records today as the last run, so it can't charge for a month already under way; the Settings buttons run it by hand for testing.

- Monthly statement (SPEC decision 81): customers on account terms with an open invoice only; all open invoices listed, credit notes left out; Pay All only when they're in one currency. Separate setting from late fees so either can run alone.

## Payment reminder emails (manual setup)

Templates: Payment Reminder: Payment Due / Past Due / Past Due Reminder / Final Notice
(model Contact). In Accounting → Configuration → Follow-up Levels, for RV Solar & Battery:

| Description | Remind (days after due date) | Email Template |
|---|---|---|
| Payment Due | 0 | Payment Reminder: Payment Due |
| Past Due | 1 | Payment Reminder: Past Due |
| Past Due Reminder | 6 | Payment Reminder: Past Due Reminder |
| Second Past Due Reminder | 11 | Payment Reminder: Past Due Reminder |
| Final Notice | 18 | Payment Reminder: Final Notice |

Tick Email and Automatic on each. Templates are kept in code: edits made in Odoo are replaced
on the next module update, so change `data/followup_mail_templates.xml` instead.

## Net 10th late fees (SPEC decision 79)

Settings → Invoicing → **Net 10th Late Fees** (per company), with the percent (1.5).
Scheduled action "Net 10th: payment reminder (7th) and late fees (11th)" runs daily and acts
once a month each. Template: Payment Reminder: Due on the 10th (Net 10th), sent by that action
(not a follow-up level). Late-fee invoices use the **Late Fee** product (LATE-FEE): set its
Income Account if late fees should post to their own account. For testing, Settings has
**Send Payment Reminders Now** and **Post Late Fees Now**.

## Monthly statement (SPEC decision 81)

Settings → Invoicing → **Monthly Statements** (per company). Scheduled action "Monthly statements (1st)"
runs daily and sends once a month, from the 1st. Template: Monthly Statement (1st), not a follow-up level.
**Send Statements Now** sends this month's statement today (testing, or a missed month).
