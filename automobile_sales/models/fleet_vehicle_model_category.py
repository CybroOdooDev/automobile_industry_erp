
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

    def write(self, vals):
        """Propagate Seating Capacity and Number of Doors updates to models in this category."""
        res = super().write(vals)
        if {'seats', 'doors'} & set(vals):
            Model = self.env['fleet.vehicle.model'].sudo()
            for category in self:
                models_rec = Model.search([('category_id', '=', category.id)])
                if models_rec:
                    updates = {}
                    if 'seats' in vals:
                        updates['seats'] = category.seats
                    if 'doors' in vals:
                        updates['doors'] = category.doors
                    models_rec.with_context(skip_model_variant_sync=True).write(updates)
        return res

