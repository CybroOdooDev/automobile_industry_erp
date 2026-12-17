/** @odoo-module **/

import { download } from "@web/core/network/download";
import { registry } from "@web/core/registry";

/**
 * Odoo 20 action report handler for Excel (.xlsx) report downloads.
 *
 * @param {Object} action - Report action payload with report_type === "xlsx".
 * @param {Object} _options - Action execution options.
 * @param {Object} env - Odoo web environment.
 * @returns {Promise<boolean>} True if handled as an XLSX download.
 */
async function automobileXlsxReportHandler(action, _options, env) {
    if (action.report_type !== "xlsx" || !action.data || !action.data.model) {
        return false;
    }
    const ui = env?.services?.ui;
    ui?.block();
    try {
        await download({
            url: "/automobile_sales/xlsx_reports",
            data: action.data,
        });
    } finally {
        ui?.unblock();
    }
    return true;
}

registry
    .category("ir.actions.report handlers")
    .add("automobile_sales_xlsx", automobileXlsxReportHandler);
