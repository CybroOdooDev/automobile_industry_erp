# -*- coding: utf-8 -*-

import math

from odoo import Command, SUPERUSER_ID, api, fields, models, _
from odoo.exceptions import UserError

from .automobile_pdi_check import DEFAULT_PDI_ITEMS


def _haversine_km(lat1, lon1, lat2, lon2):
    """Return great-circle distance in kilometers between two coordinates."""
    radius_km = 6371.0
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = (
        math.sin(d_lat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(d_lon / 2) ** 2
    )
    return 2 * radius_km * math.asin(math.sqrt(a))


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    # Vehicle & Structured Quotation Fields
    vehicle_product_id = fields.Many2one(
        'product.product',
        string='Vehicle Variant',
        domain="[('is_vehicle', '=', True)]",
        tracking=True,
    )
    is_automobile_order = fields.Boolean(
        string='Is Automobile Sales Order',
        compute='_compute_is_automobile_order',
        store=True,
    )
    has_customization = fields.Boolean(
        string='Vehicle Customization Requested',
        compute='_compute_has_customization',
        store=True,
        readonly=False,
    )
    customization_notes = fields.Text(string='Customization Requirements')
    customization_product_ids = fields.Many2many(
        'product.product',
        'sale_order_customization_product_rel',
        'order_id',
        'product_id',
        string='Customization Accessories & Fittings',
        domain="[('is_vehicle_accessory', '=', True)]",
    )

    # Discount Approval (evaluated by Studio Approval Rule on action_confirm)
    max_discount_percent = fields.Float(
        string='Maximum Discount (%)',
        compute='_compute_discount_approval_needed',
        store=True,
    )
    requires_discount_approval = fields.Boolean(
        string='Requires Manager Discount Approval',
        compute='_compute_discount_approval_needed',
        store=True,
    )

    # Customer RTO Credentials (editable from SO & synced to res.partner)
    rto_id_proof_type = fields.Selection(
        related='partner_id.rto_id_proof_type',
        readonly=False,
        string='Customer ID Proof Type',
    )
    rto_id_proof_number = fields.Char(
        related='partner_id.rto_id_proof_number',
        readonly=False,
        string='Customer ID Proof Number',
    )

    # Trade-In Evaluation
    has_trade_in = fields.Boolean(string='Has Trade-In Vehicle', tracking=True)
    trade_in_vehicle_info = fields.Char(string='Trade-In Vehicle Details')
    trade_in_id = fields.Many2one('automobile.trade.in', string='Trade-In Evaluation', copy=False)
    trade_in_status = fields.Selection(related='trade_in_id.status', string='Trade-In Status')
    trade_in_assessed_value = fields.Monetary(
        related='trade_in_id.assessed_value',
        currency_field='currency_id',
        string='Assessed Trade-In Value',
    )

    # Percentage Booking Token
    token_percentage = fields.Float(
        string='Token Amount (%)',
        default=lambda self: self.env.company.token_percentage,
        tracking=True,
    )
    vehicle_sale_price = fields.Monetary(
        string='Vehicle Sale Price',
        compute='_compute_token_amounts',
        store=True,
        currency_field='currency_id',
    )
    token_amount = fields.Monetary(
        string='Booking Token Amount',
        compute='_compute_token_amounts',
        store=True,
        currency_field='currency_id',
    )
    token_invoiced = fields.Boolean(string='Token Invoice Created', copy=False, readonly=True)

    # Multi-Company Allocation, Inter-Company & MO Tracking
    allocation_status = fields.Selection(
        selection=[
            ('pending', 'Pending Allocation'),
            ('local_stock', 'Allocated from Local Showroom'),
            ('intercompany', 'Inter-Company Showroom Transfer'),
            ('manufacturing', 'Manufacturing Order Triggered'),
            ('ready', 'Vehicle Ready at Showroom'),
        ],
        string='Vehicle Allocation Status',
        default='pending',
        copy=False,
        tracking=True,
    )
    intercompany_po_ids = fields.Many2many(
        'purchase.order',
        'automobile_so_intercompany_po_rel',
        'sale_order_id',
        'purchase_order_id',
        string='Inter-Company Purchase Orders',
        copy=False,
        readonly=True,
    )
    intercompany_po_count = fields.Integer(compute='_compute_intercompany_po_count')
    automobile_mo_ids = fields.Many2many(
        'mrp.production',
        'automobile_so_mo_rel',
        'sale_order_id',
        'production_id',
        string='Triggered Manufacturing Orders',
        copy=False,
        readonly=True,
    )
    automobile_mo_count = fields.Integer(compute='_compute_automobile_mo_count')

    # Customization Workshop (Helpdesk -> Repair Order)
    customization_status = fields.Selection(
        selection=[
            ('none', 'No Customization'),
            ('pending_fitting', 'Pending Workshop Fitting'),
            ('done', 'Customization Completed'),
        ],
        string='Customization Status',
        default='none',
        copy=False,
        tracking=True,
    )
    customization_ticket_id = fields.Many2one(
        'helpdesk.ticket',
        string='Customization Helpdesk Ticket',
        copy=False,
        readonly=True,
    )
    customization_repair_ids = fields.One2many(
        'repair.order',
        'sale_order_id',
        string='Customization Repair Orders',
    )


    # PDI & RTO Registration
    pdi_ready_to_notify = fields.Boolean(string='Ready to Notify Customer for PDI', copy=False)
    pdi_email_sent = fields.Boolean(string='PDI Readiness Email Sent', copy=False, readonly=True)
    pdi_status = fields.Selection(
        selection=[
            ('pending', 'Pending'),
            ('scheduled', 'Appointment Scheduled'),
            ('passed', 'PDI Passed'),
            ('failed', 'PDI Failed'),
        ],
        string='PDI Status',
        default='pending',
        copy=False,
        tracking=True,
    )
    pdi_check_ids = fields.One2many('automobile.pdi.check', 'sale_order_id', string='PDI Checklist')

    rto_status = fields.Selection(
        selection=[
            ('pending', 'Pending'),
            ('submitted', 'Submitted to RTO'),
            ('registered', 'RTO Registered'),
        ],
        string='RTO Registration Status',
        default='pending',
        copy=False,
        tracking=True,
    )
    rto_office = fields.Char(string='RTO Office', tracking=True)
    rto_application_no = fields.Char(string='RTO Application Number', tracking=True)
    rto_temp_reg_no = fields.Char(string='Temporary Registration No.', tracking=True)
    rto_reg_no = fields.Char(string='Permanent Registration No.', tracking=True)
    rto_fee_paid = fields.Monetary(string='RTO Registration Fee Paid', currency_field='currency_id', tracking=True)
    has_customer_delivery = fields.Boolean(
        string='Customer Delivery Created',
        compute='_compute_has_customer_delivery',
    )

    # === COMPUTES ===

    @api.depends('vehicle_product_id', 'order_line.product_id', 'order_line.automobile_line_type')
    def _compute_is_automobile_order(self):
        for order in self:
            order.is_automobile_order = bool(
                order.vehicle_product_id
                or order.order_line.filtered(
                    lambda l: l.automobile_line_type == 'vehicle' or l.product_id.is_vehicle
                )
            )

    @api.depends(
        'customization_product_ids',
        'order_line.automobile_line_type',
        'order_line.product_id',
        'order_line.display_type',
    )
    def _compute_has_customization(self):
        for order in self:
            has_cust_lines = bool(
                order.order_line.filtered(
                    lambda l: not l.display_type and (
                        l.automobile_line_type == 'customization' or l.product_id.is_vehicle_accessory
                    )
                )
            )
            order.has_customization = bool(has_cust_lines or order.customization_product_ids)

    @api.depends(
        'order_line.discount',
        'order_line.price_unit',
        'order_line.price_subtotal',
        'order_line.product_uom_qty',
        'order_line.product_id',
        'order_line.automobile_line_type',
        'company_id.discount_approval_limit',
    )
    def _compute_discount_approval_needed(self):
        for order in self:
            limit = order.company_id.discount_approval_limit or 0.0
            max_disc = 0.0
            positive_gross = 0.0
            reward_discount = 0.0
            for line in order.order_line:
                if line.display_type or line.is_downpayment or line.automobile_line_type == 'trade_in':
                    continue
                if line.discount > max_disc:
                    max_disc = line.discount
                if line.price_subtotal < 0:
                    reward_discount += abs(line.price_subtotal)
                else:
                    positive_gross += (line.price_unit * line.product_uom_qty)
            if positive_gross > 0 and reward_discount > 0:
                effective_reward_pct = (reward_discount / positive_gross) * 100.0
                max_disc = max(max_disc, effective_reward_pct)
            order.max_discount_percent = round(max_disc, 2)
            order.requires_discount_approval = bool(limit > 0 and max_disc >= limit)

    @api.depends(
        'token_percentage',
        'amount_total',
        'order_line.price_total',
        'order_line.automobile_line_type',
        'order_line.product_id',
    )
    def _compute_token_amounts(self):
        for order in self:
            vehicle_lines = order.order_line.filtered(
                lambda l: not l.display_type and (
                    l.automobile_line_type == 'vehicle' or l.product_id.is_vehicle
                )
            )
            vehicle_price = sum(vehicle_lines.mapped('price_total')) if vehicle_lines else order.amount_total
            order.vehicle_sale_price = max(vehicle_price, 0.0)
            order.token_amount = order.vehicle_sale_price * ((order.token_percentage or 0.0) / 100.0)

    def _compute_intercompany_po_count(self):
        for order in self:
            order.intercompany_po_count = len(order.intercompany_po_ids)

    def _compute_automobile_mo_count(self):
        for order in self:
            order.automobile_mo_count = len(order.automobile_mo_ids)


    @api.depends('picking_ids.picking_type_code', 'picking_ids.state')
    def _compute_has_customer_delivery(self):
        for order in self:
            order.has_customer_delivery = bool(
                order.picking_ids.filtered(
                    lambda p: p.picking_type_code == 'outgoing' and p.state != 'cancel'
                )
            )

    @api.onchange('has_customization')
    def _onchange_has_customization_clear(self):
        for order in self:
            if not order.has_customization:
                order.customization_product_ids = [Command.clear()]

    # === LIFECYCLE & STRUCTURED SO LINE BUILDER ===

    @api.model_create_multi
    def create(self, vals_list):
        orders = super().create(vals_list)
        for order in orders:
            if order.vehicle_product_id and not order.order_line:
                order.action_build_automobile_lines()
            elif order.customization_product_ids and order.state in ('draft', 'sent'):
                order._sync_customization_lines()
            if order.has_trade_in and not order.trade_in_id:
                order._ensure_trade_in_record()
        return orders

    def write(self, vals):
        res = super().write(vals)
        if vals.get('has_trade_in'):
            for order in self:
                if order.has_trade_in and not order.trade_in_id:
                    order._ensure_trade_in_record()
        if 'customization_product_ids' in vals and not self.env.context.get('skip_cust_sync'):
            for order in self:
                if order.state in ('draft', 'sent') and (order.is_automobile_order or order.order_line):
                    order.with_context(skip_cust_sync=True)._sync_customization_lines(remove_unselected=True)
        return res

    def _ensure_trade_in_record(self):
        self.ensure_one()
        if self.trade_in_id:
            if not self.trade_in_id.sale_order_id:
                self.trade_in_id.sale_order_id = self.id
            if not self.trade_in_id.task_id:
                self.trade_in_id.action_create_inspector_todo()
            return self.trade_in_id
        trade_in = self.env['automobile.trade.in'].create({
            'sale_order_id': self.id,
            'lead_id': self.opportunity_id.id if self.opportunity_id else False,
            'partner_id': self.partner_id.id,
            'company_id': self.company_id.id,
            'vehicle_make_model': self.trade_in_vehicle_info or self.name,
        })
        trade_in.action_create_inspector_todo()
        self.trade_in_id = trade_in.id
        return trade_in

    def _sync_customization_lines(self, base_seq=50, remove_unselected=False):
        """Ensure customization accessories appear once under the Customization section."""
        self.ensure_one()
        selected = self.customization_product_ids
        cust_sections = self.order_line.filtered(
            lambda l: l.display_type == 'line_section' and 'Customization' in (l.name or '')
        )

        if not selected:
            if remove_unselected:
                to_remove = self.order_line.filtered(lambda l: l.automobile_line_type == 'customization')
                (to_remove | cust_sections).unlink()
            return

        if cust_sections:
            section = cust_sections[:1]
            section.sequence = base_seq
            extra_sections = cust_sections - section
            if extra_sections:
                extra_sections.unlink()
        else:
            self.write({'order_line': [Command.create({
                'sequence': base_seq,
                'display_type': 'line_section',
                'name': _('Customization & Extra Accessories'),
            })]})

        if remove_unselected:
            stale_lines = self.order_line.filtered(
                lambda l: l.automobile_line_type == 'customization' and l.product_id not in selected
            )
            if stale_lines:
                stale_lines.unlink()

        seq = base_seq + 10
        lines_cmds = []
        dup_lines = self.env['sale.order.line']
        for acc in selected:
            matching = self.order_line.filtered(
                lambda l, p=acc: not l.display_type and l.product_id == p
            )
            if matching:
                keep = matching[:1]
                keep.write({
                    'automobile_line_type': 'customization',
                    'sequence': seq,
                })
                dup_lines |= (matching - keep)
            else:
                lines_cmds.append(Command.create({
                    'sequence': seq,
                    'product_id': acc.id,
                    'name': acc.display_name,
                    'product_uom_qty': 1.0,
                    'automobile_line_type': 'customization',
                }))
            seq += 10

        if dup_lines:
            dup_lines.unlink()
        if lines_cmds:
            self.write({'order_line': lines_cmds})

    def action_build_automobile_lines(self):
        """Populate structured SO lines: Vehicle (Ex-Showroom), Road Tax, Insurance, RTO Charges, and Customization section."""
        for order in self:
            if order.state in ('sale', 'cancel'):
                raise UserError(_('Cannot rebuild lines on a confirmed or cancelled order.'))
            company = order.company_id
            lines_cmds = []

            vehicle_line = order.order_line.filtered(lambda l: l.automobile_line_type == 'vehicle')[:1]
            if vehicle_line:
                vehicle_line.sequence = 10
            elif order.vehicle_product_id:
                lines_cmds.append(Command.create({
                    'sequence': 10,
                    'product_id': order.vehicle_product_id.id,
                    'name': _('%s (Ex-Showroom Price)', order.vehicle_product_id.display_name),
                    'product_uom_qty': 1.0,
                    'automobile_line_type': 'vehicle',
                }))

            statutory_charges = [
                (20, 'road_tax', company.automobile_road_tax_product_id, _('Road Tax')),
                (30, 'insurance', company.automobile_insurance_product_id, _('Vehicle Insurance')),
                (40, 'rto_charge', company.automobile_rto_charge_product_id, _('RTO Registration Charges')),
            ]
            for seq, line_type, product, label in statutory_charges:
                existing_stat = order.order_line.filtered(lambda l, lt=line_type: l.automobile_line_type == lt)[:1]
                if existing_stat:
                    existing_stat.sequence = seq
                elif product:
                    lines_cmds.append(Command.create({
                        'sequence': seq,
                        'product_id': product.id,
                        'name': label,
                        'product_uom_qty': 1.0,
                        'automobile_line_type': line_type,
                    }))

            if lines_cmds:
                order.write({'order_line': lines_cmds})
            order.with_context(skip_cust_sync=True)._sync_customization_lines(base_seq=50)
        return True

    # === CONFIRMATION GATES & BOOKING TOKEN ===

    def _confirmation_error_message(self):
        msg = super()._confirmation_error_message()
        if msg:
            return msg
        if self.is_automobile_order and not getattr(self, 'auto_generated', False):
            if not self.partner_id.rto_id_proof_type or not self.partner_id.rto_id_proof_number:
                return _(
                    'Customer RTO ID Proof Type and ID Proof Number are mandatory before confirming an automobile Sales Order.'
                )
            if self.trade_in_id and self.trade_in_status in ['draft','pending_inspection'] :
                return _(
                    'Customer Trade in evaluation is still pending'
                )
        return False

    def _action_confirm(self):
        # Record local stock deficit BEFORE allocation
        deficit_by_line = {}
        auto_orders = self.filtered(lambda o: o.is_automobile_order and not getattr(o, 'auto_generated', False))
        other_orders = self - auto_orders
        for order in auto_orders:
            for line in order._get_vehicle_lines():
                avail = self.env['stock.quant']._get_available_quantity(
                    line.product_id, order.warehouse_id.lot_stock_id
                )
                if avail < line.product_uom_qty:
                    deficit_by_line[line.id] = line.product_uom_qty - max(avail, 0.0)

        res = True
        if auto_orders:
            # Do NOT create customer delivery on SO confirmation; deferred until after PDI & RTO
            res = super(SaleOrder, auto_orders.with_context(skip_procurement=True))._action_confirm()
        if other_orders:
            res = super(SaleOrder, other_orders)._action_confirm()

        for order in auto_orders:
            order._create_default_pdi_checklist()
            order._allocate_vehicle_sources(deficit_by_line)
            order._create_token_downpayment_invoice()
            # If vehicle is already in local showroom stock, trigger workshop repair or PDI notification
            if order.allocation_status == 'local_stock':
                order._handle_vehicle_ready_at_showroom()
        return res

    def _get_vehicle_lines(self):
        self.ensure_one()
        return self.order_line.filtered(
            lambda l: not l.display_type and (
                l.automobile_line_type == 'vehicle' or l.product_id.is_vehicle
            )
        )

    def _get_customization_lines(self):
        self.ensure_one()
        return self.order_line.filtered(
            lambda l: not l.display_type and (
                l.automobile_line_type == 'customization' or l.product_id.is_vehicle_accessory
            )
        )

    def _create_token_downpayment_invoice(self):
        self.ensure_one()
        if self.token_invoiced or self.token_percentage <= 0 or self.token_amount <= 0:
            return False
        wizard = self.env['sale.advance.payment.inv'].with_company(self.company_id).create({
            'sale_order_ids': [Command.set(self.ids)],
            'advance_payment_method': 'fixed',
            'fixed_amount': self.token_amount,
        })
        invoice = wizard._create_invoices(self)
        self.token_invoiced = True
        return invoice

    # === MULTI-COMPANY VEHICLE ALLOCATION (LOCAL -> NEAREST/FIFO INTER-COMPANY -> MO) ===

    def _allocate_vehicle_sources(self, deficit_by_line):
        self.ensure_one()
        vehicle_lines = self._get_vehicle_lines()
        if not vehicle_lines:
            return
        any_intercompany = False
        any_mo = False
        for line in vehicle_lines:
            needed_qty = deficit_by_line.get(line.id, 0.0)
            if needed_qty <= 0:
                continue
            source_company = self._find_sister_showroom_company(line.product_id, needed_qty)
            if source_company:
                self._create_intercompany_transfer_po(line, needed_qty, source_company)
                any_intercompany = True
            else:
                self._create_vehicle_manufacturing_order(line, needed_qty)
                any_mo = True

        if any_mo:
            self.allocation_status = 'manufacturing'
        elif any_intercompany:
            self.allocation_status = 'intercompany'
        else:
            self.allocation_status = 'local_stock'

    def _find_sister_showroom_company(self, product, qty):
        """Select a sister showroom company using Sales Settings: 'nearest' or 'fifo'."""
        self.ensure_one()
        Quant = self.env['stock.quant'].sudo()
        candidate_quants = Quant.search([
            ('product_id', '=', product.id),
            ('company_id', '!=', self.company_id.id),
            ('location_id.usage', '=', 'internal'),
            ('quantity', '>', 0),
        ])
        available_by_company = {}
        earliest_in_date = {}
        for quant in candidate_quants:
            free_qty = quant.quantity - quant.reserved_quantity
            if free_qty <= 0:
                continue
            comp = quant.company_id
            available_by_company[comp] = available_by_company.get(comp, 0.0) + free_qty
            if quant.in_date:
                prev = earliest_in_date.get(comp)
                if not prev or quant.in_date < prev:
                    earliest_in_date[comp] = quant.in_date

        eligible_companies = [c for c, avail in available_by_company.items() if avail >= qty]
        if not eligible_companies:
            return False

        strategy = self.company_id.stock_allocation_strategy or 'nearest'
        if strategy == 'fifo':
            return min(
                eligible_companies,
                key=lambda c: (earliest_in_date.get(c) or fields.Datetime.now(), c.showroom_priority, c.id),
            )

        # Nearest Showroom strategy using partner geolocation coordinates (fallback to showroom_priority)
        dest_partner = self.company_id.partner_id.sudo()
        has_dest_coords = bool(dest_partner.partner_latitude or dest_partner.partner_longitude)

        def _nearest_sort_key(comp):
            src_partner = comp.partner_id.sudo()
            if has_dest_coords and (src_partner.partner_latitude or src_partner.partner_longitude):
                dist = _haversine_km(
                    dest_partner.partner_latitude,
                    dest_partner.partner_longitude,
                    src_partner.partner_latitude,
                    src_partner.partner_longitude,
                )
                return (0, dist, comp.showroom_priority, comp.id)
            return (1, 0.0, comp.showroom_priority, comp.id)

        return min(eligible_companies, key=_nearest_sort_key)

    def _create_intercompany_transfer_po(self, line, qty, source_company):
        """Create and confirm an inter-company Purchase Order to pull vehicle from sister showroom."""
        self.ensure_one()
        PurchaseOrder = self.env['purchase.order'].with_company(self.company_id).sudo()
        picking_type = self.env['stock.picking.type'].sudo().search([
            ('warehouse_id', '=', self.warehouse_id.id),
            ('code', '=', 'incoming'),
        ], limit=1)
        po_vals = {
            'partner_id': source_company.partner_id.id,
            'company_id': self.company_id.id,
            'origin': self.name,
            'picking_type_id': picking_type.id if picking_type else False,
            'order_line': [Command.create({
                'product_id': line.product_id.id,
                'name': line.name,
                'product_qty': qty,
                'uom_id': line.product_uom_id.id,
                'price_unit': line.product_id.standard_price or line.price_unit,
                'date_planned': fields.Datetime.now(),
            })],
        }
        po = PurchaseOrder.create(po_vals)
        po.button_confirm()
        if not po.auto_sale_order_id and source_company.intercompany_generate_sales_orders:
            po.with_user(SUPERUSER_ID).with_company(source_company).inter_company_create_sale_order(source_company)
        self.intercompany_po_ids = [Command.link(po.id)]
        self.message_post(
            body=_(
                'Inter-company transfer PO %s created to source %s from %s (%s strategy).',
                po.name,
                line.product_id.display_name,
                source_company.display_name,
                self.company_id.stock_allocation_strategy,
            )
        )
        return po

    def _create_vehicle_manufacturing_order(self, line, qty):
        """Create and confirm a Manufacturing Order when vehicle is out of stock across all showrooms."""
        self.ensure_one()
        mfg_company = self.company_id.automobile_manufacturing_company_id or self.company_id
        MrpProduction = self.env['mrp.production'].with_company(mfg_company).sudo()
        picking_type = self.env['stock.picking.type'].sudo().search([
            ('code', '=', 'mrp_operation'),
            ('warehouse_id.company_id', '=', mfg_company.id),
        ], limit=1)
        bom_map = self.env['mrp.bom'].sudo()._bom_find(line.product_id, company_id=mfg_company.id)
        bom = bom_map.get(line.product_id)

        mo_vals = {
            'product_id': line.product_id.id,
            'product_qty': qty,
            'company_id': mfg_company.id,
            'origin': self.name,
            'bom_id': bom.id if bom else False,
            'picking_type_id': picking_type.id if picking_type else False,
        }
        mo = MrpProduction.create(mo_vals)
        mo.action_confirm()
        self.automobile_mo_ids = [Command.link(mo.id)]
        self.message_post(
            body=_(
                'Manufacturing Order %s created in %s for %s (out of stock across showrooms).',
                mo.name,
                mfg_company.display_name,
                line.product_id.display_name,
            )
        )
        return mo

    # === VEHICLE ARRIVAL, CUSTOMIZATION HELPDESK/REPAIR & PDI GATE ===

    def _handle_vehicle_ready_at_showroom(self, arrival_picking=False, finished_lot=False):
        """Orchestrate Customization Helpdesk/Repair Order or release PDI notification when vehicle is at showroom."""
        self.ensure_one()
        if not self.is_automobile_order or getattr(self, 'auto_generated', False):
            return
        if self.allocation_status != 'ready':
            self.allocation_status = 'ready'

        cust_lines = self._get_customization_lines()
        if cust_lines:
            if not self.customization_ticket_id:
                self._create_customization_helpdesk_and_repair(
                    arrival_picking=arrival_picking,
                    cust_lines=cust_lines,
                    finished_lot=finished_lot,
                )
        elif not self.pdi_email_sent:
            self.pdi_ready_to_notify = True

    def _create_customization_helpdesk_and_repair(self, arrival_picking, cust_lines, finished_lot=False):
        self.ensure_one()
        vehicle_line = self._get_vehicle_lines()[:1]
        vehicle_product = vehicle_line.product_id or self.vehicle_product_id
        lot_id = finished_lot.id if finished_lot else False
        if not lot_id and arrival_picking:
            vehicle_moves = arrival_picking.move_ids.filtered(lambda m: m.product_id == vehicle_product)
            lots = vehicle_moves.move_line_ids.mapped('lot_id')
            lot_id = lots[:1].id if lots else False

        team = self.company_id.automobile_customization_team_id or self.env['helpdesk.team'].sudo().search(
            [('company_id', 'in', [self.company_id.id, False])], limit=1
        )
        acc_summary = ''.join(
            f"<li>{l.product_id.display_name} (Qty: {l.product_uom_qty})</li>" for l in cust_lines
        )
        ticket = self.env['helpdesk.ticket'].sudo().create({
            'name': _('Vehicle Customization: %s (%s)', self.name, vehicle_product.display_name if vehicle_product else ''),
            'team_id': team.id if team else False,
            'partner_id': self.partner_id.id,
            'company_id': self.company_id.id,
            'sale_order_id': self.id,
            'description': _(
                '<p>Install customer-requested accessories/fittings before PDI:</p><ul>%s</ul><p>Notes: %s</p>',
                acc_summary,
                self.customization_notes or '-',
            ),
        })

        repair_moves = [
            Command.create({
                'repair_line_type': 'add',
                'product_id': acc.product_id.id,
                'description_picking': acc.name,
                'product_uom_qty': acc.product_uom_qty,
                'uom_id': acc.product_uom_id.id,
                'company_id': self.company_id.id,
                'sale_line_id': acc.id,
            })
            for acc in cust_lines
        ]
        repair = self.env['repair.order'].sudo().create({
            'partner_id': self.partner_id.id,
            'company_id': self.company_id.id,
            'ticket_id': ticket.id,
            'sale_order_id': self.id,
            'product_id': vehicle_product.id if vehicle_product else False,
            'product_qty': 1.0,
            'lot_id': lot_id,
            'internal_notes': self.customization_notes or ticket.description,
            'move_ids': repair_moves,
        })
        self.write({
            'customization_ticket_id': ticket.id,
            'customization_status': 'pending_fitting',
            'pdi_ready_to_notify': False,
        })
        self.message_post(
            body=_(
                'Customization Helpdesk Ticket %s and Repair Order %s created. PDI notification is held until fittings are completed.',
                ticket.name,
                repair.name,
            )
        )
        return ticket, repair

    def _on_customization_repairs_done(self):
        """Release PDI notification gate once all customization repair orders are completed."""
        for order in self:
            if not order.customization_repair_ids:
                continue
            active_repairs = order.customization_repair_ids.filtered(lambda r: r.state != 'cancel')
            if active_repairs and all(r.state == 'done' for r in active_repairs):
                order.customization_status = 'done'
                if order.customization_ticket_id:
                    closed_stage = self.env['helpdesk.stage'].sudo().search(
                        [('fold', '=', True)], limit=1
                    )
                    if closed_stage:
                        order.customization_ticket_id.sudo().stage_id = closed_stage.id
                if not order.pdi_check_ids.filtered(lambda c: 'Customization' in (c.name or '')):
                    order.write({
                        'pdi_check_ids': [Command.create({
                            'sequence': 60,
                            'name': _('Verify Installed Customization Accessories & Fittings'),
                            'status': 'pending',
                        })]
                    })
                if not order.pdi_email_sent:
                    order.pdi_ready_to_notify = True

    def action_send_pdi_ready_email(self):
        """Send automatic PDI readiness email to the customer (invoked by base.automation)."""
        template = self.env.ref('automobile_sales.mail_template_pdi_ready', raise_if_not_found=False)
        for order in self:
            if order.pdi_email_sent or not order.partner_id.email:
                if order.pdi_email_sent:
                    continue
            if template and order.partner_id.email:
                template.sudo().send_mail(order.id, force_send=False)
            order.pdi_email_sent = True
            order.message_post(body=_('Customer notified by email that the vehicle is ready for PDI appointment.'))
        return True

    # === PDI CHECKLIST, APPOINTMENT & RTO ===

    def _create_default_pdi_checklist(self):
        self.ensure_one()
        if self.pdi_check_ids:
            return
        self.write({
            'pdi_check_ids': [
                Command.create({'sequence': seq, 'name': label, 'status': 'pending'})
                for seq, label in DEFAULT_PDI_ITEMS
            ]
        })

    def action_schedule_pdi_appointment(self):
        self.ensure_one()
        if self.customization_status == 'pending_fitting':
            raise UserError(_('Cannot schedule PDI while vehicle customization Repair Order is still pending.'))
        return {
            'name': _('Schedule PDI Appointment'),
            'type': 'ir.actions.act_window',
            'res_model': 'calendar.event',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_name': _('PDI Inspection: %s - %s', self.name, self.partner_id.display_name),
                'default_res_model': 'sale.order',
                'default_res_id': self.id,
                'default_partner_ids': [Command.set(self.partner_id.ids)],
                'default_user_id': self.user_id.id or self.env.uid,
            },
        }

    def _sync_pdi_status_from_checklist(self):
        """Keep pdi_status consistent when additional checklist items are added or modified."""
        for order in self:
            if not order.pdi_check_ids:
                continue
            if order.pdi_check_ids.filtered(lambda c: c.status == 'failed'):
                if order.pdi_status != 'failed':
                    order.pdi_status = 'failed'

    def action_mark_pdi_passed(self):
        for order in self:
            if order.customization_status == 'pending_fitting':
                raise UserError(_('Customization Repair Order must be completed before marking PDI as Passed.'))
            if order.pdi_check_ids.filtered(lambda c: c.status == 'failed'):
                raise UserError(_('Cannot pass PDI while one or more checklist items have failed.'))
            order.pdi_check_ids.filtered(lambda c: c.status == 'pending').write({'status': 'passed'})
            order.pdi_status = 'passed'
        return True

    def action_mark_rto_registered(self):
        for order in self:
            if not order.rto_reg_no:
                raise UserError(_('Please enter the Permanent Registration Number before marking RTO as Registered.'))
            order.rto_status = 'registered'
        return True

    def action_create_customer_delivery(self):
        """Create the outgoing customer delivery picking only after PDI and RTO registration complete."""
        for order in self:
            if not order.is_automobile_order or order.state != 'sale':
                raise UserError(_('Customer delivery can only be created for confirmed automobile Sales Orders.'))
            if order.customization_status == 'pending_fitting':
                raise UserError(_('Cannot create customer delivery while Customization Repair Order is still pending.'))
            if order.pdi_status != 'passed':
                raise UserError(_('Pre-Delivery Inspection (PDI) must be marked as Passed before creating customer delivery.'))
            if order.rto_status != 'registered':
                raise UserError(_('RTO Registration must be completed before creating customer delivery.'))
            if order.has_customer_delivery:
                raise UserError(_('A customer delivery order already exists for %s.', order.name))
            order.order_line.with_context(skip_procurement=False)._action_launch_stock_rule()
        if len(self) == 1:
            return self.action_view_delivery()
        return True

    # === SMART BUTTON ACTIONS ===

    def action_view_intercompany_pos(self):
        self.ensure_one()
        return {
            'name': _('Inter-Company Purchase Orders'),
            'type': 'ir.actions.act_window',
            'res_model': 'purchase.order',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.intercompany_po_ids.ids)],
        }

    def action_view_automobile_mos(self):
        self.ensure_one()
        return {
            'name': _('Triggered Manufacturing Orders'),
            'type': 'ir.actions.act_window',
            'res_model': 'mrp.production',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.automobile_mo_ids.ids)],
        }



    def action_create_trade_in(self):
        self.ensure_one()
        trade_in = self._ensure_trade_in_record()
        return {
            'name': _('Trade-In Evaluation'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.trade.in',
            'res_id': trade_in.id,
            'view_mode': 'form',
        }
