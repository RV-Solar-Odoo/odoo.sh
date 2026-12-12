/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { PurchaseFileUploader } from "@purchase/components/purchase_file_uploader/purchase_file_uploader";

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
