# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import models


class RepairOrder(models.Model):
    _inherit = 'repair.order'

    def action_repair_done(self):
        res = super().action_repair_done()
        done_orders = self.filtered(
            lambda r: r.state == 'done' and r.sale_order_id and r.sale_order_id.is_automobile_order
        )
        if done_orders:
            done_orders.mapped('sale_order_id').sudo()._on_customization_repairs_done()
        return res

    def write(self, vals):
        res = super().write(vals)
        if vals.get('state') == 'done':
            done_orders = self.filtered(
                lambda r: r.state == 'done' and r.sale_order_id and r.sale_order_id.is_automobile_order
            )
            if done_orders:
                done_orders.mapped('sale_order_id').sudo()._on_customization_repairs_done()
        return res
