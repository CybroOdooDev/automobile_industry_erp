# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import api, fields, models


AUTOMOBILE_LINE_TYPES = [
    ('vehicle', 'Vehicle (Ex-Showroom)'),
    ('road_tax', 'Road Tax'),
    ('insurance', 'Insurance'),
    ('rto_charge', 'RTO Registration Charges'),
    ('customization', 'Customization / Accessory'),
    ('trade_in', 'Trade-In Credit'),
    ('other', 'Other'),
]


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    automobile_line_type = fields.Selection(
        selection=AUTOMOBILE_LINE_TYPES,
        string='Automobile Line Type',
        default='other',
    )

    @api.onchange('product_id')
    def _onchange_product_id_automobile_type(self):
        for line in self:
            if not line.product_id or line.automobile_line_type not in (False, 'other'):
                continue
            company = line.company_id or line.order_id.company_id or self.env.company
            if line.product_id.is_vehicle:
                line.automobile_line_type = 'vehicle'
            elif line.product_id.is_vehicle_accessory:
                line.automobile_line_type = 'customization'
            elif line.product_id == company.automobile_road_tax_product_id:
                line.automobile_line_type = 'road_tax'
            elif line.product_id == company.automobile_insurance_product_id:
                line.automobile_line_type = 'insurance'
            elif line.product_id == company.automobile_rto_charge_product_id:
                line.automobile_line_type = 'rto_charge'
            elif line.product_id == company.automobile_trade_in_product_id:
                line.automobile_line_type = 'trade_in'

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        for line in lines:
            if line.automobile_line_type == 'other' and line.product_id:
                if line.product_id.is_vehicle:
                    line.automobile_line_type = 'vehicle'
                elif line.product_id.is_vehicle_accessory:
                    line.automobile_line_type = 'customization'
        return lines
