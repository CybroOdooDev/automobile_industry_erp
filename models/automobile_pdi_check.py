# -*- coding: utf-8 -*-

from odoo import api, fields, models


DEFAULT_PDI_ITEMS = [
    (10, 'Exterior Body, Paint & Glass Inspection'),
    (20, 'Interior Trim, Electronics & Infotainment Check'),
    (30, 'Engine / Battery, Fluids & Diagnostics Check'),
    (40, 'Lights, Brakes, Tires & Road Test'),
    (50, 'Spare Wheel, Toolkit, First-Aid & Owner Manual'),
]


class AutomobilePdiCheck(models.Model):
    _name = 'automobile.pdi.check'
    _description = 'Pre-Delivery Inspection Checklist Item'
    _order = 'sequence, id'

    name = fields.Char(string='Check Item', required=True)
    sequence = fields.Integer(default=10)
    sale_order_id = fields.Many2one('sale.order', string='Sales Order', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one('res.company', related='sale_order_id.company_id', store=True)
    status = fields.Selection(
        selection=[
            ('pending', 'Pending'),
            ('passed', 'Passed'),
            ('failed', 'Failed'),
        ],
        string='Status',
        default='pending',
        required=True,
    )
    checked_by_id = fields.Many2one('res.users', string='', readonly=True)
    verified_by =fields.Selection(selection=[
        ('user', 'Employee'),
        ('cus', 'Customer'),
    ],string='Verified By',required=True)
    checked_date = fields.Datetime(string='Checked On', readonly=True)
    remarks = fields.Char(string='Remarks')

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records.mapped('sale_order_id')._sync_pdi_status_from_checklist()
        return records

    def write(self, vals):
        if 'status' in vals and vals['status'] in ('passed', 'failed'):
            vals.setdefault('checked_date', fields.Datetime.now())
        res = super().write(vals)
        if 'status' in vals:
            self.mapped('sale_order_id')._sync_pdi_status_from_checklist()
        return res

    def unlink(self):
        orders = self.mapped('sale_order_id')
        res = super().unlink()
        orders._sync_pdi_status_from_checklist()
        return res
