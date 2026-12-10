# -*- coding: utf-8 -*-

from odoo import api, fields, models


AUTOMOBILE_LINE_TYPES = [
    ('vehicle', 'Vehicle (Ex-Showroom)'),
    ('road_tax', 'Road Tax'),
    ('insurance', 'Vehicle Insurance'),
    ('rto_charge', 'RTO Registration Charges'),
    ('accessory', 'Accessory / Option'),
    ('trade_in', 'Trade-In Deduction'),
    ('discount', 'Global Discount'),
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
            elif line.product_id == company.x('road_tax', create_if_missing=False):
                line.automobile_line_type = 'road_tax'
            elif line.product_id == company._get_automobile_service_product('insurance', create_if_missing=False):
                line.automobile_line_type = 'insurance'
            elif line.product_id == company._get_automobile_service_product('rto_charge', create_if_missing=False):
                line.automobile_line_type = 'rto_charge'
            elif line.product_id == company._get_automobile_service_product('trade_in', create_if_missing=False):
                line.automobile_line_type = 'trade_in'
            elif company.sale_discount_product_id and line.product_id == company.sale_discount_product_id:
                line.automobile_line_type = 'discount'
