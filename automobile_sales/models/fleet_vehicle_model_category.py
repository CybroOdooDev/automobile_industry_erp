
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class FleetVehicleModelCategory(models.Model):
    """Automobile dealership extensions for fleet.vehicle.model.category."""

    _inherit = 'fleet.vehicle.model.category'

    seats = fields.Integer(
        string='Seating Capacity',
        help='Default seating capacity for vehicles in this category.',
    )
    doors = fields.Integer(
        string='Number of Doors',
        help='Default number of doors for vehicles in this category.',
    )
    vehicle_type_ids = fields.Many2many(
        'fleet.vehicle.type',
        'fleet_category_vehicle_type_rel',
        'category_id',
        'vehicle_type_id',
        string='Vehicle Types',
        help='Vehicle types for which this category is available.',
    )

    @api.constrains('seats', 'doors')
    def _check_non_negative_capacity(self):
        """Validate constraints on non negative capacity."""
        for category in self:
            if category.seats < 0:
                raise ValidationError(_('Seating Capacity cannot be negative.'))
            if category.doors < 0:
                raise ValidationError(_('Number of Doors cannot be negative.'))

