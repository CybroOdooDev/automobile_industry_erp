# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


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
