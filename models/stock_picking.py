# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import api, fields, models, _
from odoo.exceptions import UserError


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    is_automobile_delivery = fields.Boolean(
        compute='_compute_is_automobile_delivery',
        store=True,
    )
    sale_customization_status = fields.Selection(
        related='sale_id.customization_status',
        string='Customization Status',
    )
    sale_pdi_status = fields.Selection(
        related='sale_id.pdi_status',
        string='PDI Status',
    )
    sale_rto_status = fields.Selection(
        related='sale_id.rto_status',
        string='RTO Status',
    )

    @api.depends('picking_type_code', 'sale_id.is_automobile_order')
    def _compute_is_automobile_delivery(self):
        for picking in self:
            picking.is_automobile_delivery = bool(
                picking.picking_type_code == 'outgoing'
                and picking.sale_id
                and picking.sale_id.is_automobile_order
                and not getattr(picking.sale_id, 'auto_generated', False)
            )

    def _compute_state(self):
        res = super()._compute_state()
        for picking in self:
            if (
                picking.id
                and picking.state == 'assigned'
                and picking.picking_type_code == 'outgoing'
                and picking.sale_id
                and picking.sale_id.is_automobile_order
                and not getattr(picking.sale_id, 'auto_generated', False)
                and not picking.sale_id.pdi_email_sent
                and not picking.sale_id.customization_ticket_id
            ):
                picking.sale_id.sudo()._handle_vehicle_ready_at_showroom(picking)
        return res

    def button_validate(self):
        for picking in self:
            if picking.is_automobile_delivery:
                order = picking.sale_id
                if order.customization_status == 'pending_fitting':
                    raise UserError(_(
                        'Cannot deliver vehicle for %s while the Customization Repair Order is still pending.',
                        order.name,
                    ))
                if order.pdi_status != 'passed':
                    raise UserError(_(
                        'Pre-Delivery Inspection (PDI) must be marked as Passed before delivering %s.',
                        order.name,
                    ))
                if order.rto_status != 'registered':
                    raise UserError(_(
                        'Vehicle RTO Registration must be marked as Registered before delivering %s.',
                        order.name,
                    ))
        return super().button_validate()
