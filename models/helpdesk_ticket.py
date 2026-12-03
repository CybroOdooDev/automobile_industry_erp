# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


class HelpdeskTicket(models.Model):
    _inherit = 'helpdesk.ticket'

    automobile_vehicle_product_id = fields.Many2one(
        related='sale_order_id.vehicle_product_id',
        string='Vehicle Variant',
    )
    automobile_customization_status = fields.Selection(
        related='sale_order_id.customization_status',
        string='Customization Status',
    )
