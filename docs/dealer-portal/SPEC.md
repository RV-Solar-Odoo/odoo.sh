# Dealer Portal — Module Build Specification

**Project:** RV Solar & Battery dealer portal on Odoo 19 Enterprise (Odoo.sh)
**Owner:** Casey Shirts · **Builder:** in-house developer, using Claude Code
**Version:** 1.1 · November 6, 2026 (Casey's decisions on quotes, certificates, alert lists and forced logout applied)
**Go-live target:** all active modules in production by Friday, December 4, 2026

This document holds everything needed to build the dealer portal modules: architecture, conventions, a full spec for each module, how the modules interact, test plans, and ready-to-use Claude Code prompts. Keep it in the repository at `docs/dealer-portal/SPEC.md` and treat it as the source of truth. When a decision changes, update this file first, then the code.

---

## Contents

1. How to use this document with Claude Code
2. Discovery: facts to gather before writing code
3. Architecture and module map
4. Shared conventions (all modules)
5. Odoo 19 verification checklist
6. Module specs
   - 6.0 `rvsb_dealer_base`
   - 6.1 `rvsb_portal_fixes` (Tasks 2–5)
   - 6.2 `rvsb_portal_account_info` (Tasks 6–8)
   - 6.3 `rvsb_portal_orders` (Tasks 9–14)
   - 6.4 `rvsb_portal_addresses` (Tasks 15–16) + `rvsb_portal_addresses_shippo`
   - 6.5 `rvsb_portal_documents` (Tasks 17–18)
   - 6.6 `rvsb_dealer_onboarding` (Task 19)
   - 6.7 `rvsb_portal_roles` (Task 20)
   - 6.8 `rvsb_dealer_quotes` (Task 21)
   - 6.9 `rvsb_installer_locator` (Task 22)
7. Configuration-only task (Task 1: Stripe Link)
8. Cross-module interaction map
9. Testing strategy and full regression checklist
10. Decisions log (defaults in effect; confirm with Casey)
11. Parked work
12. Claude Code prompt library (one prompt per module)
13. Schedule reference

---

## 1. How to use this document with Claude Code

1. Copy `CLAUDE.md` (supplied alongside this file) to the repository root. Claude Code reads it automatically at the start of every session.
2. Put this file at `docs/dealer-portal/SPEC.md`.
3. Build **one module per Claude Code session**, in the order in Section 3. Start each session with that module's prompt from Section 12.
4. Use **plan mode first** (Shift+Tab in Claude Code, or ask "plan only, don't write code yet"). Have Claude read the spec section and the real Odoo 19 source files listed under "Touch points", then propose a file-by-file plan. Approve or correct the plan before any code is written.
5. Require Claude to **verify every Odoo template ID, controller method and field name against the actual Odoo 19 source** before inheriting it (Section 5). Names in this spec that are marked *(verify)* are best guesses from earlier Odoo versions.
6. Require tests with every module (Section 9). On Odoo.sh, push to a development branch so tests run automatically on each build.
7. When Claude makes a decision the spec does not cover, it must ask, or note it in the module's `README.md` under "Decisions made during build" and in Section 10 of this file.

Good prompt habits for this project:

- Point at the section: "Implement Section 6.3, Task 11 only." Small, scoped asks produce better Odoo code than "build the whole module".
- Paste the real error: full traceback from the Odoo.sh build log or the browser console, plus the steps to reproduce.
- Ask for the diff to be explained: "List every inherited template and xpath you added, and why each anchor is stable."
- Ask Claude to re-read Section 4 before finishing any module, then confirm each convention is met.

---

## 2. Discovery: facts to gather before writing code

Collect these on staging and record the answers in `docs/dealer-portal/DISCOVERY.md`. Several specs depend on them.

| # | Question | Where to look | Used by |
|---|---|---|---|
| D1 | Exact names of every pricelist that counts as a dealer tier | Sales → Products → Pricelists | base, fixes |
| D2 | How the "Become a Dealer" form works today: which page, which form, which model receives submissions (crm.lead, res.partner, mail message, other), and where attachments land | Website editor → form properties; recent submissions | fixes, documents, onboarding |
| D3 | Where the "Become a Dealer" button lives: website menu record, header template, portal home, or page snippet | Website → Configuration → Menus; page HTML | fixes |
| D4 | Company and website records for RV Solar & Battery vs. Nomadiq (multi-company is enabled on this database) | Settings → Companies; Website → Configuration → Websites | all |
| D5 | Name, version and vendor of the installed Shippo add-on, and the method that builds the address payload sent to Shippo | Apps; the add-on's source in the repo or vendor package | addresses_shippo |
| D6 | Other custom modules in the repo and anything they inherit in portal/website_sale (known: `website_sale_tag_groups`, the Victron E-Order stock module) | repo | all (avoid conflicts) |
| D7 | Theme in use and any customized portal templates | Website → theme; Settings → Technical → Views filtered by "portal" with `arch_fs` empty (DB-edited views) | fixes, account_info |
| D8 | Whether Accounting → Settings → "Sales Credit Limit" is on, and which partners have limits | Accounting settings | account_info |
| D9 | Installed or available apps: Helpdesk, Sign, eLearning, Blog, Loyalty, Resellers (partner directory) | Apps | various |
| D10 | Payment providers in use on the RV Solar website and whether saved cards are used | Website → Payment providers | orders (refunds) |
| D11 | How "Approved Dealer" is tracked today (tag, pricelist only, or both) | Contacts | base |

---

## 3. Architecture and module map

All modules live in one folder in the repository, for example `addons/rvsb/`, with each module in its own subfolder. Every module depends on `rvsb_dealer_base`, which holds the shared building blocks: who counts as a dealer, the portal role field and permission check, company settings, shared tile styles, and security groups.

```
rvsb_dealer_base
├── rvsb_portal_fixes            (Phase 1)
├── rvsb_portal_account_info     (Phase 2)
├── rvsb_portal_orders           (Phase 3)
├── rvsb_portal_addresses        (Phase 4)
│     └── rvsb_portal_addresses_shippo   (bridge, auto-installs when the Shippo add-on is present)
├── rvsb_portal_documents        (Phase 5)
├── rvsb_dealer_onboarding       (Phase 6; also depends on rvsb_portal_documents)
├── rvsb_portal_roles            (Phase 7; depends on every portal module above)
├── rvsb_dealer_quotes           (Phase 8)
└── rvsb_installer_locator       (Phase 8)
```

Build order: base → fixes → account_info → orders → addresses (+ shippo bridge) → documents → onboarding → roles → quotes → installer_locator.

**Why a base module.** Two concepts are used by nearly every module: "is this customer an approved dealer?" and "may this portal user do X?". Defining them once in `rvsb_dealer_base`, from day one, means:

- Every module checks permissions through one helper, so Phase 7 (roles) adds a management UI and record rules without retrofitting earlier modules.
- Until Phase 7 ships, every portal user defaults to the Owner role, so behavior is unchanged.

---

## 4. Shared conventions (all modules)

**Naming**
- Module technical names: `rvsb_<area>`. Python model names for new models: `rvsb.<thing>` (for example `rvsb.dealer.certificate`).
- New fields on existing models: prefix `rvsb_` (for example `res.partner.rvsb_address_category`).
- XML IDs: `<module>.<descriptive_name>`. Templates: `rvsb_<module>_<purpose>`.
- Routes: under `/my/...` for portal pages and `/rvsb/...` for JSON or download endpoints.

**Manifest**
- `version`: `19.0.1.0.0`, bumped on every change that alters data or views.
- `license`: `OPL-1` (or as Casey decides). `author`: RV Solar & Battery.
- Declare `assets` for CSS/JS under `web.assets_frontend`. No inline `<style>` in templates.

**Multi-company and multi-website**
- Multi-company is enabled on this database. Every setting is stored per company (`res.company` fields exposed through `res.config.settings`). Every new model holding business data has `company_id`, with the standard multi-company record rule.
- Portal pages resolve the company from `request.website.company_id`. Never hardcode a company, website, pricelist, team or user ID. Everything configurable goes in Settings → Website → Dealer Portal.

**Security**
- Portal controllers must only ever return data for the logged-in user's commercial partner (`request.env.user.partner_id.commercial_partner_id`). When `sudo()` is needed, apply it only after building a domain constrained to that commercial partner, and never pass user input straight into a domain without validation.
- Every portal route checks permissions with `rvsb_dealer_base`'s helper (Section 6.0) before rendering or acting.
- Every new model has an `ir.model.access.csv` entry for internal users, and portal access only where explicitly specified.
- File uploads: validate extension and MIME type, cap size at 20 MB per file, store as `ir.attachment` linked to the record, never as a public attachment.

**Front end**
- Inherit templates with xpaths anchored on stable attributes (`t-call`, `id`, named `t-set`, `hasclass(...)`), never on position or text. Re-check every xpath against the Odoo 19 source.
- Reuse the portal's own card and tile markup so new tiles match the existing My Portal tiles exactly. Base provides `rvsb_dealer_base.portal_tile`, a wrapper around the standard portal home entry.
- Mobile-first. Test at 375 px wide.
- All user-facing strings are translatable (`_()` in Python; plain text in QWeb is picked up automatically).

**Code quality**
- No changes to Odoo core or the Enterprise source. Everything is done by inheritance or configuration.
- No monkey-patching. Override methods with `super()`.
- Use `@api.model_create_multi` for `create` overrides; avoid N+1 queries in portal list pages (prefetch, use `read_group`/`_read_group` for counts).
- Each module ships `README.md` (what it does, settings, dependencies, decisions made during build) and `tests/`.
- Add a data migration (`migrations/19.0.x.y.z/post-migrate.py`) whenever a release changes stored data that already exists in production.

**Terminology**
- The customer account area is called **My Portal** in all user-facing text (formerly "My Account").

---

## 5. Odoo 19 verification checklist

APIs changed between Odoo 16 and 19. Before using any of these, Claude must grep the Odoo 19 source on the build (or the local source tree) and use the real name. Record findings in `docs/dealer-portal/DISCOVERY.md`.

| Item | What to verify |
|---|---|
| Portal home entries | Template used for My Portal home cards (earlier versions: `portal.portal_my_home` with `portal.portal_docs_entry`), its parameters (icon, title, text, url, placeholder_count, config_card) and how counters are computed (`_prepare_home_portal_values`) |
| Security page | Template and route for "Connection & Security" (earlier: `/my/security`, `portal.portal_my_security`), field names for old/new passwords |
| Password reset | `auth_signup` reset template and field names (`password`, `confirm_password`) |
| My Orders | Controller in `sale/controllers/portal.py`: `portal_my_orders`, `_prepare_sale_portal_rendering_values`, `_prepare_orders_domain`, `_get_sale_searchbar_sortings`, searchbar input/filter hooks; templates `sale.portal_my_orders`, `sale.portal_my_quotations` |
| Cart API | Odoo 19 refactored cart methods. Find the current method that adds a product and quantity to the website order (earlier: `sale.order._cart_update`) |
| Portal reorder | Website setting and route for reorder from portal |
| Addresses | Portal address book route/template and the checkout address form (Odoo 18 added a `/my/addresses` page); the controller methods that validate and write address fields |
| Users and groups | Field name for a user's groups (`groups_id` was renamed in recent versions; check `res.users`), and how groups are categorised (privileges vs. categories) |
| SQL constraints | Odoo 19 declaration style for constraints (`models.Constraint` vs `_sql_constraints`) |
| List views | `<list>` tag (renamed from `<tree>` in Odoo 18) |
| View modifiers | `invisible=`/`readonly=` Python expressions (no `attrs`) |
| Activity plans | `mail.activity.plan` model, its `res_model` field and how plans are launched in code |
| Loyalty eWallet | `loyalty.program` with `program_type='ewallet'`, `loyalty.card.points`, and the history model (`loyalty.history` in recent versions) for adding balance |
| Payment refunds | Refund wizard on `account.payment` / `payment.transaction` for providers that support refunds (Stripe) |
| Sign | `sign.template` / `sign.request` creation API and roles |
| Credit limit | `res.partner.credit_limit`, `use_partner_credit_limit`, `credit`, `credit_to_invoice`; company flag `account_use_credit_limit` |
| Delivery tracking | `stock.picking.carrier_tracking_ref`, `carrier_tracking_url` |
| eLearning | `slide.channel` visibility/enroll fields and the method to add members |
| Resellers | Partner directory module (`website_crm_partner_assign`), `res.partner.grade_id`, publication flag and route |
| Commercial fields | Whether `property_product_pricelist` and the new `rvsb_*` partner fields sync from the company to child contacts (`_commercial_fields`) |

---

## 6. Module specs

Each module spec follows the same layout: **Purpose · Depends · Settings · Data model · Behavior · Routes and templates · Backend UI · Security · Interactions · Edge cases · Tests · Acceptance (Casey's sign-off list)**.

---

### 6.0 `rvsb_dealer_base`

**Purpose.** Shared foundation: dealer status, portal roles and the permission check, company-level settings, shared tile markup and CSS, and the website-menu visibility control.

**Depends:** `base`, `portal`, `website`, `sale`, `product`.

**Settings (Settings → Website → Dealer Portal; stored on `res.company`)**

| Field | Type | Meaning |
|---|---|---|
| `rvsb_dealer_pricelist_ids` | m2m `product.pricelist` | Pricelists that count as dealer tiers (Discovery D1) |
| `rvsb_dealer_tag_id` | m2o `res.partner.category` | "Approved Dealer" tag. Created by data file if missing (noupdate) |

**Data model**

`res.partner` (new fields):

| Field | Type | Notes |
|---|---|---|
| `rvsb_is_approved_dealer` | Boolean, computed, stored, not synced to children directly | True when the **commercial partner** has the Approved Dealer tag OR its pricelist is in `rvsb_dealer_pricelist_ids` for the partner's company. Recompute on changes to `category_id`, `property_product_pricelist`, `parent_id` (depends through `commercial_partner_id`). Because the pricelist is company-dependent, compute in the context of the website's company; also expose a non-stored helper `_rvsb_is_dealer(company)` that always computes fresh |
| `rvsb_portal_role` | Selection: `owner`, `buyer`, `accountant`, `viewer`. Default `owner` | Role of this contact when it logs into the portal. Only meaningful on contacts that have a portal user. Not a commercial field |

`website.menu` (new field):

| Field | Type | Notes |
|---|---|---|
| `rvsb_visibility` | Selection: `all` (default), `non_dealers`, `dealers` | Inherit the menu rendering template so a menu is skipped when the condition fails for the current visitor. Public visitors count as non-dealers |

**Permission helper**

In `res.users` (or a mixin on `res.partner`), add:

```python
RVSB_PERMISSIONS = {
    'view_orders':        {'owner', 'buyer', 'accountant', 'viewer'},
    'place_orders':       {'owner', 'buyer'},
    'cancel_orders':      {'owner', 'buyer'},
    'pin_orders':         {'owner', 'buyer'},
    'upload_po':          {'owner', 'buyer'},
    'export_orders':      {'owner', 'buyer', 'accountant'},
    'manage_addresses':   {'owner', 'buyer'},
    'view_invoices':      {'owner', 'buyer', 'accountant'},
    'make_payments':      {'owner', 'buyer', 'accountant'},
    'view_credit':        {'owner', 'buyer', 'accountant'},
    'view_store_credit':  {'owner', 'buyer', 'accountant'},
    'manage_certificates':{'owner', 'accountant'},
    'export_pricing':     {'owner'},
    'view_resources':     {'owner', 'buyer', 'accountant', 'viewer'},
    'submit_tickets':     {'owner', 'buyer', 'accountant'},
    'create_quotes':      {'owner', 'buyer'},
    'manage_users':       {'owner'},
}

def rvsb_can(self, permission) -> bool
```

- Internal users always return True (staff testing as themselves).
- Public user returns False for everything.
- Portal users: look up `self.partner_id.rvsb_portal_role` (default `owner`) in the table.
- Add a controller helper `rvsb_require(permission)` that raises `werkzeug.exceptions.Forbidden` (or redirects to `/my` with a flash message) when the check fails. Every module's routes call it.
- In QWeb, templates call `request.env.user.rvsb_can('...')` to hide UI elements.
- Keep the table in one place; Phase 7 reads and extends it. If Casey changes the role matrix (Section 10), change it only here.

**Shared front end**
- `rvsb_dealer_base.portal_tile`: a QWeb template rendering one card identical to the standard My Portal home card, with params `icon`, `title`, `text`, `url`, and optional `badge`. Every module uses it for new tiles.
- `static/src/scss/rvsb_portal.scss`: shared styles (tile grid, status pills, credit bar colours, empty states).

**Alert lists (who gets notified)**

Casey's requirement: staff choose who receives each kind of alert by ticking people from a list of everyone in the company, and can add or remove people or whole groups at any time without code.

New model `rvsb.alert.list` (one record per alert type, per company):

| Field | Type | Notes |
|---|---|---|
| `name` | Char | e.g. "Cancellation requests" |
| `code` | Selection, unique per company | `cancel_request`, `help_return`, `help_warranty`, `help_feedback`, `help_part`, `cert_review`, `application_review`, `installer_listing` |
| `company_id` | m2o `res.company` | |
| `user_ids` | m2m `res.users`, domain internal users of the company | Shown with the `many2many_checkboxes` widget: every internal user listed with a tick box |
| `group_ids` | m2m `res.groups` | Optional: tick a whole group (e.g. "Sales / Administrator"); every member is included automatically, including people added to that group later |
| `extra_emails` | Char | Optional comma-separated addresses (shared inboxes such as orders@) |
| `notify_mode` | Selection: `activity_and_email` (default), `email_only`, `activity_only` | |
| `recipient_user_ids` | m2m computed (not stored) | `user_ids` ∪ users of `group_ids`, active and internal only |

- Data file creates the eight lists for each company (noupdate), empty. Settings → Website → Dealer Portal shows a "Notifications" block with one line per list ("Cancellation requests — 3 people, 1 group, orders@… → Edit") opening the list form.
- Menu: Sales → Configuration → Dealer Portal Alerts (list of all eight, editable by `group_rvsb_dealer_manager`).
- Helper `self.env['rvsb.alert.list']._rvsb_notify(code, record, summary, body, company)`: creates one To-Do activity per recipient user (deadline today) and/or sends one email to all recipients plus `extra_emails`, per `notify_mode`. Adds recipient users as followers of the record. Every module calls this helper; no module stores its own list of users.
- If a list resolves to nobody, fall back to the record's salesperson, then to the company's email, and log a warning.

**Security groups**
- `rvsb_dealer_base.group_rvsb_dealer_manager` ("Dealer Portal Manager", implies `base.group_user`): approves applications and cancel requests, reviews certificates, approves installer listings. Assign to sales management.

**Tests**
- Dealer flag: tag only, pricelist only, both, neither; child contact inherits from company; multi-company pricelist case.
- `rvsb_can` matrix: every permission × every role, plus internal and public users.
- Menu visibility for public, retail portal, dealer portal.
- Alert lists: recipients from ticked users plus group members (including a user added to the group later), archived/portal users excluded, extra emails included, fallback when empty, each notify mode.

**Acceptance**
- No visible change for users. Settings page shows the Dealer Portal section with the two fields.

---

### 6.1 `rvsb_portal_fixes` (Tasks 2–5)

**Purpose.** Password field fix, security-page rename, hide Become a Dealer for approved dealers, and the Help & Feedback hub.

**Depends:** `rvsb_dealer_base`, `auth_signup`, `portal`, `website`, `helpdesk`.

**Settings (per company)**

| Field | Type | Meaning |
|---|---|---|
| `rvsb_help_team_id` | m2o `helpdesk.team` | Superseded by decision 20. Use the existing teams, one per kind. Do not create "Dealer Support". |
| `rvsb_ticket_type_return_id` | m2o `helpdesk.ticket.type` | "Return" |
| `rvsb_ticket_type_warranty_id` | m2o `helpdesk.ticket.type` | "Warranty Claim" |
| `rvsb_ticket_type_feedback_id` | m2o `helpdesk.ticket.type` | "Feedback" |
| `rvsb_ticket_type_part_id` | m2o `helpdesk.ticket.type` | "Part Request" |

Data file (noupdate): create the four ticket types if they don't exist.

**Task 2 — Blank password fields**
- Inherit the reset-password template and the portal change-password template (Section 5).
- On new-password inputs: `autocomplete="new-password"`, `value=""`. On the current-password input: `autocomplete="current-password"`, `value=""`.
- Make sure no default value is rendered from `qcontext`.
- If the asterisks persist, check the browser devtools for an autofill extension and confirm the HTML `value` attribute is empty. Document the finding in the README.

**Task 3 — Rename**
- Change the home card title and the page heading from "Connection & Security" to "Password & Security". Use xpath on the title attribute/text node of the card and the `<h3>`/breadcrumb of the page; also update the breadcrumb.
- Check for the string in the theme's customized views (Discovery D7).

**Task 4 — Hide Become a Dealer**
- Depending on Discovery D3:
  - **Website menu:** set `rvsb_visibility = 'non_dealers'` on the menu record (data file or documented manual step; prefer a manual step documented in the README, since menu IDs differ per database).
  - **Template or snippet button:** wrap it in `t-if="not request.env.user.partner_id.rvsb_is_approved_dealer"`.
- Pending applicants (not yet approved) still see it.

**Task 5 — Help & Feedback**

*Entry point.* For approved dealers with the `submit_tickets` permission, show a "Help & Feedback" button in the same spot Become a Dealer used (menu with `rvsb_visibility = 'dealers'`, or the same template slot) and a "Help & Feedback" tile on My Portal home.

*Hub page.* `GET /my/help`, title "Help & Feedback". Four tiles using `rvsb_dealer_base.portal_tile`, the same size and shape as the My Portal tiles, each with a title and a 1–2 line description of what the option does. Starter copy (Casey approves on staging):

| Tile | Description |
|---|---|
| Start a return | Return unused or incorrect items from an order. We'll review it and send return instructions. |
| Start a warranty claim | Report a product that has failed. Include the serial number and photos so we can process it quickly. |
| Website & operations feedback | Something broken, confusing or slow — on the site, in shipping, billing or anything else? Tell us and we'll fix it. |
| Request a part we don't stock | Need something we don't carry? Tell us what it is and roughly how many you use per year. |

*Forms.* `GET/POST /my/help/<kind>` where kind ∈ `return`, `warranty`, `feedback`, `part`. Built as module templates posting to the module's own controller (not the website form builder), so fields, validation and prefill stay in code.

| Kind | Fields (required marked *) |
|---|---|
| return | Order* (dropdown of the dealer's confirmed orders, last 24 months), product/SKU* (dropdown filtered to the chosen order's lines, populated via JSON route), serial number, quantity*, reason* (select: wrong item, damaged in shipping, ordered in error, other), details, photos (up to 5 images) |
| warranty | Order (dropdown, optional), product/SKU* (text or dropdown), serial number*, install date*, description of failure*, photos/video (up to 5 files, images or mp4/mov) |
| feedback | Area* (select: website, ordering, shipping, billing, other), description*, screenshot (up to 3 images) |
| part | Manufacturer*, part number or description*, estimated quantity per year, link |

*On submit.* Create `helpdesk.ticket` with:
- `team_id` = setting; `ticket_type_id` = setting for the kind;
- `partner_id` = the logged-in contact (so replies go to the person who asked); `partner_email` from the user;
- `name`: "[Return] SO1234 – Victron MultiPlus-II 12/3000" (pattern `[<Kind>] <order or area> – <product or short text>`);
- `description`: an HTML summary of all fields;
- attachments linked to the ticket;
- for return/warranty with an order, also post a note on the `sale.order` linking the ticket;
- notify the matching alert list (`help_return`, `help_warranty`, `help_feedback`, `help_part`) via `_rvsb_notify`; its users are added as ticket followers. If the list has exactly one user, also set them as the ticket's assignee; otherwise leave assignment to Helpdesk's team rules.

Then show a confirmation page with the ticket reference and a link to the ticket in the portal (Helpdesk provides `/my/tickets`). The confirmation email comes from Helpdesk's stage template on the "New" stage; document that configuration in the README.

*Validation.* Server-side checks for required fields, order ownership (the order must belong to the commercial partner), file type/size, and a CSRF token. Rate-limit to 10 tickets per user per hour.

**Security.** Routes require login plus `submit_tickets`. The order and product dropdown JSON route returns only the commercial partner's orders.

**Interactions.** The dealer flag comes from base (Phase 6 approval sets the tag, which flips the button). Phase 7 roles hide the hub for Viewers.

**Edge cases.** A dealer with zero orders: the Return form shows "No orders found — use Feedback instead". The helpdesk team is not configured: hide the hub and log a warning.

**Tests.** Password templates render empty values; rename present in both places; button visibility for retail/pending/approved; each form creates the correct ticket type and team; rejects an order belonging to another partner; attachment limits.

**Acceptance.** As listed in the Kickoff Guide, Tasks 2–5.

---

### 6.2 `rvsb_portal_account_info` (Tasks 6–8)

**Built in the existing app modules.** Tracking is `int_sale_customizations`. The sales rep and `res.partner.int_portal_role` are `int_contacts_customizations`. Credit is `int_account_customizations`. The `rvsb_*` module is not created. The store-credit slot id is `int_account_cards`. Portal role defaults to Owner. Owner, Buyer and Accountant see credit (Buyer since decision 62). Viewer does not. Credit (Task 8) is shown only to approved dealer companies (the shop's pricelist rule, see D11). Internal users always see it. The visibility check is `res.users._int_portal_can_view_credit` in `int_account_customizations`, the one place to extend for roles.

**Purpose.** Tracking links in My Orders, assigned sales rep, and credit limit/usage on My Portal.

**Depends:** `rvsb_dealer_base`, `sale_stock`, `stock_delivery` (verify name; earlier `delivery`), `account`.

**Task 6 — Tracking column**
- Add a "Tracking" column to the My Orders list. On the order page, use Odoo's delivery list instead of a second shipments block. Show every outgoing delivery, not only the latest 3, and render tracking numbers there with the same link rules. A Partial pill sits on that heading when some deliveries are still open.
- For each order: outgoing pickings (`picking_ids` filtered to `picking_type_code == 'outgoing'`, state `done`) that have `carrier_tracking_ref`. Render one link per picking: text = tracking number, href = `carrier_tracking_url` (open in new tab, `rel="noopener"`). If the URL is empty, show the number as plain text.
- An order with tracking refs separated by commas in one picking: split and render each.
- Unshipped: "—". Partially shipped: links for shipped pickings plus a "Partial" pill.
- Performance: compute in one pass over the page's orders with prefetching. No per-row queries.

**Task 7 — Sales rep card**
- Source: `commercial_partner_id.user_id` (salesperson on the company contact).
- Card on My Portal home (top of page, above the tiles): "Your Sales Rep", name, email (`mailto:`), phone (`tel:`), from the user's related partner (`work_phone`/`phone`, `email`). Avatar if available.
- Hidden when no salesperson is set.

**Task 8 — Credit card**
- Visible when the company has credit limits enabled AND the commercial partner has a limit > 0 AND the user has `view_credit`.
- Values (company currency, computed with sudo on the commercial partner only):
  - **Limit** = `credit_limit` (respecting `use_partner_credit_limit` and the company default; verify how Odoo 19 resolves the effective limit)
  - **Used** = `credit` (open receivable balance) + `credit_to_invoice` (confirmed, not-yet-invoiced order amounts)
  - **Available** = max(limit − used, 0); if used > limit, show "Over limit by $X" in red
  - **Usage %** = used / limit
- Display: three dollar figures plus a horizontal bar. Colors: green below 75%, amber 75–90%, red above 90%. Caption: "Includes open invoices and confirmed orders not yet invoiced. Updated in real time."
- Placement: My Portal home, next to the sales rep card; also at the top of the invoices page.

**Security.** All values computed server-side for the user's own commercial partner. No new routes.

**Interactions.** Phase 3 adds store credit display beside the credit card (orders module renders it into a slot Accounting Customizations provides: an empty `<div id="int_account_cards"/>` container other modules can xpath into). Phase 7 hides the credit card for Buyers and Viewers.

**Edge cases.** Multi-currency: if the partner trades in another currency, show the company-currency figures and a note. Negative receivable (customer has credit): treat as 0 used plus a "Credit on account: $X" line.

**Tests.** Tracking: none, one, multiple pickings, missing URL. Rep: set and unset. Credit: under, near and over the limit; no limit; limits disabled; values match the backend partner form to the cent.

---

### 6.3 `rvsb_portal_orders` (Tasks 9–14)

**Purpose.** Make My Orders usable at hundreds of orders: search and filters, backorders, cancellation requests with store-credit refunds, pinned orders, export, PO upload.

**Depends:** `rvsb_dealer_base`, `rvsb_portal_account_info`, `sale_stock`, `website_sale`, `sale_loyalty`, `account_payment`, `payment`.

**Settings (per company)**

| Field | Type | Meaning |
|---|---|---|
| `rvsb_store_credit_program_id` | m2o `loyalty.program` (domain `program_type = 'ewallet'`) | The "Store Credit" eWallet program |
| `rvsb_store_credit_product_id` | m2o `product.product` | Product used for store-credit top-up invoices (the eWallet program's top-up product) |
| `rvsb_max_pinned` | Integer, default 5 | Pin limit |

**Task 9 — Search and filters**
- Extend the My Orders controller's search inputs (verify hook names, Section 5). Searchbar options:

| Search in | Domain (always ANDed with the portal's own partner domain) |
|---|---|
| Order # | `name ilike` |
| PO # | `client_order_ref ilike` |
| Ship-to | `partner_shipping_id.name`, `.street`, `.city`, `.zip` ilike (OR) |
| Product / SKU | `order_line.product_id.default_code` or `.name` ilike |
| Serial # | `picking_ids.move_line_ids.lot_id.name` ilike |
| All | OR of the above |

- Date range: `date_from`/`date_to` inputs filtering `date_order`.
- Status filter: All, Open (not fully delivered), Shipped, Backordered, Cancelled, Cancellation requested.
- Sort: newest (default), oldest, order #, total.
- Keep search/filter in the query string so paging and export keep them.
- Serial search: run the lot search with sudo, restricted to pickings whose `sale_id.partner_id` is a child of the commercial partner, then filter orders by the resulting IDs. Never expose lots belonging to another customer.
- Performance target: under 2 seconds on 300+ orders. Add database indexes only if profiling shows the need (`index=True` on new fields only).

**Task 10 — Backorders on My Orders**
- No Deliveries tile. My Orders has a "Show backorders" tick box at the top, ticked by default. Ticked: orders with an open backorder sort to the top, under any pinned orders, with a Backordered pill. Unticked: those orders are left out. Export follows the box. `/my/deliveries` and `/my/backorders` redirect to My Orders.
- An order counts as backordered when it has an open outgoing shipment that is a backorder, or that is still open after another shipment on the order went out.
- Dealers see outgoing shipments only, never warehouse picks. The order page lists them. Detail `GET /my/deliveries/<id>`, linked from the order page, after the ownership check: status (Shipped, Backordered, or Preparation), dates, order, PO, ship-to, tracking, product lines, and a delivery slip link using the order's portal token.

**Task 11 — Cancellation requests and store credit**

*New fields on `sale.order`:*

| Field | Type |
|---|---|
| `rvsb_cancel_state` | Selection: `none` (default), `requested`, `approved`, `denied` (tracked) |
| `rvsb_cancel_reason` | Selection: `no_longer_needed`, `ordered_wrong_item`, `found_elsewhere`, `delay`, `other` |
| `rvsb_cancel_note` | Text (dealer's note) |
| `rvsb_cancel_refund_pref` | Selection: `store_credit`, `original` |
| `rvsb_cancel_requested_by` | m2o `res.users` |
| `rvsb_cancel_requested_on` | Datetime |
| `rvsb_cancel_decided_by` | m2o `res.users` |
| `rvsb_cancel_decision_note` | Text |
| `rvsb_can_request_cancel` | Boolean, computed (not stored) |

*Eligibility (`rvsb_can_request_cancel`):* state is `sale` (or `sent` if paid online), no outgoing picking is `done`, no outgoing picking is in a "packed/ready and labels printed" state if that is detectable (otherwise ignore), `rvsb_cancel_state` in (`none`, `denied`), and the user has `cancel_orders`.

*Dealer flow (portal):*
1. "Request cancellation" button on the order detail page and in the row's action menu.
2. Modal or page: reason (required), note, refund preference radios — **Store credit** (listed first, with helper text "Applied instantly to your next order once approved") and **Original payment method**. If the order is unpaid (credit terms or not yet paid), hide the refund choice.
3. Submit sets `rvsb_cancel_state = 'requested'` plus the request fields, posts a chatter message, and shows the order with a "Cancellation requested — we'll confirm shortly" pill. **Nothing is cancelled and nothing is refunded at this point.**

*Staff alert:* call `_rvsb_notify('cancel_request', order, ...)` (base alert lists); the order's salesperson is always added as well. The email subject is "Cancel request: SO1234 – <Dealer>" and the body includes order status, picking states and payment status.

*Backend:* on the sale order form, a banner when `rvsb_cancel_state = 'requested'` with buttons **Confirm cancellation** and **Deny** (visible to `group_rvsb_dealer_manager` and sales managers). A filter "Cancellation requested" in the Sales order list view.

*Confirm cancellation (server action):*
1. Re-check that no outgoing picking is done. If one is, block with a message.
2. Cancel the order using the internal cancel method (Odoo's `_action_cancel`, verify), which cancels open pickings.
3. Handle money:
   - **Not paid, not invoiced:** nothing further.
   - **Invoiced, not paid:** create and post a full credit note (reversal) for the open invoice(s) and reconcile it with the invoice.
   - **Paid, refund to original:** create and post a credit note; then refund the payment through the provider's refund flow (Stripe supports refunds through Odoo's payment refund wizard; verify the API). If the payment was not made through a refundable provider (check, bank transfer), create an activity for accounting to refund manually.
   - **Paid, refund as store credit:** create and post a credit note. Then create and post an invoice for the store-credit top-up product for the same amount and reconcile it against the credit note (receivable nets to zero; the liability moves to the eWallet product's income/liability account). Then add the amount to the partner's eWallet card in the Store Credit program (create the `loyalty.card` for the commercial partner if none exists) and record a history line "Refund – SO1234". **Have the accounting setup reviewed by Casey's accountant before go-live; see Section 10.**
   - Staff can override the dealer's refund preference with a selection on the confirm wizard.
4. Set `rvsb_cancel_state = 'approved'`, the decision fields, and post to chatter.
5. Email the dealer (template `rvsb_portal_orders.mail_cancel_approved`) with the refund method and amount.

*Deny:* wizard with a required note. Sets `denied`, emails the dealer (template `mail_cancel_denied`) with the note, closes the activities. The order continues normally. The dealer may request again later (state `denied` allows it).

*Store credit display:* a "Store credit" card in the `int_account_cards` slot showing the eWallet balance (users with `view_store_credit`). The eWallet must be configured to be usable at checkout (sale_loyalty handles application at checkout).

*Shipping race condition:* if staff start picking an order with a pending cancel request, show a warning banner on the picking ("Cancellation requested by customer") so the warehouse holds it. Add a related field on `stock.picking` for this.

**Task 12 — Pinned orders**
- Pins are per user: `res.users.rvsb_pinned_order_ids` (m2m `sale.order`), max `rvsb_max_pinned` (default 5).
- Superseded by decision 33 (favorite orders). Original: pin/unpin icon on each row and on the order page (JSON route `POST /rvsb/orders/<id>/pin`, checks ownership and `pin_orders`). A 6th pin returns a message: "You can pin up to 5 orders. Unpin one first."
- Pinned orders stay in the main My Orders list and sort to the top. The selected sort still applies within the pinned rows and within the rest. Search and filters apply to pinned orders the same as the other rows.
- "Reorder" button on pinned rows and the order page: use Odoo's built-in portal reorder (enable the website setting; verify route). If not available in Odoo 19, add each line to the cart at current price through the current cart API, skip unavailable or unpublished products, and show a notice listing skipped items.

**Task 13 — Export**
- Route `GET /rvsb/export/orders?format=xlsx|csv&<current filters>`; route `GET /rvsb/export/addresses?format=xlsx|csv`.
- Orders export: one row per order line. Columns: Order #, Order date, PO #, Status, Ship-to name, Ship-to address (one cell), SKU, Product, Qty ordered, Qty delivered, Unit price, Line subtotal, Order total, Tracking #s, Serial #s (comma-separated, from done move lines for that product).
- Addresses export: Name, Category (business/customer), Commercial/Residential, Dock, Forklift, Street, Street 2, City, State, ZIP, Country, Phone, Email.
- XLSX via `xlsxwriter` (bundled with Odoo); CSV UTF-8 with BOM so Excel opens it correctly. Filename `orders_<YYYY-MM-DD>.xlsx`.
- Applies the same domain and filters as the list. Cap at 10,000 rows with a message if exceeded.
- Permissions: `export_orders`; addresses export requires `manage_addresses`.

**Task 14 — Upload a PO**
- Page `GET /my/po-upload` (tile "Upload a PO", also a button on My Orders). Requires `upload_po`.
- Downloadable template `GET /my/po-template.xlsx` with columns: `SKU`, `Qty`, and an optional header cell for `PO Number`.
- **Spreadsheet (.xlsx or .csv):** find the header row by the words dealers use (SKU, Part Number, Item #, Item Code, Material, Manufacturer Part Number, Supplier Part Number, Coupa's source-part-num, Barcode, UPC, Qty, Quantity, Quantity Ordered, Order Quantity). A blank cell falls through to the next part column on that row. A part number inside a longer item name still matches. Totals, freight, and comment rows are not lines. The PO number is the cell beside or directly under its label, or a PO Number column. Match each part number to `default_code`, then the barcode, ignoring spaces, dashes, and case. The product must be `sale_ok`, published on the current website, and allowed for the company. Show a review page before anything is added to the cart: the dealer changes a quantity, leaves a line off, and can replace what is already in the cart. Confirm adds the kept lines with the current cart API, sets `client_order_ref` from the PO number, marks the order `int_uploaded_po`, and attaches the file as a private attachment. That file stays on the order when checkout confirms it, in the quotation chatter and as a download on the order page. My Orders has a PO # column for those orders. Prices on the file are not used; the cart uses the current store price.
- **PDF with text:** same review. A token is a line only when it equals a part number or barcode we sell. The quantity is the number in front of Units, EA, or pcs, including `1.00 Units` on an order PDF. Otherwise it is the whole number before the price, so a voltage or a model number in the description, and the price itself, are not the quantity. A quantity that wraps under the description, after a note such as Backorder, still belongs to that part. An order number (`Order # S00691`) and an ordinal (`10th`) are not parts. A voltage wrapped onto its own line, such as 120V, is not listed as a part. The built-in reader does not use a language model.
- **Claude, when an Anthropic API key is set** (`int_sale.anthropic_api_key`, Settings → Website → Purchase order reading): the upload is sent to Claude Sonnet 5.5 (`claude-sonnet-5-5`), so dealer POs in any layout are read reliably (decision 80). A PDF or a photo (JPEG, PNG, GIF, WebP) is sent as the file. A spreadsheet is sent as its cell text, because the model does not read `.xlsx` bytes. The model returns JSON: `po_number` and `lines` of `sku`, `qty`, and `description`. Those lines use the same catalog match and the same review page. The cart price is still the store price. If the key is empty, the request fails, or no lines come back, the built-in reader above is used. A photo with no key, or a photo Claude cannot read, is refused. A scanned PDF that Claude does not read still goes to the salesperson.
- **PDF with no text** (a scan): create a draft quotation for the commercial partner, attach the file, and an activity for the salesperson "Enter PO from upload". The review page can also send a text PDF to that same path.
- Limits: 10 MB, 500 rows. A code that matches two products is left unmatched.

**Security.** Every route checks ownership and the matching permission. Export streams only the user's data.

**Interactions.** Uses account_info's card slot. Phase 7 hides buttons by role. Phase 4's address fields appear in the export.

**Edge cases.** Order with multiple invoices; partially paid invoices (refund only the paid portion; credit-note the rest); a cancel request on an order that ships before staff act (confirm blocks); dealer leaves the company (pins belong to the user, so they leave with them); products archived since the original order (reorder skips them).

**Tests.** Every search field; serial isolation between customers; backorder list after a partial delivery; cancel flows: unpaid, invoiced-unpaid, paid→card (Stripe test mode), paid→store credit (balance increases, accounting nets to zero), deny, ship-before-confirm; pin limit; export columns and filters; PO upload valid/invalid SKUs, PDF path.

---

### 6.4 `rvsb_portal_addresses` (Tasks 15–16) and `rvsb_portal_addresses_shippo`

**Purpose.** Split the address book into business vs. customer (drop-ship) addresses, and record delivery-site details for accurate shipping.

**Depends:** `rvsb_dealer_base`, `website_sale`, `portal`, `stock_delivery` (verify).

**Data model — `res.partner` (address contacts):**

| Field | Type | Notes |
|---|---|---|
| `rvsb_address_category` | Selection: `business`, `customer`. Default `business` | Business location vs. customer/drop-ship |
| `rvsb_location_type` | Selection: `commercial`, `residential` | Required on new addresses created through the portal or checkout |
| `rvsb_has_loading_dock` | Boolean | Shown only when commercial |
| `rvsb_has_forklift` | Boolean | Shown only when commercial |

None of these are commercial fields; they belong to each address.

**Migration (post-install):** existing child addresses of dealer companies get `rvsb_address_category = 'business'` (Decision 4) and an empty location type (the dealer is prompted to set it the next time the address is used at checkout).

**Task 15 — Split address book**
- Portal address page (verify route, Section 5): two sections, "My business locations" and "Customer / drop-ship addresses", each with its own search box (name, street, city, ZIP) and paging (20 per page). The counts appear in the section headers.
- Each address card: name, address, category badge, location type, dock/forklift icons, Edit, "Move to business/customer" action.
- The add/edit address form gets a "This address is: My business location / A customer (drop-ship)" radio.
- Checkout address selection: show both groups under headings, business first; the search box filters both. Selecting a customer address works exactly like any delivery address.
- Requires `manage_addresses` to add, edit or move; Viewers and Accountants see read-only.

**Task 16 — Delivery details**
- Add to the portal and checkout address forms: "Commercial / Residential" (required radio) and, when commercial, checkboxes "Loading dock" and "Forklift on site" (toggled in JS; validated server-side: cleared if residential).
- On `sale.order`: related, read-only fields `rvsb_ship_location_type`, `rvsb_ship_has_dock`, `rvsb_ship_has_forklift` from `partner_shipping_id`, shown on the order form and in the checkout review step ("Commercial · Loading dock · Forklift").
- On `stock.picking`: snapshot (stored, copied at picking creation from the order's shipping address) of the same three fields, shown on the delivery form near the carrier fields and printed on the picking slip, so warehouse staff see "Residential — liftgate required" or "Commercial — dock, forklift" when quoting freight.
- Liftgate logic note on the picking: `liftgate_needed = residential OR (commercial AND NOT dock AND NOT forklift)`, as a computed boolean with a red badge.

**Bridge module `rvsb_portal_addresses_shippo`**
- `auto_install: True`, depends on `rvsb_portal_addresses` and the Shippo add-on (Discovery D5).
- Override the add-on's address payload builder so the "to" address includes Shippo's residential flag (`is_residential`) from `rvsb_location_type` (residential → True, commercial → False, unset → omit).
- If the add-on exposes no clean hook, override the narrowest method that builds the address dict and call `super()`. Document the method in the README.
- Test with a mocked Shippo request: assert the payload flag.

**Interactions.** The orders export includes these fields. The quote tool (Phase 8) can pick a customer address as the quote recipient. Blind shipping (parked) would later hang off customer addresses.

**Edge cases.** The billing/company address itself is always business and cannot be moved. Addresses created by staff in the backend default to business with no location type; checkout prompts for it.

**Tests.** Category default and move; search in each section; required location type at checkout; dock/forklift cleared when residential; picking snapshot; Shippo payload flag.

---

### 6.5 `rvsb_portal_documents` (Tasks 17–18)

**Purpose.** A Documents tab (application files, tax certificates with expirations and reminders, pricing download) and a dealer-only Resources tab.

**Depends:** `rvsb_dealer_base`, `website_sale`, `website_blog`, `website_slides`, `mail`.

**Settings (per company)**

| Field | Type | Default |
|---|---|---|
| `rvsb_cert_reminder_days` | Char | `60,30,7` |
| `rvsb_dealer_blog_id` | m2o `blog.blog` | "Dealer Bulletins" |
| `rvsb_dealer_channel_ids` | m2m `slide.channel` | Dealer training courses |

**New model `rvsb.dealer.certificate`**

| Field | Type | Notes |
|---|---|---|
| `partner_id` | m2o `res.partner`, required | Commercial partner |
| `company_id` | m2o `res.company` | Selling company |
| `cert_type` | Selection: `resale`, `sales_tax_exemption`, `other` | |
| `state_id` | m2o `res.country.state` | Issuing state |
| `cert_number` | Char | |
| `issue_date`, `expiration_date` | Date | Expiration optional (some certificates don't expire) |
| `attachment_id` | m2o `ir.attachment`, required | The file |
| `status` | Selection: `pending_review`, `valid`, `expiring` (≤ first reminder window), `expired`, `superseded`, `rejected` | Computed/stored and updated by cron |
| `replaced_by_id` / `replaces_id` | m2o self | Version history |
| `reviewed_by`, `reviewed_on` | m2o users, Datetime | |
| `reminder_sent_days` | Char | Thresholds already sent, e.g. `60,30`, to avoid duplicates |

Constraint: one active (`pending_review`/`valid`/`expiring`) certificate per partner + cert_type + state.

`res.partner` computed: `rvsb_cert_status` (worst status across active certificates) shown as a badge on the contact form and in the dealer list view.

**Task 17 — Documents tab**

Page `GET /my/documents` (tile "Documents"). Sections:

1. **Application documents.** Read-only list of attachments on the commercial partner flagged `rvsb_portal_category = 'application'` (new Selection field on `ir.attachment`, or a dedicated link model if adding a field to attachments is undesirable). Each has a view/download link through a module route that checks ownership (do not make attachments public). Phase 6 tags application files with this category on approval; for existing dealers, document a one-time backfill from wherever applications land today (Discovery D2).
2. **Tax & resale certificates.** Table: type, state, number, expiration, status pill, file link. Actions (permission `manage_certificates`): **Replace** (upload new file + number + expiration; creates a new record in `pending_review` that `replaces_id` the old one; the old one stays `valid` until staff approve the new one, then becomes `superseded`) and **Add certificate**. Staff review: `_rvsb_notify('cert_review', ...)` (base alert lists), with Approve/Reject buttons on the certificate form (Reject requires a note emailed to the dealer).
3. **Pricing.** Button "Download my pricing (XLSX)" (permission `export_pricing`). Columns: SKU, product name, category, the dealer's price (from their pricelist via the pricelist pricing method for qty 1; verify method name), MSRP if the MSRP pricelist is configured (Phase 8 setting; omit the column otherwise), stock status (in stock / ships in 5–7 days / backorder — reuse the Victron E-Order stock module's status if available, Discovery D6). Published, `sale_ok` products for the website only. Filename `pricing_<company>_<YYYY-MM-DD>.xlsx`.

**Reminder cron** (daily, 06:00 company time):
- For each active certificate with an expiration date: when days remaining ≤ a threshold not yet in `reminder_sent_days`, email the dealer (all contacts with `owner` or `accountant` role, else the company email) using template `mail_cert_expiring` ("Your <state> resale certificate expires on <date>. Upload a new one in My Portal → Documents."), notify the `cert_review` alert list, and record the threshold.
- On the day after expiration: status `expired`, email `mail_cert_expired`, activity for staff. Do not block ordering (Decision log); staff decide on tax treatment.

**Task 18 — Dealer Resources tab**

Page `GET /my/resources` (tile "Dealer Resources", permission `view_resources`, dealers only). Sections:
- **Announcements & technical bulletins:** latest 10 posts from `rvsb_dealer_blog_id`, with "View all" linking to the blog. Use blog tags "Announcement" and "Technical Bulletin" as section filters.
- **Training:** cards for each channel in `rvsb_dealer_channel_ids` with progress if enrolled.

Dealer-only enforcement:
- `blog.blog.rvsb_dealer_only` Boolean. For such blogs, override the blog controllers so non-dealers (public, retail portal) get a 404 on the blog, its posts, tags and feeds. Exclude them from the sitemap and set `noindex`. Add a record rule for portal/public on `blog.post` where `blog_id.rvsb_dealer_only = False` unless the user is a dealer (the rule domain can test `user.partner_id.rvsb_is_approved_dealer`). Remember that controllers often use `sudo()`, so the controller check is the main guard; the rule is a backstop.
- eLearning channels: set visibility to members only and enrollment to invite only (configuration). Auto-enroll the commercial partner's portal users when they become approved dealers (hook called by Phase 6 approval and a manual "Enroll all dealers" button in settings for existing dealers).

**Interactions.** Phase 6 approval tags application documents and enrolls the dealer in training. Phase 7 role checks for certificates and pricing. Phase 8 quote tool reuses the MSRP pricelist setting.

**Tests.** Certificate lifecycle (add → review → valid → expiring reminders at each threshold once → expired); replace keeps the old one valid until approved; documents of another partner return 404; pricing XLSX matches pricelist computation; dealer-only blog 404 for retail and public, accessible to dealers; sitemap exclusion.

---

### 6.6 `rvsb_dealer_onboarding` (Task 19)

**Purpose.** Replace the "move them to a new price tier" process with a tracked application: applicants get a real portal login immediately, staff work a checklist, approval sets everything in one step.

**Depends:** `rvsb_dealer_base`, `rvsb_portal_fixes`, `rvsb_portal_documents`, `website`, `portal`, `auth_signup`, `sign`, `mail`, `website_slides`.

**Settings (per company)**

| Field | Type | Meaning |
|---|---|---|
| `rvsb_application_plan_id` | m2o `mail.activity.plan` (res_model `rvsb.dealer.application`) | "Dealer Approval" plan |
| `rvsb_agreement_template_id` | m2o `sign.template` | Dealer agreement (placeholder on staging; final from Casey by Nov 30) |
| `rvsb_default_dealer_pricelist_id` | m2o `product.pricelist` | Pre-filled on the approve wizard |
| (alert list `application_review`) | base | Notified on new applications and info uploads; the plan's activities are assigned to these users unless the plan sets its own assignees |

**New model `rvsb.dealer.application`** (`mail.thread`, `mail.activity.mixin`)

| Field | Type | Notes |
|---|---|---|
| `name` | Char, sequence `DA/00001` | |
| `partner_id` | m2o `res.partner` | The applicant **company** (created on submit, `is_company=True`) |
| `contact_id` | m2o `res.partner` | The person applying (child of `partner_id`) |
| `user_id` | m2o `res.users` | The portal user created on submit |
| `company_id` | m2o `res.company` | From the website |
| Business fields | | Copy the current form fields exactly (Discovery D2): legal business name, DBA, EIN, business type, years in business, website, phone, address, resale/tax certificate number and state, business license number, expected monthly volume, how they heard about us, notes |
| `attachment_ids` | m2m `ir.attachment` | Uploaded documents (certificate, license, other) |
| `stage` | Selection: `received`, `under_review`, `info_requested`, `approved`, `rejected` (tracked) | |
| `portal_status` | Computed: `received` → "Received", `under_review`/`info_requested` → "Under review", `approved` → "Approved", `rejected` → "Not approved" | What the dealer sees |
| `checklist_done` | Boolean, computed | True when no plan activities remain open and the sign request is completed |
| `sign_request_id` | m2o `sign.request` | |
| `approved_by`, `approved_on` | | |
| `pricelist_id`, `credit_limit`, `salesperson_id` | Set at approval | |
| `rejection_reason` | Text | |

**Applicant flow (website)**
1. Replace or extend the current Become a Dealer form (Discovery D2) with a module-owned form at `/dealer/apply` (keep the old URL redirecting to it). Fields as today, plus **Email** and **Password / Confirm password** (minimum 8 characters).
2. If the email already has a user: ask them to log in first, then prefill the form; the application links to the existing user.
3. On submit (in one transaction): create the company partner and contact, create the portal user via the standard signup method (verify; the user must be portal, not internal), create the application, attach files (category `application`), launch the activity plan, log the user in, and redirect to `/my/application`.
4. Auto-reply email (template `mail_application_received`): "Thanks — your application DA/00042 is in. Log in any time at <url> to see its status." This replaces the old auto-reply that pointed to a messaging portal without an account.

**Applicant view (`/my/application`)**
- Status pills: Received → Under review → Approved (Decision 1: simple status only; the internal checklist stays internal).
- Uploaded documents list.
- When `info_requested`: a message box showing staff's request and an upload form; submitting attaches files to the application, posts in chatter, moves the stage back to `under_review` and notifies the reviewer.
- A My Portal home tile "Dealer application" shows while the application is not approved.

**Staff flow (backend)**
- Menu: Sales → Dealers → Applications (list, kanban by stage, form). Default filter: open applications. Columns: name, company, contact, date, stage, open activities count, days waiting.
- On create: the plan creates four activities: **Verify address · Verify sales tax certificate · Verify business license · Signed dealer agreement**. Plan contents are configuration, so staff can add steps later without code.
- Button **Send dealer agreement**: creates a `sign.request` from the template with the contact as signer; on completion (hook on sign request state), mark the "Signed dealer agreement" activity done automatically and attach the signed PDF to the partner with category `application`.
- Button **Request more info**: wizard with a message (required) and a checklist of items; sets `info_requested`, emails the applicant (template `mail_application_info_requested`) with a link to `/my/application`.
- **Approve** button visible only when `checklist_done`. Wizard fields: price tier (pricelist, required, domain = dealer pricelists), credit limit, salesperson, payment terms (optional), "Enroll in dealer training" (checked). On confirm:
  1. Set the pricelist on the company partner (company-dependent property in the website's company), `credit_limit` + `use_partner_credit_limit`, `user_id`, payment terms.
  2. Add the Approved Dealer tag (base recomputes `rvsb_is_approved_dealer`).
  3. Set the applicant's `rvsb_portal_role = 'owner'`.
  4. Tag application attachments for the Documents tab; create `rvsb.dealer.certificate` records from the certificate details in the application (status `valid`, reviewed by the approver).
  5. Enroll in dealer training channels (documents module hook).
  6. Set stage `approved`, email `mail_application_approved` (welcome, sales rep contact, link to My Portal and Dealer Resources).
- **Reject**: wizard with a reason (internal) and an optional message to the applicant; email `mail_application_rejected`. The user remains a retail portal user.

**Migration of existing applications.** A server action or one-time script (documented in the README) that creates `rvsb.dealer.application` records for pending applicants from today's source (Discovery D2), creates their portal users without passwords (they receive a "set your password" invitation), and launches the plan.

**Interactions.** Approval flips Become a Dealer → Help & Feedback (base + fixes), populates Documents (documents), enrolls training (documents), sets credit and rep cards (account_info), sets the Owner role (roles).

**Edge cases.** Duplicate application from the same company (same EIN or email domain): warn staff on the form with a link to the earlier one. Sign request declined: activity stays open, reviewer notified. Approver forgets training enrollment: settings button to enroll all dealers.

**Tests.** Signup creates exactly one portal user and logs in; existing email path; plan activities created; info-request round trip; sign completion closes the activity; Approve hidden until checklist done; approval sets all six outcomes; reject path; access: one applicant cannot view another's application.

---

### 6.7 `rvsb_portal_roles` (Task 20)

**Purpose.** Let a dealer's Owner add their own staff and assign roles; enforce the role matrix on every page, route and record.

**Depends:** `rvsb_dealer_base`, `rvsb_portal_fixes`, `rvsb_portal_account_info`, `rvsb_portal_orders`, `rvsb_portal_addresses`, `rvsb_portal_documents`, `website_sale`, `account`. (The quotes and installer modules are built later and do their own `rvsb_can` checks, so roles does not depend on them.)

**Role matrix (source of truth is the table in base)**

| Role | Can do | Cannot do |
|---|---|---|
| Owner / Admin | Everything, including adding and removing users | — |
| Buyer | Place and view orders, cancel requests, pins, PO upload, export orders, manage ship-to addresses, quotes, tickets | Payments, credit, invoices, store credit, certificates, pricing export, user management |
| Accountant | Invoices, payments, statements, credit limit and usage, store credit, tax certificates, view and export orders, tickets | Place or cancel orders, PO upload, manage addresses, quotes, pricing export, user management |
| Viewer | Order status and tracking, Dealer Resources | Everything else |

**User management page (`/my/users`, permission `manage_users`)**
- List of the company's portal users: name, email, role, last login, status (active, invited, disabled).
- **Invite user**: name, email, role → create a child contact of the commercial partner, grant portal access (standard portal wizard method; verify), send the invitation email. If the email already belongs to a user of another company: refuse with "This email is linked to another account. Contact us."
- **Change role** (select), **Disable** (archive the portal user; keep the contact), **Re-send invite**.
- Guardrails: an Owner cannot demote or disable themselves if they are the last Owner; at least one Owner must exist.
- Every change posts to the company partner's chatter (who changed what) for audit.

**Enforcement, in three layers**
1. **UI:** home tiles, menus, buttons and columns are hidden with `rvsb_can` (each module already does this for its own features). This module adds the checks to standard Odoo portal pages: invoices (`view_invoices`), payment methods/pay buttons (`make_payments`), quotations/orders cart and "Accept & Pay" (`place_orders`/`make_payments`), and checkout.
2. **Routes:** override standard portal controllers for invoices (`/my/invoices*`), payment methods (`/my/payment_method`), and the website checkout and cart-add routes (verify Odoo 19 routes), calling `rvsb_require(...)` before `super()`. Users without `place_orders` see prices and products but the add-to-cart button is replaced with "Ask your account owner to order" and cart routes return 403.
3. **Record rules** (backstop, portal group only): `account.move` readable only when the user's role is owner/accountant; similar rule for `payment.token`. Write the rules with a Python-expression domain that tests `user.partner_id.rvsb_portal_role`. Verify that rule domains can reference user fields this way in Odoo 19.

**Existing users.** Post-install migration: every existing extra portal login under a dealer company keeps `owner` (Decision 5), so nobody loses access. Document how Casey's team can bulk-change roles in the backend (list view of contacts with the role column editable).

**Forced logout (Decision 5).** Every dealer portal user starts a fresh session under the role system.
- Add `rvsb_session_epoch` (Integer, default 0) to `res.users` and include it in the fields that make up the user's session token (override the method that lists session-token fields, `_get_session_token_fields` in recent versions — verify in Odoo 19). Incrementing the value invalidates every existing session for that user on their next request, without changing their password.
- **Go-live:** the post-install migration increments `rvsb_session_epoch` for all portal users linked to dealer companies (and only them, never internal users). Everyone is signed out and logs back in under their role.
- **Every role change or disable afterward** (from `/my/users` or the backend) increments the epoch for that user, so the new permissions apply from a clean login.
- Backend button for `group_rvsb_dealer_manager` on the company contact: **Sign out all users of this dealer**.
- Optional heads-up: a dismissible banner on My Portal for 7 days after go-live: "We've added team roles. Your account owner can manage users under My Portal → Users."
- Test: an HttpCase with an active portal session gets redirected to login after the migration or a role change; internal users' sessions are untouched.

**Backend.** Add `rvsb_portal_role` to the contact form (Sales/Contacts tab) and the portal-access wizard, visible to `group_rvsb_dealer_manager`.

**Pricing for sub-users.** Confirm that child contacts get the company's pricelist at checkout (commercial field behavior, Section 5). If not, add the pricelist to the commercial fields for portal pricing.

**Tests.** Full matrix test: for each role, request every portal route (HttpCase) and assert 200/403/redirect; record-rule tests reading invoices as each role; invite flow; last-Owner guard; cross-company isolation (a user of dealer A can never read dealer B's orders, invoices, addresses, documents, quotes, even by guessing IDs).

---

### 6.8 `rvsb_dealer_quotes` (Task 21)

**Purpose.** Dealers create branded quotes for their own customers at MAP, MSRP or a custom margin, and deliver them as PDF, print or email.

**First slice (decision 42).** Built in `int_sale_customizations`, not a new module. Customer quotes are `/my/customer-quotes`. `/my/quotes` stays the quotations RV Solar sends the dealer. The company default is `res.partner.int_quote_price_basis` (MAP or MSRP). PDF, email, and cart conversion are not in this slice.

**Depends:** `rvsb_dealer_base`, `rvsb_portal_addresses`, `website_sale`, `mail`.

**Settings (per company)**

| Field | Type | Meaning |
|---|---|---|
| `rvsb_map_pricelist_id` | m2o `product.pricelist` | MAP prices (data supplied by Casey's team by Nov 23) |
| `rvsb_msrp_pricelist_id` | m2o `product.pricelist` | MSRP prices |
| `rvsb_quote_below_map` | Selection: `allow`, `warn` (default), `block` | Custom-margin quotes priced below MAP (Decision 6, confirmed: warn) |
| `rvsb_quote_validity_days` | Integer, default 30 | Default "valid until" |

**`res.partner` (commercial):** `rvsb_quote_logo` (Image, max 1024 px), `rvsb_quote_footer` (Text: dealer's terms, license number, contact line). Edited on `/my/quotes/branding`.

**New model `rvsb.dealer.quote`**

| Field | Type | Notes |
|---|---|---|
| `name` | Char, sequence per dealer `Q-<dealer short code>-0001` | |
| `partner_id` | m2o commercial partner (the dealer) | |
| `user_id` | m2o `res.users` | Creator |
| `company_id` | m2o `res.company` | |
| `customer_name`, `customer_email`, `customer_phone` | Char | The dealer's end customer |
| `customer_address_id` | m2o `res.partner` (domain: dealer's customer addresses) | Optional, from Phase 4 |
| `pricing_basis` | Selection: `map`, `msrp`, `margin` | |
| `margin_pct` | Float | Used when `margin`: price = dealer cost × (1 + margin%) (markup on cost). Show the resulting gross margin % on screen to avoid confusion. Confirmed: markup on cost (Section 10, decision 15) |
| `line_ids` | o2m `rvsb.dealer.quote.line` | |
| `labor_lines` | o2m (description, amount) | Optional install labor / misc lines added by the dealer |
| `notes` | Html | |
| `valid_until` | Date | |
| `state` | Selection: `draft`, `sent`, `accepted`, `converted` | Accepted is set manually by the dealer |
| Totals | Monetary computed | Subtotal, labor, total; tax line optional (dealer enters a tax %; we don't calculate their local tax) |

`rvsb.dealer.quote.line`: `product_id`, `quantity`, `unit_price` (computed from basis, editable per line when basis = margin), `dealer_cost` (from the dealer's pricelist; **never printed**), `below_map` flag.

**Portal**
- `/my/quotes`: list (search, state filter), New quote.
- Editor `/my/quotes/<id>`: product search (published, sale_ok products; JSON autocomplete by SKU/name), quantity, pricing basis selector, margin input, per-line price override (margin mode), labor lines, customer details, notes, valid-until. Live totals. Dealer-only columns (cost, profit) visible on screen only.
- Below-MAP: per `rvsb_quote_below_map`: `warn` shows a yellow warning on the line and a confirmation before sending; `block` prevents saving a price below MAP.
- Actions: **Download PDF** (saves, then opens the PDF in a new tab; Print was removed, decision 78), ~~Email to customer~~ (dropped, decision 44: the dealer sends the PDF themselves, so nothing goes out from our domain), **Duplicate**, **Mark accepted**, **Order these items** (adds the quote's product lines to the dealer's cart at the dealer's own price via the current cart API; sets state `converted`; stores the resulting order on the quote).

**PDF report (QWeb, `report_rvsb_dealer_quote`)**
- Header: dealer logo and dealer company name/address/phone/email. **No RV Solar branding, logo or pricing anywhere.** Use a custom paper layout, not the company's external layout (which would print RV Solar's header).
- Body: quote number, date, valid until, customer block, lines (SKU, description, qty, unit price, line total), labor lines, subtotal, tax (if entered), total, notes, dealer footer.
- Product descriptions: the website description (short) without internal notes.

**Security.** Quotes are visible only to users of the owning commercial partner. `create_quotes` permission. Dealer cost is never rendered in the PDF or email.

**Interactions.** Uses Phase 4 customer addresses; the MSRP pricelist setting is reused by the Documents pricing export; roles hide quotes for Accountant/Viewer.

**Tests.** Price computation for each basis; below-MAP warn/block; PDF contains no RV Solar strings or dealer cost (assert on rendered HTML); email attachment; order conversion uses the dealer's price; isolation between dealers.

---

### 6.9 `rvsb_installer_locator` (Task 22)

**Purpose.** Public "Find a local installer" page listing dealers who opt in and are approved by staff.

**Depends:** `rvsb_dealer_base`, `website_crm_partner_assign` (Resellers; verify name in Odoo 19), `website`.

**Settings:** `rvsb_installer_grade_id` (m2o partner grade "Installer", created by data file if missing).

**`res.partner` (commercial) fields:** `rvsb_installer_optin` (Boolean), `rvsb_installer_state` (`none`, `requested`, `listed`, `declined`), `rvsb_installer_services` (m2m tags: RV, Marine, Off-grid, Residential solar), `rvsb_installer_radius` (Integer miles), `rvsb_installer_blurb` (Text, 300 chars).

**Dealer side.** On My Portal (Owner only), a card "Get listed as a local installer": checkbox, services, service radius, short description, preview of the listing. Saving with opt-in sets `requested` and notifies the `installer_listing` alert list. Opting out unpublishes immediately.

**Staff side.** On the contact form, **List installer** / **Decline** buttons. Listing sets the grade, publishes the partner on the partner directory (verify publication field) and sets `listed`. The listing shows only the business name, city/state, phone, website, services and blurb — never the street address unless the dealer ticks "Show my street address".

**Public page.** Use the partner directory's page and map (configured for the RV Solar website), filtered to the Installer grade, with search by ZIP/city and a services filter. Retitle the page "Find a local installer". Add a "Find a local installer" button to the website header or footer (Casey picks the spot) linking to it. Approved dealers who never opt in never appear.

**Tests.** Opt-in → requested → listed → visible; opt-out removes from the page immediately; declined never visible; street address hidden by default.

---

## 7. Stripe Link on My Payments

Opening My Payments builds Stripe's card form with the customer's saved email. Link then texts a verification code before the customer asks to pay. `int_website_customizations` turns that prompt off (`wallets.link` = `never`) when the card form is created. Card payments and saved cards stay. Link is not a separate payment method on the Stripe provider.

---

## 8. Cross-module interaction map

| Event | Triggered in | Effects in other modules |
|---|---|---|
| Dealer approved | onboarding | base: dealer flag true → fixes: Become a Dealer hidden, Help & Feedback shown → account_info: rep and credit cards appear → documents: application files visible, certificates created, training enrolled → roles: applicant is Owner → installer_locator: opt-in card available |
| Approved Dealer tag removed or pricelist changed to retail | backend | base: dealer flag false → reverse of the above for UI (data is kept) |
| Cancel request submitted | orders | activity + email to staff; picking shows warning banner |
| Cancel approved with store credit | orders | credit note + top-up invoice reconciled; eWallet balance up → store credit card on My Portal; usable at checkout |
| Certificate nearing expiry | documents (cron) | emails to Owner/Accountant users; staff activity |
| Address set residential | addresses | order and picking show liftgate flag; Shippo bridge sends residential flag |
| User role changed | roles | every module's `rvsb_can` checks change immediately (no cache, or clear cache on write) |
| Quote converted | quotes | lines added to cart at dealer price → normal checkout → normal order flow |

Shared settings page: every module adds its fields to one "Dealer Portal" block in Website settings, grouped by module heading.

---

## 9. Testing strategy and full regression checklist

**Automated tests (every module):**
- `TransactionCase` for model logic (computes, state transitions, accounting entries, cron).
- `HttpCase` for routes (status codes per role, ownership checks) and at least one JS tour per page with interactive behavior (forms, pins, quote editor).
- Tag tests `post_install`, `-at_install`. Run locally with `--test-tags /rvsb_<module>`; Odoo.sh runs them on each development-branch build.
- Test data: create partners, products and pricelists in `setUpClass`; never depend on production data.

**Staging data (from the Kickoff Guide):** retail customer; approved dealer with credit limit, rep and 300+ orders (shipped with tracking, backordered, unshipped); pending applicant; dealer with three extra logins.

**Full regression before each production deploy (manual, about 20 minutes):**
1. Log in as retail: My Portal home, orders, addresses, payments; Become a Dealer visible; Dealer Resources not reachable by URL.
2. Log in as dealer Owner: all tiles; search orders by each field; backorders; pin and reorder; export both files; PO upload (XLSX + PDF); request cancellation; addresses split and checkout with a residential address; documents and pricing download; resources; Help & Feedback each form; quote create → PDF → email → convert; installer opt-in.
3. Staff: approve a cancel request with store credit; review a certificate; run a full application from signup to approval.
4. Log in as Buyer, Accountant and Viewer: check the matrix.
5. Place one real-card checkout on production after deploy (refund it afterward).

---

## 10. Decisions log (defaults in effect; confirm with Casey)

These defaults were recommended before kickoff. The build uses them unless Casey says otherwise. When confirmed or changed, update this table and the relevant module spec.

| # | Decision | Default in this spec | Confirmed? |
|---|---|---|---|
| 1 | Applicant sees simple status or full checklist | Simple status (Received → Under review → Approved) | ☐ |
| 2 | Refund options on approved cancellations | Both; store credit listed first; staff can override | ☐ |
| 3 | Accountant role permissions | As in Section 6.7 | ☐ |
| 4 | Default category for existing addresses | Business; dealers recategorize | ☐ |
| 5 | Default role for existing extra logins | Owner, and every dealer portal user is logged out when roles go live (confirmed by Casey) | ☑ |
| 6 | Quotes priced below MAP | Warn but allow (confirmed by Casey) | ☑ |
| 7 | Who gets cancel alerts, Help & Feedback tickets and other staff alerts | Per-alert lists with tick boxes for every internal user, optional whole groups and extra inboxes, editable any time (base, Alert lists) (confirmed by Casey) | ☑ |
| 8 | Dealer pricelist list | From Discovery D1 | ☐ |
| 9 | Pin limit | 5 (confirmed by Casey) | ☑ |
| 10 | Cancel flow | Request → staff decide → no refund until confirmed (confirmed by Casey) | ☑ |
| 11 | Credit display | Dollar amounts plus usage bar (confirmed by Casey) | ☑ |
| 12 | Roles | Owner, Buyer, Viewer plus Accountant (confirmed by Casey) | ☑ |
| 13 | Application documents | Arrive with the application; reps may request more (confirmed by Casey) | ☑ |
| 14 | Store-credit accounting (credit note + top-up invoice reconciled) | Needs accountant sign-off before production | ☐ |
| 15 | Quote "custom margin" meaning | Markup on dealer cost; show resulting margin % (confirmed by Casey) | ☑ |
| 16 | Expired tax certificate | Notify only; do not block orders (confirmed by Casey) | ☑ |
| 17 | Installer listing shows street address | Hidden unless the dealer opts in | ☐ |
| 18 | Where the current phase is built | Grant, 2026-11-08: no new module. Tasks 2–5 go in `int_website_customizations` (password fields, Password & Security, Become a Dealer) and `int_helpdesk_customizations` (Help & Feedback). Follow the repo `int_*` module rule. Section 3's `rvsb_*` modules stay the behavior spec for later phases until Grant says to create them. All of this work stays on `staging1`. | ☑ Grant |
| 19 | Ticket types on Odoo 19 | This database has no `helpdesk.ticket.type` and no `ticket_type_id`. The four Help & Feedback kinds are `helpdesk.tag` records. Company settings that Section 6.1 calls ticket-type fields point at `helpdesk.tag`. | ☑ verified live 2026-11-08 |
| 20 | Which team, and dealer vs retail | Grant, 2026-11-08: do not create a helpdesk team. Returns and warranty claims use the existing returns team (RVSB Returns). Feedback and part requests use the existing general inquiries team. Keep the four kind tags. The ticket copies the contact's Tags field and uses the same names. It does not invent a Customer type from the pricelist. | ☑ Grant |
| 21 | Dealer account email | Grant, 2026-11-08: retail guests can still create an account after checkout. When staff approve a dealer, the account email sends a create-password link if they have no login. If they already created an account at checkout, keep that login and email them to sign in. Do not create a second user. | ☑ Grant |
| 22 | Dealer invite on the opportunity | Grant, 2026-11-08: **Create Dealer Account** on the CRM opportunity opens a wizard. Staff pick the pricelist. Confirm sets that pricelist on the commercial partner, adds the contact tag **RVSB Dealer** (create the tag by that name if it is missing; do not hardcode an id), then sends the account email from decision 21. A later helpdesk ticket copies that contact tag onto the ticket. | ☑ Grant |
| 23 | Where Tasks 6–8 are built | Grant asked for tracking, the sales rep card, and the credit card on 2026-11-09, and to follow the one-app module names. Tracking is in `int_sale_customizations`. The sales rep and portal role are in `int_contacts_customizations`. Credit is in `int_account_customizations`. `rvsb_portal_account_info` is not created. The empty store-credit slot id is `int_account_cards`. Credit uses Odoo's `credit` plus `credit_to_invoice` on the commercial partner. Buyer and Viewer do not receive the figures (Buyer does since decision 62). Existing contacts stay Owner. | ☑ |
| 24 | Review with Casey, 2026-11-11 | Help & Feedback is open to every logged-in user, not only dealers. Each form has a `retail` flag in `HELP_KINDS` (`int_helpdesk_customizations`) to hide it from retail later. Retail returns and warranty claims ask "Where did you buy it?" (direct, or a dealer from the approved-dealer list), saved as `helpdesk.ticket.int_help_purchase_source` and `int_help_purchase_dealer_id` and in the description. The portal return form asks the same questions as the public returns form (reason, original packaging, condition, desired outcome) and fills the serial from the order's delivered lots. Part requests: manufacturer optional, Comments added. Create Dealer Account sets an optional credit limit (`CREDIT_LIMIT_CHOICES` in `int_crm_customizations/wizard/dealer_invite.py`). | ☑ Grant / Casey |
| 25 | Help & Feedback is the site helpdesk, 2026-11-11 | Grant: Help & Feedback is for everyone, guests included, and replaces the helpdesk. It moved from `/my/help` to the public `/help` (old addresses redirect). The header button is the website-editor button, linked to `/help` for everyone; the script that rewrote it for dealers (and made the header jump on every page) is removed. Dealers differ only in the hero Become a Dealer button and the bottom home page section. Guests type name, email, phone and their order number; they get no order list, returns list or sales rep. A fifth form, General inquiries, goes to the general-inquiries team. Each form has `retail` and `public` flags in `HELP_KINDS`. Guest spam limits: a hidden trap field, and 10 requests per hour per IP and per email (`helpdesk.ticket.int_help_ip`). "Product is defective" is not a return reason: that is a warranty claim. | ☑ Grant |
| 26 | Where Tasks 9–16 and user management are built | Grant, 2026-11-14: build the orders phase and user management now, in the existing modules, and test on staging1. Permissions and `/my/users` are in `int_contacts_customizations`. Orders search, backorders, pins, reorder, export, PO upload, and cancellation are in `int_sale_customizations`. Invoice and payment visibility is in `int_account_customizations`. The Shippo residential flag is in `int_shippo_customizations`. Viewer still sees order prices and tracking. Financial pages hidden by role are invoices, payments, credit, and store credit. My Orders "All" includes cancelled orders. Store credit still needs an accountant review before production (decision 14). The credit card stays limited to approved dealers, and then the role. | ☑ Grant |
| 27 | Deliveries instead of a Backorders tile | Grant, 2026-11-14: My Portal has Deliveries, not Backorders. The tile is the third card, directly under Your Orders. The list is every outgoing shipment for the commercial partner, including backorders, and each row opens that delivery. Cancelled shipments stay off the list. | ☑ Grant |
| 28 | Pinned orders in the main list | Grant, 2026-11-14: no separate Pinned section. Pinned orders sort to the top of My Orders. | ☑ Grant |
| 29 | Deliveries include picks | Grant, 2026-11-14: Deliveries lists every pick and outgoing shipment on the dealer's orders, done or not, including backorders. Vendor receipts stay off the list. Cancelled shipments stay off the list. | ☑ Grant |
| 30 | Backorders tick box instead of Deliveries, 2026-11-14 | Grant: replaces decisions 27 and 29. The Deliveries tile and list are removed, because they showed internal picks (Picked, Preparation). My Orders has a "Show backorders" box, ticked by default so no order disappears on a first visit. Ticked puts backordered orders at the top, below pinned orders; unticked hides them. The Backordered filter option is removed, since the box does that job. Dealers see outgoing shipments only, on the order page too. | ☑ Grant |
| 31 | Header Help & Feedback button, 2026-11-14 | Grant: every signed-in user, dealer, retail or staff, sees Help & Feedback in the header. It is rendered on the server (`int_helpdesk_customizations.header_help_feedback`, on `website.placeholder_header_call_to_action`), and the website-editor button (Become a Dealer) is hidden for them by CSS, so nothing changes after load. Guests still see the editor button. While editing the site, the editor button stays visible. | ☑ Grant |
| 32 | My addresses as tabs, 2026-11-14 | Grant: My addresses shows three tabs, My Business Locations, Customer Addresses, and Billing Addresses, instead of stacked lists. Cards are restyled in the brand colours. Category and location show as tags, styled like the shop's product tags. The move link only shows on My addresses, not at checkout. | ☑ Grant |
| 33 | My Orders tabs and favorite orders, 2026-11-15 | Grant: replaces decisions 28 and 30's tick box. My Orders has four tabs: All Orders (with search), Favorite Orders, Backorders, Quotes; the Quotations box is removed from My Portal. Favorite orders are saved product lists (`int.favorite.order` in `int_sale_customizations`) shared by the dealer company, 25 per dealer. Saved from a past order (named by its order number, renamable) or from the cart ("Save Cart as a Favorite"). Fully editable: rename, quantities, remove, add products. Layout C: compact rows with product thumbnails, open one to tick items and set quantities. Owner and Buyer change them. Reorder is always at today's prices. Starred orders were converted on update. | ☑ Grant |
| 34 | Dealer application certificate upload, 2026-11-17 | Build decision: the live `/dealer-application` upload was added in the website editor as a custom field ("Exemption Certificate"), not the lead's Tax Exemption Certificate field, so the server check refused every tax-exempt application. The check now also takes an upload labelled "Exemption Certificate" or "Tax Exemption Certificate" and stores it on `x_tax_exemption_document`. Accepted types: PDF, JPG, PNG, BMP (BMP added 2026-11-17 at Grant's request). Binding the editor field to Tax Exemption Certificate also works. 2026-11-18: the old Studio "Tax Exempt" box (`x_studio_tax_exempt`) also counts as the claim and sets `x_is_tax_exempt`, after the form was switched to it. | ☐ Grant |
| 35 | Resend Invite on My Portal → Users, 2026-11-18 | Grant: the button only shows for enabled logins that have never signed in, emails that login's own contact, and never re-enables a disabled login. After sending it reads "Invite Sent" for 10 minutes, with the sent time under the status, then "Resend Invite" again. The page confirms the send, and each resend is logged on the dealer's chatter. | ☑ Grant |
| 36 | Lead Documents tab, 2026-11-18 | Grant: a Documents tab on leads and opportunities lists each application file under its label, with View (built-in viewer), Download, Delete (sales managers and admins only, also from Files), and a Reviewed box that records who and when. Staff can upload under an existing or new label. All documents also show in the chatter's Files. The Tax Exemption Certificate lives on this tab; Grant Tax Exemption needs it Reviewed. Create Dealer Account copies reviewed documents to the dealer's company contact. | ☑ Grant |
| 37 | Backorders and dealer terms at checkout, 2026-11-20 | Ian with Casey. **Backorders:** a storable product with Odoo's "Sell when Out-of-Stock" ticked can be ordered when neither we nor Victron have enough; unticking it keeps the old "Currently unavailable" rule. The shop shows "Backorder · no ETA yet", and Add to Cart on the product page asks first when part of the quantity would be backordered. At the payment step the backordered quantity moves to its own Backorder line at the same price. Checkout charges the rest only: in-stock items, their tax and shipping. Shipping is quoted on what ships now. Coupons and promotions only count and discount what is paid now; a dealer's discount is already in the price. Express checkout is off for these carts. A cart that is all backorder is placed with Place Backorder and nothing is charged. On confirmation the Backorder lines get their own delivery and go on one shared draft backorder PO per vendor (the product's vendor, otherwise Victron for products with a Victron SKU), assigned to Casey and kept apart from the Victron shortfall RFQs. A product with no vendor gets a note on the order. Backorder lines are not invoiced and do not use credit until staff click Release Backorder for Invoicing; staff then add backorder shipping and invoice as usual. Nothing is emailed to the customer automatically. Customers cancel backordered items from the order page: straight away while the PO is a draft, otherwise as a request a sales manager confirms. **Dealer terms:** Create Dealer Account sets payment terms, Net 10th by default (due the 10th of the month after the invoice). At checkout, a dealer whose company has terms other than Immediate, a credit limit, no overdue invoice, and enough available credit for the pay-now amount sees Place Order on Account; paying by card is still offered. Buyers can order on account but never see credit figures. An order over the available credit is paid by card. The temporary credit override is parked (Section 11). | ☑ Ian |
| 38 | Checkout follow-ups from staging testing, 2026-11-23 | Ian. **Order summary:** when part of the cart is backordered, the summary on the payment page shows "Delivery (ships now)", a "Backordered, billed when it arrives" line and a bold Due Today line under Total, and the button reads "Pay $X Now". The left-hand box is reduced to one sentence about backorder invoicing. **Thank-you page:** a payment equal to the pay-now amount counts as paid in full, so the "amount does not match" warning only appears for a real mismatch. **All-backorder carts:** checkout offers only "Ships When Backorder Arrives" ($0; shipping is invoiced with the backorder) and store pickup, instead of asking Shippo to quote an empty parcel. **Big carts:** the Shippo quote packs the cart into as many boxes as it needs, each under its box limit and 150 lb. Carts over the freight limit (500 lb by default, Inventory → Settings → Shippo), needing more than 20 boxes, or with an item over 150 lb are offered only "Freight: We'll Quote Shipping" ($0) and store pickup; confirming one leaves a note and a Quote freight activity for the salesperson. This stands in until the freight feature is built. **Credit wording:** the messages say "Please choose a payment method below to complete your order" and point to the sales representative for more credit. **Staff warning:** a contact with its own credit limit but no Sales payment terms shows a warning on its form; the Purchase "Payment Terms" field has the same label and doesn't count. | ☑ Ian |
| 39 | Payment-page order summary, 2026-11-24 | Ian. When part of the cart is backordered, the summary is split in two. **Paying today:** items shipping now, shipping ("Free" at $0), tax, and Due Today, which they add up to. **Billed when it ships** (a shaded box): backordered items with their count, shipping TBD, and tax, then "We'll let you know when there's an ETA and bill these items then." Nothing about the backorder (price, shipping or tax) is charged today. Tax rows are left out at $0, so a tax-exempt dealer sees none. The full order total isn't shown, and the separate note above the payment methods is removed. On phones, every checkout step after the cart (address, delivery, payment) shows the full order summary on the page instead of Odoo's "Order" side panel, with a sticky Pay / Continue button at the bottom (2026-11-25). | ☑ Ian |
| 40 | Dealer Documents page, 2026-11-25 | Ian. Built in `int_crm_customizations` (no new module). **Application Documents** are read live from the dealer's lead Documents tab with the same labels; dealers replace a file, which adds an unreviewed document on the lead. **Certificates** follow 6.5 with a Business License type added; one current and one pending certificate per dealer, type and state (6.5's single-active rule would block a pending replacement); Other is not limited. Review alerts go to the dealer's salesperson, else a Certificate Reviewer setting (the alert-list system lives in Helpdesk). No backfill for existing dealers. **Logo** is the company contact's `image_1920` (PNG/JPG/WebP, 5 MB). **Dealer Agreement** is the newest file under a new Dealer Agreement lead label, "Not signed yet" until then; the Sign template comes later. Every role views and downloads; Owner and Accountant change certificates and application files; Owner changes the logo. Pricing XLSX and Dealer Resources are not part of this round. | ☑ Ian |
| 41 | Upload a PO into the cart, 2026-11-26 | Grant: read .xlsx, .csv, and text PDFs without a language model. Headings such as SKU, Part Number, Item #, Qty, and Quantity are accepted. A part number matches the internal reference or the barcode, ignoring spaces, dashes, and case. The dealer reviews the lines, changes quantities, drops lines, and then adds the rest to the cart. The original file stays a private attachment on that order, including after the cart is placed, and the order page has a download link. My Orders shows a PO # when the order came from this page. A PDF with no readable text is sent to the salesperson as a draft quotation. A dealer's own part numbers that are not our SKUs stay unmatched. The temporary credit override stays parked. Later the same day: also read the column names used on Vertex42, QuickBooks, Xero, SAP, Coupa, and NetSuite purchase orders. The PO number can sit beside or under its label. A part number inside a longer item name still matches. On a printed line, the quantity is the whole number before the price, not a voltage in the description and not the price. | ☑ Grant |
| 42 | Customer quotes, first slice, 2026-11-26 | Grant: a dealer builds a quote for their own customer in `int_sale_customizations` at `/my/customer-quotes`. `/my/quotes` stays the quotations RV Solar sends the dealer. The account owner sets the company default to MAP or MSRP on the company contact (`int_quote_price_basis`). A new quote copies that choice. The dealer can switch one quote and can type a line price. No MAP uses MSRP and the line says so. Below MAP warns and still saves. Wholesale and product margin are on the dealer's screen only. Product search does not include wholesale. Labor and other charges are lines without a product. Owner and Buyer edit. Accountant and Viewer do not. PDF, email, and adding the products to the cart come next. | ☑ Grant |
| 43 | Dealer application address and social links, 2026-11-27 | Ian. The website editor can now place the lead's own address fields (business address), a typed State box matched to the state ("TX" or "Texas"; unmatched text stays on the lead), a "Billing Address Is Different" box with billing fields, and optional Facebook, Instagram, TikTok and LinkedIn boxes. Billing fields are dropped if the box is unticked; the country defaults to the US. Converting the lead or Create Dealer Account creates the company with the business address and the person under it, and the billing address becomes an Invoice address under the company. An existing contact's address is never overwritten (filled only when empty), and the lead keeps the address the dealer typed. Social links stay on the lead (Application tab) for verifying the business; they aren't copied to the contact or shown in My Portal. | ☑ Ian |
| 44 | Customer quote editor, 2026-11-28 | Ian. **No email from us:** quotes are not emailed from the portal. Mail from our servers would carry our domain, so the dealer downloads or prints the quote and sends it themselves; Email to customer is dropped from 6.8. **Lines** look like Edit Favorite: product image, name, SKU tag, price each, − / + quantity, line total, bin; wholesale and margin sit in small text under each product. Labor and other lines show a wrench. **Live pricing:** switching MAP / MSRP reprices every line whose price was not typed by hand, and line totals, customer total and margin follow quantity and price as they change; Save Quote still saves, and an "Unsaved changes" note shows until then. On save the new basis is applied first, so a swapped price stays automatic. Margin while editing uses the unit wholesale shown on the page; a quantity break shows after saving. **PDF:** Download PDF and Print (`/my/customer-quotes/<id>/pdf`, Owner and Buyer) render `report_int_dealer_quote` on `web.html_container`, not the company layout: the dealer's logo (the company contact image from Documents), name, address, phone, email and website; Prepared for (customer, address, phone, email); quote number, date, valid until; lines with picture, SKU, qty, price and total; Total marked "Before any sales tax"; notes. No RV Solar branding, wholesale or margin; a test checks the rendered HTML. The PDF is the last saved version. Tax %, a dealer footer and Duplicate / Mark accepted are not built yet. | ☑ Ian |
| 45 | Customer quote redesign, 2026-11-28 | Ian. **No MAP/MSRP switch in the editor**, so a customer looking at the screen doesn't see that the dealer could charge less: New Quote takes the Quote Settings default and can pick the other; the dealer can still type any line price. **Show Dealer Info** (off by default, off on every page load) reveals wholesale, margin and the MAP notes. **Editor**: customer details folded into one row; lines with the price box and stepper the same height; labor and charges under the lines; a totals card beside the memo; a sticky bar with the total, Download PDF, Print and Save Quote. **Quote Settings tab** (Owner): default price, logo, company subheading, accent colour and footer line, with a live preview. The logo moved here from My Portal → Documents, which now shows it read-only with a link. **PDF**: no boxes; black and white plus the dealer's accent on the band, headings and total (darkened for text when too light); logo, name and subheading; From with Prepared by, and Prepared for; footer line and page numbers on every page; Letter paper. | ☑ Ian |
| 46 | Customer quote savings, fees, and quick start, 2026-11-28 | Grant. A MAP line also shows the struck MSRP, on the editor, the product search, and the PDF, without a "Save" or "You save" amount. Labor and other charges sit in their own section under the products; the add control says Hide labor and other charges while it is open, and adding a charge does not reload the page. A fee can be marked Taxable with a percent; that tax is on the fee only and is included in the customer total. Quote Settings keeps the existing accent (`int_quote_accent`): Custom opens a colour grid with a hex field under it, and has no outline. The first visit shows a four-step quick start, once per user, and Quick start sits on the breadcrumb row. | ☑ Grant |
| 47 | Quote bar is Print then Download, 2026-11-28 | Grant. The editor has no Save Quote button. The sticky bar shows the customer total, then Print, then Download PDF as the blue button on the right. Both store the quote first, then open the PDF, so the file matches the screen. | ☑ Grant |
| 48 | Show Dealer Info starts on, 2026-11-28 | Grant. The quote editor opens with Show Dealer Info on, so wholesale, margin and the MAP notes are visible. The switch still hides them. The PDF still has none of those. | ☑ Grant |
| 49 | Discount, price columns, and autosave, 2026-11-28 | Grant. Quote Settings has a third default, Discount: a percent off MSRP the owner types. A new quote can pick it and keeps that percent; changing the default later does not reprice quotes already made. MSRP and Your price are separate columns on the editor and the PDF. Your price is hidden when every product line is priced at its MSRP. The editor saves on each change. There is no unsaved-changes note. | ☑ Grant |
| 50 | Quote PDF and sales-order PDF, 2026-11-28 | Grant. The customer quote PDF no longer says "Before any sales tax". The quotation and order downloaded from a sales order (portal Quotes, Print, and the pro-forma) use that same layout: accent band, company logo, From and Prepared for, borderless lines with pictures, sections and notes, tax only when there is tax. The selling company is From. It does not show wholesale. | ☑ Grant |
| 51 | Discount percent sits on the Discount choice, 2026-11-28 | Grant. Quote Settings shows the percent box on the same line as the Discount radio, reading "Discount [n] % off MSRP". It is quiet until Discount is selected. Using the box selects Discount. | ☑ Grant |
| 52 | Order PDF quantities on PO upload, 2026-11-28 | Grant. An order PDF such as Order S00691 was reading `1.00 Units` as a price, so quantities were missing and `1400` inside Orion XS 1400 became the quantity. The number in front of Units, EA, or pcs is the quantity. A wrapped quantity under Backorder still counts. Order # S00691 and "10th" are not part lines. Free shipping (`1.00 Units 0.00`) is not a line. | ☑ Grant |
| 53 | Claude reads an uploaded PO, 2026-11-28 | Grant. When an Anthropic API key is saved in Settings, Upload a PO asks Claude Haiku 5.5 (`claude-haiku-5-5`) for JSON (`po_number`, and lines of `sku`, `qty`, `description`). The existing catalog match and review page still decide what can be added to the cart. Prices on the file are not used. Spreadsheets are sent as cell text. A photo is accepted. No key, a failed call, or no lines falls back to the built-in reader. | ☑ Grant |
| 54 | Dealer application State is a US dropdown, 2026-11-28 | Ian. Replaces the typed State / Province boxes from decision 43. The business and billing State fields on the dealer application are dropdowns of the 50 US states and DC, saved to the lead's State and the Billing State, then to the company and its Invoice address on conversion as before. Choosing a state sets the country to the US. Non-US states are not offered. |
| 55 | Dealer application address blocks and Google lookup, 2026-11-28 | Ian. On the dealer application, each address shows as one block: a Business Address (or Billing Address) heading, Street, Apt/suite, then City, State and ZIP on one row, stacked on phones. Google address suggestions from checkout work on both addresses and fill City, State and ZIP. If Google can't confirm an address, a note under it says so and offers Google's correction, but the form always sends. Checkout and My Account still block unconfirmed addresses. |
| 56 | Dealers land on My Portal after signing in, 2026-11-30 | Ian. A signed-in approved dealer (a portal user whose company pricelist is not the public one, the shop's dealer rule) goes to `/my` when the sign-in would otherwise end on the home page (no return page, `/`, or a language home such as `/en`). A sign-in started from another page (cart, checkout, an order link) still returns to that page. Staff, retail customers and pending applicants are unchanged. `int_website_customizations` overrides `Website._login_redirect`. |
| 57 | Exemption certificate optional on the dealer application, 2026-12-01 | Ian. Applicants who tick Tax Exempt must still choose a reason, but can send the application without the certificate. An uploaded certificate must still be a PDF, JPG, PNG or BMP. Grant Tax Exemption doesn't require a certificate either (updated the same day): a sales admin or invoicing user decides, the lead's Tax Exemption tab shows the certificate as Missing or Not reviewed yet, and the approval note in the chatter says when it was granted without a reviewed certificate. Granted without one, the contact keeps any certificate it already has. Business license and resale certificate fields stay optional. |
| 58 | My Portal Documents: one panel per certificate, Other Documents, previews, 2026-12-02 | Ian. Certificates show as three panels, Business License, Resale Certificate and Sales Tax Exemption, each listing one certificate per issuing state with its own upload form ("+ Add Another State" once one exists); there is no type dropdown. Create Dealer Account copies the application's business license and exemption certificate into those panels as **Needs Details**, with the business address's state and, for the license, the number typed on the application (Studio field `x_studio_business_license_number`). The dealer adds the number and dates (Save Details), then it is Pending Review as before; staff may approve it either way. The empty Resale panel shows the resale number from the application (`x_studio_resale_certificate_number`). Files moved into Certificates no longer show under Application Documents. A new **Other Documents** area (`int.dealer.document`) takes any other upload with a short description, and staff can **request** a named document from the contact's Documents button: the dealer's Owner and Accountant get an email and an upload slot appears at the top of Other Documents. Uploads put a to-do on the dealer's salesperson (else the Certificate Reviewer). Application files show as tiles with a preview (a thumbnail for photos, the first page for PDFs via Odoo's bundled pdf.js) and the label they were uploaded under. Existing dealers with a login get the same mapping in the 19.0.1.11.0 migration. |
| 59 | Request Document from the lead or opportunity, 2026-12-02 | Ian. A **Request Document** button on the lead/opportunity form asks for a named document with an optional note. The route is chosen on send: an approved dealer (dealer pricelist) with an active portal login gets it in My Portal → Documents → Other Documents, as in decision 58. Anyone else (no login, a retail login, or an applicant not yet approved) gets an email with a private upload link for that one request: no sign-in, one upload, good for 30 days, closed by Cancel Request, and replaced with a fresh link by Send Request Again. A file sent through the link lands on the lead's Documents tab under a label named after the request, so it shows in My Portal under Application Documents once the dealer is approved. Requests are listed on the lead's Documents tab; an upload gives the lead's salesperson a to-do and a chatter note. A lead needs an email to request (the dealer application always has one). |
| 60 | Dealer Prices on the product form and list, 2026-12-02 | Ian. Staff see what each dealer pricelist charges on the product form (a **Dealer Prices** block under MAP) and in an optional Dealer Prices column on the product list, so a price can be given over the phone. The pricelists shown are the ones ticked **Show on Products** (a checkbox on the pricelist), for the current company or shared; prices are calculated live by the pricelist for 1 unit, with no "% off". Variants priced differently are listed one by one. Updated the same day: the form shows on every product form and the variant form, and the product lists get one optional column per pricelist (Dealer 1, Dealer 2, Dealer 3, picked by **Product List Column** on the pricelist) instead of one combined column. Sales users and up only; nothing on the website. Built in `int_sale_customizations`. |
| 61 | Dealer onboarding: one path from application to account, 2026-12-03 | Ian, from client notes. **Create Dealer Account** also converts the lead to an opportunity in the first pipeline stage; afterwards the lead shows Dealer Account Created and Send Account Email Again, and Odoo's Convert to Opportunity is hidden on dealer applications until then. **Tax exemption** is all on the lead's Tax Exemption tab: the certificate (preview, download, upload), optional details staff may enter (issuing state, number, issued, expires), **Approve Exemption** and **Revoke Exemption**; the certificate no longer shows on the Documents tab. Approving marks the certificate reviewed, applies the exemption to the contact, and approves the dealer's Sales Tax Exemption certificate in My Portal with those details, so the dealer doesn't have to complete it. **Accounts:** the application page asks visitors who aren't signed in to sign in first, and the form's thank-you page (`/dealer-application/thank-you`) offers Create Your Account with the application's name and email; accounts are not created automatically on submit. Product list column auto-sizing is deferred. |
| 62 | Dealer invoices: invoiced on account, statuses, Pay Selected, Buyers see money, 2026-12-04 | Ian. **On-account orders are invoiced automatically.** Place Order on Account posts the invoice for what ships now and emails it (the card-order invoice is still not emailed); open backorder lines are left off, and their invoice is created, posted and emailed when their delivery is validated (or at Release Backorder for Invoicing if that delivery was already done). A failure is noted on the order for staff and never blocks it. **Statuses on My Portal → Invoices:** Overdue (past the due date), Due Now (due this calendar month, so on Net 10th from the 1st to the 10th), Unpaid (due later), Credit (an open credit note) and Paid (including In Payment). The list sorts Overdue, Due Now, Unpaid, Credit, Paid, oldest due date first (Paid newest first), and the filter dropdown offers each status. **Pay Selected:** dealers tick open invoices, see the running total, and pay them on one summary page with one card payment that Odoo reconciles against each invoice's full balance. No partial or custom amounts. The selection must be the dealer's own (commercial partner), posted, open and on the website's company; it is rechecked, with the amount, when the payment starts, and nothing is charged if anything changed. **Pay on Account** moved under Pay Now in the order summary (option A, Two Buttons): an outlined Place Order on Account with "Invoiced on Net 10th terms · $X available", or a Pay on Account Not Available note with the reason. **Buyers** now see and pay invoices and see credit and store credit (`view_invoices`, `make_payments`, `view_credit`, `view_store_credit`, and the invoice record rules). Late fees and the 1st-of-month statement email come later. | ☑ |
| 63 | Client list, 2026-12-04: export, icons, shop cards, warranty note, My Portal address, quote builder | Ian, from client notes. **My Orders export:** with no orders listed, Export XLSX and CSV are greyed out with no link, and the export route refuses an empty result instead of sending a blank file. **Tile icons:** Upload a PO (upload arrow), Password & Security (padlock) and Users (person) get their own icons in Odoo's portal style instead of the shared connection icon. **Shop cards:** signed-in dealers no longer see the crossed-out MSRP on product cards; the product page still lists MSRP, MAP and their price. Retail is unchanged. **Warranty claim:** a note under the order field: "Enter your order number if purchased from RVSB. If ordered elsewhere, leave blank." ("Choose your order" when the dropdown shows). **My Portal address** is `/my-portal`; `/my` and `/my/home` forward there with their query string, and the dealer sign-in landing (decision 56) and the application thank-you page use it. **Quote builder:** Quote Settings has "What to show on your quotes" switches for address, phone, email, website and Prepared by (all on by default; the PDF and the preview follow them); Quick start is the **Quote User Guide** with new copy that says the quote isn't sent to the customer; New Quote is **Start Quote**; clicking the product search opens a list of up to 20 products and typing filters it; Add fee is **Add to Quote** and only as wide as its label. | ☑ |
| 64 | Dealer checkout: delivery addresses in tabs, 2026-12-04 | Ian. At checkout a signed-in dealer (pricelist rule) picks the delivery address from two tabs, as on My Portal → Addresses: **My Business Locations** and **Customer Addresses** (by `int_address_category`), each with a count, a search box that filters its cards, and its own Add Address. Add Address on Customer Addresses presets the new address as "A customer (drop-ship)". The tab holding the order's current delivery address opens first. Billing stays its own section below. Retail checkout is unchanged. The cards stay inside Odoo's `#delivery_address_list`, so its checkout script still selects them; both tabs' Add Address links follow the "Same as delivery address" switch. | ☑ |
| 65 | Quote editor wording and Internal Memo, 2026-12-05 | Ian, from the client. **Show Dealer Info** is renamed **Show My Price** (it still starts on), with a note in front of it: "Your price and margin won't appear on the customer's quote." An **Internal Memo** under Valid until is for the dealer's team, with the note "Only your team sees this. It isn't shown to your customer." It is never printed on the PDF. Quote Settings opens with "These settings apply to every quote your team creates." (the "Account owner only" line is gone; only Owners can open the tab). | ☑ Ian |
| 66 | Header My Portal button and Sign Out, 2026-12-05 | Ian. Signed-in customers (portal logins, dealer and retail) see a **My Portal** button in the header, linking to `/my-portal`, in place of the account dropdown (`portal.user_dropdown`, used by every header layout). **Sign Out** is on My Portal under the contact details (`portal.side_content`, also the phone slide-out). Staff keep Odoo's dropdown with Apps and Logout. Signed-out visitors still see Sign In. | ☑ Ian |
| 67 | Quote header settings bar; price picked on the quote, 2026-12-05 | Ian, from the client (Option B of three mock-ups). Under the quote number, one shaded bar holds **Valid until**, **Customer price** (MAP / MSRP / % off MSRP buttons, the percent box beside % off) and **Show My Price** with "Only you see this. Never on the customer's quote." under it; the cells stack on a phone. The **Internal Memo** is a collapsible row under the bar ("Only your team sees this"), open when it has text. **This replaces decision 45's "no MAP/MSRP switch in the editor"**: the client wants the price on the quote and hiding it from an onlooker is not a concern. Start Quote now asks only for the customer and opens the quote at the Quote Settings default. Switching the price or changing the percent reprices every product line not typed by hand, live and on save; a typed price stays. The percent belongs to that quote; Quote Settings keeps the default. | ☑ Ian |
| 68 | Saved order product search opens on click, 2026-12-06 | Ian. On Edit Favorite, clicking into "Add a product by name or SKU" lists up to 20 products straight away and typing filters from the first letter, the same as the quote builder (`/my/favorites/products` uses `int.dealer.quote._int_find_products`). Click elsewhere or Escape closes the list. | ☑ Ian |
| 69 | Wishlist heart toggles, 2026-12-06 | Ian. For shoppers who see the wishlist (retail, signed-out; dealers get Add to Saved Order under change #4), a second click on the heart removes the product, on shop cards, product snippets and the product page. A filled heart is no longer disabled; it reads "Remove from wishlist". A shop-card heart stands for the product, so it removes every variant of it; the product page heart follows the selected variant. Removal goes through `/shop/wishlist/int_remove_product` and only touches the visitor's own wishlist (their partner when signed in, this session's lines when signed out). The cart's "Save for Later" is unchanged. | ☑ Ian |
| 70 | "Interested in credit and terms?" card, 2026-12-06 | Ian, from the client. A dealer with no credit limit sees this card where the credit card would be (My Portal, next to the rep card, and the invoice list), with progress: account open 90 days (from the company contact's creation date) and 10 orders placed (confirmed orders on this company; quotations and cancelled orders don't count), each with a bar and "x of y", then "Contact your sales rep to apply." No rep details on the card. Same viewers as the credit card: Owner, Accountant, Buyer of an approved dealer; staff never see it. Shown only when the company uses credit limits, as the credit card is. Meeting the targets doesn't grant anything; staff still set the limit. | ☑ Ian |
| 71 | Checkout Memo, 2026-12-06 | Ian, from the client. Dealer checkout has an optional free-form **Memo** in the order summary on the payment step (near the total, discount code and Pay buttons). It is not always a PO, so it is its own field (`sale.order.int_memo`), not the PO # (`client_order_ref`). It shows as a Memo column in My Orders, is searchable there and in the export, and is a field on the backend sales order. **Not printed on the order PDF for now** (Ian, may revisit). Retail checkout is unchanged. The memo locks when the order is placed. | ☑ Ian |
| 72 | Dealer documents on the lead/opportunity and contact, 2026-12-07 | Ian. Everything a dealer uploads for review (certificates, Other Documents, replaced application files) shows on the Documents tab of every lead/opportunity linked to the dealer, and on a Dealer Documents tab of the contact form (company and person contacts), found through the company contact, so existing uploads show too. Staff review certificates there: Review opens the certificate in a dialog to fill in state, number and dates and Approve or Reject. The spec 6.5 status badge (worst current certificate status) shows on the lead and contact. Each upload notes the document, the lead and the contact, and puts one to-do on the lead (the newest open opportunity when the upload has no lead of its own; the contact when there is no lead) for the lead salesperson, else the contact salesperson, else the Certificate Reviewer, else the sales team leader. Review closes the to-do. A one-time migration gives a to-do to uploads already waiting on staff. | ☑ Ian |
| 73 | Add to Saved Order, and Favorite Orders → Saved Orders, 2026-12-07 | Ian, from the client. Dealer logins (dealer pricelist) that may edit saved orders, Owner and Buyer, get **Add to Saved Order** beside Add to Cart on shop cards and the product page. It opens a dialog: quantity stepper, then one of the dealer's saved orders or a new one (a name is required); the same product adds to its quantity. The button keeps no state. Variants: a card with several variants offers an Option choice; the product page saves the chosen variant. Dealers have no wishlist (heart, header link, Save for Later, the wishlist page sends them to Saved Orders); existing wishlist lines stay, hidden. Retail and visitors keep the toggling heart (decision 69). Favorite Orders is renamed **Saved Orders** in everything customers read, and "Save Cart as a Favorite" is "Save Cart as a Saved Order"; URLs (`/my/favorites`) and the model are unchanged. | ☑ Ian |
| 74 | My Portal tiles and the quote builder on phones, 2026-12-08 | Ian, from the client. Odoo's own Documents tile (from the Documents app, shown to anyone who owns or is shared a document) is hidden on My Portal; customers use our Documents page (`/my/documents`). A **Saved Orders** tile (opens `/my/favorites`) joins the Orders group for every dealer login, so an Owner has 12 tiles; the Saved Orders tab in My Orders stays. Shop cards: Add to Cart is full-width accent blue for every customer, with Add to Saved Order under it for dealers. Saved order cards on phones use one three-row layout. The customer quote builder on phones: price-basis text centred, Show My Price sized to its content, each line as product / captioned price and quantity / MSRP and line total, and the product search gets a Done button, scrolls to the top and hides the sticky total bar while the list is open. | ☑ Ian |
| 75 | Business address on file is locked for dealers, 2026-12-08 | Ian, from the client. A dealer's business address on file (the company contact, and its contacts of type Contact, which Odoo keeps in step with it) can't be changed from the portal: street, apartment, city, ZIP, state, country and the company name show read-only, enforced on `res.partner.write` for portal logins. Other business locations, customer and billing addresses stay editable, and so do the person's name, email and phone. An address that isn't complete yet stays editable so it can be filled in. Owners and Buyers send **Request an Address Change** (`/my/address/change`); it doesn't change anything, notes the contact and gives a to-do to the dealer's salesperson (then the Certificate Reviewer, then the sales team leader, as for documents). A newer request replaces a waiting one. Staff click **Apply New Address** (copies it onto the company; Odoo passes it to its contacts) or **Decline** (optional reason); the dealer is emailed either way. Requests: a banner and an Address Requests tab on the contact, and CRM → Sales → Address Change Requests. | ☑ Ian |
| 76 | Dealer application notification, 2026-12-09 | Grant. The email when a dealer application is submitted includes the application: company, contact, email, phone, website, addresses, industry, type of business, license and resale numbers, social links, tax exemption, files, comments, and other answers. It replaces the notice that only said a lead was created. Contact-form leads are unchanged. | ☑ Grant |
| 77 | Payment reminder emails, 2026-12-11 | Ian. Four email templates for Accounting → Follow-up Levels, set up by hand: Payment Due (0 days after the due date), Past Due (+1), Past Due Reminder (+6 and +11) and Final Notice (+18, the 28th for Net 10th). Each greets the company (or the person and their company), shows the total due today or earlier in its currency, lists those invoices (number, date, due date, amount due, each linking to its own payable page), and has Pay Now (Pay Selected with those invoices ticked) and View Your Account (My Portal → Invoices), in our usual email layout. The emails don't mention paying on account: Ian, 2026-12-11, says a past-due customer can keep using available credit (to confirm against decision 37). Only customers on Net 10th (matched by XML ID) get the interest sentences: +6/+11 "1.5% interest is applied on the 1st of each month to any outstanding balance"; +18 "If the balance isn't paid by the 1st, 1.5% interest will be applied to it on the 1st." Templates live in int_account_customizations; edits in Odoo are replaced on update. | ☑ Ian |
| 78 | Download PDF opens the quote, 2026-12-12 | Grant. The quote builder no longer has a Print button. Download PDF saves the quote, then opens the PDF in a new tab, which is what Print did. | ☑ Grant |
| 79 | Net 10th late fee and due-date reminder, 2026-12-13 | Ian, from the client. Settings → Invoicing → Net 10th Late Fees, per company, off until turned on (turning it on starts with the next 7th and 11th). **The 7th:** Net 10th customers with a balance due by the coming 10th get an email (Payment Reminder: Due on the 10th) listing those invoices, already past-due ones included, with Pay Now. It says a 1.5% late fee is charged on the 11th as one charge on the total past-due balance, and that from the 11th orders can't be placed on account credit while a past-due balance or late fee is unpaid. **The 11th:** each Net 10th customer with a past-due balance gets one posted late-fee invoice (product Late Fee, no tax, due right away) for 1.5% of what's past due, listing those invoices. Not emailed by itself; it shows in My Portal and in the follow-up emails. Decided while building, to confirm: Net 10th customers only; late fees aren't charged again (no fee on a fee); under $1 isn't charged; open credit notes don't reduce the balance; once per customer per month (cancel a fee to charge again). A daily scheduled action does both, catching up for a few days if it missed the day. **Ordering on account:** confirms decision 37: a past-due invoice stops ordering on account, and so does an unpaid late fee; paying them opens it again straight away. This replaces the note in decision 77 that a past-due customer can keep using credit. The follow-up emails now say so to customers on terms, and their Net 10th sentences say late fee on the 11th instead of interest on the 1st. Settings has Send Payment Reminders Now and Post Late Fees Now for testing. **Showing it (2026-12-13):** My Portal → Invoices tags a late fee with an amber Late Fee tag and a line under it ("1.5% of $595.45 past due on Dec 11, 2026: INV/…, INV/…", each linking to that invoice); each charged invoice says "Late fee charged Dec 11: <fee>". While a late fee is unpaid, a notice above the list says so, that ordering on account is paused until the past-due invoices and the fee are paid, and has Pay Past-Due Balance (Pay Selected with those ticked). The invoice PDF, and so the invoice's own page, has a Late Fee note under the title with the same line; the invoice page also shows the tag above the amount. Rows that open to show invoice lines are for later. **Credit after paying (2026-12-13):** an invoice paid online shows In Payment until the bank match, and Odoo 19 keeps it in the customer's receivable until then (no Outstanding Receipts account on the payment method). Credit used (checkout and the My Portal credit card) leaves out In Payment invoices, so paying frees credit straight away. Stripe ACH only reaches In Payment once the transfer settles; a payment reversed later puts the invoice back to unpaid and credit follows. Whether to set an Outstanding Receipts account is a question for the accountant. | ☐ Ian |
| 80 | Uploaded documents are read by Claude Sonnet, 2026-12-13 | Grant. Upload a PO and the Victron uploads (proforma, order confirmation, invoice, packing list, serial file) use Claude Sonnet 5.5 (`claude-sonnet-5-5`) instead of Haiku, so new layouts, scans, photos and spreadsheets are read reliably. Claude returns the requested fields as JSON and the code maps them; there is no second check layered on top. The built-in readers run only when no key is set or Claude cannot be reached. A Victron serial file is never sent whole: Claude sees its first rows with long unbroken values (keys) blanked out, names the columns, and Odoo reads every row. Refusals fall back to another model on Anthropic's side (`fallbacks: "default"`). |
| 81 | Monthly statement on the 1st, 2026-12-14 | Ian, from the client. Settings → Invoicing → Monthly Statements, per company, off until turned on (turning it on starts with the next 1st; Send Statements Now sends one by hand). On the 1st, every customer on account terms (not Immediate) with an open invoice gets one email (Monthly Statement (1st)) listing all their open invoices, oldest due first: past-due ones marked Past due, late fees marked, plus the total balance and the past-due total. Pay All opens Pay Selected with every invoice ticked; each invoice number opens that invoice to pay on its own; View Your Account opens My Portal → Invoices. Net 10th customers also get the coming 10th and, when late fees are on, the 1.5% late-fee line; customers with a past-due balance get the account-credit line. Decided while building, to confirm: card-only (Immediate) customers don't get one; customers with nothing open don't get one; open credit notes aren't listed; Pay All is left out when invoices are in more than one currency. A daily scheduled action sends it, catching up for a few days if it missed the 1st. | ☐ Ian |
| 82 | SKU and category in the shop, 2026-12-17 | Ian, from the client. For retail and dealers alike. **Shop tile:** the product's broadest shop category (the top-level parent of its first eCommerce category, e.g. Distribution & Wiring for a bus bar) in a small grey label above the name, and the SKU (Internal Reference) in a light-blue box under the name, number only. **Product page:** the SKU in the same box directly under the product name, above the description, with a Copy button. Nothing shows when a product has no category or no Internal Reference. Decided while building: a product with variants shows the variant's Internal Reference when the page or tile has one, else the product's; the product page doesn't change the SKU when a shopper switches variants. | ☐ Ian |
| 83 | Clear Cart, 2026-12-17 | Ian, from the client. The cart page has a footer under the last product, on a divider: Continue Shopping (back to the shop) on the left and Clear Cart (trash icon) on the right, as matching small white outlined buttons (updated 2026-12-17; first built as a lone button, which floated in the space under the list). It opens a confirm: "Clear your cart? This removes all N products from your cart. You can't undo this." with Cancel and a red Clear Cart. Confirming removes every line from the visitor's own cart (still a quotation) and reloads the cart page; saved orders and past orders aren't touched. Shown only when the cart has products. | ☐ Ian |
| 84 | Quote Settings as tiles, 2026-12-18 | Ian. My Portal → Customer Quotes → Quote Settings keeps the same fields and preview (on the right, in view while scrolling) but lays the fields out as six tiles in two columns on a light panel, in matched pairs: Default customer price + Logo, Quote accent colour + What to show, Footer line + Company subheading. Tiles in a row are the same height, with the hint at the bottom. Customer price is a MAP · MSRP · Discount toggle; the % box shows only with Discount. Logo shows the current logo with an Upload/Replace Logo button. What to show has its switches in two columns, each switch right in front of its name (no dividers), Prepared by across. Footer and subheading have no hint. One column on phones, preview on top. | ☐ Ian |
| 85 | Quote Settings: unsaved changes and the saved note, 2026-12-19 | Ian. The Save Changes button is blue only when something has changed; otherwise it reads Saved with a green check. Saving happens without reloading the page and shows "Quote settings saved." beside the button (an error shows there in red instead, and the changes stay on the page). The save bar stays at the bottom of the screen while the form is in view. Clicking a link with unsaved changes opens "Save your quote settings?" with Stay, Don't Save and Save Changes (saves, then goes); closing the tab, reloading or Back gets the browser's own leave warning. | ☐ Ian |
| 86 | New Quote and New Sales Order on the contact form, 2026-12-24 | Ian. Salespeople get **New Quote** and **New Sales Order** in a bar above every contact except Vendor and Employee contacts (unless also Retail or RVSB Dealer). Both open a new order filled in from the contact. From a person at a company, the company is the customer and the person is the order's new Contact field. New Sales Order confirms itself when first saved with lines; saved empty it stays a quotation. New from the contact's Sales button keeps the customer (the Retail/Wholesale list now starts from the customer instead of clearing a wholesale one). | ☑ Ian |
| 87 | Customers and Vendors apps, 2026-12-24 | Ian, from the client. Two tiles on the apps screen for all internal users; Contacts is unchanged. **Customers** lists Retail and RVSB Dealer customers with All / Retail / Wholesale in the top menu; **Vendors** lists Vendor contacts. New on Retail, Wholesale or Vendors fills in that tag (Wholesale → RVSB Dealer, so staff can add a dealer by hand without an application; they can remove it). New on All asks Retail or Wholesale. A hand-added dealer gets the tag only; pricelist and portal login still come from the dealer invite. | ☑ Ian |

---

## 11. Parked work

**Temporary credit override.** A dealer slightly over their available credit asks us, and staff allow one order on account above the limit. Ian, 2026-11-20: after the backorder and terms work is live on production.

**Blind shipping.** A checkout checkbox so the label ships from the dealer's name and the packing slip carries no RV Solar branding or pricing. Depends on whether the Shippo add-on supports a per-order ship-from override. **Do not build.** When un-parked, it hangs off Phase 4 customer addresses and the Shippo bridge module.

**Dealer agreement with MAP policy.** Legal document drafted separately and reviewed by an attorney. The final PDF becomes the Sign template in Phase 6 by Nov 30.

---

## 12. Claude Code prompt library

Use one prompt per session. Replace nothing; the prompts reference this file. Each prompt assumes `CLAUDE.md` is at the repository root.

### 12.0 Discovery (run once, before any module)

```
Read CLAUDE.md and docs/dealer-portal/SPEC.md sections 2, 3 and 5.
Do not write module code yet.
1. Inspect this repository: list every custom module, its dependencies, and every
   portal/website_sale template or controller it inherits.
2. Using the Odoo 19 source available in this environment, complete the Section 5
   verification checklist: for each item give the real template ID, method name,
   field name or route, with file path and line number.
3. Write the results to docs/dealer-portal/DISCOVERY.md, plus a list of the
   Section 2 questions you could not answer from code (I will answer those).
```

### 12.1 `rvsb_dealer_base`

```
Read CLAUDE.md, docs/dealer-portal/SPEC.md (sections 3, 4, 6.0) and
docs/dealer-portal/DISCOVERY.md.
Plan first: list every file you will create, every model/field, every inherited
template with its exact xpath anchor from the Odoo 19 source. Wait for my OK.
Then build addons/rvsb/rvsb_dealer_base exactly per section 6.0, including the
RVSB_PERMISSIONS table, rvsb_can(), the controller helper, the portal_tile
template, the website.menu visibility field, the rvsb.alert.list model with its
tick-box form, _rvsb_notify helper and settings block, and settings.
Write the tests listed in 6.0 and run them with --test-tags /rvsb_dealer_base.
Finish by checking each convention in section 4 and reporting pass/fail.
```

### 12.2 `rvsb_portal_fixes`

```
Read CLAUDE.md, SPEC.md sections 4, 5 and 6.1, and DISCOVERY.md (D2, D3, D7).
rvsb_dealer_base is installed. Plan first and wait for my OK.
Build addons/rvsb/rvsb_portal_fixes per section 6.1: Task 2 password fields,
Task 3 rename, Task 4 Become a Dealer visibility (use the D3 finding),
Task 5 Help & Feedback hub, four forms, own controller, helpdesk tickets,
rate limit, validation. Use rvsb_dealer_base.portal_tile for tiles.
Write and run the 6.1 tests. Then list the manual configuration steps
(helpdesk team, ticket types, stage email) for the README.
```

### 12.3 `rvsb_portal_account_info`

```
Read CLAUDE.md, SPEC.md sections 4, 5 and 6.2, and DISCOVERY.md.
Plan first (include the exact My Orders template and controller you will extend,
and how you avoid per-row queries). Wait for my OK.
Build per section 6.2: tracking column, sales rep card, credit card with bar and
color thresholds, and the int_account_cards slot for later modules.
Write and run the 6.2 tests, including a check that portal credit figures equal
the backend partner figures.
```

### 12.4 `rvsb_portal_orders`

```
Read CLAUDE.md, SPEC.md sections 4, 5, 6.3 and 10 (decisions 2, 9, 10, 14),
and DISCOVERY.md (cart API, reorder, loyalty, payment refund findings).
This is the largest module. Plan first, task by task (9 to 14), and wait for my OK.
Then implement ONE task at a time in this order: 9, 10, 12, 13, 14, 11.
After each task, run its tests and stop for my review before the next.
For Task 11, show me the exact journal entries created in each refund path
before writing the code that creates them.
```

### 12.5 `rvsb_portal_addresses` and the Shippo bridge

```
Read CLAUDE.md, SPEC.md sections 4, 5, 6.4 and decision 4, and DISCOVERY.md
(address routes, D5 Shippo add-on).
Plan first, including the migration script and the exact Shippo add-on method you
will override. Wait for my OK.
Build rvsb_portal_addresses and the auto-install bridge rvsb_portal_addresses_shippo
per section 6.4. Write and run the tests, including a mocked Shippo payload test.
```

### 12.6 `rvsb_portal_documents`

```
Read CLAUDE.md, SPEC.md sections 4, 5, 6.5 and decision 16, and DISCOVERY.md (D2, D6).
Plan first (model, cron, controllers, blog/eLearning restriction approach).
Wait for my OK.
Build per section 6.5: certificate model and lifecycle, review activities, reminder
cron with de-duplication, Documents page, pricing XLSX, Dealer Resources page with
dealer-only blog enforcement and the training enrollment hook used by onboarding.
Write and run the 6.5 tests (back-date expirations to test each reminder).
```

### 12.7 `rvsb_dealer_onboarding`

```
Read CLAUDE.md, SPEC.md sections 4, 5, 6.6, 8 and decision 1, and DISCOVERY.md (D2).
Plan first: the application model, the signup transaction, the activity plan launch,
the sign-request completion hook, the approve wizard's six outcomes, and the
migration of existing applications. Wait for my OK.
Build per section 6.6. Write and run the 6.6 tests, including a full
signup-to-approval HttpCase.
```

### 12.8 `rvsb_portal_roles`

```
Read CLAUDE.md, SPEC.md sections 4, 5, 6.0 (permission table), 6.7 and decisions 3 and 5.
Plan first: list every standard Odoo portal/website route you will guard, with file
path from the Odoo 19 source, and every record rule. Wait for my OK.
Build per section 6.7: user management page, invite/role/disable, last-Owner guard,
three enforcement layers, migration for existing users, and the forced-logout
session epoch (go-live migration, per-user on role change, dealer-wide button).
Write the full matrix HttpCase test (every role x every route) and the
cross-company isolation tests. Run them all.
```

### 12.9 `rvsb_dealer_quotes`

```
Read CLAUDE.md, SPEC.md sections 4, 5, 6.8 and decisions 6, 15 and 42.
Decision 42: the first slice is already in `int_sale_customizations` at `/my/customer-quotes`. Do not take over `/my/quotes`.
Plan first: models, editor page (JS approach), price computation, PDF layout that
avoids the company external layout, email sending, cart conversion. Wait for my OK.
Build per section 6.8. Tests must assert the rendered PDF HTML contains no
"RV Solar" string and no dealer cost.
```

### 12.10 `rvsb_installer_locator`

```
Read CLAUDE.md, SPEC.md sections 4, 5, 6.9 and decision 17, and DISCOVERY.md
(Resellers module findings).
Plan first and wait for my OK. Build per section 6.9 and run its tests.
```

### Prompts for common situations

- **Build failed on Odoo.sh:** "Here is the full build log from Odoo.sh: <paste>. Find the root cause, explain it, and fix it. Do not change unrelated files."
- **Template inheritance broke after an update:** "This xpath no longer matches: <paste error>. Open the current Odoo 19 template, find a stable anchor and update the inheritance. Explain why the new anchor is stable."
- **Behavior doesn't match spec:** "Section 6.X says <quote>. Current behavior: <describe>. Steps: <list>. Fix it and add a regression test."
- **Spec change from Casey:** "Casey changed decision N to <new value>. Update SPEC.md section 10 and the affected module spec first, show me the diff, then update code and tests."
- **Before every deploy:** "Re-read SPEC.md section 4 and the module's spec. Review the module against both and list any gaps. Then run all rvsb tests."

---

## 13. Schedule reference

| Week | Dates | Goes live | On staging for Friday review |
|---|---|---|---|
| 0 | Nov 5–6 | — | Staging branch, test data, discovery |
| 1 | Nov 9–13 | base, fixes (Phase 1), account_info (Phase 2) | orders (Phase 3) |
| 2 | Nov 16–20 | orders, addresses (Phases 3–4) | documents (Phase 5) |
| 3 | Nov 23–25 | documents | onboarding (Phase 6) |
| 4 | Nov 30–Dec 4 | onboarding, roles, quotes, installer locator (Phases 6–8) | Full regression |

If behind at the end of week 3, Phase 8 (quotes, installer locator) moves one week. Nothing else slips.
