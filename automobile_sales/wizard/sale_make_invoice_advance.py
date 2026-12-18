# -*- coding: utf-8 -*-

from odoo import models


class SaleAdvancePaymentInv(models.TransientModel):
    _inherit = 'sale.advance.payment.inv'

    def create_invoices(self):
        self.sale_order_ids._check_automobile_pdi_before_invoice()
        return super().create_invoices()
