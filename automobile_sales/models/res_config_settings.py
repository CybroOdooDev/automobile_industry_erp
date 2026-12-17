# -*- coding: utf-8 -*-

from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    test_drive_km_limit = fields.Float(
        related='company_id.test_drive_km_limit',
        readonly=False,
    )
    automobile_trim_attribute_id = fields.Many2one(
        related='company_id.automobile_trim_attribute_id',
        readonly=False,
    )
    automobile_fuel_attribute_id = fields.Many2one(
        related='company_id.automobile_fuel_attribute_id',
        readonly=False,
    )
    automobile_transmission_attribute_id = fields.Many2one(
        related='company_id.automobile_transmission_attribute_id',
        readonly=False,
    )
    automobile_color_attribute_id = fields.Many2one(
        related='company_id.automobile_color_attribute_id',
        readonly=False,
    )
    automobile_auto_create_fleet_stock = fields.Boolean(
        related='company_id.automobile_auto_create_fleet_stock',
        readonly=False,
    )
    automobile_hsrp_vendor_id = fields.Many2one(
        related='company_id.automobile_hsrp_vendor_id',
        readonly=False,
    )
    automobile_hsrp_product_id = fields.Many2one(
        related='company_id.automobile_hsrp_product_id',
        readonly=False,
    )
