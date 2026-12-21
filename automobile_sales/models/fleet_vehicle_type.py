# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class FleetVehicleType(models.Model):
    """Vehicle Type model."""

    _name = 'fleet.vehicle.type'
    _description = 'Vehicle Type'
    _order = 'name, id'

    name = fields.Char(
        string='Vehicle Type',
        required=True,
        help='Vehicle Type for this record.',
    )
    vehicle_type = fields.Selection(
        selection=[('car', 'Car'), ('bike', 'Bike'), ('other', 'Other')],
        string='Base Layout',
        default='car',
        required=True,
        help='Current selection for base layout.',
    )
    road_tax_rate = fields.Float(
        string='Road Tax Rate (%)',
        default=0.0,
        help='Percentage of Ex-Showroom Price applied as Road Tax on quotations for this vehicle type.',
    )
    has_airbags = fields.Boolean(
        string='Supports Airbags',
        default=False,
        help='Enable if vehicles of this type support airbags.',
    )
    active = fields.Boolean(default=True, help='Indicates whether active is enabled or active.')

    @api.constrains('road_tax_rate')
    def _check_road_tax_rate(self):
        """Validate constraints on road tax rate."""
        for rec in self:
            if rec.road_tax_rate < 0.0:
                raise ValidationError(_('Road Tax Rate (%) cannot be negative.'))
