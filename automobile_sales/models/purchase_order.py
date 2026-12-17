# -*- coding: utf-8 -*-

from odoo import api, fields, models


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    automobile_source_pdi_id = fields.Many2one(
        'automobile.pdi',
        string='Source Failed PDI',
        copy=False,
        tracking=True,
    )
    automobile_sale_order_id = fields.Many2one(
        'sale.order',
        string='Automobile Sales Order',
        copy=False,
        tracking=True,
    )
    automobile_license_plate_id = fields.Many2one(
        'automobile.license.plate',
        string='Automobile License Plate (HSRP)',
        copy=False,
        tracking=True,
    )

    def _sync_hsrp_plate_cost_to_sale_order(self):
        for po in self.filtered(lambda p: p.automobile_license_plate_id and p.state != 'cancel'):
            plate = po.automobile_license_plate_id.sudo()
            amount = sum(po.sudo().order_line.mapped('price_subtotal'))
            if amount > 0:
                if plate.hsrp_unit_cost != amount:
                    plate.with_context(skip_state_lock=True).write({'hsrp_unit_cost': amount})
                plate._sync_plate_charge_to_sale_order()

    def button_confirm(self):
        res = super().button_confirm()
        self._sync_hsrp_plate_cost_to_sale_order()
        return res

    def write(self, vals):
        res = super().write(vals)
        if {'order_line', 'state'} & set(vals):
            self._sync_hsrp_plate_cost_to_sale_order()
        return res


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.mapped('order_id')._sync_hsrp_plate_cost_to_sale_order()
        return lines

    def write(self, vals):
        res = super().write(vals)
        if {'price_unit', 'product_qty'} & set(vals):
            self.mapped('order_id')._sync_hsrp_plate_cost_to_sale_order()
        return res
