import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";
import { getScrollingElement } from "@web/core/utils/scrolling";

const STEPS = 7;
// Step 1 shows each vehicle in turn, then settles on the RV the later steps are drawn on.
const VEHICLES = ["rv", "boat", "van", "cabin", "rv"];

/**
 * Kit Builder teaser: while .kt-track scrolls past, .kt-pin stays stuck to the viewport
 * (CSS) and this reads the scroll position once per frame and writes:
 *   - data-kt-step (1-7) and data-kt-vehicle on .kt-track, which the SCSS turns into
 *     the visible text, parts, lines and step number;
 *   - --p (0-1) on .kt-track for the progress bar.
 * The section height comes from CSS alone, so the page is the same height before and
 * after this starts and a restored scroll position doesn't move.
 *
 * Registered in public.interactions only, so it doesn't run in the website builder: the
 * stacked edit layout in the SCSS takes over there. With reduced motion it doesn't pin;
 * each step gets its own still copy of the illustration instead.
 */
export class KitTeaser extends Interaction {
    static selector = ".s_kit_teaser";
    dynamicContent = {
        ".kt-dot": { "t-on-click.noUpdate": this.onDotClick },
    };

    setup() {
        this.track = this.el.querySelector(".kt-track");
        this.pin = this.el.querySelector(".kt-pin");
        this.dots = [...this.el.querySelectorAll(".kt-dot")];
        this.step = 0;
        this.vehicle = "";
        this.frame = 0;
        this.reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    }

    start() {
        if (!this.track || !this.pin) {
            return;
        }
        this.registerCleanup(() => this.reset());
        if (this.reduced) {
            this.buildStills();
            return;
        }
        this.measureLines();
        this.el.classList.add("kt-live");
        // Capture, because some layouts scroll #wrapwrap instead of the window and scroll
        // doesn't bubble.
        this.addListener(window, "scroll.noUpdate", this.requestFrame, { capture: true, passive: true });
        this.addListener(window, "resize.noUpdate", this.requestFrame, { passive: true });
        this.registerCleanup(() => cancelAnimationFrame(this.frame));
        this.update();
    }

    requestFrame() {
        if (!this.frame) {
            this.frame = requestAnimationFrame(() => {
                this.frame = 0;
                this.update();
            });
        }
    }

    /** Reads first, then writes, and only touches the DOM when something changed. */
    update() {
        const rect = this.track.getBoundingClientRect();
        const distance = Math.max(1, rect.height - this.pin.offsetHeight);
        const p = Math.min(1, Math.max(0, -rect.top / distance));
        const position = Math.min(STEPS - 0.0001, p * STEPS);
        const step = Math.floor(position) + 1;
        const vehicle = step === 1 ? VEHICLES[Math.floor(position * VEHICLES.length)] : "rv";

        this.track.style.setProperty("--p", p.toFixed(4));
        if (step !== this.step) {
            this.step = step;
            this.track.dataset.ktStep = String(step);
            for (const dot of this.dots) {
                if (Number(dot.dataset.ktGo) === step) {
                    dot.setAttribute("aria-current", "step");
                } else {
                    dot.removeAttribute("aria-current");
                }
            }
        }
        if (vehicle !== this.vehicle) {
            this.vehicle = vehicle;
            this.track.dataset.ktVehicle = vehicle;
        }
    }

    /** Lines draw themselves with stroke-dashoffset, so each one needs its length. */
    measureLines() {
        for (const path of this.el.querySelectorAll(".kt-wire")) {
            try {
                path.style.setProperty("--kt-len", String(Math.ceil(path.getTotalLength()) + 2));
            } catch {
                // Not rendered: the line simply fades in instead of drawing.
            }
        }
    }

    onDotClick(ev) {
        const step = Number(ev.currentTarget.dataset.ktGo);
        if (!step) {
            return;
        }
        const rect = this.track.getBoundingClientRect();
        const distance = Math.max(1, rect.height - this.pin.offsetHeight);
        // Land a little way into the step; step 1 starts at the very top so the vehicles
        // cycle again.
        const p = step === 1 ? 0 : (step - 1 + 0.35) / STEPS;
        const scroller = getScrollingElement(this.el.ownerDocument);
        scroller.scrollTo({ top: scroller.scrollTop + rect.top + p * distance, behavior: "smooth" });
    }

    /** Reduced motion: a still of the illustration after each step's text. */
    buildStills() {
        const art = this.el.querySelector(".kt-cam");
        if (!art) {
            return;
        }
        for (const stepEl of this.el.querySelectorAll(".kt-step")) {
            const still = document.createElement("div");
            still.className = "kt-still";
            still.dataset.ktStep = stepEl.dataset.ktIndex || String(STEPS);
            still.dataset.ktVehicle = "rv";
            still.appendChild(art.cloneNode(true));
            this.insert(still, stepEl, "beforeend");
        }
        this.el.classList.add("kt-stills");
    }

    /** Leaves the markup as it was, so the builder never saves runtime state. */
    reset() {
        this.el.classList.remove("kt-live", "kt-stills");
        delete this.track.dataset.ktStep;
        delete this.track.dataset.ktVehicle;
        this.track.style.removeProperty("--p");
        if (!this.track.getAttribute("style")) {
            this.track.removeAttribute("style");
        }
        for (const path of this.el.querySelectorAll(".kt-wire")) {
            path.style.removeProperty("--kt-len");
            if (!path.getAttribute("style")) {
                path.removeAttribute("style");
            }
        }
        for (const dot of this.dots) {
            dot.removeAttribute("aria-current");
        }
    }
}

registry.category("public.interactions").add("rvs_website_kit_teaser.kit_teaser", KitTeaser);
