# -*- coding: utf-8 -*-

from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    """Expose automobile service settings under Dealership Settings."""

    _inherit = 'res.config.settings'

    service_discount_approval_limit = fields.Float(
        related='company_id.service_discount_approval_limit',
        readonly=False,
    )
    service_high_value_approval_limit = fields.Monetary(
        related='company_id.service_high_value_approval_limit',
        readonly=False,
    )
    service_allow_external_vehicles = fields.Boolean(
        related='company_id.service_allow_external_vehicles',
        readonly=False,
    )
    service_allow_credit_release = fields.Boolean(
        related='company_id.service_allow_credit_release',
        readonly=False,
    )
    service_default_reminder_days = fields.Integer(
        related='company_id.service_default_reminder_days',
        readonly=False,
    )
    service_default_reminder_km = fields.Float(
        related='company_id.service_default_reminder_km',
        readonly=False,
    )
    service_free_interval_days = fields.Integer(
        related='company_id.service_free_interval_days',
        readonly=False,
    )
    service_reminder_days_before = fields.Integer(
        related='company_id.service_reminder_days_before',
        readonly=False,
    )
