# -*- coding: utf-8 -*-

from datetime import datetime, timedelta
import uuid

from markupsafe import Markup
import pytz

from odoo import Command, api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError

from .automobile_insurance import INSURANCE_DURATION_SELECTION

_MANAGER_APPROVED_LOCKED_FIELDS = frozenset({
    'partner_id',
    'partner_invoice_id',
    'partner_shipping_id',
    'validity_date',
    'date_order',
    'payment_term_id',
    'commitment_date',
})


class SaleOrder(models.Model):
    """Automobile dealership extensions for sale.order."""

    _inherit = 'sale.order'

    job_card_id = fields.Many2one(
        'automobile.job.card',
        string='Job Card',
        domain="[('id', 'in', available_job_card_ids)]",
        copy=False,
        tracking=True,
        help='Dealership Job Card linked to this quotation (filtered to the same customer with no active quotation).',
    )
    available_job_card_ids = fields.Many2many(
        'automobile.job.card',
        string='Available Job Cards',
        compute='_compute_available_job_card_ids',
        compute_sudo=True,
    )
    has_saved_job_card = fields.Boolean(
        string='Has Linked Job Card',
        compute='_compute_has_saved_job_card',
    )
    cancel_reason = fields.Text(
        string='Cancellation Reason',
    )
    parent_fleet_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Parent Vehicle Model',
        domain="[('parent_model', '=', False)]",
        tracking=True,
        help='Parent Vehicle Model selected for this automobile quotation/order.',
    )
    fleet_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Child Vehicle Model',
        domain="[('parent_model', '!=', False), ('parent_model', '=', parent_fleet_model_id)]",
        tracking=True,
        help='Child Vehicle Model specifying trim and Vehicle Type (used for Road Tax and Insurance rules).',
    )
    vehicle_product_id = fields.Many2one(
        'product.product',
        string='Vehicle Variant',
        domain="[('is_vehicle', '=', True), ('fleet_model_id', '=?', fleet_model_id)]",
        tracking=True,
        help='Specific vehicle product variant sold on this order.',
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Allocated Fleet Vehicle (VIN)',
        domain="[('product_id', '=?', vehicle_product_id), ('vehicle_role', 'in', ('showroom_stock', 'customer_sold'))]",
        copy=False,
        tracking=True,
        check_company=True,
        help='Assign the specific physical VIN from Showroom Stock; required before PDI, RTO registration, and vehicle delivery.',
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
        help='Vehicle discount percentage transferred from the approved Job Card; increasing discount beyond this requires Sales Manager approval.',
    )
    insurance_line_id = fields.Many2one(
        'automobile.vehicle.insurance.line',
        string='Insurance Policy',
        copy=False,
        tracking=True,
        help="Selected insurance plan used to price the Quotation's insurance line and initialize the Insurance Policy request upon order confirmation.",
    )
    customer_insurance_years = fields.Selection(
        selection=INSURANCE_DURATION_SELECTION,
        string='Insurance Duration (Years)',
        default='1',
        copy=False,
        tracking=True,
        help='Policy tenure in years used to calculate the quoted insurance total and prefill the Insurance Policy request.',
    )
    insurance_amount = fields.Monetary(
        string='Calculated Insurance Amount',
        currency_field='currency_id',
        copy=False,
        tracking=True,
        help='Total insurance premium quoted on this order based on Ex-Showroom Price, plan rate, and duration.',
    )
    has_trade_in = fields.Boolean(string='Has Trade-In', tracking=True)
    trade_in_ids = fields.Many2many(
        'automobile.trade.in',
        'sale_order_automobile_trade_in_rel',
        'sale_order_id',
        'trade_in_id',
        string='Trade-In Records',
        copy=False,
        tracking=True,
    )
    trade_in_id = fields.Many2one('automobile.trade.in', string='Trade-In Record', copy=False, tracking=True)
    trade_in_state = fields.Selection(related='trade_in_id.state', string='Trade-In Status')

    # Sales Manager Approval & Customer Decision Workflow
    manager_approval_state = fields.Selection(
        [
            ('draft', 'Not Requested'),
            ('pending', 'Pending Manager Approval'),
            ('approved', 'Approved'),
            ('rejected', 'Rejected'),
        ],
        string='Manager Approval Status',
        default='draft',
        copy=False,
        tracking=True,
        help='Tracks Sales Manager review; quotations must be Approved before they can be sent to the customer or confirmed.',
    )
    manager_approved_by_id = fields.Many2one(
        'res.users',
        string='Reviewed By Manager',
        copy=False,
        readonly=True,
        tracking=True,
    )
    manager_approval_date = fields.Datetime(
        string='Manager Decision Date',
        copy=False,
        readonly=True,
    )
    manager_rejection_reason = fields.Text(
        string='Manager Rejection Reason',
        copy=False,
        tracking=True,
    )
    customer_approval_state = fields.Selection(
        [
            ('pending', 'Pending Customer Response'),
            ('accepted', 'Accepted by Customer'),
            ('rejected', 'Rejected by Customer'),
        ],
        string='Customer Decision',
        default='pending',
        copy=False,
        tracking=True,
        help='Tracks customer acceptance or rejection of the sent quotation (via portal link or manual recording).',
    )
    customer_response_date = fields.Datetime(
        string='Customer Decision Date',
        copy=False,
        readonly=True,
    )
    customer_rejection_reason = fields.Text(
        string='Customer Rejection Reason',
        copy=False,
        tracking=True,
    )
    quotation_decision_token = fields.Char(
        string='Customer Quotation Decision Token',
        copy=False,
        groups='base.group_system',
    )
    order_change_summary = fields.Text(
        string='Order Line Change Summary',
        copy=False,
        readonly=True,
        tracking=True,
        help='Summary of order line or discount modifications detected after approval that require Sales Manager re-approval.',
    )
    needs_order_change_approval = fields.Boolean(
        string='Needs Revision Approval',
        compute='_compute_needs_order_change_approval',
        help='True when a confirmed or approved order was modified (such as insurance re-application) and requires Sales Manager re-approval before invoicing.',
    )
    automobile_stage = fields.Selection(
        [
            ('draft', 'Quotation'),
            ('pending_approval', 'Pending Manager Approval'),
            ('manager_rejected', 'Manager Rejected'),
            ('manager_approved', 'Manager Approved'),
            ('sent', 'Quotation Sent'),
            ('customer_rejected', 'Customer Rejected'),
            ('customer_accepted', 'Customer Accepted'),
            ('sale', 'Sales Order'),
            ('cancel', 'Cancelled'),
        ],
        string='Quotation Stage',
        compute='_compute_automobile_stage',
        store=True,
        readonly=True,
        tracking=True,
        help='Dealership quotation lifecycle stage combining standard Odoo Sales state with Manager Approval and Customer Decision.',
    )

    allotment_id = fields.Many2one(
        'automobile.vehicle.allotment',
        string='Active Vehicle Allotment',
        copy=False,
        tracking=True,
    )
    allotment_ids = fields.One2many(
        'automobile.vehicle.allotment',
        'sale_order_id',
        string='Vehicle Allotments',
    )

    allotment_state = fields.Selection(
        related='allotment_id.state',
        string='Allotment Status',
        store=True,
    )
    pdi_id = fields.Many2one('automobile.pdi', string='Active PDI Checklist', copy=False, tracking=True)
    pdi_ids = fields.One2many('automobile.pdi', 'sale_order_id', string='All PDI Inspections')
    pdi_state = fields.Selection(related='pdi_id.state', string='PDI Status', store=True)
    rto_user_id = fields.Many2one(
        'res.users',
        string='Assigned RTO Member',
        domain=lambda self: self._get_rto_user_domain(),
        copy=False,
        tracking=True,
        help='RTO team member assigned by Sales to handle vehicle registration on this order.',
    )
    rto_id = fields.Many2one('automobile.rto.registration', string='RTO Registration', copy=False, tracking=True)
    rto_state = fields.Selection(related='rto_id.state', string='RTO Status', store=True)
    customisation_repair_id = fields.Many2one(
        'repair.order',
        string='Customisation Repair Order',
        copy=False,
        tracking=True,
        help='Repair Order created after vehicle allotment to install customer-selected vehicle customisation accessories; must be completed before delivery.',
    )
    customisation_repair_state = fields.Selection(
        related='customisation_repair_id.state',
        string='Customisation Repair Status',
        store=True,
        compute_sudo=True,
    )
    has_automobile_customisations = fields.Boolean(
        string='Has Vehicle Customisations',
        compute='_compute_has_automobile_customisations',
        compute_sudo=True,
    )
    is_customer_invoice_paid = fields.Boolean(
        string='Customer Invoice Paid',
        compute='_compute_is_customer_invoice_paid',
        compute_sudo=True,
        help='True once the full order amount has been invoiced and paid/reconciled; required before final vehicle delivery.',
    )
    is_operational_clearance_done = fields.Boolean(
        string='PDI, Insurance & RTO Completed',
        compute='_compute_is_operational_clearance_done',
        compute_sudo=True,
        help='True when PDI is Passed, Insurance is Issued, RTO is Registered/Completed, and HSRP plates are Affixed; required before final invoice ("Delivered quantities") and delivery.',
    )
    delivery_call_activity_scheduled = fields.Boolean(
        string='Delivery Call Activity Scheduled',
        copy=False,
    )
    expiry_reminder_activity_scheduled = fields.Boolean(
        string='Expiry Call Reminder Scheduled',
        copy=False,
        help='True once the 2-day pre-expiration customer call reminder activity has been created for the salesperson.',
    )
    is_expired_cancelled = fields.Boolean(
        string='Cancelled Due to Expiration',
        copy=False,
        readonly=True,
        help='True when this quotation was automatically cancelled after its Expiration Date passed without confirmation.',
    )
    insurance_policy_id = fields.Many2one('automobile.insurance.policy', string='Active Insurance Policy', copy=False, tracking=True)
    insurance_policy_ids = fields.One2many('automobile.insurance.policy', 'sale_order_id', string='All Insurance Requests')
    insurance_policy_state = fields.Selection(related='insurance_policy_id.state', string='Insurance Status', store=True)
    rto_plate_state = fields.Selection(related='rto_id.plate_state', string='License Plate Status', store=True)
    rto_rc_state = fields.Selection(related='rto_id.rc_state', string='RC Book Status', store=True)
    is_fancy_number = fields.Boolean(
        string='Fancy / Choice Number Requested',
        copy=False,
        tracking=True,
        help='When enabled, creates a linked Fancy Number Request when RTO Registration is initiated.',
    )
    fancy_requested_no = fields.Char(
        string='Requested Fancy / Choice No.',
        copy=False,
        tracking=True,
        help="Customer's requested fancy/choice registration number carried over to RTO Registration.",
    )
    fancy_number_fee = fields.Monetary(
        string='Estimated Fancy Number Fee',
        currency_field='currency_id',
        copy=False,
        tracking=True,
        help='Estimated fee for the fancy number; updated if the dealership pays and bills the customer.',
    )
    delivery_ready_email_sent = fields.Boolean(string='Delivery Ready Email Sent', copy=False, tracking=True)
    is_delivery_vehicle_in_stock = fields.Boolean(
        string='Delivery Vehicles On Hand',
        compute='_compute_is_delivery_vehicle_in_stock',
        compute_sudo=True,
        help='Indicates whether the ordered vehicle variant or allocated VIN is currently available in internal stock.',
    )

    @api.depends('partner_id', 'company_id', 'job_card_id')
    def _compute_available_job_card_ids(self):
        """Return Job Cards matching the quotation's customer that do not have an active quotation/order."""
        JobCard = self.env['automobile.job.card'].sudo()
        for order in self:
            if not order.partner_id:
                order.available_job_card_ids = JobCard
                continue
            current_id = order._origin.id or order.id
            domain = [
                ('partner_id', '=', order.partner_id.id),
                ('state', 'not in', ('done', 'cancelled')),
            ]
            if order.company_id:
                domain.append(('company_id', 'in', [order.company_id.id, False]))
            candidates = JobCard.search(domain)
            available = candidates.filtered(
                lambda jc: not jc.sale_order_ids.filtered(
                    lambda so: so.id != current_id and so.state in ('draft', 'sent', 'sale')
                )
            )
            order.available_job_card_ids = available

    @api.depends('job_card_id')
    def _compute_has_saved_job_card(self):
        """True once a Job Card is already saved on this Sales Order."""
        for order in self:
            order.has_saved_job_card = bool(order._origin and order._origin.job_card_id)

    @api.constrains('job_card_id', 'partner_id', 'state')
    def _check_job_card_customer_and_active_quotation(self):
        """Ensure linked Job Card matches the quotation's customer and has no other active quotation."""
        for order in self.filtered('job_card_id'):
            jc = order.job_card_id.sudo()
            if order.partner_id and jc.partner_id and jc.partner_id != order.partner_id:
                raise ValidationError(_(
                    'Job Card %s belongs to customer %s and cannot be linked to quotation %s for customer %s.',
                    jc.name,
                    jc.partner_id.display_name,
                    order.name or _('New'),
                    order.partner_id.display_name,
                ))
            if order.state in ('draft', 'sent', 'sale'):
                other_active = jc.sale_order_ids.filtered(
                    lambda so: so.id != order.id and so.state in ('draft', 'sent', 'sale')
                )
                if other_active:
                    raise ValidationError(_(
                        'Job Card %s already has an active quotation/order (%s) and cannot be linked to %s.',
                        jc.name,
                        ', '.join(other_active.mapped('name')),
                        order.name or _('New'),
                    ))

    @api.onchange('partner_id')
    def _onchange_partner_id_clear_mismatched_job_card(self):
        """Clear selected Job Card if the quotation customer changes to a different partner."""
        for order in self:
            if order.job_card_id and order.partner_id and order.job_card_id.partner_id != order.partner_id:
                order.job_card_id = False

    @api.onchange('job_card_id')
    def _onchange_job_card_id_populate_fields(self):
        """Pre-fill dealership fields when linking an available Job Card on the quotation form."""
        for order in self:
            jc = order.job_card_id
            if not jc:
                continue
            parent_model = jc.parent_fleet_model_id or (jc.fleet_model_id.parent_model if jc.fleet_model_id else False)
            order.parent_fleet_model_id = parent_model
            order.fleet_model_id = jc.fleet_model_id
            order.vehicle_product_id = jc._resolve_vehicle_product()
            order.insurance_line_id = jc.insurance_line_id
            if jc.customer_insurance_years:
                order.customer_insurance_years = jc.customer_insurance_years
            order.crm_approved_discount_pct = jc.discount_requested_pct if jc.discount_requested_pct > 0 else 0.0
            order.has_trade_in = bool(jc._get_quotation_trade_ins(order))
            order.is_fancy_number = jc.is_fancy_number
            order.fancy_requested_no = jc.fancy_requested_no
            order.fancy_number_fee = jc.fancy_number_fee
            if jc.lead_id:
                order.opportunity_id = jc.lead_id
            order.origin = jc.name

    def _get_rto_user_domain(self):
        """Return rto user domain."""
        group = self.env.ref('automobile_sales.group_rto_registration', raise_if_not_found=False)
        if group:
            return [('share', '=', False), ('all_group_ids', 'in', [group.id])]
        return [('share', '=', False)]

    def _is_delivery_vehicle_in_stock(self):
        """Internal helper to is delivery vehicle in stock."""
        self.ensure_one()
        pickings = self.picking_ids.filtered(
            lambda p: p.picking_type_code == 'outgoing' and p.state != 'cancel'
        )
        StockQuant = self.env['stock.quant'].sudo()
        if not pickings:
            order_sudo = self.sudo()
            if (
                order_sudo.pdi_id
                and order_sudo.pdi_id.state == 'failed'
                and order_sudo.pdi_id.failure_disposition == 'vendor_return'
                and order_sudo.pdi_id.replacement_po_id
                and not order_sudo.pdi_id.replacement_po_id.picking_ids.filtered(
                    lambda pk: pk.picking_type_code == 'incoming' and pk.state == 'done'
                )
            ):
                return False
            vehicle_line = self.order_line.filtered(
                lambda l: not l.display_type and (l.automobile_line_type == 'vehicle' or l.product_id.is_vehicle)
            )[:1]
            product = vehicle_line.product_id or self.vehicle_product_id
            if not product:
                return False
            warehouse = self.warehouse_id or self.env['stock.warehouse'].sudo().search(
                [('company_id', '=', self.company_id.id)], limit=1
            )
            if not warehouse or not warehouse.lot_stock_id:
                return False
            needed = vehicle_line.product_uom_qty if vehicle_line and vehicle_line.product_uom_qty > 0 else 1.0
            return StockQuant._get_available_quantity(product, warehouse.lot_stock_id) >= needed
        if all(p.state == 'done' for p in pickings):
            return True
        vehicle_moves = pickings.mapped('move_ids').filtered(
            lambda m: m.state != 'cancel' and (m.product_id.is_vehicle or m.product_id == self.vehicle_product_id)
        )
        if vehicle_moves:
            needed_by_loc = {}
            for move in vehicle_moves:
                if move.state == 'done':
                    continue
                reserved = sum(move.move_line_ids.mapped('quantity'))
                shortfall = max(move.product_uom_qty - reserved, 0.0)
                if shortfall > 0:
                    key = (move.product_id.id, move.location_id.id)
                    needed_by_loc[key] = needed_by_loc.get(key, 0.0) + shortfall
            for (prod_id, loc_id), shortfall in needed_by_loc.items():
                prod = self.env['product.product'].browse(prod_id)
                loc = self.env['stock.location'].browse(loc_id)
                if StockQuant._get_available_quantity(prod, loc) < shortfall:
                    return False
            return True
        if self.vehicle_product_id:
            return StockQuant._get_available_quantity(self.vehicle_product_id, pickings[:1].location_id) >= 1.0
        return False

    @api.depends(
        'picking_ids.state',
        'picking_ids.picking_type_code',
        'picking_ids.move_ids.state',
        'picking_ids.move_ids.product_uom_qty',
        'picking_ids.move_ids.move_line_ids.quantity',
        'vehicle_product_id',
    )
    def _compute_is_delivery_vehicle_in_stock(self):
        """Compute is delivery vehicle in stock."""
        for order in self:
            order.is_delivery_vehicle_in_stock = order._is_delivery_vehicle_in_stock()

    def _get_net_customer_paid_amount(self):
        """Return total customer payment collected on posted invoices (handling paid, in_payment, partial, and refunds)."""
        self.ensure_one()
        order_sudo = self.sudo()
        posted_invoices = order_sudo.invoice_ids.filtered(
            lambda m: m.move_type == 'out_invoice' and m.state == 'posted'
        )
        posted_refunds = order_sudo.invoice_ids.filtered(
            lambda m: m.move_type == 'out_refund' and m.state == 'posted'
        )
        paid_total = 0.0
        for inv in posted_invoices:
            if inv.payment_state in ('in_payment', 'paid'):
                paid_total += inv.amount_total
            else:
                paid_total += max((inv.amount_total or 0.0) - (inv.amount_residual or 0.0), 0.0)
        refund_total = sum(posted_refunds.mapped('amount_total'))
        return paid_total - refund_total

    def _get_automobile_pre_payment_blockers(self):
        """Return human-readable list of blockers required before Final Invoice / Full Customer Payment."""
        self.ensure_one()
        blockers = []
        if not self.is_automobile_order:
            return blockers
        order_sudo = self.sudo()
        if not order_sudo.insurance_policy_id or order_sudo.insurance_policy_id.state != 'issued':
            blockers.append(_('Vehicle Insurance Policy must be marked Issued'))
        return blockers

    def _get_customisation_order_lines(self):
        """Return Sales Order lines representing vehicle customisation accessories."""
        self.ensure_one()
        return self.sudo().order_line.filtered(
            lambda l: not l.display_type
            and l.product_id
            and l.product_uom_qty > 0
            and (l.automobile_line_type == 'accessory' or l.product_id.is_vehicle_accessory)
        )

    @api.depends('order_line.display_type', 'order_line.product_id', 'order_line.product_id.is_vehicle_accessory', 'order_line.automobile_line_type', 'order_line.product_uom_qty')
    def _compute_has_automobile_customisations(self):
        for order in self:
            order.has_automobile_customisations = bool(order._get_customisation_order_lines())

    def _get_automobile_delivery_blockers(self):
        """Return human-readable list of operational clearance items required before Vehicle Delivery."""
        self.ensure_one()
        blockers = []
        if not self.is_automobile_order:
            return blockers
        order_sudo = self.sudo()
        if not order_sudo.pdi_id or order_sudo.pdi_id.state != 'passed':
            blockers.append(_('Vehicle PDI Checklist must be marked Passed'))
        if not order_sudo.insurance_policy_id or order_sudo.insurance_policy_id.state != 'issued':
            blockers.append(_('Vehicle Insurance Policy must be marked Issued'))
        if not order_sudo.rto_id or order_sudo.rto_id.state != 'completed':
            blockers.append(_('RTO Registration must be marked Completed'))
        else:
            if order_sudo.rto_id.rc_state != 'digital_issued':
                blockers.append(_('Digital RC must be Issued in RC Book'))
            if order_sudo.rto_id.plate_state != 'affixed':
                blockers.append(_('HSRP License Plate must be Affixed on the vehicle'))
        if order_sudo._get_customisation_order_lines():
            if not order_sudo.customisation_repair_id or order_sudo.customisation_repair_id.state != 'done':
                blockers.append(_('Vehicle Customisation Repair Order must be Completed (Done)'))
        return blockers

    @api.depends(
        'is_automobile_order',
        'pdi_id',
        'pdi_id.state',
        'insurance_policy_id',
        'insurance_policy_id.state',
        'rto_id',
        'rto_id.state',
        'rto_id.rc_state',
        'rto_id.plate_state',
        'customisation_repair_id',
        'customisation_repair_id.state',
        'order_line.automobile_line_type',
        'order_line.product_id.is_vehicle_accessory',
        'order_line.product_uom_qty',
    )
    def _compute_is_operational_clearance_done(self):
        for order in self:
            order.is_operational_clearance_done = bool(
                order.is_automobile_order and not order._get_automobile_delivery_blockers()
            )

    @api.depends(
        'invoice_ids.state',
        'invoice_ids.move_type',
        'invoice_ids.payment_state',
        'invoice_ids.amount_total',
        'invoice_ids.amount_residual',
        'invoice_status',
        'amount_total',
    )
    def _compute_is_customer_invoice_paid(self):
        """Compute is customer invoice paid."""
        for order in self:
            order_sudo = order.sudo()
            draft_moves = order_sudo.invoice_ids.filtered(
                lambda m: m.move_type in ('out_invoice', 'out_refund') and m.state == 'draft'
            )
            posted_invoices = order_sudo.invoice_ids.filtered(
                lambda m: m.move_type == 'out_invoice' and m.state == 'posted'
            )
            paid_invoices = posted_invoices.filtered(
                lambda m: m.payment_state in ('in_payment', 'paid')
            )
            unpaid_invoices = posted_invoices.filtered(
                lambda m: m.payment_state not in ('in_payment', 'paid')
            )
            net_paid_total = order_sudo._get_net_customer_paid_amount()
            order.is_customer_invoice_paid = bool(
                paid_invoices
                and not draft_moves
                and not unpaid_invoices
                and net_paid_total >= max(order_sudo.amount_total or 0.0, 0.0) - 0.01
            )

    @api.depends('is_automobile_order', 'state', 'manager_approval_state', 'customer_approval_state')
    def _compute_needs_order_change_approval(self):
        """Compute needs order change approval."""
        for order in self:
            order.needs_order_change_approval = bool(
                order.is_automobile_order
                and order.state == 'sale'
                and (
                    order.manager_approval_state != 'approved'
                    or order.customer_approval_state != 'accepted'
                )
            )

    @api.depends('state', 'manager_approval_state', 'customer_approval_state')
    def _compute_automobile_stage(self):
        """Compute automobile stage."""
        for order in self:
            if order.state == 'cancel':
                order.automobile_stage = 'cancel'
            elif order.state == 'sale':
                order.automobile_stage = 'sale'
            elif order.manager_approval_state == 'pending':
                order.automobile_stage = 'pending_approval'
            elif order.manager_approval_state == 'rejected':
                order.automobile_stage = 'manager_rejected'
            elif order.customer_approval_state == 'rejected':
                order.automobile_stage = 'customer_rejected'
            elif order.manager_approval_state == 'approved':
                if order.customer_approval_state == 'accepted':
                    order.automobile_stage = 'customer_accepted'
                elif order.state == 'sent':
                    order.automobile_stage = 'sent'
                else:
                    order.automobile_stage = 'manager_approved'
            else:
                order.automobile_stage = 'draft'

    def _is_user_delivery_authorized(self):
        """Internal helper to is user delivery authorized."""
        self.ensure_one()
        if self.env.su:
            return True
        user = self.env.user
        return bool(
            user.has_group('base.group_system')
            or user.has_group('automobile_sales.group_automobile_admin')
            or user.has_group('automobile_sales.group_automobile_sales_manager')
            or user.has_group('automobile_sales.group_automobile_inventory_manager')
            or (self.user_id and self.user_id == user)
        )

    def _check_delivery_permission(self):
        """Validate constraints on delivery permission."""
        for order in self:
            if not order._is_user_delivery_authorized():
                raise AccessError(_(
                    'Only an Administrator, Sales Manager, or the Responsible Person (%s) for Sales Order %s can create or validate delivery.',
                    order.user_id.name or _('Unassigned'),
                    order.name,
                ))

    def _check_sales_manager_permission(self):
        """Validate constraints on sales manager permission."""
        if not (
            self.env.su
            or self.env.user.has_group('automobile_sales.group_automobile_sales_manager')
        ):
            raise AccessError(_('Only a Sales Manager can approve or reject a quotation approval request.'))

    def _check_customer_decision_recorder_permission(self):
        if not (
            self.env.su
            or self.env.user.has_group('automobile_sales.group_automobile_salesperson')
            or self.env.user.has_group('automobile_sales.group_automobile_sales_manager')
            or self.env.user.has_group('automobile_sales.group_automobile_admin')
            or self.env.user.has_group('base.group_system')
        ):
            raise AccessError(_(
                'Only a Showroom Salesperson, Sales Manager, or Administrator can record a customer decision on a Sales Order.'
            ))

    def _get_sales_manager_emails(self):
        """Return sales manager emails."""
        group = self.env.ref('automobile_sales.group_automobile_sales_manager', raise_if_not_found=False)
        if not group:
            return ''
        managers = self.env['res.users'].sudo().search([
            ('active', '=', True),
            ('share', '=', False),
            ('all_group_ids', 'in', [group.id]),
        ])
        emails = sorted({
            self.env['res.company']._sanitize_email_header(email)
            for u in managers
            for email in [(u.email or u.partner_id.email or '')]
            if email and email.strip()
        })
        return ','.join(emails)

    def get_quotation_decision_urls(self):
        """Return quotation decision urls."""
        self.ensure_one()
        token = self.sudo().quotation_decision_token
        if not token:
            token = uuid.uuid4().hex
            if self.id and isinstance(self.id, int):
                self.sudo().write({'quotation_decision_token': token})
        base_url = (self.get_base_url() or self.env['ir.config_parameter'].sudo().get_str('web.base.url') or '').rstrip('/')
        return {
            'accept_url': f'{base_url}/automobile/quotation/{self.id}/accept/{token}',
            'reject_url': f'{base_url}/automobile/quotation/{self.id}/reject/{token}',
        }

    def _trigger_order_change_reapproval(self, reason=False, schedule_activity=False):
        """Reset Manager & Customer approval when an automobile order's lines change."""
        clean_reason = (reason or '').strip()
        for order in self.filtered(lambda o: o.is_automobile_order and o.state != 'cancel'):
            if order.state in ('draft', 'sent'):
                if (
                    order.manager_approval_state not in ('pending', 'approved')
                    and order.customer_approval_state != 'accepted'
                ):
                    continue
                summary = clean_reason or _('Quotation lines were updated.')
                reset_vals = {
                    'manager_approval_state': 'draft',
                    'manager_approved_by_id': False,
                    'manager_approval_date': False,
                    'manager_rejection_reason': False,
                    'customer_approval_state': 'pending',
                    'customer_response_date': False,
                    'customer_rejection_reason': False,
                    'quotation_decision_token': False,
                    'order_change_summary': summary,
                }
                if order.state == 'sent':
                    reset_vals['state'] = 'draft'
                order.sudo().write(reset_vals)
                order.sudo().message_post(
                    body=_(
                        'Quotation lines updated (%s). Sales Manager and Customer approval have been reset and must be obtained again.',
                        summary,
                    )
                )
            elif order.state == 'sale':
                summary = clean_reason or _('Sales Order lines were updated.')
                order.sudo().write({
                    'manager_approval_state': 'draft',
                    'manager_approved_by_id': False,
                    'manager_approval_date': False,
                    'manager_rejection_reason': False,
                    'customer_approval_state': 'pending',
                    'customer_response_date': False,
                    'customer_rejection_reason': False,
                    'quotation_decision_token': False,
                    'order_change_summary': summary,
                })
                order.sudo().message_post(
                    body=_(
                        'Sales Order lines updated (%s). Sales Manager approval and Customer acceptance are required before creating a customer invoice.',
                        summary,
                    )
                )
                if schedule_activity:
                    salesperson = (
                        order.user_id
                        or (order.job_card_id.user_id if order.job_card_id else False)
                        or self.env.user
                    )

        return True

    def action_request_manager_approval(self):
        """Execute workflow action: request manager approval."""
        template = self.env.ref('automobile_sales.mail_template_quotation_manager_approval_request', raise_if_not_found=False)
        manager_emails = self._get_sales_manager_emails()
        for order in self:
            if not order.is_automobile_order:
                continue
            if order.state not in ('draft', 'sent', 'sale'):
                raise UserError(_('Approval can only be requested for draft, sent, or confirmed orders requiring revision approval.'))
            if order.manager_approval_state not in ('draft', 'rejected'):
                raise UserError(_('Order %s is already pending approval or has been approved.', order.name))
            if not order.order_line:
                raise UserError(_('Please add at least one order line before requesting Sales Manager approval.'))
            order.write({
                'manager_approval_state': 'pending',
                'manager_rejection_reason': False,
                'manager_approved_by_id': False,
                'manager_approval_date': False,
            })
            if order.state == 'sale':
                order.message_post(body=_('Sales Manager approval requested for revised Sales Order %s by %s.', order.name, self.env.user.name))
            else:
                order.message_post(body=_('Sales Manager approval requested by %s.', self.env.user.name))
            if template and manager_emails:
                order.company_id._send_automobile_mail(
                    template,
                    order.id,
                    email_to=manager_emails,
                    sender_user=order.user_id or self.env.user,
                    force_send=False,
                )
        return True

    def action_manager_approve(self):
        """Execute workflow action: manager approve."""
        self._check_sales_manager_permission()
        for order in self:
            if not order.is_automobile_order:
                continue
            if order.state not in ('draft', 'sent', 'sale'):
                raise UserError(_('Only draft, sent, or revised sales orders can be approved.'))
            if order.manager_approval_state != 'pending':
                raise UserError(_('Order %s is not awaiting Sales Manager approval.', order.name))
            order.write({
                'manager_approval_state': 'approved',
                'manager_approved_by_id': self.env.user.id,
                'manager_approval_date': fields.Datetime.now(),
                'manager_rejection_reason': False,
                'customer_approval_state': 'pending',
                'customer_response_date': False,
                'customer_rejection_reason': False,
            })
            order.sudo().write({'quotation_decision_token': uuid.uuid4().hex})
            if order.state == 'sale':
                order.message_post(
                    body=_('Revised Sales Order approved by Sales Manager (%s). You can now send it to the customer for acceptance.', self.env.user.name)
                )
            else:
                order.message_post(
                    body=_('Quotation approved by Sales Manager (%s). You can now send it to the customer.', self.env.user.name)
                )
        return True

    def action_manager_reject(self):
        """Execute workflow action: manager reject."""
        self.ensure_one()
        self._check_sales_manager_permission()
        if not self.is_automobile_order:
            raise UserError(_('This action is only available for automobile orders.'))
        if self.state not in ('draft', 'sent', 'sale'):
            raise UserError(_('Only draft, sent, or revised sales orders can be rejected.'))
        if self.manager_approval_state != 'pending':
            raise UserError(_('Order %s is not awaiting Sales Manager approval.', self.name))
        return {
            'name': _('Reject Revised Order') if self.state == 'sale' else _('Reject Quotation'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.quotation.reject.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_sale_order_id': self.id,
                'default_rejection_type': 'manager',
            },
        }

    def _finalize_manager_reject(self, reason):
        """Internal helper to finalize manager reject."""
        self._check_sales_manager_permission()
        reason = (reason or '').strip()
        if not reason:
            raise UserError(_('A rejection reason is required.'))
        for order in self:
            if order.state not in ('draft', 'sent', 'sale'):
                raise UserError(_('Only draft, sent, or revised sales orders can be rejected.'))
            if order.manager_approval_state != 'pending':
                raise UserError(_('Order %s is not awaiting Sales Manager approval.', order.name))
            vals = {
                'manager_approval_state': 'rejected',
                'manager_approved_by_id': self.env.user.id,
                'manager_approval_date': fields.Datetime.now(),
                'manager_rejection_reason': reason,
            }
            if order.state == 'sent':
                vals['state'] = 'draft'
            order.write(vals)
            doc_label = _('Revised Sales Order') if order.state == 'sale' else _('Quotation')
            order.message_post(
                body=_(
                    '%s rejected by Sales Manager (%s). Reason: %s. Please rework and request approval again.',
                    doc_label,
                    self.env.user.name,
                    reason,
                )
            )
        return True

    def _get_automobile_salesperson(self):
        """Return the responsible salesperson user for notifications and call activities."""
        self.ensure_one()
        return (
            self.user_id
            or (self.job_card_id.user_id if self.job_card_id else False)
            or self.create_uid
            or self.env.user
        )

    def _is_quotation_expired(self):
        """Return True if this unconfirmed or auto-cancelled automobile quotation is past its Expiration Date."""
        self.ensure_one()
        if not self.is_automobile_order:
            return False
        today = fields.Date.context_today(self)
        if self.state in ('draft', 'sent') and self.validity_date and self.validity_date < today:
            return True
        if self.state == 'cancel':
            return bool(self.is_expired_cancelled)
        return False

    def _auto_cancel_expired_quotation(self):
        """Automatically cancel unconfirmed automobile quotation(s) whose Expiration Date has passed."""
        for order in self.filtered(lambda o: o.is_automobile_order and o.state in ('draft', 'sent')):
            exp_str = fields.Date.to_string(order.validity_date) if order.validity_date else '-'
            order.sudo().with_context(skip_manager_approval_lock=True).write({
                'is_expired_cancelled': True,
                'cancel_reason': _(
                    'Automatically cancelled because the quotation expired on %s without confirmation.',
                    exp_str,
                ),
            })
            order.sudo().with_context(skip_manager_approval_lock=True)._action_cancel()
            order.sudo().message_post(
                body=_(
                    'Quotation %s expired on %s without confirmation and was automatically cancelled.',
                    order.name,
                    exp_str,
                )
            )
        return True

    def _handle_expired_customer_approval_attempt(self):
        """Ensure expired quotation is cancelled, notify salesperson, and schedule a Call activity to create a new quotation."""
        template = self.env.ref(
            'automobile_sales.mail_template_quotation_expired_customer_attempt',
            raise_if_not_found=False,
        )
        call_type = self.env.ref('mail.mail_activity_data_call', raise_if_not_found=False)
        for order in self:
            if order.state in ('draft', 'sent'):
                order._auto_cancel_expired_quotation()
            salesperson = order._get_automobile_salesperson()
            today = fields.Date.context_today(order)
            exp_str = fields.Date.to_string(order.validity_date) if order.validity_date else '-'
            contact_info = ' / '.join(
                part for part in (order.partner_id.phone, order.partner_id.email) if part
            ) or '-'
            call_summary = _(
                'Call %s: Tried to Approve Expired Quotation %s — Create New Quotation',
                order.partner_id.display_name or '-',
                order.name,
            )
            already_scheduled = bool(
                call_type
                and order.sudo().activity_ids.filtered(
                    lambda a: a.activity_type_id == call_type
                    and (not salesperson or a.user_id == salesperson)
                    and a.summary == call_summary
                )
            )
            if already_scheduled:
                continue
            msg_body = _(
                'Customer %s tried to approve expired Sales Quotation %s (expired on %s). '
                'Please call the customer (%s) to create a new quotation.',
                order.partner_id.display_name or '-',
                order.name,
                exp_str,
                contact_info,
            )
            partner_ids = [salesperson.partner_id.id] if salesperson and salesperson.partner_id else []
            order.sudo().message_post(
                body=msg_body,
                partner_ids=partner_ids,
                subtype_xmlid='mail.mt_comment',
            )
            if salesperson:
                order.sudo().activity_schedule(
                    act_type_xmlid='mail.mail_activity_data_call',
                    date_deadline=today,
                    summary=call_summary,
                    note=Markup(
                        '<p>%s <strong>%s</strong> %s <strong>%s</strong> (%s %s).</p>'
                        '<p>%s <strong>%s</strong> (%s) %s</p>'
                    ) % (
                        _('Customer'),
                        order.partner_id.display_name or '-',
                        _('tried to approve expired Sales Quotation'),
                        order.name or '-',
                        _('expired on'),
                        exp_str,
                        _('Please call'),
                        order.partner_id.display_name or '-',
                        contact_info,
                        _('to create a new quotation.'),
                    ),
                    user_id=salesperson.id,
                )
                recipient_partner = salesperson.partner_id
                target_email = salesperson.email or (recipient_partner.email if recipient_partner else False)
                if template and target_email:
                    order.company_id._send_automobile_mail(
                        template,
                        order.id,
                        recipient_partner=recipient_partner if (recipient_partner and recipient_partner.email) else None,
                        email_to=None if (recipient_partner and recipient_partner.email) else target_email,
                        sender_user=salesperson,
                        force_send=False,
                    )
        return True

    @api.model
    def _cron_check_automobile_quotation_expiry(self):
        """Daily cron: (1) schedule Call activity 2 days before expiry; (2) auto-cancel expired unconfirmed quotations."""
        today = fields.Date.context_today(self)
        warn_cutoff = today + timedelta(days=2)

        # 1. Quotations expiring within 2 days (not yet expired, not yet confirmed) -> Call activity for salesperson
        expiring_soon = self.sudo().search([
            ('is_automobile_order', '=', True),
            ('state', 'in', ('draft', 'sent')),
            ('validity_date', '!=', False),
            ('validity_date', '>=', today),
            ('validity_date', '<=', warn_cutoff),
            ('expiry_reminder_activity_scheduled', '=', False),
        ])
        for order in expiring_soon:
            salesperson = order._get_automobile_salesperson()
            days_left = (order.validity_date - today).days
            exp_str = fields.Date.to_string(order.validity_date)
            contact_info = ' / '.join(
                part for part in (order.partner_id.phone, order.partner_id.email) if part
            ) or '-'
            order.sudo().activity_schedule(
                act_type_xmlid='mail.mail_activity_data_call',
                date_deadline=today,
                summary=_(
                    'Call %s: Quotation %s Expiring on %s',
                    order.partner_id.display_name or '-',
                    order.name,
                    exp_str,
                ),
                note=Markup(
                    '<p>%s <strong>%s</strong> %s <strong>%s</strong> (%s %s).</p>'
                    '<p>%s <strong>%s</strong> (%s) %s</p>'
                ) % (
                    _('Sales Quotation'),
                    order.name or '-',
                    _('is still not confirmed and expires on'),
                    exp_str,
                    days_left,
                    _('day(s) remaining'),
                    _('Please call customer'),
                    order.partner_id.display_name or '-',
                    contact_info,
                    _('to follow up before the quotation expires.'),
                ),
                user_id=salesperson.id,
            )
            order.sudo().with_context(skip_manager_approval_lock=True).write({
                'expiry_reminder_activity_scheduled': True,
            })
            order.sudo().message_post(body=_(
                'Quotation %s expires on %s. Scheduled a Call activity for %s to follow up with %s.',
                order.name,
                exp_str,
                salesperson.name,
                order.partner_id.display_name or '-',
            ))

        # 2. Quotations past their Expiration Date (still unconfirmed) -> automatically cancel
        expired_orders = self.sudo().search([
            ('is_automobile_order', '=', True),
            ('state', 'in', ('draft', 'sent')),
            ('validity_date', '!=', False),
            ('validity_date', '<', today),
        ])
        if expired_orders:
            expired_orders._auto_cancel_expired_quotation()
        return True

    @api.onchange('validity_date')
    def _onchange_validity_date_not_past(self):
        """Warn immediately if a user selects a past Expiration Date on an unconfirmed automobile quotation."""
        for order in self:
            if (
                order.is_automobile_order
                and order.state in ('draft', 'sent')
                and order.validity_date
                and order.validity_date < fields.Date.context_today(order)
            ):
                order.validity_date = False
                return {
                    'warning': {
                        'title': _('Invalid Expiration Date'),
                        'message': _('Expiration Date cannot be in the past.'),
                    }
                }

    def action_customer_accept_quotation(self):
        """Execute workflow action: customer accept quotation."""
        self._check_customer_decision_recorder_permission()
        from_portal = bool(self.env.context.get('from_customer_portal'))
        for order in self:
            if order._is_quotation_expired():
                order._handle_expired_customer_approval_attempt()
                salesperson = order._get_automobile_salesperson()
                return {
                    'type': 'ir.actions.client',
                    'tag': 'display_notification',
                    'params': {
                        'title': _('Quotation Expired'),
                        'message': _(
                            'Quotation %s has expired and has been cancelled. Please contact %s to create a new quotation.',
                            order.name,
                            salesperson.name if salesperson else _('your salesperson'),
                        ),
                        'type': 'danger',
                        'sticky': True,
                        'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
                    },
                }
            if order.state not in ('draft', 'sent', 'sale'):
                raise UserError(_('Order %s is not open for customer acceptance.', order.name))
            if order.manager_approval_state != 'approved':
                raise UserError(_('Order %s must be approved by a Sales Manager before customer acceptance.', order.name))
            order.sudo().write({
                'customer_approval_state': 'accepted',
                'customer_response_date': fields.Datetime.now(),
                'customer_rejection_reason': False,
            })
            recorder_note = '' if (from_portal or self.env.su) else _(' (recorded by %s)', self.env.user.name)
            if order.state == 'sale':
                order.message_post(body=_(
                    'Customer accepted revised Sales Order %s%s. Order revision approval is complete.',
                    order.name,
                    recorder_note,
                ))
            else:
                order.message_post(body=_(
                    'Customer accepted Quotation %s%s. Ready for order confirmation.',
                    order.name,
                    recorder_note,
                ))
        return True

    def action_record_customer_reject(self):
        self.ensure_one()
        self._check_customer_decision_recorder_permission()
        if not self.is_automobile_order:
            raise UserError(_('This action is only available for automobile orders.'))
        if self.state not in ('draft', 'sent', 'sale'):
            raise UserError(_('Order %s is not open for customer rejection.', self.name))
        if self.manager_approval_state != 'approved' or self.customer_approval_state != 'pending':
            raise UserError(_('Order %s is not awaiting customer response.', self.name))
        return {
            'name': _('Record Customer Rejection (Revised Order)') if self.state == 'sale' else _('Record Customer Rejection'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.quotation.reject.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_sale_order_id': self.id,
                'default_rejection_type': 'customer',
            },
        }

    def _parse_followup_call_datetime(self, raw_value, salesperson=None):
        """Parse optional customer-preferred call datetime (naive UTC for Odoo storage)."""
        default_dt = (fields.Datetime.now() + timedelta(days=1)).replace(hour=4, minute=30, second=0, microsecond=0)
        if not raw_value:
            return default_dt
        if isinstance(raw_value, datetime):
            dt = raw_value
        else:
            cleaned = str(raw_value).strip().replace('T', ' ')
            if len(cleaned) == 16:
                cleaned = f'{cleaned}:00'
            try:
                dt = datetime.fromisoformat(cleaned)
            except ValueError:
                return default_dt
        if dt.tzinfo is not None:
            return dt.astimezone(pytz.UTC).replace(tzinfo=None)
        tz_name = (salesperson.tz if salesperson else False) or self.env.user.tz or 'UTC'
        try:
            local_tz = pytz.timezone(tz_name)
            return local_tz.localize(dt).astimezone(pytz.UTC).replace(tzinfo=None)
        except Exception:
            return dt

    def _schedule_customer_rejection_followup_call(self, reason, preferred_call_datetime=None):
        """Schedule a Call activity + Calendar Event between Customer and Salesperson when a Quotation is rejected."""
        self.ensure_one()
        salesperson = self.user_id or (self.job_card_id.user_id if self.job_card_id else False) or self.env.user
        call_start = self._parse_followup_call_datetime(preferred_call_datetime, salesperson=salesperson)
        attendee_partner_ids = list(dict.fromkeys(
            pid for pid in (
                self.partner_id.id if self.partner_id else False,
                salesperson.partner_id.id if salesperson and salesperson.partner_id else False,
            ) if pid
        ))
        vehicle_label = (
            self.vehicle_product_id.display_name
            if self.vehicle_product_id
            else (self.fleet_model_id.display_name if self.fleet_model_id else '-')
        )
        activity_summary = _(
            'Follow-Up Call with %s: Rejected Quotation %s',
            self.partner_id.display_name or '-',
            self.name,
        )
        activity_note = Markup(
            '<p><strong>%s</strong></p>'
            '<ul>'
            '<li><strong>%s</strong> %s</li>'
            '<li><strong>%s</strong> %s (%s)</li>'
            '<li><strong>%s</strong> %s</li>'
            '<li><strong>%s</strong> %s</li>'
            '<li><strong>%s</strong> %s</li>'
            '</ul>'
        ) % (
            _('Customer Rejected Quotation — Follow-Up Call Scheduled'),
            _('Quotation:'),
            self.name or '-',
            _('Customer:'),
            self.partner_id.display_name or '-',
            self.partner_id.phone or self.partner_id.email or '-',
            _('Salesperson:'),
            salesperson.name or '-',
            _('Vehicle:'),
            vehicle_label,
            _('Rejection Reason:'),
            reason,
        )
        self.sudo().activity_schedule(
            act_type_xmlid='mail.mail_activity_data_call',
            date_deadline=call_start.date(),
            summary=activity_summary,
            note=activity_note,
            user_id=salesperson.id,
        )
        self.message_post(
            body=_(
                'Scheduled follow-up Call Activity for Salesperson %s with customer %s on %s.',
                salesperson.name or '-',
                self.partner_id.display_name or '-',
                fields.Datetime.to_string(call_start),
            )
        )
        if self.job_card_id:
            self.job_card_id.sudo().message_post(
                body=_(
                    'Customer %s rejected %s %s. Reason: %s. Follow-up call scheduled for %s.',
                    self.partner_id.display_name or '-',
                    _('Revised Sales Order') if self.state == 'sale' else _('Quotation'),
                    self.name,
                    reason,
                    salesperson.name or '-',
                )
            )
        return

    def action_customer_reject_quotation(self, reason='', preferred_call_datetime=None):
        """Execute workflow action: customer reject quotation."""
        self._check_customer_decision_recorder_permission()
        reason = (reason or '').strip()
        if not reason:
            raise UserError(_('Please provide a reason for rejecting this order.'))
        from_portal = bool(self.env.context.get('from_customer_portal'))
        recorder_note = '' if (from_portal or self.env.su) else _(' (recorded by %s)', self.env.user.name)
        for order in self:
            if order.state not in ('draft', 'sent', 'sale'):
                raise UserError(_('Order %s is not open for customer rejection.', order.name))
            if order.manager_approval_state != 'approved':
                raise UserError(_('Order %s is not awaiting customer response.', order.name))
            vals = {
                'customer_approval_state': 'rejected',
                'customer_response_date': fields.Datetime.now(),
                'customer_rejection_reason': reason,
                'manager_approval_state': 'draft',
                'manager_approved_by_id': False,
                'manager_approval_date': False,
                'quotation_decision_token': False,
            }
            if order.state == 'sent':
                vals['state'] = 'draft'
            order.sudo().write(vals)
            doc_label = _('Revised Sales Order') if order.state == 'sale' else _('Quotation')
            order.message_post(
                body=_(
                    'Customer rejected %s %s%s. Reason: %s. Please rework and request Sales Manager approval again.',
                    doc_label,
                    order.name,
                    recorder_note,
                    reason,
                )
            )
            order._schedule_customer_rejection_followup_call(
                reason=reason,
                preferred_call_datetime=preferred_call_datetime,
            )
        return True

    @api.depends('job_card_id', 'parent_fleet_model_id', 'fleet_model_id', 'vehicle_product_id', 'fleet_vehicle_id', 'order_line.product_id', 'order_line.automobile_line_type')
    def _compute_is_automobile_order(self):
        """Compute is automobile order."""
        for order in self:
            order.is_automobile_order = bool(
                order.job_card_id
                or order.parent_fleet_model_id
                or order.fleet_model_id
                or order.vehicle_product_id
                or order.fleet_vehicle_id
                or order.order_line.filtered(lambda l: l.automobile_line_type == 'vehicle' or l.product_id.is_vehicle)
            )

    @api.onchange('parent_fleet_model_id')
    def _onchange_parent_fleet_model_id(self):
        """Update dependent fields when parent fleet model changes."""
        for order in self:
            if order.fleet_model_id and order.fleet_model_id.parent_model != order.parent_fleet_model_id:
                order.fleet_model_id = False
                order.vehicle_product_id = False

    @api.onchange('fleet_model_id')
    def _onchange_fleet_model_id(self):
        """Update dependent fields when fleet model changes."""
        for order in self:
            if order.fleet_model_id:
                if order.fleet_model_id.parent_model:
                    order.parent_fleet_model_id = order.fleet_model_id.parent_model
                if order.fleet_model_id.product_id:
                    order.vehicle_product_id = order.fleet_model_id.product_id
            else:
                order.vehicle_product_id = False

    @api.onchange('fleet_vehicle_id')
    def _onchange_fleet_vehicle_id(self):
        """Update dependent fields when fleet vehicle changes."""
        for order in self:
            if order.fleet_vehicle_id:
                if order.fleet_vehicle_id.model_id:
                    order.fleet_model_id = order.fleet_vehicle_id.model_id
                    if order.fleet_vehicle_id.parent_model_id or order.fleet_vehicle_id.model_id.parent_model:
                        order.parent_fleet_model_id = order.fleet_vehicle_id.parent_model_id or order.fleet_vehicle_id.model_id.parent_model
                if order.fleet_vehicle_id.product_id:
                    order.vehicle_product_id = order.fleet_vehicle_id.product_id

    @api.model_create_multi
    def create(self, vals_list):
        """Create records with automobile dealership defaults and validations."""
        FleetVehicle = self.env['fleet.vehicle'].sudo()
        JobCard = self.env['automobile.job.card']
        Lead = self.env['crm.lead']
        for vals in vals_list:
            if vals.get('job_card_id'):
                jc = JobCard.browse(vals['job_card_id'])
                jc._check_quotation_creation_gates()
                if not vals.get('opportunity_id') and jc.lead_id:
                    vals['opportunity_id'] = jc.lead_id.id
                if not vals.get('origin') and jc.name:
                    vals['origin'] = jc.name
                if not vals.get('fleet_model_id') and jc.fleet_model_id:
                    vals['fleet_model_id'] = jc.fleet_model_id.id
                if not vals.get('parent_fleet_model_id'):
                    parent_m = jc.parent_fleet_model_id or (jc.fleet_model_id.parent_model if jc.fleet_model_id else False)
                    if parent_m:
                        vals['parent_fleet_model_id'] = parent_m.id
                if not vals.get('vehicle_product_id'):
                    vp = jc._resolve_vehicle_product()
                    if vp:
                        vals['vehicle_product_id'] = vp.id
                if not vals.get('insurance_line_id') and jc.insurance_line_id:
                    vals['insurance_line_id'] = jc.insurance_line_id.id
            elif vals.get('opportunity_id') and not self.env.context.get('skip_job_card_auto_link'):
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
                parent_m = fv.parent_model_id or (fv.model_id.parent_model if fv.model_id else False)
                if parent_m and not vals.get('parent_fleet_model_id'):
                    vals['parent_fleet_model_id'] = parent_m.id
            if vals.get('fleet_model_id'):
                child = self.env['fleet.vehicle.model'].browse(vals['fleet_model_id'])
                if not vals.get('parent_fleet_model_id') and child.parent_model:
                    vals['parent_fleet_model_id'] = child.parent_model.id
                if not vals.get('vehicle_product_id'):
                    product = child._get_default_vehicle_product()
                    if product:
                        vals['vehicle_product_id'] = product.id
            elif vals.get('parent_fleet_model_id') and not vals.get('vehicle_product_id'):
                parent = self.env['fleet.vehicle.model'].browse(vals['parent_fleet_model_id'])
                product = parent._get_default_vehicle_product()
                if product:
                    vals['vehicle_product_id'] = product.id
            if vals.get('trade_in_id') and 'trade_in_ids' not in vals:
                vals['trade_in_ids'] = [Command.link(vals['trade_in_id'])]
        orders = super().create(vals_list)
        if not self.env.context.get('install_mode') and not self.env.context.get('skip_validity_date_check'):
            for order in orders:
                if (
                    order.is_automobile_order
                    and order.state in ('draft', 'sent')
                    and order.validity_date
                    and order.validity_date < fields.Date.context_today(order)
                ):
                    raise ValidationError(_('Expiration Date cannot be in the past.'))
        for order in orders:
            if (
                order.vehicle_product_id
                or order.fleet_model_id
                or order.parent_fleet_model_id
                or order.trade_in_ids
                or (order.job_card_id and (order.job_card_id.customisation_line_ids or order.job_card_id._get_quotation_trade_ins(order)))
            ) and not order.order_line:
                order.with_context(skip_line_approval_reset=True).action_build_automobile_lines()
        return orders

    def write(self, vals):
        """Update records while enforcing dealership workflow locks and syncs."""
        vals = dict(vals)
        if (
            not self.env.su
            and not self.env.context.get('skip_manager_approval_lock')
            and (_MANAGER_APPROVED_LOCKED_FIELDS & set(vals))
        ):
            locked_orders = self.filtered(
                lambda o: o.is_automobile_order
                and o.state in ('draft', 'sent')
                and o.manager_approval_state == 'approved'
            )
            for order in locked_orders:
                for fname in (_MANAGER_APPROVED_LOCKED_FIELDS & set(vals)):
                    field = self._fields[fname]
                    if field.type == 'many2one':
                        old_val = order[fname].id or False
                        new_val = vals[fname] or False
                    elif field.type == 'date':
                        old_val = order[fname] or False
                        new_val = fields.Date.to_date(vals[fname]) if vals[fname] else False
                    elif field.type == 'datetime':
                        old_val = order[fname] or False
                        new_val = fields.Datetime.to_datetime(vals[fname]) if vals[fname] else False
                    else:
                        old_val = order[fname]
                        new_val = vals[fname]
                    if new_val != old_val:
                        raise UserError(_(
                            'Customer, Expiration Date, Quotation Date, Payment Terms, and Delivery Date '
                            'cannot be changed on %s after Sales Manager approval.',
                            order.name,
                        ))
        if (
            'validity_date' in vals
            and vals.get('validity_date')
            and not self.env.context.get('install_mode')
            and not self.env.context.get('skip_validity_date_check')
        ):
            new_validity = fields.Date.to_date(vals['validity_date'])
            for order in self.filtered(lambda o: o.is_automobile_order and o.state in ('draft', 'sent')):
                if new_validity and new_validity < fields.Date.context_today(order):
                    raise ValidationError(_('Expiration Date cannot be in the past.'))
            if new_validity and 'expiry_reminder_activity_scheduled' not in vals:
                today = fields.Date.context_today(self)
                if new_validity > today + timedelta(days=2):
                    vals['expiry_reminder_activity_scheduled'] = False
        if (
            'job_card_id' in vals
            and not self.env.su
            and not self.env.context.get('skip_manager_approval_lock')
            and not self.env.context.get('skip_job_card_sync')
        ):
            new_jc_id = vals['job_card_id'] or False
            for order in self:
                if new_jc_id == (order.job_card_id.id or False):
                    continue
                if order.job_card_id:
                    raise UserError(_('Job Card cannot be changed on %s once linked.', order.name))
                if order.state in ('sale', 'cancel') or (
                    order.is_automobile_order and order.manager_approval_state == 'approved'
                ):
                    raise UserError(_(
                        'Job Card cannot be changed on %s after Sales Manager approval or confirmation.',
                        order.name,
                    ))
        newly_linked_jc_orders = self.env['sale.order']
        if vals.get('job_card_id') and not self.env.context.get('skip_job_card_sync'):
            jc = self.env['automobile.job.card'].browse(vals['job_card_id'])
            newly_linked_jc_orders = self.filtered(lambda o: o.job_card_id.id != vals['job_card_id'])
            if newly_linked_jc_orders:
                jc._check_quotation_creation_gates()
                if jc.lead_id and 'opportunity_id' not in vals:
                    vals['opportunity_id'] = jc.lead_id.id
                if jc.name and 'origin' not in vals:
                    vals['origin'] = jc.name
        res = super().write(vals)
        if newly_linked_jc_orders:
            for order in newly_linked_jc_orders.filtered(lambda o: o.state in ('draft', 'sent') and o.job_card_id):
                order.with_context(skip_job_card_sync=True, skip_line_approval_reset=True).action_sync_from_job_card()
        if 'rto_user_id' in vals and vals['rto_user_id']:
            for order in self:
                if order.rto_id and order.rto_id.state == 'draft' and order.rto_id.rto_user_id != order.rto_user_id:
                    order.rto_id.sudo().with_context(skip_state_lock=True).write({
                        'rto_user_id': order.rto_user_id.id,
                    })
        return res

    def copy(self, default=None):
        """Do not copy Job Card or CRM Opportunity link when duplicating a Sales Order."""
        default = dict(default or {})
        default.setdefault('job_card_id', False)
        default.setdefault('opportunity_id', False)
        default.setdefault('cancel_reason', False)
        default.setdefault('is_expired_cancelled', False)
        default.setdefault('expiry_reminder_activity_scheduled', False)
        default.setdefault('manager_approval_state', 'draft')
        default.setdefault('customer_approval_state', 'pending')
        if len(self) == 1:
            if self.is_automobile_order or self.job_card_id:
                default.setdefault('origin', False)
            if self.validity_date and self.validity_date < fields.Date.context_today(self):
                default.setdefault('validity_date', False)
        return super(SaleOrder, self.with_context(skip_job_card_auto_link=True)).copy(default=default)

    def _check_automobile_approval_before_invoice(self):
        """Validate constraints on automobile pdi before invoice."""
        for order in self.filtered('is_automobile_order'):
            if order.manager_approval_state != 'approved':
                raise UserError(_(
                    'Customer invoice cannot be created for %s because the order lines were updated and require Sales Manager approval.',
                    order.name,
                ))
            if order.customer_approval_state != 'accepted':
                raise UserError(_(
                    'Customer invoice cannot be created for %s because the revised order requires Customer acceptance.',
                    order.name,
                ))

    def _check_automobile_completion_before_final_invoice(self):
        self._check_automobile_approval_before_invoice()
        for order in self.filtered('is_automobile_order'):
            blockers = order._get_automobile_pre_payment_blockers()
            if blockers:
                raise UserError(_(
                    'Final / Regular customer invoice cannot be created for %s until the Vehicle Insurance Policy is issued:\n- %s\n\nYou may create a partial Down Payment invoice in the meantime.',
                    order.name,
                    '\n- '.join(blockers),
                ))

    def _create_invoices(self, *args, **kwargs):
        """Internal helper to create invoices."""
        self._check_automobile_completion_before_final_invoice()
        return super()._create_invoices(*args, **kwargs)

    def action_quotation_send(self):
        """Execute workflow action: quotation send."""
        for order in self:
            if order.is_automobile_order and order.state in ('draft', 'sent', 'sale') and order.manager_approval_state != 'approved':
                raise UserError(_(
                    '%s %s must be approved by a Sales Manager before it can be sent to the customer.',
                    _('Sales Order') if order.state == 'sale' else _('Quotation'),
                    order.name,
                ))
            if (
                order.is_automobile_order
                and (
                    order.state in ('draft', 'sent')
                    or (order.state == 'sale' and order.customer_approval_state != 'accepted')
                )
                and not order.sudo().quotation_decision_token
            ):
                order.sudo().write({'quotation_decision_token': uuid.uuid4().hex})
        return super().action_quotation_send()

    def action_quotation_sent(self):
        """Execute workflow action: quotation sent."""
        for order in self:
            if order.is_automobile_order and order.manager_approval_state != 'approved':
                raise UserError(_(
                    'Quotation %s must be approved by a Sales Manager before it can be marked as sent.',
                    order.name,
                ))
        return super().action_quotation_sent()

    def _find_mail_template(self):
        """Internal helper to find mail template."""
        self.ensure_one()
        if (
            self.is_automobile_order
            and not self.env.context.get('proforma')
            and (
                self.state != 'sale'
                or (
                    self.state == 'sale'
                    and self.manager_approval_state == 'approved'
                    and self.customer_approval_state != 'accepted'
                )
            )
        ):
            template = self.env.ref('automobile_sales.mail_template_automobile_quotation_customer', raise_if_not_found=False)
            if template:
                return template
        return super()._find_mail_template()

    def _check_cancel_not_allotted(self):
        """Prevent cancelling an automobile Sales Order once a vehicle has been allotted."""
        for order in self.filtered('is_automobile_order'):
            if order.fleet_vehicle_id or (order.allotment_id and order.allotment_id.sudo().state == 'allotted'):
                vehicle_label = (
                    order.fleet_vehicle_id.display_name
                    if order.fleet_vehicle_id
                    else order.allotment_id.name
                )
                raise UserError(_(
                    'Sales Order %s cannot be cancelled because a vehicle (%s) has already been allotted.',
                    order.name,
                    vehicle_label,
                ))

    def action_cancel(self):
        """Block cancelling an automobile Sales Order once a vehicle is allotted."""
        self._check_cancel_not_allotted()
        return super().action_cancel()

    def _action_cancel(self):
        """Internal helper to action cancel."""
        self._check_cancel_not_allotted()
        res = super()._action_cancel()
        showroom_state = self.env.ref('automobile_sales.fleet_vehicle_state_showroom_stock', raise_if_not_found=False)
        for order in self:
            # Release reserved Showroom Stock fleet vehicle if order cancelled prior to delivery
            if (
                order.fleet_vehicle_id
                and order.fleet_vehicle_id.vehicle_role == 'showroom_stock'
                and order.fleet_vehicle_id.sale_order_id == order
            ):
                release_vals = {
                    'sale_order_id': False,
                    'customer_id': False,
                }
                if showroom_state:
                    release_vals['state_id'] = showroom_state.id
                order.fleet_vehicle_id.sudo().with_context(
                    skip_fleet_product_sync=True,
                    allow_fleet_stage_transition=True,
                ).write(release_vals)
                order.sudo().write({'fleet_vehicle_id': False})
            open_allotments = order.allotment_ids.filtered(lambda a: a.state in ('pending', 'waiting_stock'))
            if open_allotments:
                open_allotments._release_reserved_fleet_vehicle()
                open_allotments.sudo().write({'state': 'cancelled', 'fleet_vehicle_id': False})
                open_allotments.sudo().activity_feedback(['mail.mail_activity_data_todo'])
            trade_ins = (order.trade_in_ids | order.trade_in_id).filtered(
                lambda ti: ti.sale_order_id == order and ti.state == 'applied'
            )
            for trade_in in trade_ins:
                trade_in.sudo().with_context(skip_state_lock=True).write({
                    'state': 'customer_accepted',
                    'sale_order_id': False,
                })
                trade_in.sudo().message_post(
                    body=_(
                        'Quotation %s was cancelled. Trade-In %s has been released back to Customer Accepted and can be linked to a new quotation.',
                        order.name,
                        trade_in.name,
                    )
                )
        return res

    def action_draft(self):
        """Execute workflow action: draft."""
        res = super().action_draft()
        auto_orders = self.filtered('is_automobile_order')
        if auto_orders:
            auto_orders.sudo().with_context(skip_manager_approval_lock=True).write({
                'manager_approval_state': 'draft',
                'manager_approved_by_id': False,
                'manager_approval_date': False,
                'manager_rejection_reason': False,
                'customer_approval_state': 'pending',
                'customer_response_date': False,
                'customer_rejection_reason': False,
                'quotation_decision_token': False,
                'order_change_summary': False,
                'expiry_reminder_activity_scheduled': False,
                'is_expired_cancelled': False,
            })
            for order in auto_orders:
                if order.validity_date and order.validity_date < fields.Date.context_today(order):
                    order.sudo().with_context(skip_manager_approval_lock=True, skip_validity_date_check=True).write({
                        'validity_date': False,
                    })
                if order.has_trade_in or order.trade_in_ids or order.trade_in_id:
                    order.with_context(skip_line_approval_reset=True)._sync_trade_in_lines()
                    order.with_context(skip_line_approval_reset=True)._sync_automobile_line_sections()
        return res

    def _apply_job_card_global_discount(self):
        """Apply crm_approved_discount_pct as a single Discount line calculated strictly from Ex-Showroom Price."""
        for order in self:
            if order.state in ('sale', 'cancel'):
                continue
            discount_product = order.company_id.sale_discount_product_id
            existing_discount_lines = order.order_line.filtered(
                lambda l: l.automobile_line_type == 'discount'
                or (discount_product and l.product_id == discount_product)
            )
            if existing_discount_lines:
                existing_discount_lines.unlink()
            pct = order.crm_approved_discount_pct or 0.0
            if pct <= 0:
                order._sync_automobile_line_sections()
                continue
            vehicle_line = order.order_line.filtered(
                lambda l: not l.display_type and (l.automobile_line_type == 'vehicle' or l.product_id.is_vehicle)
            )[:1]
            ex_showroom_price = (
                order.fleet_model_id.base_list_price
                if order.fleet_model_id and order.fleet_model_id.base_list_price > 0
                else (vehicle_line.price_unit if vehicle_line else 0.0)
            )
            if ex_showroom_price <= 0:
                order._sync_automobile_line_sections()
                continue
            wizard = self.env['sale.order.discount'].sudo().with_company(order.company_id).create({
                'sale_order_id': order.id,
                'discount_type': 'so_discount',
                'discount_percentage': pct / 100.0,
            })
            discount_product = wizard._get_discount_product()
            discount_amount = order.currency_id.round(ex_showroom_price * (pct / 100.0))
            if discount_amount <= 0:
                order._sync_automobile_line_sections()
                continue
            pct_label = f'{pct:g}'
            self.env['sale.order.line'].sudo().with_context(skip_discount_lock=True).create({
                'order_id': order.id,
                'sequence': 800,
                'product_id': discount_product.id,
                'name': _('Discount %s%% (Ex-Showroom Price)', pct_label),
                'product_uom_qty': 1.0,
                'price_unit': -abs(discount_amount),
                'tax_ids': [Command.set(vehicle_line.tax_ids.ids)] if vehicle_line else [Command.clear()],
                'automobile_line_type': 'discount',
            })
            order._sync_automobile_line_sections()

    def _sync_automobile_line_sections(self):
        """Group automobile quotation lines under clean section headers (Vehicle, Service Fees, Customisations, Discount, Trade-In)."""
        section_specs = [
            (
                'vehicle',
                5,
                10,
                _('Vehicle'),
                lambda l: not l.display_type and (l.automobile_line_type == 'vehicle' or l.product_id.is_vehicle),
            ),
            (
                'service_fee',
                15,
                20,
                _('Service Fees'),
                lambda l: not l.display_type and l.automobile_line_type in (
                    'road_tax', 'insurance', 'rto_charge', 'fancy_number', 'hsrp_plate', 'test_drive_extra_km',
                ),
            ),
            (
                'customisation',
                45,
                51,
                _('Customisations'),
                lambda l: not l.display_type and l.automobile_line_type == 'accessory',
            ),
            (
                'discount',
                790,
                800,
                _('Discount'),
                lambda l: not l.display_type and l.automobile_line_type == 'discount',
            ),
            (
                'trade_in',
                890,
                900,
                _('Trade-In'),
                lambda l: not l.display_type and l.automobile_line_type == 'trade_in',
            ),
        ]
        for order in self:
            if not order.is_automobile_order or order.state in ('sale', 'cancel'):
                continue
            cmds = []
            for key, sec_seq, item_base_seq, label, matcher in section_specs:
                matched_lines = order.order_line.filtered(matcher)
                existing_sections = order.order_line.filtered(
                    lambda l, k=key: l.display_type == 'line_section' and l.automobile_section_key == k
                )
                if matched_lines:
                    if existing_sections:
                        keep = existing_sections[:1]
                        if keep.sequence != sec_seq or keep.name != label:
                            cmds.append(Command.update(keep.id, {'sequence': sec_seq, 'name': label}))
                        for extra in existing_sections[1:]:
                            cmds.append(Command.delete(extra.id))
                    else:
                        cmds.append(Command.create({
                            'display_type': 'line_section',
                            'name': label,
                            'sequence': sec_seq,
                            'automobile_section_key': key,
                        }))
                    if key == 'service_fee':
                        fee_seq_map = {
                            'road_tax': 20,
                            'insurance': 30,
                            'rto_charge': 40,
                            'fancy_number': 42,
                            'hsrp_plate': 44,
                            'test_drive_extra_km': 45,
                        }
                        for idx, line in enumerate(matched_lines):
                            target_seq = fee_seq_map.get(line.automobile_line_type, item_base_seq + idx)
                            if line.sequence != target_seq:
                                cmds.append(Command.update(line.id, {'sequence': target_seq}))
                    else:
                        for idx, line in enumerate(matched_lines):
                            target_seq = item_base_seq + idx
                            if line.sequence != target_seq:
                                cmds.append(Command.update(line.id, {'sequence': target_seq}))
                elif existing_sections:
                    for sec in existing_sections:
                        cmds.append(Command.delete(sec.id))
            if cmds:
                order.with_context(skip_discount_lock=True, skip_line_approval_reset=True).write({'order_line': cmds})

    def _sync_trade_in_lines(self):
        """Apply all customer-accepted (or already applied to this order) trade-ins as separate quotation lines, and remove stale lines."""
        for order in self:
            if order.state in ('sale', 'cancel'):
                continue
            company = order.company_id
            if order.job_card_id:
                candidates = order.job_card_id._get_quotation_trade_ins(order)
            else:
                candidates = order.trade_in_ids | order.trade_in_id
            eligible = candidates.filtered(lambda ti: ti._is_available_for_quotation(order))

            previously_applied = self.env['automobile.trade.in'].sudo().search([
                ('sale_order_id', '=', order.id),
                ('state', '=', 'applied'),
            ])
            removed = previously_applied - eligible
            if removed:
                removed.sudo().with_context(skip_state_lock=True).write({
                    'state': 'customer_accepted',
                    'sale_order_id': False,
                })

            header_updates = {}
            if set(order.trade_in_ids.ids) != set(eligible.ids):
                header_updates['trade_in_ids'] = [Command.set(eligible.ids)]
            expected_primary = eligible[:1].id if eligible else False
            if order.trade_in_id.id != expected_primary:
                header_updates['trade_in_id'] = expected_primary
            expected_has_ti = bool(eligible)
            if order.has_trade_in != expected_has_ti:
                header_updates['has_trade_in'] = expected_has_ti
            if header_updates:
                order.sudo().write(header_updates)

            stale_lines = order.order_line.filtered(
                lambda l: l.automobile_line_type == 'trade_in' and (
                    not eligible
                    or (l.trade_in_id and l.trade_in_id not in eligible)
                    or (not l.trade_in_id and len(eligible) > 1)
                )
            )
            if stale_lines:
                stale_lines.unlink()

            for idx, trade_in in enumerate(eligible):
                if trade_in.sale_order_id != order or trade_in.state != 'applied':
                    if trade_in.state == 'customer_accepted' or not trade_in.sale_order_id or trade_in.sale_order_id.state == 'cancel':
                        trade_in.sudo().with_context(skip_state_lock=True).write({
                            'sale_order_id': order.id,
                            'state': 'customer_accepted',
                        })
                if trade_in.state == 'customer_accepted':
                    trade_in.action_apply_to_sale_order()
                elif trade_in.state == 'applied' and trade_in.sale_order_id == order:
                    existing_ti_line = order.order_line.filtered(
                        lambda l, ti=trade_in: l.automobile_line_type == 'trade_in' and l.trade_in_id == ti
                    )[:1]
                    if not existing_ti_line and len(eligible) == 1:
                        existing_ti_line = order.order_line.filtered(
                            lambda l: l.automobile_line_type == 'trade_in' and not l.trade_in_id
                        )[:1]
                    ti_vals = {
                        'name': _('Trade-In Credit: %s (%s)', trade_in.vehicle_display, trade_in.registration_number or trade_in.vin_number or trade_in.name),
                        'price_unit': -abs(trade_in.assessed_value),
                        'trade_in_id': trade_in.id,
                    }
                    if existing_ti_line:
                        existing_ti_line.write(ti_vals)
                    else:
                        ti_product = company._get_automobile_service_product('trade_in')
                        if ti_product:
                            self.env['sale.order.line'].create({
                                'order_id': order.id,
                                'sequence': 900 + idx,
                                'product_id': ti_product.id,
                                'product_uom_qty': 1.0,
                                'automobile_line_type': 'trade_in',
                                **ti_vals,
                            })

    def _prepare_statutory_line_cmds(self, ex_showroom_price=None):
        """Build create/update commands for Road Tax, Insurance, and RTO Charges without mutating shared products."""
        self.ensure_one()
        company = self.company_id
        if ex_showroom_price is None:
            ex_showroom_price = (
                self.fleet_model_id.base_list_price
                if self.fleet_model_id and self.fleet_model_id.base_list_price > 0
                else (self.vehicle_product_id.lst_price if self.vehicle_product_id else 0.0)
            )
        vtype = (
            self.fleet_model_id.vehicle_type_model_id
            or self.parent_fleet_model_id.vehicle_type_model_id
        )
        road_tax_label = _('Road Tax')
        road_tax_price = None
        if vtype and vtype.road_tax_rate > 0 and ex_showroom_price > 0:
            road_tax_price = self.currency_id.round(ex_showroom_price * (vtype.road_tax_rate / 100.0))
            road_tax_label = _('Road Tax (%s%%)', f'{vtype.road_tax_rate:g}')

        ins_label = _('Vehicle Insurance')
        ins_price = None
        if self.insurance_line_id:
            years = int(self.customer_insurance_years or '1')
            ins_label = f'{self.insurance_line_id.name} ({years} Yr)'
            if self.insurance_amount > 0:
                ins_price = self.insurance_amount
            elif ex_showroom_price > 0:
                ins_price = self.currency_id.round(
                    ex_showroom_price * ((self.insurance_line_id.rate_pct or 0.0) / 100.0) * years
                )
            else:
                ins_price = 0.0

        rto_product = company._get_automobile_service_product('rto_charge')
        rto_price = company.automobile_rto_registration_fee

        statutory = [
            (20, 'road_tax', company._get_automobile_service_product('road_tax'), road_tax_label, road_tax_price),
            (30, 'insurance', company._get_automobile_service_product('insurance'), ins_label, ins_price),
            (40, 'rto_charge', rto_product, _('RTO Registration Charges'), rto_price),
        ]
        cmds = []
        for seq, ltype, product, label, computed_price in statutory:
            if not product:
                continue
            existing = self.order_line.filtered(lambda l, lt=ltype: l.automobile_line_type == lt)[:1]
            if existing:
                if computed_price is not None:
                    cmds.append(Command.update(existing.id, {
                        'product_id': product.id,
                        'name': label,
                        'price_unit': computed_price,
                    }))
            else:
                vals = {
                    'sequence': seq,
                    'product_id': product.id,
                    'name': label,
                    'product_uom_qty': 1.0,
                    'automobile_line_type': ltype,
                }
                if computed_price is not None:
                    vals['price_unit'] = computed_price
                cmds.append(Command.create(vals))
        return cmds

    def action_build_automobile_lines(self):
        """Populate Vehicle, Road Tax, Insurance, RTO Charges, Job Card Customisations, Global Discount line, and accepted Trade-Ins."""
        for order in self:
            if order.state in ('sale', 'cancel'):
                raise UserError(_('Cannot rebuild lines on a confirmed or cancelled Sales Order.'))
            if not order.vehicle_product_id:
                model = order.fleet_model_id or order.parent_fleet_model_id
                if model:
                    vehicle_product = model._get_default_vehicle_product()
                    if vehicle_product:
                        order.write({'vehicle_product_id': vehicle_product.id})
            lines_cmds = []

            ex_showroom_price = (
                order.fleet_model_id.base_list_price
                if order.fleet_model_id and order.fleet_model_id.base_list_price > 0
                else (order.vehicle_product_id.lst_price if order.vehicle_product_id else 0.0)
            )
            if order.vehicle_product_id and not order.order_line.filtered(lambda l: l.automobile_line_type == 'vehicle'):
                vehicle_vals = {
                    'sequence': 10,
                    'product_id': order.vehicle_product_id.id,
                    'name': _('%s (Ex-Showroom Price)', order.vehicle_product_id.display_name),
                    'product_uom_qty': 1.0,
                    'automobile_line_type': 'vehicle',
                }
                if order.fleet_model_id and order.fleet_model_id.base_list_price > 0:
                    vehicle_vals['price_unit'] = order.fleet_model_id.base_list_price
                lines_cmds.append(Command.create(vehicle_vals))

            lines_cmds.extend(order._prepare_statutory_line_cmds(ex_showroom_price=ex_showroom_price))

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

            order._sync_trade_in_lines()
            order._sync_test_drive_extra_charge_lines()
            order._apply_job_card_global_discount()
            order._sync_automobile_line_sections()
        return True

    def action_sync_from_job_card(self):
        """Sync updated header fields, vehicle/discount, customisations, and trade-ins from the linked Job Card."""
        for order in self:
            job_card = order.job_card_id
            if not job_card:
                continue
            if order.state in ('sale', 'cancel'):
                raise UserError(_('Cannot update a confirmed or cancelled Sales Order (%s) from Job Card.', order.name))

            header_vals = job_card._prepare_quotation_update_vals(order)
            if header_vals:
                order.write(header_vals)

            if not order.vehicle_product_id:
                model = order.fleet_model_id or order.parent_fleet_model_id
                if model:
                    vehicle_product = model._get_default_vehicle_product()
                    if vehicle_product:
                        order.write({'vehicle_product_id': vehicle_product.id})

            company = order.company_id
            lines_cmds = []

            # 1. Vehicle line (variant, without per-line discount)
            existing_vehicle_lines = order.order_line.filtered(lambda l: l.automobile_line_type == 'vehicle')
            ex_showroom_price = (
                order.fleet_model_id.base_list_price
                if order.fleet_model_id and order.fleet_model_id.base_list_price > 0
                else (order.vehicle_product_id.lst_price if order.vehicle_product_id else 0.0)
            )
            if order.vehicle_product_id:
                if existing_vehicle_lines:
                    vline = existing_vehicle_lines[:1]
                    v_vals = {'discount': 0.0}
                    if vline.product_id != order.vehicle_product_id:
                        v_vals.update({
                            'product_id': order.vehicle_product_id.id,
                            'name': _('%s (Ex-Showroom Price)', order.vehicle_product_id.display_name),
                            'price_unit': ex_showroom_price,
                        })
                    elif ex_showroom_price > 0 and vline.price_unit != ex_showroom_price:
                        v_vals['price_unit'] = ex_showroom_price
                    lines_cmds.append(Command.update(vline.id, v_vals))
                else:
                    lines_cmds.append(Command.create({
                        'sequence': 10,
                        'product_id': order.vehicle_product_id.id,
                        'name': _('%s (Ex-Showroom Price)', order.vehicle_product_id.display_name),
                        'product_uom_qty': 1.0,
                        'price_unit': ex_showroom_price,
                        'automobile_line_type': 'vehicle',
                    }))
            elif existing_vehicle_lines:
                for vline in existing_vehicle_lines:
                    lines_cmds.append(Command.delete(vline.id))

            # 2. Statutory lines (add or update Road Tax & Insurance from Vehicle Type / Job Card)
            lines_cmds.extend(order._prepare_statutory_line_cmds(ex_showroom_price=ex_showroom_price))

            # 3. Customisation / Accessory lines (create, update, or delete)
            existing_by_jc_line = {sol.job_card_line_id.id: sol for sol in order.order_line.filtered('job_card_line_id')}
            current_jc_line_ids = set(job_card.customisation_line_ids.ids)
            for idx, cline in enumerate(job_card.customisation_line_ids, start=1):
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
                if cline.id in existing_by_jc_line:
                    sol = existing_by_jc_line[cline.id]
                    if not cline.price_unit and sol.product_id != cline.product_id:
                        line_vals['price_unit'] = cline.product_id.lst_price
                    lines_cmds.append(Command.update(sol.id, line_vals))
                else:
                    lines_cmds.append(Command.create(line_vals))
            for jc_line_id, sol in existing_by_jc_line.items():
                if jc_line_id not in current_jc_line_ids:
                    lines_cmds.append(Command.delete(sol.id))

            if lines_cmds:
                order.with_context(skip_discount_lock=True, skip_line_approval_reset=True).write({'order_line': lines_cmds})

            # 4. Trade-In lines (all customer-accepted trade-ins from Job Card)
            order.with_context(skip_line_approval_reset=True)._sync_trade_in_lines()

            # 4b. Test Drive Extra KM Charge lines chosen for Quotation settlement
            order.with_context(skip_line_approval_reset=True)._sync_test_drive_extra_charge_lines()

            # 5. Global Discount line via sale.order.discount.action_apply_discount()
            order.with_context(skip_line_approval_reset=True)._apply_job_card_global_discount()
            order.with_context(skip_line_approval_reset=True)._sync_automobile_line_sections()

            # 6. Reset prior approval if quotation was already approved or pending when modified from Job Card
            if order.manager_approval_state in ('pending', 'approved') or order.customer_approval_state == 'accepted':
                order._trigger_order_change_reapproval(
                    reason=_('Quotation synced with updated Job Card %s.', job_card.name),
                )
        return True

    def _confirmation_error_message(self):
        """Internal helper to confirmation error message."""
        msg = super()._confirmation_error_message()
        if msg:
            return msg
        if self.is_automobile_order:
            if self.validity_date and self.validity_date < fields.Date.context_today(self):
                return _(
                    'Quotation %s expired on %s and cannot be confirmed. Please create a new quotation.',
                    self.name,
                    fields.Date.to_string(self.validity_date),
                )
            if self.manager_approval_state != 'approved':
                return _('Sales Manager approval is required before confirming Quotation %s.', self.name)
            if self.customer_approval_state != 'accepted':
                return _('Customer acceptance is required before confirming Quotation %s.', self.name)
            if self.has_trade_in:
                trade_ins = self.trade_in_ids | self.trade_in_id
                if not trade_ins or any(ti.state not in ('customer_accepted', 'applied') for ti in trade_ins):
                    return _('Trade-In must be accepted by the customer (or removed) before confirming the Sales Order.')
        return False

    def action_confirm(self):
        """Allow Odoo confirmation to stamp date_order while preserving manager-approval lock on manual edits."""
        return super(SaleOrder, self.with_context(skip_manager_approval_lock=True)).action_confirm()

    def _sync_test_drive_extra_charge_lines(self):
        """Sync Test Drive Extra KM Charge lines marked for Quotation settlement onto this draft/sent Quotation."""
        for order in self:
            if order.state in ('sale', 'cancel'):
                continue
            candidate_tds = self.env['automobile.test.drive']
            if order.job_card_id:
                candidate_tds |= order.job_card_id.test_drive_ids
            if order.opportunity_id:
                candidate_tds |= order.opportunity_id.test_drive_ids
            candidate_tds |= order.order_line.mapped('test_drive_id')

            eligible_tds = candidate_tds.filtered(
                lambda td: td.state == 'done'
                and td.conversion_status == 'converted'
                and td.km_limit_exceeded
                and td.extra_charge_amount > 0
                and td.extra_charge_payment_mode == 'quotation'
                and not (td.extra_charge_payment_id and td.extra_charge_payment_id.state not in ('draft', 'canceled', 'rejected'))
                and (
                    not td.extra_charge_sale_order_id
                    or td.extra_charge_sale_order_id == order
                    or td.extra_charge_sale_order_id.state == 'cancel'
                )
            )

            existing_by_td = {
                sol.test_drive_id.id: sol
                for sol in order.order_line.filtered(
                    lambda l: not l.display_type and l.automobile_line_type == 'test_drive_extra_km' and l.test_drive_id
                )
            }
            eligible_ids = set(eligible_tds.ids)
            cmds = []
            for td_id, sol in existing_by_td.items():
                if td_id not in eligible_ids:
                    cmds.append(Command.delete(sol.id))

            product = order.company_id._get_automobile_service_product('test_drive_extra_km') if eligible_tds else False
            if product:
                for td in eligible_tds:
                    label = _(
                        'Test Drive Extra KM Charge (%s — %s km extra)',
                        td.name,
                        f'{td.extra_km:g}',
                    )
                    line_vals = {
                        'sequence': 45,
                        'product_id': product.id,
                        'name': label,
                        'product_uom_qty': td.extra_km,
                        'price_unit': td.extra_charge_per_km,
                        'automobile_line_type': 'test_drive_extra_km',
                        'test_drive_id': td.id,
                    }
                    if td.id in existing_by_td:
                        cmds.append(Command.update(existing_by_td[td.id].id, line_vals))
                    else:
                        cmds.append(Command.create(line_vals))

            if cmds:
                order.with_context(skip_discount_lock=True).write({'order_line': cmds})

            updated_by_td = {
                sol.test_drive_id.id: sol
                for sol in order.order_line.filtered(
                    lambda l: not l.display_type and l.automobile_line_type == 'test_drive_extra_km' and l.test_drive_id
                )
            }
            for td in eligible_tds:
                sol = updated_by_td.get(td.id)
                if sol and (td.extra_charge_sale_order_id != order or td.extra_charge_sale_line_id != sol):
                    td.with_context(skip_state_lock=True).sudo().write({
                        'extra_charge_sale_order_id': order.id,
                        'extra_charge_sale_line_id': sol.id,
                    })

    def _upsert_automobile_charge_line(self, line_type, product_key, label, price_unit, sequence=40):
        """Create or update a statutory/RTO/Fancy/HSRP charge line on the Sales Order (including confirmed SO)."""
        self.ensure_one()
        if self.state == 'cancel' or price_unit <= 0:
            return self.env['sale.order.line']
        product = self.company_id._get_automobile_service_product(product_key)
        if not product:
            return self.env['sale.order.line']
        was_locked = bool(self.locked)
        if was_locked:
            self.sudo().write({'locked': False})
        try:
            line = self.order_line.filtered(
                lambda l: not l.display_type and l.automobile_line_type == line_type
            )[:1]
            if line:
                if line.qty_invoiced == 0:
                    line.sudo().with_context(skip_discount_lock=True).write({
                        'name': label,
                        'price_unit': price_unit,
                    })
                return line
            return self.env['sale.order.line'].sudo().with_context(skip_discount_lock=True).create({
                'order_id': self.id,
                'sequence': sequence,
                'product_id': product.id,
                'name': label,
                'product_uom_qty': 1.0,
                'price_unit': price_unit,
                'automobile_line_type': line_type,
            })
        finally:
            if was_locked:
                self.sudo().write({'locked': True})

    def _prepare_rto_vals(self, vehicle=False):
        """Prepare dictionary values for rto vals."""
        self.ensure_one()
        vehicle = vehicle or self.fleet_vehicle_id
        road_tax_line = self.sudo().order_line.filtered(
            lambda l: not l.display_type and l.automobile_line_type == 'road_tax'
        )[:1]
        rto_charge_line = self.sudo().order_line.filtered(
            lambda l: not l.display_type and l.automobile_line_type == 'rto_charge'
        )[:1]
        default_rto_fee = (
            rto_charge_line.price_subtotal
            if rto_charge_line
            else (self.company_id.automobile_rto_registration_fee or 0.0)
        )
        vals = {
            'sale_order_id': self.id,
            'company_id': self.company_id.id,
            'fleet_vehicle_id': vehicle.id if vehicle else False,
            'rto_user_id': self.rto_user_id.id if self.rto_user_id else False,
            'road_tax_amount': road_tax_line.price_subtotal if road_tax_line else 0.0,
            'rto_fee_paid': default_rto_fee,
        }
        is_fancy = self.is_fancy_number or (self.job_card_id.is_fancy_number if self.job_card_id else False)
        if is_fancy:
            vals.update({
                'is_fancy_number': True,
                'fancy_requested_no': self.fancy_requested_no or (
                    self.job_card_id.fancy_requested_no if self.job_card_id else False
                ),
                'fancy_number_fee': self.fancy_number_fee or (
                    self.job_card_id.fancy_number_fee if self.job_card_id else 0.0
                ),
            })
        return vals

    def _ensure_post_confirmation_records(self, picking=None):
        """Ensure PDI Checklist and Delivery cross-links exist once a Fleet Vehicle is allotted.

        Insurance Policy, RTO Registration, and Customisation Repair Order are only created
        after PDI is marked PASSED, taking the Fleet Vehicle from the passed PDI.
        """
        Pdi = self.env['automobile.pdi'].sudo()
        for order in self:
            if not order.is_automobile_order or order.state != 'sale':
                continue
            vehicle = order.fleet_vehicle_id
            if not vehicle:
                # Wait until Inventory Manager allots a Showroom Stock vehicle
                continue
            out_pickings = order.picking_ids.filtered(
                lambda p: p.picking_type_code == 'outgoing' and p.state != 'cancel'
            )
            out_picking = picking or out_pickings[:1]

            created_items = []

            # 1. PDI Checklist (always initialized first after vehicle allotment)
            pdi = order.pdi_id
            if not pdi:
                default_insp = Pdi._resolve_default_inspector()
                pdi = Pdi.create({
                    'sale_order_id': order.id,
                    'picking_id': out_picking.id if out_picking else False,
                    'company_id': order.company_id.id,
                    'fleet_vehicle_id': vehicle.id,
                    'inspector_id': default_insp.id,
                })
                order.sudo().write({'pdi_id': pdi.id})
                created_items.append(_('PDI Checklist (%s)', pdi.name))
            elif pdi.state not in ('failed', 'passed'):
                updates = {}
                if out_picking and pdi.picking_id != out_picking:
                    updates['picking_id'] = out_picking.id
                if vehicle and pdi.fleet_vehicle_id != vehicle:
                    updates['fleet_vehicle_id'] = vehicle.id
                if updates:
                    pdi.with_context(skip_state_lock=True).write(updates)

            # 2. Cross-link Delivery Order(s) to the allotted Fleet Vehicle & PDI
            open_out_pickings = (out_pickings | (out_picking if out_picking else self.env['stock.picking'])).filtered(
                lambda p: p.state not in ('done', 'cancel')
            )
            for pk in open_out_pickings:
                if pk.fleet_vehicle_id != vehicle:
                    pk.sudo().write({'fleet_vehicle_id': vehicle.id})
            if out_picking and created_items:
                created_items.append(_('Delivery Order (%s)', out_picking.name))

            if created_items:
                order.sudo().message_post(body=_(
                    'Post-allotment records initialized for Fleet Vehicle %s (Chassis/VIN: %s): %s. '
                    'Pass the PDI Checklist to automatically create Insurance Policy, RTO Registration, and Customisation Repair (if applicable).',
                    vehicle.display_name,
                    vehicle.vin_sn or '-',
                    ', '.join(created_items),
                ))

            # 3. Only create Insurance, RTO & Customisation once PDI is Passed
            if pdi and pdi.state == 'passed':
                order.sudo()._ensure_post_pdi_passed_records(
                    pdi=pdi,
                    vehicle=pdi.fleet_vehicle_id or vehicle,
                    picking=out_picking,
                )
        return True

    def _ensure_post_pdi_passed_records(self, pdi=None, vehicle=None, picking=None):
        """Create/sync Insurance Policy, RTO Registration, and Customisation Repair using the passed PDI's Fleet Vehicle."""
        Rto = self.env['automobile.rto.registration'].sudo()
        for order in self:
            if not order.is_automobile_order or order.state != 'sale':
                continue
            passed_pdi = pdi or order.pdi_id
            if not passed_pdi or passed_pdi.state != 'passed':
                continue
            passed_vehicle = passed_pdi.fleet_vehicle_id or vehicle or order.fleet_vehicle_id
            if not passed_vehicle:
                continue

            # Ensure Sales Order, Delivery Order(s), and Fleet Vehicle all reference the passed PDI's vehicle
            if order.fleet_vehicle_id != passed_vehicle:
                order.sudo().write({'fleet_vehicle_id': passed_vehicle.id})
            order.sudo()._assign_or_create_fleet_unit()

            out_pickings = order.picking_ids.filtered(
                lambda p: p.picking_type_code == 'outgoing' and p.state != 'cancel'
            )
            out_picking = picking or passed_pdi.picking_id or out_pickings[:1]
            for pk in (out_pickings | (out_picking if out_picking else self.env['stock.picking'])).filtered(
                lambda p: p.state not in ('done', 'cancel')
            ):
                if pk.fleet_vehicle_id != passed_vehicle:
                    pk.sudo().write({'fleet_vehicle_id': passed_vehicle.id})

            created_items = []

            # 1. Insurance Policy (created from passed PDI's Fleet Vehicle)
            had_policy = bool(order.insurance_policy_id and order.insurance_policy_id.state != 'cancelled')
            if order.insurance_line_id:
                order.sudo()._ensure_insurance_policy_request(vehicle=passed_vehicle)
                if order.insurance_policy_id and order.insurance_policy_id.fleet_vehicle_id != passed_vehicle:
                    order.insurance_policy_id.sudo().write({'fleet_vehicle_id': passed_vehicle.id})
                if not had_policy and order.insurance_policy_id:
                    created_items.append(_('Insurance Policy (%s)', order.insurance_policy_id.name))

            # 2. RTO Registration (created from passed PDI's Fleet Vehicle)
            rto = order.rto_id
            if not rto or rto.state == 'cancelled':
                existing_active_rto = Rto.search([
                    ('sale_order_id', '=', order.id),
                    ('state', '!=', 'cancelled'),
                ], limit=1)
                if existing_active_rto:
                    rto = existing_active_rto
                    if rto.fleet_vehicle_id != passed_vehicle:
                        rto.with_context(skip_state_lock=True).write({'fleet_vehicle_id': passed_vehicle.id})
                        rto._sync_fleet_vehicle_rto()
                else:
                    rto = Rto.create(order._prepare_rto_vals(vehicle=passed_vehicle))
                    created_items.append(_('RTO Registration (%s)', rto.name))
                order.sudo().write({'rto_id': rto.id})
                rto.sudo()._notify_assigned_rto_member()
            elif rto.fleet_vehicle_id != passed_vehicle:
                rto.with_context(skip_state_lock=True).write({'fleet_vehicle_id': passed_vehicle.id})
                rto._sync_fleet_vehicle_rto()

            # 3. Vehicle Customisation Repair Order (created from passed PDI's Fleet Vehicle)
            had_custom_repair = bool(
                order.customisation_repair_id
                and order.customisation_repair_id.state != 'cancel'
                and order.customisation_repair_id.fleet_vehicle_id == passed_vehicle
            )
            custom_repair = order.sudo()._ensure_customisation_repair_order(
                vehicle=passed_vehicle,
                picking=out_picking,
                allotment=order.allotment_id,
                force_new_for_replacement=True,
            )
            if not had_custom_repair and custom_repair:
                created_items.append(_('Customisation Repair (%s)', custom_repair.name))

            # 4. Sync links back to the active Vehicle Allotment so all smart buttons stay up-to-date
            active_allotment = order.allotment_id or order.allotment_ids.filtered(lambda a: a.state == 'allotted')[:1]
            if active_allotment:
                allot_updates = {
                    'pdi_id': passed_pdi.id,
                    'insurance_policy_id': order.insurance_policy_id.id if order.insurance_policy_id else False,
                    'rto_id': order.rto_id.id if order.rto_id else False,
                    'customisation_repair_id': order.customisation_repair_id.id if order.customisation_repair_id else False,
                }
                if out_picking and active_allotment.picking_id != out_picking:
                    allot_updates['picking_id'] = out_picking.id
                if active_allotment.fleet_vehicle_id != passed_vehicle:
                    allot_updates['fleet_vehicle_id'] = passed_vehicle.id
                active_allotment.sudo().write(allot_updates)

            if created_items:
                msg = _(
                    'PDI %s PASSED for Fleet Vehicle %s (Chassis/VIN: %s). Created: %s.',
                    passed_pdi.name,
                    passed_vehicle.display_name,
                    passed_vehicle.vin_sn or '-',
                    ', '.join(created_items),
                )
                order.sudo().message_post(body=msg)
                passed_pdi.sudo().message_post(body=msg)
                if active_allotment:
                    active_allotment.sudo().message_post(body=msg)
        return True

    def _ensure_pdi_and_rto_records(self, picking=None):
        return self._ensure_post_confirmation_records(picking=picking)

    def _ensure_insurance_policy_request(self, vehicle=False):
        """Ensure insurance policy request exists and is synchronized."""
        Policy = self.env['automobile.insurance.policy'].sudo()
        for order in self:
            if not order.is_automobile_order or order.state != 'sale' or not order.insurance_line_id:
                continue
            target_vehicle = vehicle or order.fleet_vehicle_id or order.sudo()._assign_or_create_fleet_unit()
            active_policy = order.insurance_policy_ids.filtered(lambda p: p.state != 'cancelled')[:1]
            if active_policy:
                if order.insurance_policy_id != active_policy:
                    order.sudo().write({'insurance_policy_id': active_policy.id})
                if target_vehicle and active_policy.fleet_vehicle_id != target_vehicle:
                    active_policy.sudo().write({'fleet_vehicle_id': target_vehicle.id})
                continue
            vehicle_line = order.order_line.filtered(lambda l: l.automobile_line_type == 'vehicle' or l.product_id.is_vehicle)[:1]
            ex_showroom_price = (
                order.fleet_model_id.base_list_price
                if order.fleet_model_id and order.fleet_model_id.base_list_price > 0
                else (vehicle_line.price_unit if vehicle_line else 0.0)
            )
            ins_line = order.order_line.filtered(lambda l: l.automobile_line_type == 'insurance')[:1]
            customer_amount = order.insurance_amount or (ins_line.price_unit if ins_line else 0.0)
            policy = Policy.create({
                'company_id': order.company_id.id,
                'sale_order_id': order.id,
                'partner_id': order.partner_id.id,
                'user_id': (order.user_id or (order.job_card_id.user_id if order.job_card_id else False) or self.env.user).id,
                'fleet_vehicle_id': target_vehicle.id if target_vehicle else False,
                'ex_showroom_price': ex_showroom_price,
                'insurance_line_id': order.insurance_line_id.id,
                'duration_years': order.customer_insurance_years or '1',
                'customer_amount': customer_amount,
            })
            order.sudo().write({'insurance_policy_id': policy.id})
            policy.action_send_to_agent()
        return True

    def _ensure_allotted_delivery_order(self, vehicle):
        """Create (if missing) the Delivery Order for an allotted vehicle and reserve its exact Chassis/Lot."""
        self.ensure_one()
        out_pickings = self.picking_ids.filtered(
            lambda p: p.picking_type_code == 'outgoing' and p.state != 'cancel'
        )
        if not out_pickings:
            self.order_line.with_context(allow_automobile_delivery_procurement=True).sudo()._action_launch_stock_rule()
            out_pickings = self.picking_ids.filtered(
                lambda p: p.picking_type_code == 'outgoing' and p.state != 'cancel'
            )
        out_picking = out_pickings[:1]
        if not out_picking:
            return self.env['stock.picking']
        if vehicle:
            for pk in out_pickings.filtered(lambda p: p.state not in ('done', 'cancel')):
                if pk.fleet_vehicle_id != vehicle:
                    pk.sudo().write({'fleet_vehicle_id': vehicle.id})
        if out_picking.state == 'draft':
            out_picking.sudo().action_confirm()
        if out_picking.state not in ('done', 'cancel'):
            out_picking.sudo().action_assign()
            target_lot = out_picking.sudo()._resolve_lot_for_fleet_vehicle(vehicle)
            if target_lot:
                veh_prod = (vehicle.product_id if vehicle else False) or self.vehicle_product_id
                veh_move = out_picking.move_ids.filtered(
                    lambda m: m.state not in ('done', 'cancel') and (
                        m.product_id == veh_prod or m.product_id.is_vehicle
                    )
                )[:1]
                if veh_move and target_lot.product_id == veh_move.product_id:
                    out_picking.sudo()._reserve_exact_lot_on_move(veh_move, target_lot)
        return out_picking

    def _ensure_customisation_repair_order(self, vehicle=False, picking=False, allotment=False, force_new_for_replacement=False):
        """Create and confirm a Repair Order with customisation accessory product lines when the order has customisations."""
        self.ensure_one()
        custom_lines = self._get_customisation_order_lines()
        if not custom_lines:
            return self.env['repair.order']
        vehicle = vehicle or self.fleet_vehicle_id
        product = (vehicle.product_id if vehicle else False) or self.vehicle_product_id
        if not product:
            return self.env['repair.order']

        existing = self.sudo().customisation_repair_id
        if existing and existing.state != 'cancel':
            if not force_new_for_replacement or (vehicle and existing.fleet_vehicle_id == vehicle):
                return existing
            if existing.state in ('draft', 'confirmed', 'under_repair'):
                existing.action_repair_cancel()

        out_picking = picking or self.picking_ids.filtered(
            lambda p: p.picking_type_code == 'outgoing' and p.state != 'cancel'
        )[:1]
        RepairOrder = self.env['repair.order'].sudo()
        lot = RepairOrder._resolve_repair_lot(
            product,
            fleet_vehicle=vehicle,
            picking=out_picking,
            company=self.company_id,
        )
        part_commands = []
        custom_summary_parts = []
        for line in custom_lines:
            part_commands.append(Command.create({
                'repair_line_type': 'add',
                'product_id': line.product_id.id,
                'product_uom_qty': line.product_uom_qty,
                'uom_id': line.product_uom_id.id or line.product_id.uom_id.id,
                'company_id': self.company_id.id,
            }))
            custom_summary_parts.append(f'{line.product_id.display_name} × {line.product_uom_qty:g}')

        service_mgr = RepairOrder._get_service_managers()[:1]
        repair = RepairOrder.with_company(self.company_id).with_context(skip_customisation_mail=True).create({
            'product_id': product.id,
            'lot_id': lot.id if lot else False,
            'fleet_vehicle_id': vehicle.id if vehicle else False,
            'company_id': self.company_id.id,
            'picking_id': out_picking.id if out_picking else False,
            'partner_id': self.partner_id.id if self.partner_id else False,
            'service_manager_id': service_mgr.id if service_mgr else False,
            'user_id': False,
            'is_automobile_customisation': True,
            'automobile_sale_order_id': self.id,
            'automobile_allotment_id': allotment.id if allotment else (self.allotment_id.id if self.allotment_id else False),
            'move_ids': part_commands,
            'internal_notes': _(
                'Install customer-selected vehicle customisations for Sales Order %s on vehicle %s (Chassis/VIN: %s): %s.',
                self.name,
                product.display_name,
                vehicle.vin_sn if vehicle and vehicle.vin_sn else '-',
                ', '.join(custom_summary_parts),
            ),
        })
        repair.action_validate()
        self.sudo().write({'customisation_repair_id': repair.id})
        repair.sudo()._send_service_manager_customisation_email()
        return repair

    def _sync_replacement_vehicle_records(self, vehicle, picking, source_pdi):
        """Link replacement Fleet Vehicle across Sales Order & Delivery and create a fresh follow-up PDI.

        Insurance Policy, RTO Registration, and Customisation Repair Order will be created
        automatically once this replacement vehicle's PDI is marked PASSED.
        """
        self.ensure_one()
        if vehicle and self.fleet_vehicle_id != vehicle:
            self.sudo().write({'fleet_vehicle_id': vehicle.id})
        open_out_pickings = self.picking_ids.filtered(
            lambda p: p.picking_type_code == 'outgoing' and p.state not in ('done', 'cancel')
        )
        if picking:
            open_out_pickings |= picking.filtered(lambda p: p.state not in ('done', 'cancel'))
        for pk in open_out_pickings:
            if vehicle and pk.fleet_vehicle_id != vehicle:
                pk.sudo().write({'fleet_vehicle_id': vehicle.id})

        # Sync any pre-existing non-cancelled downstream records if they already existed on the order
        if self.insurance_policy_id and self.insurance_policy_id.state != 'cancelled' and vehicle:
            if self.insurance_policy_id.fleet_vehicle_id != vehicle:
                self.insurance_policy_id.sudo().write({'fleet_vehicle_id': vehicle.id})
        if self.rto_id and self.rto_id.state != 'cancelled' and vehicle:
            if self.rto_id.fleet_vehicle_id != vehicle:
                self.rto_id.sudo().with_context(skip_state_lock=True).write({'fleet_vehicle_id': vehicle.id})
                self.rto_id.sudo()._sync_fleet_vehicle_rto()
        if (
            self.customisation_repair_id
            and self.customisation_repair_id.state in ('draft', 'confirmed', 'under_repair')
            and vehicle
            and self.customisation_repair_id.fleet_vehicle_id != vehicle
        ):
            self.customisation_repair_id.sudo().action_repair_cancel()
            self.sudo().write({'customisation_repair_id': False})

        if source_pdi and source_pdi.exists():
            source_pdi.sudo()._create_followup_pdi(
                reason='stock_replacement_reserved',
                source_label=_('Replacement Vehicle Allotted (%s)', vehicle.vin_sn or vehicle.display_name),
                picking=picking,
            )
        else:
            self.sudo()._ensure_post_confirmation_records(picking=picking)
        return True

    def _create_vehicle_allotment(self, allotment_type='initial', source_pdi=False):
        """Create a Vehicle Allotment record for the Inventory Manager."""
        self.ensure_one()
        Allotment = self.env['automobile.vehicle.allotment'].sudo()
        existing = self.allotment_ids.filtered(lambda a: a.state in ('pending', 'waiting_stock'))[:1]
        if existing:
            if self.allotment_id != existing:
                self.sudo().write({'allotment_id': existing.id})
            return existing
        allotment = Allotment.create({
            'sale_order_id': self.id,
            'company_id': self.company_id.id,
            'allotment_type': allotment_type,
            'source_pdi_id': source_pdi.id if source_pdi else False,
        })
        self.sudo().write({'allotment_id': allotment.id})
        return allotment

    def _action_confirm(self):
        """Confirm Sales Order: close Job Card and create Vehicle Allotment for Inventory Manager."""
        res = super()._action_confirm()
        for order in self:
            job_card = order.job_card_id
            if job_card and job_card.state not in ('done', 'cancelled'):
                job_card.sudo().with_context(skip_state_lock=True, skip_so_sync=True).write({'state': 'done'})
                job_card.sudo().message_post(
                    body=_('Job Card confirmed and marked as Done upon confirmation of Sales Order %s.', order.name)
                )
            if order.is_automobile_order:
                if order.fleet_vehicle_id:
                    # If a showroom vehicle was already explicitly linked, ensure delivery & post-confirmation records
                    out_picking = order.sudo()._ensure_allotted_delivery_order(order.fleet_vehicle_id)
                    order.sudo()._ensure_post_confirmation_records(picking=out_picking)
                else:
                    allotment = order.sudo()._create_vehicle_allotment(allotment_type='initial')
                    order.sudo().message_post(body=_(
                        'Vehicle Allotment %s created for Inventory Manager. Delivery, PDI, Insurance, and RTO will be generated once a Showroom Stock vehicle is allotted.',
                        allotment.name,
                    ))
        return res

    def _assign_or_create_fleet_unit(self):
        """Return the allotted Fleet Vehicle (strictly allotted by Inventory Manager; never auto-creates blank units)."""
        self.ensure_one()
        reserved_state = self.env.ref('automobile_sales.fleet_vehicle_state_reserved', raise_if_not_found=False)
        vehicle = self.fleet_vehicle_id
        if vehicle:
            updates = {}
            if vehicle.sale_order_id != self:
                updates['sale_order_id'] = self.id
            if self.partner_id and vehicle.customer_id != self.partner_id:
                updates['customer_id'] = self.partner_id.id
            if reserved_state and vehicle.vehicle_role == 'showroom_stock' and vehicle.state_id != reserved_state:
                updates['state_id'] = reserved_state.id
            if updates:
                vehicle.sudo().with_context(
                    skip_fleet_product_sync=True,
                    allow_fleet_stage_transition=True,
                ).write(updates)
        return vehicle

    def _sync_automobile_delivery_readiness(self):
        """Ensure Delivery Order is linked/assigned and send readiness notifications once PDI, Insurance, RTO, Plate, and Full Payment are all complete."""
        for order in self:
            if not order.is_automobile_order or order.state != 'sale':
                continue
            if order.needs_order_change_approval or order._get_automobile_delivery_blockers():
                continue
            out_pickings = order.picking_ids.filtered(
                lambda p: p.picking_type_code == 'outgoing' and p.state != 'cancel'
            )
            if not out_pickings:
                order.order_line.with_context(allow_automobile_delivery_procurement=True).sudo()._action_launch_stock_rule()
                out_pickings = order.picking_ids.filtered(
                    lambda p: p.picking_type_code == 'outgoing' and p.state != 'cancel'
                )
            for picking in out_pickings:
                updates = {}
                if order.pdi_id and not picking.automobile_pdi_id:
                    updates['automobile_pdi_id'] = order.pdi_id.id
                if order.rto_id and not picking.automobile_rto_id:
                    updates['automobile_rto_id'] = order.rto_id.id
                if updates:
                    picking.sudo().write(updates)
                if picking.state in ('draft', 'confirmed', 'waiting', 'partially_available'):
                    if picking.state == 'draft':
                        picking.sudo().action_confirm()
                    picking.sudo().action_assign()
                    target_lot = picking.sudo()._resolve_lot_for_fleet_vehicle(order.fleet_vehicle_id) if order.fleet_vehicle_id else False
                    if target_lot:
                        veh_prod = order.fleet_vehicle_id.product_id or order.vehicle_product_id
                        veh_move = picking.move_ids.filtered(
                            lambda m: m.product_id == veh_prod and m.state not in ('done', 'cancel')
                        )[:1]
                        if veh_move and target_lot.product_id == veh_move.product_id:
                            picking.sudo()._reserve_exact_lot_on_move(veh_move, target_lot)
            if out_pickings and order.pdi_id and not order.pdi_id.picking_id:
                order.pdi_id.sudo().with_context(skip_state_lock=True).write({'picking_id': out_pickings[:1].id})
            order.invalidate_recordset(['is_customer_invoice_paid'])
            if not order.is_customer_invoice_paid or not order.rto_id or order.rto_id.plate_state != 'affixed':
                continue
            order.sudo()._check_and_send_delivery_ready_email()
            primary_picking = out_pickings[:1]
            if primary_picking and not order.delivery_call_activity_scheduled:
                salesperson = (
                    order.user_id
                    or (order.job_card_id.user_id if order.job_card_id else False)
                    or self.env.user
                )
                contact_info = ' / '.join(
                    part for part in (order.partner_id.phone, order.partner_id.email) if part
                ) or '-'
                primary_picking.sudo().activity_schedule(
                    act_type_xmlid='mail.mail_activity_data_call',
                    date_deadline=fields.Date.context_today(order),
                    summary=_(
                        'Call %s: Vehicle Ready for Delivery (%s)',
                        order.partner_id.display_name or '-',
                        order.name,
                    ),
                    note=Markup(
                        '<p>%s</p>'
                        '<p>%s <strong>%s</strong> (%s) %s</p>'
                    ) % (
                        _('Vehicle PDI, Insurance, RTO Registration, Road Tax, Number Plate fitment, and Full Customer Payment are complete.'),
                        _('Contact customer'),
                        order.partner_id.display_name or '-',
                        contact_info,
                        _('to coordinate handover and share remaining delivery details.'),
                    ),
                    user_id=salesperson.id,
                )
                order.sudo().write({'delivery_call_activity_scheduled': True})
        return True

    def _check_and_send_delivery_ready_email(self):
        """Validate constraints on and send delivery ready email."""
        template = self.env.ref('automobile_sales.mail_template_delivery_ready', raise_if_not_found=False)
        for order in self:
            if order.delivery_ready_email_sent:
                continue
            if (
                not order.needs_order_change_approval
                and not order._get_automobile_delivery_blockers()
                and order.is_customer_invoice_paid
                and order.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing' and p.state != 'cancel')
            ):
                if template and order.partner_id.email:
                    extra = {}
                    if (
                        order.insurance_policy_id
                        and order.insurance_policy_id.state == 'issued'
                        and order.insurance_policy_id.policy_attachment_ids
                    ):
                        extra['attachment_ids'] = [
                            Command.link(att_id) for att_id in order.insurance_policy_id.policy_attachment_ids.ids
                        ]
                    order.company_id._send_automobile_mail(
                        template,
                        order.id,
                        recipient_partner=order.partner_id,
                        sender_user=order.user_id or self.env.user,
                        force_send=False,
                        extra_email_values=extra or None,
                    )
                order.delivery_ready_email_sent = True
                order.message_post(body=_(
                    'PDI, Insurance, RTO Registration, HSRP License Plate, Road Tax, and Full Customer Payment are complete. Customer delivery readiness email sent.'
                ))

    def action_view_job_card(self):
        """Open window action for job card."""
        self.ensure_one()
        return {
            'name': _('Job Card'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.job.card',
            'res_id': self.job_card_id.id,
            'view_mode': 'form',
        }

    def action_open_allotment(self):
        """Open window action for vehicle allotment."""
        self.ensure_one()
        if len(self.allotment_ids) > 1 and not self.env.context.get('open_active_allotment_form'):
            return {
                'name': _('Vehicle Allotments'),
                'type': 'ir.actions.act_window',
                'res_model': 'automobile.vehicle.allotment',
                'view_mode': 'list,form',
                'domain': [('sale_order_id', '=', self.id)],
            }
        return {
            'name': _('Vehicle Allotment'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.vehicle.allotment',
            'res_id': self.allotment_id.id,
            'view_mode': 'form',
        }

    def action_open_pdi(self):
        """Open window action for pdi."""
        self.ensure_one()
        if len(self.pdi_ids) > 1 and not self.env.context.get('open_active_pdi_form'):
            return {
                'name': _('PDI Inspections'),
                'type': 'ir.actions.act_window',
                'res_model': 'automobile.pdi',
                'view_mode': 'list,form',
                'domain': [('sale_order_id', '=', self.id)],
            }
        return {
            'name': _('PDI Checklist'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.pdi',
            'res_id': self.pdi_id.id,
            'view_mode': 'form',
        }

    def action_open_rto(self):
        """Open window action for rto."""
        self.ensure_one()
        return {
            'name': _('RTO Registration'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.rto.registration',
            'res_id': self.rto_id.id,
            'view_mode': 'form',
        }

    def action_open_insurance_policy(self):
        """Open window action for insurance policy."""
        self.ensure_one()
        if len(self.insurance_policy_ids) > 1 and not self.env.context.get('open_active_policy_form'):
            return {
                'name': _('Insurance Policies'),
                'type': 'ir.actions.act_window',
                'res_model': 'automobile.insurance.policy',
                'view_mode': 'list,form',
                'domain': [('sale_order_id', '=', self.id)],
            }
        return {
            'name': _('Insurance Policy'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.insurance.policy',
            'res_id': self.insurance_policy_id.id,
            'view_mode': 'form',
        }

    def action_open_customisation_repair(self):
        """Open window action for the vehicle customisation repair order."""
        self.ensure_one()
        if not self.customisation_repair_id:
            return False
        return {
            'name': _('Customisation Repair Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'repair.order',
            'res_id': self.customisation_repair_id.id,
            'view_mode': 'form',
        }

    def action_view_fleet_vehicle(self):
        """Open window action for fleet vehicle."""
        self.ensure_one()
        return {
            'name': _('Allocated Fleet Vehicle'),
            'type': 'ir.actions.act_window',
            'res_model': 'fleet.vehicle',
            'res_id': self.fleet_vehicle_id.id,
            'view_mode': 'form',
        }
