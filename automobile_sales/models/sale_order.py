# -*- coding: utf-8 -*-

from odoo import Command, api, fields, models, _
from odoo.exceptions import AccessError, UserError


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    job_card_id = fields.Many2one(
        'automobile.job.card',
        string='Job Card',
        copy=False,
        tracking=True,
    )
    fleet_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Vehicle Model',
        tracking=True,
    )
    vehicle_product_id = fields.Many2one(
        'product.product',
        string='Vehicle Variant',
        domain="[('is_vehicle', '=', True)]",
        tracking=True,
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Allocated Fleet Vehicle (VIN)',
        domain="[('product_id', '=?', vehicle_product_id), ('vehicle_role', 'in', ('showroom_stock', 'customer_sold'))]",
        copy=False,
        tracking=True,
        check_company=True,
    )
    fleet_vin_sn = fields.Char(related='fleet_vehicle_id.vin_sn', string='VIN / Chassis No.')
    fleet_license_plate = fields.Char(related='fleet_vehicle_id.license_plate', string='License Plate')
    is_automobile_order = fields.Boolean(
        string='Is Automobile Sales Order',
        compute='_compute_is_automobile_order',
        store=True,
    )
    crm_approved_discount_pct = fields.Float(
        string='Approved Job Card Discount (%)',
        copy=False,
        tracking=True,
    )
    has_trade_in = fields.Boolean(string='Has Trade-In', tracking=True)
    trade_in_id = fields.Many2one('automobile.trade.in', string='Trade-In Record', copy=False, tracking=True)
    trade_in_state = fields.Selection(related='trade_in_id.state', string='Trade-In Status')

    allocation_status = fields.Selection(
        selection=[
            ('pending', 'Pending Confirmation'),
            ('manufacturing', 'Manufacturing in Progress'),
            ('ready', 'Ready for PDI & RTO'),
        ],
        string='Vehicle Allocation Status',
        default='pending',
        copy=False,
        tracking=True,
    )
    automobile_mo_ids = fields.Many2many(
        'mrp.production',
        'sale_order_automobile_mo_rel',
        'order_id',
        'mo_id',
        string='Vehicle Manufacturing Orders',
        copy=False,
    )
    mo_count = fields.Integer(compute='_compute_mo_count')

    pdi_id = fields.Many2one('automobile.pdi', string='PDI Checklist', copy=False, tracking=True)
    pdi_state = fields.Selection(related='pdi_id.state', string='PDI Status', store=True)
    rto_id = fields.Many2one('automobile.rto.registration', string='RTO Registration', copy=False, tracking=True)
    rto_state = fields.Selection(related='rto_id.state', string='RTO Status', store=True)
    delivery_ready_email_sent = fields.Boolean(string='Delivery Ready Email Sent', copy=False, tracking=True)
    can_process_delivery = fields.Boolean(
        string='Can Process Delivery',
        compute='_compute_can_process_delivery',
    )

    def _is_user_delivery_authorized(self):
        self.ensure_one()
        if self.env.su:
            return True
        user = self.env.user
        return bool(
            user.has_group('base.group_system')
            or user.has_group('automobile_sales.group_automobile_admin')
            or user.has_group('automobile_sales.group_automobile_sales_manager')
            or (self.user_id and self.user_id == user)
        )

    def _compute_can_process_delivery(self):
        for order in self:
            order.can_process_delivery = order._is_user_delivery_authorized()

    def _check_delivery_permission(self):
        for order in self:
            if not order._is_user_delivery_authorized():
                raise AccessError(_(
                    'Only an Administrator, Sales Manager, or the Responsible Person (%s) for Sales Order %s can create or validate delivery.',
                    order.user_id.name or _('Unassigned'),
                    order.name,
                ))

    @api.depends('job_card_id', 'fleet_model_id', 'vehicle_product_id', 'fleet_vehicle_id', 'order_line.product_id', 'order_line.automobile_line_type')
    def _compute_is_automobile_order(self):
        for order in self:
            order.is_automobile_order = bool(
                order.job_card_id
                or order.fleet_model_id
                or order.vehicle_product_id
                or order.fleet_vehicle_id
                or order.order_line.filtered(lambda l: l.automobile_line_type == 'vehicle' or l.product_id.is_vehicle)
            )

    def _compute_mo_count(self):
        for order in self:
            order.mo_count = len(order.automobile_mo_ids)

    @api.onchange('fleet_vehicle_id')
    def _onchange_fleet_vehicle_id(self):
        for order in self:
            if order.fleet_vehicle_id:
                if order.fleet_vehicle_id.model_id:
                    order.fleet_model_id = order.fleet_vehicle_id.model_id
                if order.fleet_vehicle_id.product_id:
                    order.vehicle_product_id = order.fleet_vehicle_id.product_id

    @api.model_create_multi
    def create(self, vals_list):
        FleetVehicle = self.env['fleet.vehicle'].sudo()
        JobCard = self.env['automobile.job.card']
        Lead = self.env['crm.lead']
        for vals in vals_list:
            if vals.get('job_card_id'):
                JobCard.browse(vals['job_card_id'])._check_quotation_creation_gates()
            elif vals.get('opportunity_id'):
                lead = Lead.browse(vals['opportunity_id'])
                if lead.job_card_id:
                    vals['job_card_id'] = lead.job_card_id.id
                    lead.job_card_id._check_quotation_creation_gates()
            if vals.get('fleet_vehicle_id') and not vals.get('vehicle_product_id'):
                fv = FleetVehicle.browse(vals['fleet_vehicle_id'])
                if fv.product_id:
                    vals['vehicle_product_id'] = fv.product_id.id
                if fv.model_id and not vals.get('fleet_model_id'):
                    vals['fleet_model_id'] = fv.model_id.id
        orders = super().create(vals_list)
        for order in orders:
            if (order.vehicle_product_id or (order.job_card_id and order.job_card_id.customisation_line_ids)) and not order.order_line:
                order.action_build_automobile_lines()
        return orders

    def action_build_automobile_lines(self):
        """Populate Vehicle (with approved discount), Road Tax, Insurance, RTO Charges, Job Card Customisations, and accepted Trade-In."""
        for order in self:
            if order.state in ('sale', 'cancel'):
                raise UserError(_('Cannot rebuild lines on a confirmed or cancelled Sales Order.'))
            company = order.company_id
            lines_cmds = []

            if order.vehicle_product_id and not order.order_line.filtered(lambda l: l.automobile_line_type == 'vehicle'):
                lines_cmds.append(Command.create({
                    'sequence': 10,
                    'product_id': order.vehicle_product_id.id,
                    'name': _('%s (Ex-Showroom Price)', order.vehicle_product_id.display_name),
                    'product_uom_qty': 1.0,
                    'discount': order.crm_approved_discount_pct or 0.0,
                    'automobile_line_type': 'vehicle',
                }))

            statutory = [
                (20, 'road_tax', company._get_automobile_service_product('road_tax'), _('Road Tax')),
                (30, 'insurance', company._get_automobile_service_product('insurance'), _('Vehicle Insurance')),
                (40, 'rto_charge', company._get_automobile_service_product('rto_charge'), _('RTO Registration Charges')),
            ]
            for seq, ltype, product, label in statutory:
                if product and not order.order_line.filtered(lambda l, lt=ltype: l.automobile_line_type == lt):
                    lines_cmds.append(Command.create({
                        'sequence': seq,
                        'product_id': product.id,
                        'name': label,
                        'product_uom_qty': 1.0,
                        'automobile_line_type': ltype,
                    }))

            if order.job_card_id and order.job_card_id.customisation_line_ids:
                existing_jc_lines = order.order_line.mapped('job_card_line_id')
                for idx, cline in enumerate(order.job_card_id.customisation_line_ids, start=1):
                    if cline in existing_jc_lines:
                        continue
                    desc = cline.name or cline.product_id.display_name
                    if cline.notes:
                        desc = f'{desc} — {cline.notes}'
                    line_vals = {
                        'sequence': 50 + idx,
                        'product_id': cline.product_id.id,
                        'name': desc,
                        'product_uom_qty': cline.quantity or 1.0,
                        'automobile_line_type': 'accessory',
                        'job_card_line_id': cline.id,
                    }
                    if cline.price_unit:
                        line_vals['price_unit'] = cline.price_unit
                    lines_cmds.append(Command.create(line_vals))

            if lines_cmds:
                order.with_context(skip_discount_lock=True).write({'order_line': lines_cmds})

            if order.has_trade_in and order.trade_in_id:
                if not order.trade_in_id.sale_order_id:
                    order.trade_in_id.sudo().with_context(skip_state_lock=True).write({'sale_order_id': order.id})
                if order.trade_in_id.state == 'customer_accepted':
                    order.trade_in_id.action_apply_to_sale_order()
        return True

    def _confirmation_error_message(self):
        msg = super()._confirmation_error_message()
        if msg:
            return msg
        if self.is_automobile_order and self.has_trade_in:
            if not self.trade_in_id or self.trade_in_id.state not in ('customer_accepted', 'applied'):
                return _('Trade-In must be accepted by the customer (or removed) before confirming the Sales Order.')
        return False

    def _action_confirm(self):
        deficit_by_line = {}
        auto_orders = self.filtered(lambda o: o.is_automobile_order)
        other_orders = self - auto_orders
        for order in auto_orders:
            for line in order.order_line.filtered(lambda l: not l.display_type and (l.automobile_line_type == 'vehicle' or l.product_id.is_vehicle)):
                avail = self.env['stock.quant']._get_available_quantity(line.product_id, order.warehouse_id.lot_stock_id)
                if avail < line.product_uom_qty:
                    deficit_by_line[line.id] = line.product_uom_qty - max(avail, 0.0)

        res = True
        if auto_orders:
            res = super(SaleOrder, auto_orders.with_context(skip_procurement=True))._action_confirm()
        if other_orders:
            res = super(SaleOrder, other_orders)._action_confirm()

        for order in auto_orders:
            vehicle_lines = order.order_line.filtered(lambda l: not l.display_type and (l.automobile_line_type == 'vehicle' or l.product_id.is_vehicle))
            needs_mo = False
            for line in vehicle_lines:
                needed_qty = deficit_by_line.get(line.id, 0.0)
                if needed_qty > 0:
                    order._create_vehicle_manufacturing_order(line, needed_qty)
                    needs_mo = True
            if needs_mo:
                order.allocation_status = 'manufacturing'
            else:
                order._on_vehicle_ready_for_delivery()
        return res

    def _create_vehicle_manufacturing_order(self, line, qty):
        self.ensure_one()
        MrpProduction = self.env['mrp.production'].with_company(self.company_id).sudo()
        bom = self.env['mrp.bom'].with_company(self.company_id).sudo()._bom_find(
            line.product_id, company_id=self.company_id.id, bom_type='normal'
        ).get(line.product_id)
        picking_type = self.env['stock.picking.type'].sudo().search([
            ('warehouse_id', '=', self.warehouse_id.id),
            ('code', '=', 'mrp_operation'),
        ], limit=1) or self.env['stock.picking.type'].sudo().search([
            ('company_id', '=', self.company_id.id),
            ('code', '=', 'mrp_operation'),
        ], limit=1)
        mo = MrpProduction.create({
            'product_id': line.product_id.id,
            'product_qty': qty,
            # 'product_uom_id': line.product_uom_id.id,
            'company_id': self.company_id.id,
            'origin': self.name,
            'bom_id': bom.id if bom else False,
            'picking_type_id': picking_type.id if picking_type else False,
            'automobile_sale_order_id': self.id,
        })
        mo.action_confirm()
        self.automobile_mo_ids = [Command.link(mo.id)]
        self.message_post(body=_('Manufacturing Order %s created for %s.', mo.name, line.product_id.display_name))
        return mo

    def _assign_or_create_fleet_unit(self, lot=False):
        self.ensure_one()
        vehicle_line = self.order_line.filtered(lambda l: l.automobile_line_type == 'vehicle' or l.product_id.is_vehicle)[:1]
        vehicle_product = vehicle_line.product_id or self.vehicle_product_id
        if not vehicle_product:
            return False

        FleetVehicle = self.env['fleet.vehicle'].sudo()
        reserved_state = self.env.ref('automobile_sales.fleet_vehicle_state_reserved', raise_if_not_found=False)
        vehicle = self.fleet_vehicle_id
        if not vehicle and lot:
            vehicle = FleetVehicle.search([('lot_id', '=', lot.id)], limit=1)
        if not vehicle:
            domain = [
                ('vehicle_role', '=', 'showroom_stock'),
                ('product_id', '=', vehicle_product.id),
                ('company_id', 'in', [self.company_id.id, False]),
                '|', ('sale_order_id', '=', False), ('sale_order_id', '=', self.id),
            ]
            vehicle = FleetVehicle.search(domain, order='lot_id desc, id asc', limit=1)
        if not vehicle and lot and vehicle_product.product_tmpl_id.fleet_model_id:
            vehicle = FleetVehicle.with_context(skip_fleet_product_sync=True).create({
                'model_id': vehicle_product.product_tmpl_id.fleet_model_id.id,
                'product_id': vehicle_product.id,
                'lot_id': lot.id,
                'vin_sn': lot.name,
                'company_id': self.company_id.id,
                'vehicle_role': 'showroom_stock',
                'sale_order_id': self.id,
                'state_id': reserved_state.id if reserved_state else False,
            })
        if vehicle:
            updates = {'sale_order_id': self.id}
            if lot and not vehicle.lot_id:
                updates['lot_id'] = lot.id
            if lot and not vehicle.vin_sn:
                updates['vin_sn'] = lot.name
            if reserved_state and vehicle.vehicle_role == 'showroom_stock':
                updates['state_id'] = reserved_state.id
            vehicle.with_context(skip_fleet_product_sync=True).write(updates)
            self.fleet_vehicle_id = vehicle.id
        return vehicle

    def _ensure_pdi_and_rto_records(self, lot=False):
        self.ensure_one()
        vehicle = self._assign_or_create_fleet_unit(lot=lot)
        resolved_lot = lot or (vehicle.lot_id if vehicle else False)
        if not self.pdi_id:
            pdi = self.env['automobile.pdi'].sudo().create({
                'sale_order_id': self.id,
                'company_id': self.company_id.id,
                'fleet_vehicle_id': vehicle.id if vehicle else False,
                'lot_id': resolved_lot.id if resolved_lot else False,
            })
            self.pdi_id = pdi.id
        if not self.rto_id:
            rto = self.env['automobile.rto.registration'].sudo().create({
                'sale_order_id': self.id,
                'company_id': self.company_id.id,
                'fleet_vehicle_id': vehicle.id if vehicle else False,
                'lot_id': resolved_lot.id if resolved_lot else False,
            })
            self.rto_id = rto.id

    def _on_vehicle_ready_for_delivery(self, finished_lot=False):
        self.ensure_one()
        self.allocation_status = 'ready'
        self._ensure_pdi_and_rto_records(lot=finished_lot)
        self.message_post(body=_(
            'Vehicle is ready for delivery preparation. Standalone PDI Checklist (%s) and RTO Registration (%s) created.',
            self.pdi_id.name,
            self.rto_id.name,
        ))

    def _check_and_send_delivery_ready_email(self):
        template = self.env.ref('automobile_sales.mail_template_delivery_ready', raise_if_not_found=False)
        for order in self:
            if order.delivery_ready_email_sent:
                continue
            if order.pdi_id and order.pdi_id.state == 'passed' and order.rto_id and order.rto_id.state == 'registered':
                if template and order.partner_id.email:
                    template.sudo().send_mail(order.id, force_send=False)
                order.delivery_ready_email_sent = True
                order.message_post(body=_('Both PDI and RTO Registration are complete. Customer delivery readiness email sent.'))

    def action_create_customer_delivery(self):
        for order in self:
            order._check_delivery_permission()
            if not order.is_automobile_order or order.state != 'sale':
                raise UserError(_('Customer delivery can only be created for confirmed automobile Sales Orders.'))
            if not order.pdi_id or order.pdi_id.state != 'passed':
                raise UserError(_('PDI Checklist must be marked PASSED by Quality Inspector before creating customer delivery.'))
            if not order.rto_id or order.rto_id.state != 'registered':
                raise UserError(_('RTO Registration must be marked REGISTERED before creating customer delivery.'))
            order.sudo().order_line.with_context(skip_procurement=False)._action_launch_stock_rule()
        if len(self) == 1:
            return self.action_view_delivery()
        return True

    def action_view_job_card(self):
        self.ensure_one()
        return {
            'name': _('Job Card'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.job.card',
            'res_id': self.job_card_id.id,
            'view_mode': 'form',
        }

    def action_open_pdi(self):
        self.ensure_one()
        return {
            'name': _('PDI Checklist'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.pdi',
            'res_id': self.pdi_id.id,
            'view_mode': 'form',
        }

    def action_open_rto(self):
        self.ensure_one()
        return {
            'name': _('RTO Registration'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.rto.registration',
            'res_id': self.rto_id.id,
            'view_mode': 'form',
        }

    def action_view_automobile_mos(self):
        self.ensure_one()
        return {
            'name': _('Vehicle Manufacturing Orders'),
            'type': 'ir.actions.act_window',
            'res_model': 'mrp.production',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.automobile_mo_ids.ids)],
        }

    def action_view_fleet_vehicle(self):
        self.ensure_one()
        return {
            'name': _('Allocated Fleet Vehicle'),
            'type': 'ir.actions.act_window',
            'res_model': 'fleet.vehicle',
            'res_id': self.fleet_vehicle_id.id,
            'view_mode': 'form',
        }
