# -*- coding: utf-8 -*-

from odoo import fields, models


class ResCompany(models.Model):
    """Automobile service settings stored per company."""

    _inherit = 'res.company'

    service_discount_approval_limit = fields.Float(
        string='Service Discount Approval Limit (%)',
        default=10.0,
        help='Service discounts above this percentage require Service Manager approval.',
    )
    service_high_value_approval_limit = fields.Monetary(
        string='High-Value Estimate Approval Limit',
        currency_field='currency_id',
        default=50000.0,
        help='Service estimates exceeding this amount require Service Manager approval before sending to the customer.',
    )
    service_allow_external_vehicles = fields.Boolean(
        string='Allow Servicing External Vehicles',
        default=True,
        help='Allow creating service bookings and job cards for vehicles not originally sold by the dealership.',
    )
    service_allow_credit_release = fields.Boolean(
        string='Allow Manager Credit Release at Handover',
        default=True,
        help='Allow a Service Manager to authorize vehicle handover on credit before full invoice payment.',
    )
    service_default_reminder_days = fields.Integer(
        string='Default Next-Service Interval (Days)',
        default=180,
        help='Default number of days added after delivery to suggest the next periodic service.',
    )
    service_default_reminder_km = fields.Float(
        string='Default Next-Service Interval (km)',
        default=10000.0,
        help='Default distance in kilometres added after delivery to suggest the next periodic service.',
    )
    service_free_interval_days = fields.Integer(
        string='Free Service Interval (Days)',
        default=90,
        help='Number of days after vehicle delivery (or previous completed free service) used to calculate the next free service Planned Date.',
    )
    service_reminder_days_before = fields.Integer(
        string='Reminder Days Before Planned Date',
        default=7,
        help='Number of days before a free service Planned Date to send the reminder and self-scheduling email to the customer.',
    )
