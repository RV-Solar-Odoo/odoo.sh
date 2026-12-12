/** @odoo-module **/

import { markup } from "@odoo/owl";
import { DocumentFileUploader } from "@account/components/document_file_uploader/document_file_uploader";
import { patch } from "@web/core/utils/patch";
import { PurchaseFileUploader } from "@purchase/components/purchase_file_uploader/purchase_file_uploader";

patch(DocumentFileUploader.prototype, {
    /**
     * The Upload button beside New. A Victron PDF opens our preview
     * instead of being imported as a vendor bill.
     */
    async onUploadComplete() {
        if (this.getResModel() !== "purchase.order") {
            return super.onUploadComplete(...arguments);
        }
        let action;
        try {
            action = await this.orm.call(
                "purchase.order",
                "action_int_upload_purchase_document",
                ["", this.attachmentIdsToProcess],
                { context: { ...this.extraContext, ...this.env.searchModel.context } }
            );
        } finally {
            this.attachmentIdsToProcess = [];
        }
        if (action?.context?.notifications) {
            for (const [file, message] of Object.entries(action.context.notifications)) {
                this.notification.add(message, {
                    title: file,
                    type: "info",
                    sticky: true,
                });
            }
            delete action.context.notifications;
        }
        if (action?.help?.length) {
            action.help = markup(action.help);
        }
        if (action) {
            this.action.doAction(action);
        }
    },
});


patch(PurchaseFileUploader.prototype, {
    /**
     * A Victron proforma or packing list is previewed. Any other file stays a vendor bill.
     */
    async onUploadComplete() {
        const ids = await this.getIds();
        const attachmentIds = this.attachmentIdsToProcess;
        let action;
        try {
            action = await this.orm.call(
                this.resModel,
                "action_int_route_uploaded_files",
                [ids, attachmentIds],
                { context: { ...this.env.searchModel.context } }
            );
        } finally {
            this.attachmentIdsToProcess = [];
        }
        if (action) {
            this.action.doAction(action);
        }
    },
});
