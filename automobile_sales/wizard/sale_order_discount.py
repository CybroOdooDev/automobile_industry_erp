# -*- coding: utf-8 -*-

from odoo import Command, models, _


class SaleOrderDiscount(models.TransientModel):
    """Automobile dealership extensions for sale.order.discount."""

    _inherit = 'sale.order.discount'

    def _get_discountable_order_lines(self):
        """Return discountable order lines."""
        lines = super()._get_discountable_order_lines()
        if self.sale_order_id.is_automobile_order or self.env.context.get('automobile_vehicle_only_discount'):
            return lines.filtered(lambda l: l.automobile_line_type == 'vehicle' or l.product_id.is_vehicle)[:1]
        if self.env.context.get('automobile_exclude_trade_in_discount'):
            return lines.filtered(lambda l: l.automobile_line_type not in ('trade_in', 'discount'))
        return lines

    def _create_discount_lines(self):
        """Internal helper to create discount lines."""
        self.ensure_one()
        order = self.sale_order_id
        if not order.is_automobile_order:
            return super()._create_discount_lines()

        discount_product = self._get_discount_product()
        existing_discount_lines = order.order_line.filtered(
            lambda l: l.automobile_line_type == 'discount'
            or (discount_product and l.product_id == discount_product)
        )
        if existing_discount_lines:
            existing_discount_lines.unlink()

        vehicle_line = self._get_discountable_order_lines()[:1]
        ex_showroom_price = (
            order.fleet_model_id.base_list_price
            if order.fleet_model_id and order.fleet_model_id.base_list_price > 0
            else (vehicle_line.price_unit if vehicle_line else 0.0)
        )
        if self.discount_type == 'so_discount':
            pct = (self.discount_percentage or 0.0) * 100.0
            discount_amount = order.currency_id.round(ex_showroom_price * (self.discount_percentage or 0.0))
            name = _('Discount %s%% (Ex-Showroom Price)', f'{pct:g}')
        else:
            discount_amount = order.currency_id.round(self.discount_amount or 0.0)
            name = _('Discount (Ex-Showroom Price)')

        if discount_amount <= 0:
            order._sync_automobile_line_sections()
            return

        self.env['sale.order.line'].with_context(skip_discount_lock=True).create({
            'order_id': order.id,
            'sequence': 800,
            'product_id': discount_product.id,
            'name': name,
            'product_uom_qty': 1.0,
            'price_unit': -abs(discount_amount),
            'tax_ids': [Command.set(vehicle_line.tax_ids.ids)] if vehicle_line else [Command.clear()],
            'automobile_line_type': 'discount',
        })
        order._sync_automobile_line_sections()
