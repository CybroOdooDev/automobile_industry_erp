# -*- coding: utf-8 -*-

from odoo import fields, models


class CrmStage(models.Model):
    """Automobile dealership extensions for crm.stage."""

    _inherit = 'crm.stage'

    is_negotiation = fields.Boolean(
        string='Is Dealership Negotiation Stage',
        help='Marks the CRM stage where vehicle discounts are negotiated and approved by the Sales Manager prior to Quotation creation.',
    )
