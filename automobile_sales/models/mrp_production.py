# -*- coding: utf-8 -*-

from odoo import fields, models


class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    automobile_sale_order_id = fields.Many2one(
        'sale.order',
        string='Automobile Sales Order',
        copy=False,
    )

    def _notify_automobile_order_ready(self):
        done_mos = self.filtered(lambda mo: mo.state == 'done')
        if not done_mos:
            return
        orders = done_mos.mapped('automobile_sale_order_id') | self.env['sale.order'].sudo().search([
            ('automobile_mo_ids', 'in', done_mos.ids),
            ('is_automobile_order', '=', True),
        ])
        for order in orders:
            linked_mo = (order.automobile_mo_ids & done_mos)[:1]
            finished_lot = linked_mo.lot_producing_ids[:1] if linked_mo else False
            if order.allocation_status != 'ready' or not order.pdi_id or not order.rto_id:
                order._on_vehicle_ready_for_delivery(finished_lot=finished_lot)

    def button_mark_done(self):
        res = super().button_mark_done()
        self._notify_automobile_order_ready()
        return res

    def write(self, vals):
        res = super().write(vals)
        if vals.get('state') == 'done':
            self._notify_automobile_order_ready()
        return res
