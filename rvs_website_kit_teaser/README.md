# RV Solar Kit Builder Teaser (`rvs_website_kit_teaser`)

A homepage section that shows how the Kit Builder works. It is not the builder.

The section pins while the visitor scrolls through seven steps (setup, battery,
charging, inverter/charger, monitoring, protection, your kit). A power system
assembles inside a vehicle outline, and the section ends on a **Build Your Kit** button.

## Use

Website → Edit → Blocks → **Content** → *Kit Builder Teaser*. Drag it onto the page.

- **Style** (block options): Light or Dark. Dark adds `s_kit_teaser_dark` to the section.
- Step labels, headlines, lines, the "what's added" chips, the kicker and the button
  (text and link) are edited in place. The button link is `#` until the builder (or a
  quote page) exists. The step rail is built from the step labels, so renaming a label
  renames its rail row.
- Put it at the bottom of the page, right above the footer. The pinned scroll then
  finishes the page, instead of stopping the visitor partway down.

## How it works

- `views/snippets/s_kit_builder_teaser.xml`: markup and inline SVG. Each part and line
  has `data-kt-from="n"`, the step that adds it.
- `static/src/snippets/s_kit_builder_teaser/kit_teaser.js`: a `public.interactions`
  Interaction. On scroll (one `requestAnimationFrame` per frame) it sets
  `data-kt-step`, `data-kt-vehicle` and `--p` on `.kt-track`. On destroy it removes
  them, so the builder never saves runtime state.
- `kit_teaser.scss`: all visuals. Only transform, opacity and stroke-dashoffset animate.
  The section height comes from CSS (700vh desktop, 520vh mobile), so the page is the
  same height before and after the script starts.
- `static/src/builder/`: the Light/Dark option for the website builder.

| Mode | What shows |
| --- | --- |
| Live, desktop | Text left: big outlined step number, label, headline, line, chips, and a vertical step rail (01–07, clickable) that fills as you scroll. Drawing right, on a dot grid, drifting slightly toward each new part. Only the newest part is labelled until step 7 |
| Back to Top | While pinned, a Back to Top button (top right of the drawing on desktop, bottom right on phones, where the returning site header can't cover it) scrolls straight to the top of the page, so nobody has to scroll back through the steps |
| Live, under 768px | Drawing on top, the rail as seven segments under it, text below; the drawing zooms to the newest part and dims earlier ones |
| Edit mode | No pinning or animation (the interaction doesn't run in the builder); every step's text stacked, finished system beside it |
| `prefers-reduced-motion` | No pinning; every step stacked, each with its own still |

## Dependencies

`website`, and `rvs_website` (it loads the Archivo headline font).

## Tests

`--test-tags /rvs_website_kit_teaser`: the template renders all seven steps, and the
snippet is listed in the builder.

## Decisions made during build

- A separate module (the user's call), named after `rvs_website`.
- Step copy is placeholder copy from the brief. The final steps will come from the real builder flow.
- Button label in Title Case ("Build Your Kit") to match the site's other buttons.
- In step 1 the vehicle outlines slide and crossfade (RV → boat → van → cabin → RV)
  rather than morph path-to-path. The parts are drawn for the RV, which the later steps use.
- The glow is a blurred, tinted shape behind the part, and only its opacity changes.
- Redesign (19.0.1.1.0): the drawing is the main element (no card), with a vertical step
  rail instead of the corner numbers, which were too small to work as navigation.
- The grid is a div inside `.container`, not the `.container` itself: Odoo adds
  clearfix `::before`/`::after` boxes to `#wrap .container`, which took the first grid
  cell and pushed the text and the drawing into the wrong cells.
- Copies placed before 19.0.1.1.0 keep their old saved markup (labels with "01 / ",
  no chips). Remove them and drag in the block again.
- The energy in step 7 is a dotted stroke whose dash offset moves.
