# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import UserError


AUTOMOBILE_LINE_TYPES = [
    ('vehicle', 'Vehicle (Ex-Showroom)'),
    ('road_tax', 'Road Tax'),
    ('insurance', 'Vehicle Insurance'),
    ('rto_charge', 'RTO Registration Charges'),
    ('accessory', 'Accessory / Option'),
    ('trade_in', 'Trade-In Deduction'),
    ('other', 'Other'),
]


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    automobile_line_type = fields.Selection(
        selection=AUTOMOBILE_LINE_TYPES,
        string='Automobile Line Type',
        default='other',
    )
    job_card_line_id = fields.Many2one(
        'automobile.job.card.line',
        string='Job Card Customisation Line',
        copy=False,
        ondelete='set null',
    )

    @api.onchange('product_id')
    def _onchange_product_id_auto_type(self):
        for line in self:
            if not line.product_id:
                continue
            company = line.company_id or line.order_id.company_id or self.env.company
            if line.product_id.is_vehicle:
                line.automobile_line_type = 'vehicle'
            elif line.product_id.is_vehicle_accessory:
                line.automobile_line_type = 'accessory'
            elif line.product_id == company._get_automobile_service_product('road_tax', create_if_missing=False):
                line.automobile_line_type = 'road_tax'
            elif line.product_id == company._get_automobile_service_product('insurance', create_if_missing=False):
                line.automobile_line_type = 'insurance'
            elif line.product_id == company._get_automobile_service_product('rto_charge', create_if_missing=False):
                line.automobile_line_type = 'rto_charge'
            elif line.product_id == company._get_automobile_service_product('trade_in', create_if_missing=False):
                line.automobile_line_type = 'trade_in'

    @api.constrains('discount')
    def _check_crm_discount_lock(self):
        if self.env.context.get('skip_discount_lock') or self.env.user.has_group('automobile_sales.group_automobile_sales_manager'):
            return
        for line in self.filtered(lambda l: not l.display_type and l.order_id.is_automobile_order):
            order = line.order_id
            company = order.company_id or self.env.company
            max_allowed = order.crm_approved_discount_pct if (order.job_card_id or order.opportunity_id) else (company.discount_approval_limit or 0.0)
            if order.crm_approved_discount_pct > max_allowed:
                max_allowed = order.crm_approved_discount_pct
            if line.discount > max_allowed:
                raise UserError(_(
                    'Discount (%s%%) exceeds the Sales Manager approved / allowed limit (%s%%).',
                    line.discount,
                    max_allowed,
                ))
