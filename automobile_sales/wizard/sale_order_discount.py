# -*- coding: utf-8 -*-

from odoo import models


class SaleOrderDiscount(models.TransientModel):
    _inherit = 'sale.order.discount'

    def _get_discountable_order_lines(self):
        lines = super()._get_discountable_order_lines()
        if self.env.context.get('automobile_exclude_trade_in_discount'):
            lines = lines.filtered(lambda l: l.automobile_line_type not in ('trade_in', 'discount'))
        return lines
