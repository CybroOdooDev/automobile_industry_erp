# -*- coding: utf-8 -*-

from odoo import models


class SaleAdvancePaymentInv(models.TransientModel):
    """Automobile dealership extensions for sale.advance.payment.inv."""

    _inherit = 'sale.advance.payment.inv'

    def create_invoices(self):
        """Handle create invoices."""
        self.sale_order_ids._check_automobile_pdi_before_invoice()
        return super().create_invoices()
