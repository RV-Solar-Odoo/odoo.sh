import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";
import { loadJS } from "@web/core/assets";

// My Portal → Documents: draw the first page of a PDF into its preview box, with the
// pdf.js that ships with Odoo. The file icon stays if the PDF can't be read.
const PDFJS = "/web/static/lib/pdfjs/build/pdf.js";
const WORKER = "/web/static/lib/pdfjs/build/pdf.worker.js";

export class DocumentPreview extends Interaction {
    static selector = ".o_int_documents .o_int_doc_pdf[data-src]";

    async willStart() {
        try {
            await loadJS(PDFJS);
            const pdfjsLib = window.pdfjsLib;
            pdfjsLib.GlobalWorkerOptions.workerSrc = WORKER;
            const pdf = await pdfjsLib.getDocument({ url: this.el.dataset.src, isEvalSupported: false }).promise;
            const page = await pdf.getPage(1);
            const box = this.el.getBoundingClientRect();
            const base = page.getViewport({ scale: 1 });
            const scale = (Math.max(box.width, 48) * (window.devicePixelRatio || 1)) / base.width;
            const viewport = page.getViewport({ scale });
            const canvas = document.createElement("canvas");
            canvas.width = Math.ceil(viewport.width);
            canvas.height = Math.ceil(viewport.height);
            await page.render({ canvasContext: canvas.getContext("2d"), viewport }).promise;
            pdf.destroy();
            this.canvas = canvas;
        } catch {
            this.canvas = null;
        }
    }

    start() {
        if (!this.canvas) {
            return;
        }
        this.canvas.setAttribute("aria-hidden", "true");
        this.insert(this.canvas, this.el, "afterbegin");
        const icon = this.el.querySelector(".fa");
        if (icon) {
            icon.classList.add("d-none");
            this.registerCleanup(() => icon.classList.remove("d-none"));
        }
    }
}

registry.category("public.interactions").add("int_crm_customizations.document_preview", DocumentPreview);
