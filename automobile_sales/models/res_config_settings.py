# -*- coding: utf-8 -*-

from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    """Automobile dealership extensions for res.config.settings."""

    _inherit = 'res.config.settings'

    test_drive_km_limit = fields.Float(
        related='company_id.test_drive_km_limit',
        readonly=False,
        help='Test drive km limit referenced from company_id.test_drive_km_limit.',
    )
    automobile_hsrp_vendor_id = fields.Many2one(
        related='company_id.automobile_hsrp_vendor_id',
        readonly=False,
        help='Automobile hsrp vendor referenced from company_id.automobile_hsrp_vendor_id.',
    )
    automobile_hsrp_product_id = fields.Many2one(
        related='company_id.automobile_hsrp_product_id',
        readonly=False,
        help='Automobile hsrp product referenced from company_id.automobile_hsrp_product_id.',
    )
