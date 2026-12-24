# -*- coding: utf-8 -*-

from odoo import api, fields, models


class PurchaseOrder(models.Model):
    """Automobile dealership extensions for purchase.order."""

    _inherit = 'purchase.order'

    automobile_source_pdi_id = fields.Many2one(
        'automobile.pdi',
        string='Source Failed PDI',
        copy=False,
        tracking=True,
        help='Failed PDI record that triggered this replacement vehicle Purchase Order.',
    )
    automobile_sale_order_id = fields.Many2one(
        'sale.order',
        string='Automobile Sales Order',
        copy=False,
        tracking=True,
        help='Customer Sales Order associated with this replacement vehicle or HSRP Purchase Order.',
    )
    automobile_license_plate_id = fields.Many2one(
        'automobile.license.plate',
        string='Automobile License Plate (HSRP)',
        copy=False,
        tracking=True,
        help='HSRP License Plate record whose procurement cost and receipt status sync with this Purchase Order.',
    )

    def _sync_hsrp_plate_cost(self):
        """Keep HSRP unit cost synced from the PO without adding a charge line to the Sales Order (already included in RTO fee)."""
        for po in self.filtered(lambda p: p.automobile_license_plate_id and p.state != 'cancel'):
            plate = po.automobile_license_plate_id.sudo()
            amount = sum(po.sudo().order_line.mapped('price_subtotal'))
            if amount > 0 and plate.hsrp_unit_cost != amount:
                plate.with_context(skip_state_lock=True).write({'hsrp_unit_cost': amount})

    def button_confirm(self):
        """Handle button confirm."""
        res = super().button_confirm()
        self._sync_hsrp_plate_cost()
        return res

    def write(self, vals):
        """Update records while enforcing dealership workflow locks and syncs."""
        res = super().write(vals)
        if {'order_line', 'state'} & set(vals):
            self._sync_hsrp_plate_cost()
        return res


class PurchaseOrderLine(models.Model):
    """Automobile dealership extensions for purchase.order.line."""

    _inherit = 'purchase.order.line'

    @api.model_create_multi
    def create(self, vals_list):
        """Create records with automobile dealership defaults and validations."""
        lines = super().create(vals_list)
        lines.mapped('order_id')._sync_hsrp_plate_cost()
        return lines

    def write(self, vals):
        """Update records while enforcing dealership workflow locks and syncs."""
        res = super().write(vals)
        if {'price_unit', 'product_qty'} & set(vals):
            self.mapped('order_id')._sync_hsrp_plate_cost()
        return res
