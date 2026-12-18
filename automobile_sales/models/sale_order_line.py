# -*- coding: utf-8 -*-

from odoo import api, fields, models


AUTOMOBILE_LINE_TYPES = [
    ('vehicle', 'Vehicle (Ex-Showroom)'),
    ('road_tax', 'Road Tax'),
    ('insurance', 'Vehicle Insurance'),
    ('rto_charge', 'RTO Registration Charges'),
    ('fancy_number', 'Fancy / Choice Number Fee'),
    ('hsrp_plate', 'HSRP License Plate Charges'),
    ('accessory', 'Accessory / Option'),
    ('trade_in', 'Trade-In Deduction'),
    ('discount', 'Global Discount'),
    ('other', 'Other'),
]

AUTOMOBILE_SECTION_KEYS = [
    ('vehicle', 'Vehicle'),
    ('service_fee', 'Service Fees'),
    ('customisation', 'Customisations'),
    ('discount', 'Discount'),
    ('trade_in', 'Trade-In'),
]


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    automobile_line_type = fields.Selection(
        selection=AUTOMOBILE_LINE_TYPES,
        string='Automobile Line Type',
        default='other',
    )
    automobile_section_key = fields.Selection(
        selection=AUTOMOBILE_SECTION_KEYS,
        string='Automobile Section',
        copy=True,
    )
    job_card_line_id = fields.Many2one(
        'automobile.job.card.line',
        string='Job Card Customisation Line',
        copy=False,
        ondelete='set null',
    )
    trade_in_id = fields.Many2one(
        'automobile.trade.in',
        string='Trade-In Record',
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
            elif line.product_id == company._get_automobile_service_product('fancy_number', create_if_missing=False):
                line.automobile_line_type = 'fancy_number'
            elif line.product_id == company._get_automobile_service_product('hsrp_plate', create_if_missing=False):
                line.automobile_line_type = 'hsrp_plate'
            elif line.product_id == company._get_automobile_service_product('trade_in', create_if_missing=False):
                line.automobile_line_type = 'trade_in'
            elif company.sale_discount_product_id and line.product_id == company.sale_discount_product_id:
                line.automobile_line_type = 'discount'

    def _action_launch_stock_rule(self, *, previous_product_uom_qty=False):
        if self.env.context.get('allow_automobile_delivery_procurement') or self.env.context.get('skip_procurement'):
            return super()._action_launch_stock_rule(previous_product_uom_qty=previous_product_uom_qty)
        deferred_lines = self.filtered(
            lambda l: l.order_id.is_automobile_order and (not l.order_id.rto_id or l.order_id.rto_id.state != 'completed')
        )
        normal_lines = self - deferred_lines
        if not normal_lines:
            return True
        return super(SaleOrderLine, normal_lines)._action_launch_stock_rule(
            previous_product_uom_qty=previous_product_uom_qty,
        )
