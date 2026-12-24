# -*- coding: utf-8 -*-

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError


class AutomobileServiceSettings(models.TransientModel):
    """Service-scoped workshop policies and free service schedule settings for Service Managers."""

    _name = 'automobile.service.settings'
    _description = 'Service Workshop & Schedule Settings'

    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        readonly=True,
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='company_id.currency_id',
        readonly=True,
    )
    service_discount_approval_limit = fields.Float(
        string='Max Advisor Discount (%)',
        help='Service discounts above this percentage require Service Manager approval.',
    )
    service_high_value_approval_limit = fields.Monetary(
        string='High-Value Estimate Limit',
        currency_field='currency_id',
        help='Service estimates exceeding this amount require Service Manager approval before sending to the customer.',
    )
    service_allow_external_vehicles = fields.Boolean(
        string='Allow External Vehicles',
        help='Allow creating service bookings and job cards for vehicles not originally sold by the dealership.',
    )
    service_allow_credit_release = fields.Boolean(
        string='Allow Credit Handover',
        help='Allow a Service Manager to authorize vehicle handover on credit before full invoice payment.',
    )
    service_free_interval_days = fields.Integer(
        string='Free Service Interval (Days)',
        help='Number of days after vehicle delivery (or previous completed free service) used to calculate the next free service Planned Date.',
    )
    service_reminder_days_before = fields.Integer(
        string='Reminder Email Days Before Plan',
        help='Number of days before a free service Planned Date to send the reminder and self-scheduling email to the customer.',
    )
    service_default_reminder_days = fields.Integer(
        string='Next Service (Days)',
        help='Default number of days added after delivery to suggest the next periodic service.',
    )
    service_default_reminder_km = fields.Float(
        string='Next Service (km)',
        help='Default distance in kilometres added after delivery to suggest the next periodic service.',
    )

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        company = self.env.company
        vals.update({
            'company_id': company.id,
            'service_discount_approval_limit': company.service_discount_approval_limit,
            'service_high_value_approval_limit': company.service_high_value_approval_limit,
            'service_allow_external_vehicles': company.service_allow_external_vehicles,
            'service_allow_credit_release': company.service_allow_credit_release,
            'service_free_interval_days': company.service_free_interval_days,
            'service_reminder_days_before': company.service_reminder_days_before,
            'service_default_reminder_days': company.service_default_reminder_days,
            'service_default_reminder_km': company.service_default_reminder_km,
        })
        return vals

    def action_save(self):
        """Persist workshop policy and free-service schedule settings to the active company."""
        self.ensure_one()
        if not (
            self.env.user.has_group('automobile_service.automobile_service_group_manager')
            or self.env.user.has_group('base.group_system')
        ):
            raise AccessError(self.env._('Only a Service Manager or Administrator can update Service Settings.'))
        if self.service_free_interval_days < 1:
            raise ValidationError(self.env._('Free Service Interval (Days) must be at least 1 day.'))
        if self.service_reminder_days_before < 0 or self.service_default_reminder_days < 0:
            raise ValidationError(self.env._('Reminder days cannot be negative.'))
        self.company_id.sudo().write({
            'service_discount_approval_limit': self.service_discount_approval_limit,
            'service_high_value_approval_limit': self.service_high_value_approval_limit,
            'service_allow_external_vehicles': self.service_allow_external_vehicles,
            'service_allow_credit_release': self.service_allow_credit_release,
            'service_free_interval_days': self.service_free_interval_days,
            'service_reminder_days_before': self.service_reminder_days_before,
            'service_default_reminder_days': self.service_default_reminder_days,
            'service_default_reminder_km': self.service_default_reminder_km,
        })
        return {'type': 'ir.actions.act_window_close'}

