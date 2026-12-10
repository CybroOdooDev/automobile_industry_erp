# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    is_automobile_delivery = fields.Boolean(
        compute='_compute_is_automobile_delivery',
        store=True,
    )
    automobile_pdi_id = fields.Many2one(
        'automobile.pdi',
        related='sale_id.pdi_id',
        string='PDI Checklist',
    )
    automobile_rto_id = fields.Many2one(
        'automobile.rto.registration',
        related='sale_id.rto_id',
        string='RTO Registration',
    )
    pdi_state = fields.Selection(related='sale_id.pdi_state', string='PDI Status')
    rto_state = fields.Selection(related='sale_id.rto_state', string='RTO Status')
    can_process_delivery = fields.Boolean(
        string='Can Process Delivery',
        compute='_compute_can_process_delivery',
    )

    def _compute_can_process_delivery(self):
        for picking in self:
            if picking.is_automobile_delivery and picking.sale_id:
                picking.can_process_delivery = picking.sale_id._is_user_delivery_authorized()
            else:
                picking.can_process_delivery = True

    @api.depends('picking_type_code', 'sale_id.is_automobile_order')
    def _compute_is_automobile_delivery(self):
        for picking in self:
            picking.is_automobile_delivery = bool(
                picking.picking_type_code == 'outgoing'
                and picking.sale_id
                and picking.sale_id.is_automobile_order
            )

    def action_validate_automobile_delivery(self):
        return self.button_validate()

    def button_validate(self):
        auto_pickings = self.filtered('is_automobile_delivery')
        other_pickings = self - auto_pickings
        for picking in auto_pickings:
            order = picking.sale_id
            order._check_delivery_permission()
            if not order.pdi_id or order.pdi_id.state != 'passed':
                raise UserError(_('PDI Checklist must be marked PASSED before delivering %s.', order.name))
            if not order.rto_id or order.rto_id.state != 'registered':
                raise UserError(_('RTO Registration must be marked REGISTERED before delivering %s.', order.name))

        res = True
        if auto_pickings:
            res = super(StockPicking, auto_pickings.sudo()).button_validate()
        if other_pickings:
            other_res = super(StockPicking, other_pickings).button_validate()
            if not auto_pickings:
                res = other_res

        delivered_state = self.env.ref('automobile_sales.fleet_vehicle_state_delivered', raise_if_not_found=False)
        for picking in auto_pickings.filtered(lambda p: p.state == 'done'):
            order = picking.sale_id
            lot = picking.move_line_ids.filtered(lambda ml: ml.product_id.is_vehicle).mapped('lot_id')[:1]
            vehicle = order._assign_or_create_fleet_unit(lot=lot)
            if vehicle:
                vals = {
                    'customer_id': order.partner_id.id,
                    'driver_id': order.partner_id.id,
                    'vehicle_role': 'customer_sold',
                    'acquisition_date': fields.Date.context_today(picking),
                }
                if order.rto_id and order.rto_id.perm_reg_no and not vehicle.license_plate:
                    vals['license_plate'] = order.rto_id.perm_reg_no.strip()
                if delivered_state:
                    vals['state_id'] = delivered_state.id
                vehicle.sudo().with_context(skip_fleet_product_sync=True).write(vals)
        return res

    def action_open_pdi(self):
        self.ensure_one()
        return self.sale_id.action_open_pdi()

    def action_open_rto(self):
        self.ensure_one()
        return self.sale_id.action_open_rto()
