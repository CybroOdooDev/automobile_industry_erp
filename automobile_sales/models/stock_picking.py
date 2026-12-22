# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import UserError


class StockMove(models.Model):
    """Automobile dealership extensions for stock.move."""

    _inherit = 'stock.move'

    def _action_assign(self, force_qty=False):
        """Internal helper to action assign."""
        res = super()._action_assign(force_qty=force_qty)
        pickings = self.mapped('picking_id').filtered(
            lambda p: p.picking_type_code == 'outgoing' and p.sale_id and p.sale_id.is_automobile_order
        )
        if pickings:
            pickings.sudo()._check_and_create_automobile_pdi()
        return res


class StockPicking(models.Model):
    """Automobile dealership extensions for stock.picking."""

    _inherit = 'stock.picking'

    is_automobile_delivery = fields.Boolean(
        compute='_compute_is_automobile_delivery',
        store=True,
        help='Indicates whether is automobile delivery is enabled or active.',
    )
    is_vehicle_available = fields.Boolean(
        string='Vehicle Forecast Available',
        compute='_compute_is_vehicle_available',
        help='Indicates whether vehicle forecast available is enabled or active.',
    )
    automobile_pdi_id = fields.Many2one(
        'automobile.pdi',
        related='sale_id.pdi_id',
        string='PDI Checklist',
        help='PDI Checklist referenced from sale_id.pdi_id.',
    )
    automobile_rto_id = fields.Many2one(
        'automobile.rto.registration',
        related='sale_id.rto_id',
        string='RTO Registration',
        help='RTO Registration referenced from sale_id.rto_id.',
    )
    automobile_insurance_policy_id = fields.Many2one(
        'automobile.insurance.policy',
        related='sale_id.insurance_policy_id',
        string='Insurance Policy',
    )
    pdi_state = fields.Selection(related='sale_id.pdi_state', string='PDI Status', help='PDI Status referenced from sale_id.pdi_state.')
    pdi_inspector_id = fields.Many2one(
        'res.users',
        related='automobile_pdi_id.inspector_id',
        string='PDI Quality Inspector',
        help='PDI Quality Inspector referenced from automobile_pdi_id.inspector_id.',
    )
    insurance_policy_state = fields.Selection(
        related='sale_id.insurance_policy_state',
        string='Insurance Status',
    )
    is_customer_invoice_paid = fields.Boolean(
        related='sale_id.is_customer_invoice_paid',
        string='Customer Payment Completed',
    )
    rto_state = fields.Selection(related='sale_id.rto_state', string='RTO Status', help='RTO Status referenced from sale_id.rto_state.')
    can_process_delivery = fields.Boolean(
        string='Can Process Delivery',
        compute='_compute_can_process_delivery',
        help='Indicates whether can process delivery is enabled or active.',
    )

    def _compute_can_process_delivery(self):
        """Compute can process delivery."""
        for picking in self:
            if picking.is_automobile_delivery and picking.sale_id:
                picking.can_process_delivery = picking.sale_id._is_user_delivery_authorized()
            else:
                picking.can_process_delivery = True

    @api.depends('picking_type_code', 'sale_id.is_automobile_order')
    def _compute_is_automobile_delivery(self):
        """Compute is automobile delivery."""
        for picking in self:
            picking.is_automobile_delivery = bool(
                picking.picking_type_code == 'outgoing'
                and picking.sale_id
                and picking.sale_id.is_automobile_order
            )

    def _is_vehicle_forecast_available(self):
        """Internal helper to is vehicle forecast available."""
        self.ensure_one()
        is_auto = (
            self.picking_type_code == 'outgoing'
            and self.sale_id
            and self.sale_id.is_automobile_order
        )
        if not is_auto or self.state not in ('confirmed', 'waiting', 'assigned'):
            return False
        active_pdi = self.sale_id.pdi_id
        if (
            active_pdi
            and active_pdi.state == 'failed'
            and active_pdi.failure_disposition == 'vendor_return'
            and active_pdi.replacement_po_id
            and not active_pdi.replacement_po_id.picking_ids.filtered(
                lambda pk: pk.picking_type_code == 'incoming' and pk.state == 'done'
            )
        ):
            return False
        if self.state == 'assigned':
            return True
        return self.sale_id._is_delivery_vehicle_in_stock()

    @api.depends(
        'state', 'picking_type_code', 'sale_id.is_automobile_order',
        'sale_id.is_delivery_vehicle_in_stock',
        'move_ids.state', 'move_ids.product_uom_qty', 'move_ids.move_line_ids.quantity',
    )
    def _compute_is_vehicle_available(self):
        """Compute is vehicle available."""
        for picking in self:
            picking.is_vehicle_available = picking._is_vehicle_forecast_available()

    def _check_and_create_automobile_pdi(self):
        """Validate constraints on and create automobile pdi."""
        for picking in self:
            order = picking.sale_id
            if not order or picking.picking_type_code != 'outgoing' or picking.state == 'cancel' or not order.is_automobile_order:
                continue
            order.sudo()._ensure_pdi_and_rto_records(picking=picking)
        return True

    def _action_confirm(self):
        """Internal helper to action confirm."""
        res = super()._action_confirm()
        self.sudo()._check_and_create_automobile_pdi()
        return res

    def action_assign(self):
        """Execute workflow action: assign."""
        res = super().action_assign()
        self.sudo()._check_and_create_automobile_pdi()
        return res

    def _action_done(self):
        """Internal helper to action done."""
        res = super()._action_done()
        for receipt in self.filtered(
            lambda pk: pk.picking_type_code == 'incoming'
            and pk.state == 'done'
            and pk.purchase_id
            and pk.purchase_id.automobile_source_pdi_id
        ):
            po = receipt.purchase_id
            old_pdi = po.automobile_source_pdi_id
            order = old_pdi.sale_order_id or po.automobile_sale_order_id
            if not order:
                continue
            so_picking = old_pdi.picking_id or order.picking_ids.filtered(
                lambda pk: pk.picking_type_code == 'outgoing' and pk.state not in ('done', 'cancel')
            )[:1]
            if so_picking:
                so_picking.sudo().action_assign()
            if order.pdi_id == old_pdi:
                old_pdi.sudo()._create_followup_pdi(
                    reason='replacement_received',
                    source_label=po.name,
                )
        for receipt in self.filtered(
            lambda pk: pk.picking_type_code == 'incoming'
            and pk.state == 'done'
            and pk.purchase_id
            and pk.purchase_id.automobile_license_plate_id
        ):
            plate = receipt.purchase_id.automobile_license_plate_id
            if plate.state == 'ordered':
                plate.sudo().with_context(skip_state_lock=True).write({'state': 'received'})
                plate.sudo()._ensure_plate_fitment_repair_order()
                msg = _(
                    'HSRP plates received via incoming receipt %s (PO: %s).',
                    receipt.name,
                    receipt.purchase_id.name,
                )
                plate.sudo().message_post(body=msg)
                plate.rto_id.sudo().message_post(body=msg)
        return res

    def action_create_pdi(self):
        """Execute workflow action: create pdi."""
        self.ensure_one()
        if not self.is_automobile_delivery:
            raise UserError(_('PDI Checklists only apply to automobile customer delivery orders.'))
        if self.sale_id.pdi_id and self.sale_id.rto_id:
            return self.action_open_pdi()
        self.sudo()._check_and_create_automobile_pdi()
        return self.action_open_pdi()

    def action_validate_automobile_delivery(self):
        """Execute workflow action: validate automobile delivery."""
        return self.button_validate()

    def button_validate(self):
        """Handle button validate."""
        auto_pickings = self.filtered('is_automobile_delivery')
        other_pickings = self - auto_pickings
        for picking in auto_pickings:
            order = picking.sale_id
            order._check_delivery_permission()
            if order.needs_order_change_approval:
                raise UserError(_(
                    'Sales Order %s has pending Sales Manager / Customer revision approval and cannot be delivered yet.',
                    order.name,
                ))
            if not order.pdi_id or order.pdi_id.state != 'passed':
                raise UserError(_('PDI Checklist must be marked PASSED before delivering %s.', order.name))
            if not order.insurance_policy_id or order.insurance_policy_id.state != 'issued':
                raise UserError(_('Vehicle Insurance Policy must be marked ISSUED before delivering %s.', order.name))
            if not order.rto_id or order.rto_id.state != 'completed':
                raise UserError(_('RTO Registration must be marked COMPLETED before delivering %s.', order.name))
            if order.rto_id.plate_state != 'affixed':
                raise UserError(_('HSRP License Plate must be AFFIXED on the vehicle before delivering %s.', order.name))
            if order.rto_id.rc_state != 'digital_issued':
                raise UserError(_('Digital RC must be ISSUED in RC Book before delivering %s.', order.name))
            order.invalidate_recordset(['is_customer_invoice_paid'])
            if not order.is_customer_invoice_paid:
                raise UserError(_(
                    'Sales Order %s must be fully paid by the customer before validating vehicle delivery.',
                    order.name,
                ))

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
            vehicle = order._assign_or_create_fleet_unit()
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
        """Open window action for pdi."""
        self.ensure_one()
        return self.sale_id.with_context(open_active_pdi_form=True).action_open_pdi()

    def action_open_rto(self):
        """Open window action for rto."""
        self.ensure_one()
        return self.sale_id.action_open_rto()

    def action_open_insurance_policy(self):
        self.ensure_one()
        return self.sale_id.with_context(open_active_policy_form=True).action_open_insurance_policy()
