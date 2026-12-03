# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import models


class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    def _notify_automobile_orders_ready(self):
        done_mos = self.filtered(lambda mo: mo.state == 'done')
        if not done_mos:
            return
        orders = self.env['sale.order'].sudo().search([
            ('automobile_mo_ids', 'in', done_mos.ids),
            ('is_automobile_order', '=', True),
        ])
        for order in orders:
            linked_mo = (order.automobile_mo_ids & done_mos)[:1]
            finished_lot = linked_mo.lot_producing_ids if linked_mo else False
            order._handle_vehicle_ready_at_showroom(finished_lot=finished_lot)

    def button_mark_done(self):
        res = super().button_mark_done()
        self._notify_automobile_orders_ready()
        return res

    def write(self, vals):
        res = super().write(vals)
        if vals.get('state') == 'done':
            self._notify_automobile_orders_ready()
        return res
