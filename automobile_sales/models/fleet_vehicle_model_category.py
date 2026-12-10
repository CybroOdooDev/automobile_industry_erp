
from odoo import api, fields, models
from odoo.exceptions import ValidationError

class FleetVehicleModelCategory(models.Model):
    _inherit = 'fleet.vehicle.model.category'

    seats = fields.Integer(
        string='Seating Capacity',
        help='Default seating capacity for vehicles in this category.',
    )
    doors = fields.Integer(
        string='Number of Doors',
        help='Default number of doors for vehicles in this category.',
    )

    @api.constrains('seats', 'doors')
    def _check_non_negative_capacity(self):
        for category in self:
            if category.seats < 0:
                raise ValidationError(_('Seating Capacity cannot be negative.'))
            if category.doors < 0:
                raise ValidationError(_('Number of Doors cannot be negative.'))

