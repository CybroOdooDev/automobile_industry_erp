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

    def _action_done(self):
        res = super()._action_done()
        incoming_po_pickings = self.filtered(
            lambda p: p.state == 'done' and p.picking_type_code == 'incoming' and p.purchase_id
        )
        if incoming_po_pickings:
            po_ids = incoming_po_pickings.mapped('purchase_id').ids
            orders = self.env['sale.order'].sudo().search([
                ('intercompany_po_ids', 'in', po_ids),
                ('is_automobile_order', '=', True),
            ])
            for order in orders:
                matching_picking = incoming_po_pickings.filtered(
                    lambda p, o=order: p.purchase_id in o.intercompany_po_ids
                )[:1]
                order._handle_vehicle_ready_at_showroom(arrival_picking=matching_picking)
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
