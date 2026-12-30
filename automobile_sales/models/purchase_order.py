# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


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
    automobile_allotment_id = fields.Many2one(
        'automobile.vehicle.allotment',
        string='Vehicle Allotment',
        copy=False,
        tracking=True,
        help='Vehicle Allotment record for which this vehicle Purchase Order was created.',
    )
    automobile_license_plate_id = fields.Many2one(
        'automobile.license.plate',
        string='Automobile License Plate (HSRP)',
        copy=False,
        tracking=True,
        help='HSRP License Plate record whose procurement cost and receipt status sync with this Purchase Order.',
    )
    automobile_fleet_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Vehicle Child Model',
        copy=False,
        tracking=True,
        help='Child Vehicle Model from which this Purchase Order was created.',
    )
    automobile_allowed_vendor_ids = fields.Many2many(
        'res.partner',
        string='Child Model Vendors',
        compute='_compute_automobile_allowed_vendor_ids',
        compute_sudo=True,
    )

    @api.depends('automobile_fleet_model_id', 'automobile_fleet_model_id.vendor_line_ids.partner_id', 'automobile_fleet_model_id.vendors')
    def _compute_automobile_allowed_vendor_ids(self):
        for po in self:
            model = po.sudo().automobile_fleet_model_id
            if model:
                po.automobile_allowed_vendor_ids = model.vendor_line_ids.mapped('partner_id') | model.vendors
            else:
                po.automobile_allowed_vendor_ids = self.env['res.partner']

    @api.onchange('partner_id')
    def _onchange_partner_id_automobile_model_price(self):
        """Sync unit price from Child Model vendor line when switching between Child Model vendors."""
        for po in self:
            model = po.sudo().automobile_fleet_model_id
            if not model or not po.partner_id:
                continue
            vline = model.vendor_line_ids.filtered(lambda v: v.partner_id == po.partner_id)[:1]
            if vline and vline.cost_price > 0:
                for line in po.order_line.filtered(lambda l: not l.display_type and l.product_id.is_vehicle):
                    line.price_unit = vline.cost_price

    @api.constrains('automobile_fleet_model_id', 'partner_id')
    def _check_automobile_model_vendor(self):
        for po in self:
            if not po.automobile_fleet_model_id or not po.partner_id:
                continue
            allowed = po.sudo().automobile_allowed_vendor_ids
            if allowed and po.partner_id not in allowed:
                raise ValidationError(_(
                    'Vendor %s is not configured on Child Vehicle Model %s. Please choose one of the Child Model vendors (%s).',
                    po.partner_id.display_name,
                    po.automobile_fleet_model_id.display_name,
                    ', '.join(allowed.mapped('display_name')),
                ))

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
