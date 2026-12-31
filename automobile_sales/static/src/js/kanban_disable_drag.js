/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { KanbanRenderer } from "@web/views/kanban/kanban_renderer";

/**
 * Globally disable record drag-and-drop in all Kanban views so records cannot
 * be resequenced or moved across stages/groups by dragging.
 */
patch(KanbanRenderer.prototype, {
    get canResequenceRecords() {
        return false;
    },
});
