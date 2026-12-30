# -*- coding: utf-8 -*-

from odoo import fields, models


class AutomobileVehicleModelFreeService(models.Model):
    """Free service entitlement line configured on a Child Vehicle Model by Fleet Officer."""

    _name = 'automobile.vehicle.model.free.service'
    _description = 'Vehicle Model Free Service Plan Line'
    _order = 'sequence, id'

    model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Vehicle Model',
        required=True,
        ondelete='cascade',
        index=True,
        help='Child Vehicle Model to which this free service schedule line belongs.',
    )
    sequence = fields.Integer(
        default=10,
        help='Order in which free services become due (first line is scheduled upon vehicle delivery).',
    )
    service_plan_id = fields.Many2one(
        'automobile.service.plan',
        string='Service Plan',
        required=True,
        help='Service Plan included free of charge for this milestone.',
    )
    notes = fields.Char(
        string='Notes',
        help='Optional guidance or eligibility notes for this free service.',
    )


class FleetVehicleModel(models.Model):
    """Extend Child Vehicle Models with configurable Free Service lines."""

    _inherit = 'fleet.vehicle.model'

    free_service_line_ids = fields.One2many(
        'automobile.vehicle.model.free.service',
        'model_id',
        string='Free Service Schedule',
        help='Free service plans automatically copied onto brand-new vehicles of this model when delivered.',
    )
