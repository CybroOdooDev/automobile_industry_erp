# -*- coding: utf-8 -*-

from odoo import fields, models


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    automobile_source_pdi_id = fields.Many2one(
        'automobile.pdi',
        string='Source Failed PDI',
        copy=False,
        tracking=True,
    )
    automobile_sale_order_id = fields.Many2one(
        'sale.order',
        string='Automobile Sales Order',
        copy=False,
        tracking=True,
    )
