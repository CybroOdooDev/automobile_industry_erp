# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    stock_allocation_strategy = fields.Selection(
        related='company_id.stock_allocation_strategy',
        readonly=False,
    )
    showroom_priority = fields.Integer(
        related='company_id.showroom_priority',
        readonly=False,
    )
    discount_approval_limit = fields.Float(
        related='company_id.discount_approval_limit',
        readonly=False,
    )
    token_percentage = fields.Float(
        related='company_id.token_percentage',
        readonly=False,
    )
    lead_followup_days = fields.Integer(
        related='company_id.lead_followup_days',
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
    automobile_rto_charge_product_id = fields.Many2one(
        related='company_id.automobile_rto_charge_product_id',
        readonly=False,
    )
    automobile_trade_in_product_id = fields.Many2one(
        related='company_id.automobile_trade_in_product_id',
        readonly=False,
    )
    automobile_customization_team_id = fields.Many2one(
        related='company_id.automobile_customization_team_id',
        readonly=False,
    )
    automobile_trade_in_inspector_id = fields.Many2one(
        related='company_id.automobile_trade_in_inspector_id',
        readonly=False,
    )
    automobile_manufacturing_company_id = fields.Many2one(
        related='company_id.automobile_manufacturing_company_id',
        readonly=False,
    )
