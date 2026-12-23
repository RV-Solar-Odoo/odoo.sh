# RV Solar Kit Builder Teaser (`rvs_website_kit_teaser`)

A homepage section that shows how the Kit Builder works. It is not the builder.

The section pins while the visitor scrolls through seven steps (setup, battery,
charging, inverter/charger, monitoring, protection, your kit). A power system
assembles inside a vehicle outline, and the section ends on a **Build Your Kit** button.

## Use

Website → Edit → Blocks → **Content** → *Kit Builder Teaser*. Drag it onto the page.

- **Style** (block options): Light or Dark. Dark adds `s_kit_teaser_dark` to the section.
- Step labels, headlines, lines, the kicker and the button (text and link) are edited
  in place. The button link is `#` until the builder (or a quote page) exists.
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
| Live, desktop | Text left (40%), stage right (60%), step numbers 01–07 under the stage |
| Live, under 768px | Stage on top, text below; the stage zooms to the newest part and dims earlier ones |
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
- In step 1 the vehicle outlines crossfade (RV → boat → van → cabin → RV) rather than
  morph path-to-path. The parts are drawn for the RV, which the later steps use.
- The glow is a blurred, tinted shape behind the part, and only its opacity changes.
- The energy in step 7 is a dotted stroke whose dash offset moves.
