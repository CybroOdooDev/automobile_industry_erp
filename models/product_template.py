# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    is_vehicle = fields.Boolean(
        string='Is Automobile Vehicle',
        help="Enable for vehicle models sold in the dealership ERP.",
    )
    is_vehicle_accessory = fields.Boolean(
        string='Is Vehicle Customization Accessory',
        help="Enable for extra accessories or fittings installed via Customization Repair Orders.",
    )

    @api.onchange('is_vehicle')
    def _onchange_is_vehicle(self):
        for rec in self:
            if rec.is_vehicle:
                rec.is_vehicle_accessory = False

    @api.onchange('is_vehicle_accessory')
    def _onchange_is_vehicle_accessory(self):
        for rec in self:
            if rec.is_vehicle_accessory:
                rec.is_vehicle = False

    @api.onchange('type')
    def _onchange_type_clear_automobile_flags(self):
        for rec in self:
            if rec.type != 'consu':
                rec.is_vehicle = False
                rec.is_vehicle_accessory = False

    @api.constrains('is_vehicle', 'is_vehicle_accessory', 'type')
    def _check_automobile_product_flags(self):
        for rec in self:
            if rec.is_vehicle and rec.is_vehicle_accessory:
                raise ValidationError(_(
                    'A product cannot be both an Automobile Vehicle and a Vehicle Customization Accessory at the same time.'
                ))
            if (rec.is_vehicle or rec.is_vehicle_accessory) and rec.type != 'consu':
                raise ValidationError(_(
                    'Automobile Vehicle and Vehicle Customization Accessory flags can only be enabled when Product Type is Goods.'
                ))
