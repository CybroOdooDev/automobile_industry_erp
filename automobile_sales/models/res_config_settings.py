# -*- coding: utf-8 -*-

from odoo import api, fields, models


class ResConfigSettings(models.TransientModel):
    """Automobile dealership extensions for res.config.settings."""

    _inherit = 'res.config.settings'

    automobile_currency_id = fields.Many2one(
        related='company_id.currency_id',
        readonly=True,
    )
    test_drive_km_limit = fields.Float(
        related='company_id.test_drive_km_limit',
        readonly=False,
    )
    automobile_rto_charge_product_id = fields.Many2one(
        related='company_id.automobile_rto_charge_product_id',
        readonly=False,
    )
    automobile_rto_registration_fee = fields.Monetary(
        related='company_id.automobile_rto_registration_fee',
        currency_field='automobile_currency_id',
        readonly=False,
    )
    automobile_road_tax_product_id = fields.Many2one(
        related='company_id.automobile_road_tax_product_id',
        readonly=False,
    )
    automobile_insurance_product_id = fields.Many2one(
        related='company_id.automobile_insurance_product_id',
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

    @api.model
    def default_get(self, fields_list):
        """Ensure default statutory service products (RTO, Road Tax, Insurance) are prefilled in Settings."""
        vals = super().default_get(fields_list)
        company = (
            self.env['res.company'].browse(vals['company_id'])
            if vals.get('company_id')
            else self.env.company
        )
        product_defaults = (
            ('automobile_rto_charge_product_id', 'rto_charge'),
            ('automobile_road_tax_product_id', 'road_tax'),
            ('automobile_insurance_product_id', 'insurance'),
        )
        for field_name, service_key in product_defaults:
            if field_name in fields_list and not vals.get(field_name):
                product = company._get_automobile_service_product(service_key)
                if product:
                    vals[field_name] = product.id
        if 'automobile_hsrp_product_id' in fields_list and not vals.get('automobile_hsrp_product_id'):
            hsrp_product = company._get_automobile_hsrp_product()
            if hsrp_product:
                vals['automobile_hsrp_product_id'] = hsrp_product.id
        return vals
