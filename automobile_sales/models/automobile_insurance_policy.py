# -*- coding: utf-8 -*-

import uuid

from markupsafe import Markup

from odoo import Command, api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError

from .automobile_insurance import INSURANCE_DURATION_SELECTION


class AutomobileInsurancePolicy(models.Model):
    """Vehicle Insurance Policy model."""

    _name = 'automobile.insurance.policy'
    _description = 'Vehicle Insurance Policy'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(
        string='Policy Reference',
        required=True,
        copy=False,
        readonly=True,
        default=lambda self: _('New'),
        tracking=True,
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        copy=True,
        default=lambda self: self.env.company,
        index=True,
        tracking=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='company_id.currency_id',
        store=True,
        readonly=True,
    )
    available_sale_order_ids = fields.Many2many(
        'sale.order',
        string='Available Customer Sales Orders',
        compute='_compute_available_sale_order_ids',
        compute_sudo=True,
    )
    sale_order_id = fields.Many2one(
        'sale.order',
        string='Sales Order',
        required=False,
        copy=False,
        ondelete='cascade',
        domain="[('id', 'in', available_sale_order_ids)]",
        index=True,
        tracking=True,
        help='Optional dealership Sales Order associated with this insurance policy.',
    )
    job_card_id = fields.Many2one(
        'automobile.job.card',
        related='sale_order_id.job_card_id',
        string='Job Card',
        store=True,
        readonly=True,
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        required=True,
        copy=True,
        index=True,
        tracking=True,
    )
    customer_phone = fields.Char(related='partner_id.phone', string='Customer Phone')
    customer_email = fields.Char(related='partner_id.email', string='Customer Email')
    user_id = fields.Many2one(
        'res.users',
        string='Salesperson',
        copy=True,
        default=lambda self: self.env.user,
        tracking=True,
    )
    available_parent_model_ids = fields.Many2many(
        'fleet.vehicle.model',
        string='Available Customer Vehicle Models',
        compute='_compute_available_customer_vehicles',
        compute_sudo=True,
    )
    available_fleet_model_ids = fields.Many2many(
        'fleet.vehicle.model',
        string='Available Customer Vehicle Variants',
        compute='_compute_available_customer_vehicles',
        compute_sudo=True,
    )
    parent_fleet_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Vehicle Model',
        compute='_compute_vehicle_models',
        store=True,
        readonly=False,
        copy=False,
        domain="[('id', 'in', available_parent_model_ids)]",
        tracking=True,
        help='Vehicle model auto-filled from the selected Fleet Vehicle or Sales Order.',
    )
    fleet_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Vehicle Variant',
        compute='_compute_vehicle_models',
        store=True,
        readonly=False,
        copy=False,
        domain="[('id', 'in', available_fleet_model_ids)]",
        tracking=True,
        help='Vehicle variant auto-filled from the selected Fleet Vehicle or Sales Order.',
    )
    available_fleet_vehicle_ids = fields.Many2many(
        'fleet.vehicle',
        string='Available Customer Vehicles',
        compute='_compute_available_customer_vehicles',
        compute_sudo=True,
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Fleet Vehicle (VIN)',
        required=False,
        copy=False,
        domain="[('id', 'in', available_fleet_vehicle_ids)]",
        tracking=True,
        help='Customer purchased or order-allocated fleet vehicle covered by this policy.',
    )
    vin_sn = fields.Char(related='fleet_vehicle_id.vin_sn', string='VIN / Chassis No.')
    license_plate = fields.Char(related='fleet_vehicle_id.license_plate', string='License Plate')
    vehicle_product_id = fields.Many2one(
        'product.product',
        string='Vehicle Variant',
        compute='_compute_vehicle_product_id',
        store=True,
        readonly=True,
    )
    vehicle_type_model_id = fields.Many2one(
        'fleet.vehicle.type',
        string='Vehicle Type',
        compute='_compute_vehicle_type_model_id',
        store=True,
    )
    ex_showroom_price = fields.Monetary(
        string='Ex-Showroom Price',
        currency_field='currency_id',
        copy=False,
        tracking=True,
        help='Vehicle Ex-Showroom Price used to compute Customer Premium (Ex-Showroom × Rate % × Years).',
    )

    insurance_line_id = fields.Many2one(
        'automobile.vehicle.insurance.line',
        string='Selected Insurance Plan',
        required=False,
        copy=True,
        domain="[('insurance_company_id', '=?', insurance_company_id)]",
        tracking=True,
        help="Plan selected from the insurer's catalog; determines Coverage Type, Insurance Rate (%), and Partnership Rate (%).",
    )
    insurance_id = fields.Many2one(
        'automobile.vehicle.insurance',
        related='insurance_line_id.insurance_id',
        string='Insurance Partner',
        store=True,
        readonly=True,
    )
    insurance_company_id = fields.Many2one(
        'res.partner',
        string='Insurance Company',
        domain="[('is_insurance_company', '=', True)]",
        compute='_compute_insurance_company_and_agent',
        precompute=True,
        store=True,
        readonly=False,
        copy=True,
        tracking=True,
        help='Insurance company providing the policy (filtered by Is Insurance Company).',
    )
    agent_id = fields.Many2one(
        'res.partner',
        string='Insurance Agent',
        domain="[('parent_id', '=?', insurance_company_id)]",
        compute='_compute_insurance_company_and_agent',
        precompute=True,
        store=True,
        readonly=False,
        copy=True,
        tracking=True,
        help='Agent contact associated with the chosen insurance company.',
    )
    coverage_type_id = fields.Many2one(
        'automobile.insurance.coverage.type',
        related='insurance_line_id.coverage_type_id',
        string='Coverage Type',
        store=True,
        readonly=True,
    )
    insurance_type = fields.Selection(
        related='insurance_line_id.insurance_type',
        string='Coverage Type (Legacy)',
        store=True,
        readonly=True,
        help='Legacy selection key synchronized with Coverage Type.',
    )
    rate_pct = fields.Float(
        related='insurance_line_id.rate_pct',
        string='Insurance Rate (%)',
        store=True,
        readonly=True,
    )
    partnership_rate = fields.Float(
        related='insurance_line_id.partnership_rate',
        string='Partnership Rate (%)',
        store=True,
        readonly=True,
    )
    duration_years = fields.Selection(
        selection=INSURANCE_DURATION_SELECTION,
        string='Insurance Duration (Years)',
        required=False,
        copy=True,
        default='1',
        tracking=True,
        help="Policy coverage period in years; must meet or exceed the selected plan's minimum tenure.",
    )
    customer_amount = fields.Monetary(
        string='Customer Premium',
        currency_field='currency_id',
        copy=False,
        tracking=True,
        help='Total insurance amount charged to the customer for the selected duration.',
    )
    commission_amount = fields.Monetary(
        string='Dealership Commission',
        currency_field='currency_id',
        compute='_compute_financial_amounts',
        store=True,
        help='Commission retained by the dealership (Customer Premium × Partnership Rate %).',
    )
    payable_amount = fields.Monetary(
        string='Net Payable to Insurer',
        currency_field='currency_id',
        compute='_compute_financial_amounts',
        store=True,
        help='Net amount payable to the Insurance Company (Customer Premium − Dealership Commission), used to generate the Insurer Vendor Bill.',
    )

    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('requested', 'Requested'),
            ('accepted', 'Accepted'),
            ('rejected', 'Rejected'),
            ('issued', 'Issued'),
            ('cancelled', 'Cancelled'),
        ],
        string='Status',
        default='draft',
        required=True,
        copy=False,
        tracking=True,
    )
    attempt_number = fields.Integer(
        string='Attempt #',
        default=1,
        readonly=True,
        copy=False,
        tracking=True,
        help='Sequential request counter incremented each time a rejected policy is re-requested.',
    )
    previous_policy_id = fields.Many2one(
        'automobile.insurance.policy',
        string='Previous Attempt',
        readonly=True,
        copy=False,
    )
    reapplied_policy_ids = fields.One2many(
        'automobile.insurance.policy',
        'previous_policy_id',
        string='Follow-Up Requests',
        copy=False,
    )
    has_reapplied_policy = fields.Boolean(
        string='Has Follow-Up Request',
        compute='_compute_has_reapplied_policy',
    )
    previous_attempt_count = fields.Integer(
        string='Previous Attempts',
        compute='_compute_previous_attempt_count',
    )
    changes_taken = fields.Text(
        string='Customer Call Notes & Changes Taken',
        copy=False,
        tracking=True,
        help='Record customer discussion, updated KYC/vehicle details, or plan changes agreed after a prior rejection.',
    )

    access_token = fields.Char(string='Agent Portal Token', copy=False, readonly=True)
    request_sent_date = fields.Datetime(string='Request Sent On', readonly=True, copy=False, tracking=True)
    agent_response_date = fields.Datetime(string='Agent Response On', readonly=True, copy=False, tracking=True)
    rejection_reason = fields.Text(string='Agent Rejection Reason', readonly=True, copy=False, tracking=True)

    policy_number = fields.Char(
        string='Policy Number',
        copy=False,
        tracking=True,
        help='Official policy number issued by the insurance provider; required before marking the policy Issued and proceeding with RTO.',
    )
    start_date = fields.Date(
        string='Policy Start Date',
        copy=False,
        tracking=True,
        help='Effective start date of insurance coverage.',
    )
    expiry_date = fields.Date(
        string='Policy Expiry Date',
        copy=False,
        tracking=True,
        help='Coverage end date; automatically used to track policy validity and renewals on the Fleet Vehicle.',
    )
    policy_attachment_ids = fields.Many2many(
        'ir.attachment',
        'automobile_insurance_policy_attachment_rel',
        'policy_id',
        'attachment_id',
        string='Policy Documents',
        copy=False,
        tracking=True,
        help='Upload the issued policy certificate PDF; required before RTO submission.',
    )

    vendor_bill_id = fields.Many2one(
        'account.move',
        string='Insurer Vendor Bill',
        domain="[('move_type', '=', 'in_invoice')]",
        copy=False,
        tracking=True,
        help='Vendor bill created for the Net Payable to Insurer amount once the policy is issued.',
    )
    payment_state = fields.Selection(
        related='vendor_bill_id.payment_state',
        string='Payment Status',
        readonly=True,
    )
    so_needs_revision_approval = fields.Boolean(
        related='sale_order_id.needs_order_change_approval',
        string='Sales Order Needs Revision Approval',
        readonly=True,
        compute_sudo=True,
    )
    so_has_fleet_vehicle = fields.Boolean(compute='_compute_so_locked_fields', compute_sudo=True)
    so_has_user = fields.Boolean(compute='_compute_so_locked_fields', compute_sudo=True)
    so_has_insurance_company = fields.Boolean(compute='_compute_so_locked_fields', compute_sudo=True)
    so_has_agent = fields.Boolean(compute='_compute_so_locked_fields', compute_sudo=True)
    so_has_insurance_line = fields.Boolean(compute='_compute_so_locked_fields', compute_sudo=True)
    so_has_duration_years = fields.Boolean(compute='_compute_so_locked_fields', compute_sudo=True)
    so_has_ex_showroom_price = fields.Boolean(compute='_compute_so_locked_fields', compute_sudo=True)
    so_has_customer_amount = fields.Boolean(compute='_compute_so_locked_fields', compute_sudo=True)
    notes = fields.Html(string='Internal Notes', copy=False, tracking=True)

    @api.depends('reapplied_policy_ids')
    def _compute_has_reapplied_policy(self):
        """Compute whether a follow-up re-request has already been created from this policy."""
        for rec in self:
            rec.has_reapplied_policy = bool(rec.reapplied_policy_ids)

    def _get_related_attempt_policies(self):
        """Return all other insurance policy attempts in the same chain (ancestors and descendants)."""
        self.ensure_one()
        origin = self._origin
        if not origin:
            return self.env['automobile.insurance.policy']
        root = origin
        seen = {root.id}
        while root.previous_policy_id and root.previous_policy_id.id not in seen:
            root = root.previous_policy_id
            seen.add(root.id)
        collected_ids = []
        queue = [root]
        visited = {root.id}
        while queue:
            curr = queue.pop(0)
            if curr.id != origin.id:
                collected_ids.append(curr.id)
            for child in curr.reapplied_policy_ids:
                if child.id not in visited:
                    visited.add(child.id)
                    queue.append(child)
        return self.env['automobile.insurance.policy'].browse(collected_ids)

    @api.depends('previous_policy_id', 'reapplied_policy_ids')
    def _compute_previous_attempt_count(self):
        """Compute total number of other attempts related to this policy."""
        for rec in self:
            rec.previous_attempt_count = len(rec._get_related_attempt_policies()) if rec._origin else 0

    @api.depends('partner_id', 'sale_order_id')
    def _compute_available_sale_order_ids(self):
        """Filter selectable Sales Orders to the selected customer where insurance policy is empty or cancelled."""
        SaleOrder = self.env['sale.order']
        for rec in self:
            partner = rec.partner_id._origin
            if not partner:
                rec.available_sale_order_ids = SaleOrder.browse()
                continue
            orders = SaleOrder.search([
                ('is_automobile_order', '=', True),
                ('state', '=', 'sale'),
                ('partner_id', '=', partner.id),
                '|',
                ('insurance_policy_id', '=', False),
                ('insurance_policy_id.state', '=', 'cancelled'),
            ])
            current_order = rec.sale_order_id._origin
            if current_order and current_order.partner_id == partner:
                orders |= current_order
            rec.available_sale_order_ids = orders

    @api.depends(
        'sale_order_id',
        'sale_order_id.fleet_vehicle_id',
        'sale_order_id.user_id',
        'sale_order_id.job_card_id.user_id',
        'sale_order_id.insurance_line_id',
        'sale_order_id.insurance_line_id.insurance_company_id',
        'sale_order_id.insurance_line_id.agent_id',
        'sale_order_id.customer_insurance_years',
        'sale_order_id.fleet_model_id.base_list_price',
        'sale_order_id.insurance_amount',
        'sale_order_id.order_line.automobile_line_type',
        'sale_order_id.order_line.product_id.is_vehicle',
    )
    def _compute_so_locked_fields(self):
        """Determine which fields are populated from the linked Sales Order and therefore read-only."""
        for rec in self:
            order = rec.sale_order_id
            if not order:
                rec.so_has_fleet_vehicle = False
                rec.so_has_user = False
                rec.so_has_insurance_company = False
                rec.so_has_agent = False
                rec.so_has_insurance_line = False
                rec.so_has_duration_years = False
                rec.so_has_ex_showroom_price = False
                rec.so_has_customer_amount = False
                continue
            vehicle_line = order.order_line.filtered(
                lambda l: l.automobile_line_type == 'vehicle' or l.product_id.is_vehicle
            )[:1]
            ins_line = order.order_line.filtered(
                lambda l: l.automobile_line_type == 'insurance'
            )[:1]
            rec.so_has_fleet_vehicle = bool(order.fleet_vehicle_id)
            rec.so_has_user = bool(order.user_id or (order.job_card_id and order.job_card_id.user_id))
            rec.so_has_insurance_line = bool(order.insurance_line_id)
            rec.so_has_insurance_company = bool(order.insurance_line_id and order.insurance_line_id.insurance_company_id)
            rec.so_has_agent = bool(order.insurance_line_id and order.insurance_line_id.agent_id)
            rec.so_has_duration_years = bool(order.customer_insurance_years)
            rec.so_has_ex_showroom_price = bool(
                (order.fleet_model_id and order.fleet_model_id.base_list_price > 0)
                or (vehicle_line and vehicle_line.price_unit > 0)
            )
            rec.so_has_customer_amount = bool(order.insurance_amount or (ins_line and ins_line.price_unit > 0))

    @api.depends(
        'fleet_vehicle_id',
        'fleet_vehicle_id.parent_model_id',
        'fleet_vehicle_id.model_id',
        'fleet_vehicle_id.model_id.parent_model',
        'sale_order_id',
        'sale_order_id.parent_fleet_model_id',
        'sale_order_id.fleet_model_id',
        'sale_order_id.fleet_model_id.parent_model',
    )
    def _compute_vehicle_models(self):
        """Auto-fill Vehicle Model (Parent Model) and Vehicle Variant from Fleet Vehicle or Sales Order."""
        for rec in self:
            fleet_model = (
                rec.fleet_vehicle_id.model_id
                or rec.sale_order_id.fleet_model_id
                or False
            )
            parent_model = (
                rec.fleet_vehicle_id.parent_model_id
                or (rec.fleet_vehicle_id.model_id.parent_model if rec.fleet_vehicle_id.model_id else False)
                or rec.sale_order_id.parent_fleet_model_id
                or (rec.sale_order_id.fleet_model_id.parent_model if rec.sale_order_id.fleet_model_id else False)
                or (fleet_model.parent_model if fleet_model else False)
                or False
            )
            rec.fleet_model_id = fleet_model
            rec.parent_fleet_model_id = parent_model

    @api.model
    def _is_vehicle_delivered(self, vehicle):
        """Return True if the fleet vehicle is Delivered or Returned to Vendor."""
        if not vehicle:
            return False
        delivered_state = self.env.ref('automobile_sales.fleet_vehicle_state_delivered', raise_if_not_found=False)
        returned_state = self.env.ref('automobile_sales.fleet_vehicle_state_returned', raise_if_not_found=False)
        return bool(
            vehicle.vehicle_role in ('customer_sold', 'vendor_returned')
            or (delivered_state and vehicle.state_id == delivered_state)
            or (returned_state and vehicle.state_id == returned_state)
        )

    @api.depends(
        'sale_order_id',
        'sale_order_id.fleet_vehicle_id',
        'sale_order_id.vehicle_product_id',
        'sale_order_id.parent_fleet_model_id',
        'sale_order_id.fleet_model_id',
        'partner_id',
    )
    def _compute_available_customer_vehicles(self):
        """Allow all active non-delivered, non-returned fleet vehicles."""
        FleetVehicle = self.env['fleet.vehicle']
        delivered_state = self.env.ref('automobile_sales.fleet_vehicle_state_delivered', raise_if_not_found=False)
        returned_state = self.env.ref('automobile_sales.fleet_vehicle_state_returned', raise_if_not_found=False)
        not_delivered_domain = [('vehicle_role', 'not in', ('customer_sold', 'vendor_returned'))]
        if delivered_state:
            not_delivered_domain.append(('state_id', '!=', delivered_state.id))
        if returned_state:
            not_delivered_domain.append(('state_id', '!=', returned_state.id))
        for rec in self:
            order = rec.sale_order_id._origin
            partner = rec.partner_id._origin
            current_vehicle = rec.fleet_vehicle_id._origin
            if order:
                vehicles = order.fleet_vehicle_id | FleetVehicle.search([
                    ('sale_order_id', '=', order.id),
                    *not_delivered_domain,
                ])
                if not vehicles and order.vehicle_product_id:
                    vehicles = FleetVehicle.search([
                        ('product_id', '=', order.vehicle_product_id.id),
                        *not_delivered_domain,
                    ])
                vehicles = vehicles.filtered(
                    lambda v: (
                        not self._is_vehicle_delivered(v)
                        or (rec._origin and v.insurance_policy_id == rec._origin)
                    )
                    and (
                        not v.insurance_policy_id
                        or v.insurance_policy_id.state in ('rejected', 'cancelled')
                        or (rec._origin and v.insurance_policy_id == rec._origin)
                    )
                )
                parent_models = (
                    order.parent_fleet_model_id
                    | order.fleet_model_id.parent_model
                    | vehicles.mapped('parent_model_id')
                    | vehicles.mapped('model_id.parent_model')
                )
                child_models = order.fleet_model_id | vehicles.mapped('model_id')
                rec.available_parent_model_ids = parent_models
                rec.available_fleet_model_ids = child_models
                rec.available_fleet_vehicle_ids = vehicles
            elif partner:
                vehicles = FleetVehicle.search([
                    *not_delivered_domain,
                    '|',
                    ('insurance_policy_id', '=', False),
                    ('insurance_policy_id.state', 'in', ('rejected', 'cancelled')),
                    '|', '|', '|',
                    ('customer_id', '=', partner.id),
                    ('driver_id', '=', partner.id),
                    ('sale_order_id.partner_id', '=', partner.id),
                    '&', '&',
                    ('customer_id', '=', False),
                    ('driver_id', '=', False),
                    ('sale_order_id', '=', False),
                ])
                if current_vehicle and rec._origin and current_vehicle.insurance_policy_id == rec._origin:
                    vehicles |= current_vehicle
                parent_models = vehicles.mapped('parent_model_id') | vehicles.mapped('model_id.parent_model')
                child_models = vehicles.mapped('model_id')
                rec.available_parent_model_ids = parent_models
                rec.available_fleet_model_ids = child_models
                rec.available_fleet_vehicle_ids = vehicles
            else:
                vehicles = FleetVehicle.search([
                    *not_delivered_domain,
                    '|',
                    ('insurance_policy_id', '=', False),
                    ('insurance_policy_id.state', 'in', ('rejected', 'cancelled')),
                ])
                if current_vehicle and rec._origin and current_vehicle.insurance_policy_id == rec._origin:
                    vehicles |= current_vehicle
                parent_models = vehicles.mapped('parent_model_id') | vehicles.mapped('model_id.parent_model')
                child_models = vehicles.mapped('model_id')
                rec.available_parent_model_ids = parent_models
                rec.available_fleet_model_ids = child_models
                rec.available_fleet_vehicle_ids = vehicles

    @api.depends(
        'sale_order_id.vehicle_product_id',
        'fleet_vehicle_id.product_id',
        'fleet_model_id.product_id',
        'fleet_vehicle_id.model_id.product_id',
    )
    def _compute_vehicle_product_id(self):
        """Resolve the vehicle product variant from the Sales Order, Fleet Vehicle, or Variant."""
        for rec in self:
            rec.vehicle_product_id = (
                rec.sale_order_id.vehicle_product_id
                or rec.fleet_vehicle_id.product_id
                or rec.fleet_model_id.product_id
                or rec.fleet_vehicle_id.model_id.product_id
                or False
            )

    @api.depends(
        'insurance_line_id',
        'insurance_line_id.insurance_company_id',
        'insurance_line_id.agent_id',
    )
    def _compute_insurance_company_and_agent(self):
        """Sync Insurance Company and Agent from the selected insurance plan."""
        for rec in self:
            if rec.insurance_line_id:
                rec.insurance_company_id = rec.insurance_line_id.insurance_company_id
                rec.agent_id = rec.insurance_line_id.agent_id

    @api.depends(
        'fleet_vehicle_id.vehicle_type_model_id',
        'fleet_vehicle_id.model_id.vehicle_type_model_id',
        'fleet_vehicle_id.parent_model_id.vehicle_type_model_id',
        'sale_order_id.fleet_model_id.vehicle_type_model_id',
        'sale_order_id.parent_fleet_model_id.vehicle_type_model_id',
        'fleet_model_id.vehicle_type_model_id',
        'parent_fleet_model_id.vehicle_type_model_id',
        'insurance_line_id.vehicle_type_id',
    )
    def _compute_vehicle_type_model_id(self):
        """Compute vehicle type model."""
        for rec in self:
            vtype = (
                rec.fleet_vehicle_id.vehicle_type_model_id
                or rec.fleet_vehicle_id.model_id.vehicle_type_model_id
                or rec.fleet_vehicle_id.parent_model_id.vehicle_type_model_id
                or rec.sale_order_id.fleet_model_id.vehicle_type_model_id
                or rec.fleet_model_id.vehicle_type_model_id
                or rec.parent_fleet_model_id.vehicle_type_model_id
                or rec.sale_order_id.parent_fleet_model_id.vehicle_type_model_id
                or rec.insurance_line_id.vehicle_type_id
            )
            rec.vehicle_type_model_id = vtype.id if vtype else False

    @api.onchange('sale_order_id')
    def _onchange_sale_order_id(self):
        """Auto-fetch customer, vehicle, plan, and premium from Sales Order, or clear them when Sales Order is removed."""
        for rec in self:
            order = rec.sale_order_id
            if not order:
                rec.partner_id = False
                rec.fleet_vehicle_id = False
                rec.parent_fleet_model_id = False
                rec.fleet_model_id = False
                rec.vehicle_product_id = False
                rec.ex_showroom_price = 0.0
                rec.insurance_line_id = False
                rec.insurance_company_id = False
                rec.agent_id = False
                rec.customer_amount = 0.0
                continue
            rec.company_id = order.company_id
            rec.partner_id = order.partner_id
            rec.user_id = order.user_id or (order.job_card_id.user_id if order.job_card_id else False) or rec.user_id
            if order.fleet_vehicle_id:
                rec.fleet_vehicle_id = order.fleet_vehicle_id
            elif rec.available_fleet_vehicle_ids:
                rec.fleet_vehicle_id = rec.available_fleet_vehicle_ids[:1]
            elif rec.fleet_vehicle_id and rec.fleet_vehicle_id._origin not in rec.available_fleet_vehicle_ids._origin:
                rec.fleet_vehicle_id = False
            rec.fleet_model_id = order.fleet_model_id or rec.fleet_vehicle_id.model_id or False
            rec.parent_fleet_model_id = (
                order.parent_fleet_model_id
                or (order.fleet_model_id.parent_model if order.fleet_model_id else False)
                or rec.fleet_vehicle_id.parent_model_id
                or (rec.fleet_vehicle_id.model_id.parent_model if rec.fleet_vehicle_id.model_id else False)
                or False
            )
            vehicle_line = order.order_line.filtered(
                lambda l: l.automobile_line_type == 'vehicle' or l.product_id.is_vehicle
            )[:1]
            rec.ex_showroom_price = (
                order.fleet_model_id.base_list_price
                if order.fleet_model_id and order.fleet_model_id.base_list_price > 0
                else (vehicle_line.price_unit if vehicle_line else rec.ex_showroom_price)
            )
            if order.insurance_line_id:
                rec.insurance_line_id = order.insurance_line_id
                rec.insurance_company_id = order.insurance_line_id.insurance_company_id
                rec.agent_id = order.insurance_line_id.agent_id
            if order.customer_insurance_years:
                rec.duration_years = order.customer_insurance_years
            ins_line = order.order_line.filtered(lambda l: l.automobile_line_type == 'insurance')[:1]
            if order.insurance_amount or ins_line:
                rec.customer_amount = order.insurance_amount or ins_line.price_unit

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        """Filter and auto-select the customer's Sales Order / vehicle, or clear dependent fields when Customer is removed."""
        for rec in self:
            so_cleared = False
            if rec.sale_order_id and (not rec.partner_id or rec.sale_order_id._origin not in rec.available_sale_order_ids._origin):
                rec.sale_order_id = False
                so_cleared = True
            if rec.sale_order_id:
                continue
            if not rec.partner_id:
                rec.parent_fleet_model_id = False
                rec.fleet_model_id = False
                rec.fleet_vehicle_id = False
                rec.vehicle_product_id = False
                rec.ex_showroom_price = 0.0
                rec.customer_amount = 0.0
                if so_cleared:
                    rec.insurance_line_id = False
                    rec.insurance_company_id = False
                    rec.agent_id = False
                continue
            if so_cleared:
                rec.insurance_line_id = False
                rec.insurance_company_id = False
                rec.agent_id = False
                rec.customer_amount = 0.0
            vehicle_cleared = False
            if rec.parent_fleet_model_id and rec.parent_fleet_model_id._origin not in rec.available_parent_model_ids._origin:
                rec.parent_fleet_model_id = False
            if rec.fleet_model_id and rec.fleet_model_id._origin not in rec.available_fleet_model_ids._origin:
                rec.fleet_model_id = False
                vehicle_cleared = True
            if rec.fleet_vehicle_id and rec.fleet_vehicle_id._origin not in rec.available_fleet_vehicle_ids._origin:
                rec.fleet_vehicle_id = False
                vehicle_cleared = True
            if vehicle_cleared and not rec.fleet_vehicle_id and not rec.fleet_model_id:
                rec.vehicle_product_id = False
                rec.ex_showroom_price = 0.0
                rec.customer_amount = 0.0
            if not rec.fleet_vehicle_id and len(rec.available_fleet_vehicle_ids) == 1:
                vehicle = rec.available_fleet_vehicle_ids[:1]
                rec.fleet_vehicle_id = vehicle
                rec.parent_fleet_model_id = vehicle.parent_model_id or vehicle.model_id.parent_model
                rec.fleet_model_id = vehicle.model_id
            elif not rec.parent_fleet_model_id and len(rec.available_parent_model_ids) == 1:
                rec.parent_fleet_model_id = rec.available_parent_model_ids[:1]
                if not rec.fleet_model_id and len(rec.available_fleet_model_ids) == 1:
                    rec.fleet_model_id = rec.available_fleet_model_ids[:1]

    @api.onchange('parent_fleet_model_id')
    def _onchange_parent_fleet_model_id(self):
        """Filter variants and VINs when the Vehicle Model changes, or clear them when removed."""
        for rec in self:
            if rec.sale_order_id:
                continue
            if not rec.parent_fleet_model_id:
                rec.fleet_model_id = False
                rec.fleet_vehicle_id = False
                rec.vehicle_product_id = False
                rec.ex_showroom_price = 0.0
                rec.customer_amount = 0.0
                continue
            if rec.fleet_model_id and rec.fleet_model_id.parent_model._origin != rec.parent_fleet_model_id._origin:
                rec.fleet_model_id = False
            if rec.fleet_vehicle_id and rec.fleet_vehicle_id._origin not in rec.available_fleet_vehicle_ids._origin:
                rec.fleet_vehicle_id = False
            if not rec.fleet_model_id and len(rec.available_fleet_model_ids) == 1:
                rec.fleet_model_id = rec.available_fleet_model_ids[:1]
            if not rec.fleet_vehicle_id and len(rec.available_fleet_vehicle_ids) == 1:
                rec.fleet_vehicle_id = rec.available_fleet_vehicle_ids[:1]

    @api.onchange('fleet_model_id')
    def _onchange_fleet_model_id(self):
        """Sync parent model, filter VINs, and update price when the Vehicle Variant changes or is removed."""
        for rec in self:
            if rec.sale_order_id:
                continue
            if not rec.fleet_model_id:
                rec.fleet_vehicle_id = False
                rec.vehicle_product_id = False
                rec.ex_showroom_price = 0.0
                rec.customer_amount = 0.0
                continue
            if rec.fleet_model_id.parent_model:
                rec.parent_fleet_model_id = rec.fleet_model_id.parent_model
            if rec.fleet_vehicle_id and rec.fleet_vehicle_id._origin not in rec.available_fleet_vehicle_ids._origin:
                rec.fleet_vehicle_id = False
            if not rec.fleet_vehicle_id and len(rec.available_fleet_vehicle_ids) == 1:
                rec.fleet_vehicle_id = rec.available_fleet_vehicle_ids[:1]
            if rec.fleet_model_id.base_list_price > 0:
                rec.ex_showroom_price = rec.fleet_model_id.base_list_price

    @api.onchange('fleet_vehicle_id')
    def _onchange_fleet_vehicle_id(self):
        """Populate customer, model/variant, and ex-showroom price from Fleet Vehicle, or clear them when removed."""
        for rec in self:
            vehicle = rec.fleet_vehicle_id
            if not vehicle:
                if not rec.sale_order_id:
                    rec.parent_fleet_model_id = False
                    rec.fleet_model_id = False
                    rec.vehicle_product_id = False
                    rec.ex_showroom_price = 0.0
                    rec.customer_amount = 0.0
                continue
            owner = vehicle.customer_id or vehicle.sale_order_id.partner_id or vehicle.driver_id
            if owner and not rec.sale_order_id:
                rec.partner_id = owner
            if vehicle.model_id:
                rec.fleet_model_id = vehicle.model_id
                rec.parent_fleet_model_id = vehicle.parent_model_id or vehicle.model_id.parent_model or False
            elif vehicle.parent_model_id:
                rec.parent_fleet_model_id = vehicle.parent_model_id
                rec.fleet_model_id = False
            if rec.sale_order_id:
                continue
            price = (
                vehicle.model_id.base_list_price
                if vehicle.model_id and vehicle.model_id.base_list_price > 0
                else (
                    vehicle.product_id.lst_price
                    if vehicle.product_id and vehicle.product_id.lst_price > 0
                    else (vehicle.car_value or 0.0)
                )
            )
            if price > 0:
                rec.ex_showroom_price = price

    @api.onchange('insurance_company_id')
    def _onchange_insurance_company_id(self):
        """Reset agent, insurance plan, and premium when insurance company is removed or changed."""
        for rec in self:
            if not rec.insurance_company_id:
                rec.agent_id = False
                rec.insurance_line_id = False
                if not rec.sale_order_id:
                    rec.customer_amount = 0.0
                continue
            if rec.agent_id and rec.agent_id.parent_id != rec.insurance_company_id:
                rec.agent_id = False
            if rec.insurance_line_id and rec.insurance_line_id.insurance_company_id != rec.insurance_company_id:
                rec.insurance_line_id = False
                if not rec.sale_order_id:
                    rec.customer_amount = 0.0

    @api.onchange('insurance_line_id', 'duration_years', 'ex_showroom_price')
    def _onchange_calculate_customer_amount(self):
        """Compute customer premium automatically for manual policies, or reset when plan/price is cleared."""
        for rec in self:
            if rec.sale_order_id:
                continue
            if not rec.insurance_line_id or not rec.ex_showroom_price:
                rec.customer_amount = 0.0
                continue
            years = int(rec.duration_years or 1)
            raw = rec.ex_showroom_price * ((rec.insurance_line_id.rate_pct or 0.0) / 100.0) * years
            rec.customer_amount = rec.currency_id.round(raw) if rec.currency_id else raw

    @api.depends('customer_amount', 'partnership_rate', 'currency_id')
    def _compute_financial_amounts(self):
        """Compute financial amounts."""
        for rec in self:
            currency = rec.currency_id or rec.company_id.currency_id
            total = rec.customer_amount or 0.0
            commission = currency.round(total * ((rec.partnership_rate or 0.0) / 100.0)) if currency else total * ((rec.partnership_rate or 0.0) / 100.0)
            rec.commission_amount = commission
            rec.payable_amount = max(0.0, total - commission)

    @api.constrains('fleet_vehicle_id')
    def _check_fleet_vehicle_not_delivered(self):
        """Prevent creating or assigning an Insurance Policy to a Delivered fleet vehicle."""
        if self.env.context.get('install_mode'):
            return
        for rec in self:
            if rec.fleet_vehicle_id and rec.state == 'draft' and self._is_vehicle_delivered(rec.fleet_vehicle_id):
                raise ValidationError(_(
                    'An Insurance Policy cannot be created for delivered vehicle %s.',
                    rec.fleet_vehicle_id.display_name,
                ))

    @api.constrains('start_date', 'expiry_date')
    def _check_policy_dates(self):
        """Validate constraints on policy dates."""
        for rec in self:
            if rec.start_date and rec.expiry_date and rec.expiry_date < rec.start_date:
                raise ValidationError(_('Policy Expiry Date cannot be earlier than Policy Start Date.'))

    @api.model_create_multi
    def create(self, vals_list):
        """Create records with automobile dealership defaults and validations."""
        SaleOrder = self.env['sale.order']
        FleetVehicle = self.env['fleet.vehicle']
        for vals in vals_list:
            if vals.get('sale_order_id'):
                order = SaleOrder.browse(vals['sale_order_id'])
                if order.exists():
                    vals.setdefault('company_id', order.company_id.id)
                    vals.setdefault('partner_id', order.partner_id.id)
                    if not vals.get('fleet_vehicle_id') and order.fleet_vehicle_id:
                        vals['fleet_vehicle_id'] = order.fleet_vehicle_id.id
                    if not vals.get('fleet_model_id') and order.fleet_model_id:
                        vals['fleet_model_id'] = order.fleet_model_id.id
                    if not vals.get('parent_fleet_model_id'):
                        parent_m = order.parent_fleet_model_id or (
                            order.fleet_model_id.parent_model if order.fleet_model_id else False
                        )
                        if parent_m:
                            vals['parent_fleet_model_id'] = parent_m.id
                    if not vals.get('user_id'):
                        user = order.user_id or (order.job_card_id.user_id if order.job_card_id else False)
                        if user:
                            vals['user_id'] = user.id
                    if not vals.get('insurance_line_id') and order.insurance_line_id:
                        vals['insurance_line_id'] = order.insurance_line_id.id
                    if not vals.get('duration_years') and order.customer_insurance_years:
                        vals['duration_years'] = order.customer_insurance_years
                    if not vals.get('ex_showroom_price'):
                        vehicle_line = order.order_line.filtered(
                            lambda l: l.automobile_line_type == 'vehicle' or l.product_id.is_vehicle
                        )[:1]
                        price = (
                            order.fleet_model_id.base_list_price
                            if order.fleet_model_id and order.fleet_model_id.base_list_price > 0
                            else (vehicle_line.price_unit if vehicle_line else 0.0)
                        )
                        if price:
                            vals['ex_showroom_price'] = price
                    if not vals.get('customer_amount'):
                        ins_line = order.order_line.filtered(lambda l: l.automobile_line_type == 'insurance')[:1]
                        amount = order.insurance_amount or (ins_line.price_unit if ins_line else 0.0)
                        if amount:
                            vals['customer_amount'] = amount
            if vals.get('fleet_vehicle_id'):
                vehicle = FleetVehicle.browse(vals['fleet_vehicle_id'])
                if not vals.get('partner_id'):
                    owner = vehicle.customer_id or vehicle.sale_order_id.partner_id or vehicle.driver_id
                    if owner:
                        vals['partner_id'] = owner.id
                if not vals.get('fleet_model_id') and vehicle.model_id:
                    vals['fleet_model_id'] = vehicle.model_id.id
                if not vals.get('parent_fleet_model_id'):
                    parent_m = vehicle.parent_model_id or (
                        vehicle.model_id.parent_model if vehicle.model_id else False
                    )
                    if parent_m:
                        vals['parent_fleet_model_id'] = parent_m.id
            if not vals.get('name') or vals.get('name') == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('automobile.insurance.policy') or _('New')
            if not vals.get('access_token'):
                vals['access_token'] = uuid.uuid4().hex
        records = super().create(vals_list)
        records._sync_fleet_vehicle_insurance_policy()
        return records

    def write(self, vals):
        """Sync Fleet Vehicle active insurance policy link and cascade-clear dependent fields when source fields are removed."""
        vals = dict(vals)
        if 'insurance_company_id' in vals and not vals['insurance_company_id']:
            vals.setdefault('agent_id', False)
            vals.setdefault('insurance_line_id', False)
        if 'fleet_vehicle_id' in vals and not vals['fleet_vehicle_id']:
            if not any(self.mapped('sale_order_id')) and not vals.get('sale_order_id'):
                vals.setdefault('ex_showroom_price', 0.0)
                vals.setdefault('customer_amount', 0.0)
        old_vehicles = (
            {rec.id: rec.fleet_vehicle_id for rec in self}
            if 'fleet_vehicle_id' in vals
            else {}
        )
        res = super().write(vals)
        if 'fleet_vehicle_id' in vals:
            for rec in self:
                old_veh = old_vehicles.get(rec.id)
                if old_veh and old_veh != rec.fleet_vehicle_id and old_veh.insurance_policy_id == rec:
                    old_veh.sudo().with_context(skip_fleet_product_sync=True).write({
                        'insurance_policy_id': False,
                    })
            self._sync_fleet_vehicle_insurance_policy()
        return res

    def _sync_fleet_vehicle_insurance_policy(self):
        """Link this insurance policy onto its Fleet Vehicle if none is active, or replace a rejected/cancelled one."""
        for rec in self:
            if rec.state == 'cancelled':
                continue
            vehicle = rec.fleet_vehicle_id
            if not vehicle:
                continue
            current = vehicle.insurance_policy_id
            if (
                not current
                or current == rec
                or current.state in ('rejected', 'cancelled')
                or rec.state == 'issued'
            ):
                if current != rec:
                    vehicle.sudo().with_context(skip_fleet_product_sync=True).write({
                        'insurance_policy_id': rec.id,
                    })

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        """Enforce deletion rule: only Draft insurance policies can be deleted."""
        if any(rec.state != 'draft' for rec in self):
            raise UserError(_('Insurance Policy records can only be deleted when in Draft status.'))

    def _get_agent_recipient_partner(self):
        """Return agent recipient partner."""
        self.ensure_one()
        if self.agent_id and self.agent_id.email:
            return self.agent_id
        if self.insurance_company_id and self.insurance_company_id.email:
            return self.insurance_company_id
        return self.agent_id or self.insurance_company_id

    def _get_portal_action_url(self, action):
        """Return portal action url."""
        self.ensure_one()
        base_url = (
            self.get_base_url()
            or self.env['ir.config_parameter'].sudo().get_str('web.base.url')
            or ''
        ).rstrip('/')
        return f'{base_url}/automobile/insurance/{self.id}/{action}/{self.access_token or ""}'

    def _get_vehicle_summary_label(self):
        """Return vehicle summary label."""
        self.ensure_one()
        if self.vehicle_product_id:
            return self.vehicle_product_id.display_name
        if self.sale_order_id and self.sale_order_id.fleet_model_id:
            return self.sale_order_id.fleet_model_id.display_name
        if self.fleet_vehicle_id and self.fleet_vehicle_id.model_id:
            return self.fleet_vehicle_id.model_id.display_name
        return '-'

    def _get_insurance_type_label(self):
        """Return insurance type label."""
        self.ensure_one()
        if self.coverage_type_id:
            return self.coverage_type_id.name or ''
        if not self.insurance_type:
            return ''
        sel = dict(self.insurance_line_id._fields['insurance_type']._description_selection(self.env))
        return sel.get(self.insurance_type, self.insurance_type) or ''

    def _get_customer_contact_label(self):
        """Return customer contact label."""
        self.ensure_one()
        parts = [val.strip() for val in (self.customer_email, self.customer_phone) if val and val.strip()]
        return ', '.join(parts) if parts else '-'

    def _send_agent_request_email(self):
        """Send notification: send agent request email."""
        template = self.env.ref('automobile_sales.mail_template_insurance_agent_request', raise_if_not_found=False)
        for rec in self:
            recipient = rec._get_agent_recipient_partner()
            if template and recipient and recipient.email:
                rec.company_id._send_automobile_mail(
                    template,
                    rec.id,
                    recipient_partner=recipient,
                    sender_user=rec.user_id or rec.sale_order_id.user_id or self.env.user,
                    force_send=False,
                )

    def action_send_to_agent(self):
        """Execute workflow action: send to agent."""
        for rec in self:
            if rec.state not in ('draft', 'requested'):
                raise UserError(_('Insurance request can only be sent from Draft or Requested status.'))
            missing_fields = []
            if not rec.parent_fleet_model_id:
                missing_fields.append(_('Vehicle Model'))
            if not rec.fleet_model_id:
                missing_fields.append(_('Vehicle Variant'))
            if not rec.fleet_vehicle_id:
                missing_fields.append(_('Fleet Vehicle (VIN)'))
            if not rec.insurance_company_id:
                missing_fields.append(_('Insurance Company'))
            if not rec.agent_id:
                missing_fields.append(_('Insurance Agent'))
            if not rec.insurance_line_id:
                missing_fields.append(_('Selected Insurance Plan'))
            if not rec.duration_years:
                missing_fields.append(_('Insurance Duration (Years)'))
            if missing_fields:
                raise ValidationError(_(
                    'The following fields are required before requesting Insurance Policy %s:\n- %s',
                    rec.name,
                    '\n- '.join(missing_fields),
                ))
            updates = {
                'state': 'requested',
                'request_sent_date': fields.Datetime.now(),
            }
            if not rec.access_token:
                updates['access_token'] = uuid.uuid4().hex
            rec.write(updates)
            if rec.sale_order_id:
                if rec.sale_order_id.insurance_policy_id != rec:
                    rec.sale_order_id.sudo().write({'insurance_policy_id': rec.id})
            rec._send_agent_request_email()
            recipient = rec._get_agent_recipient_partner()
            rec.message_post(
                body=_(
                    'Insurance inquiry %s sent to agent %s (%s).',
                    rec.name,
                    recipient.display_name if recipient else '-',
                    rec.insurance_line_id.name,
                )
            )
            if rec.sale_order_id:
                rec.sale_order_id.sudo().message_post(
                    body=_(
                        'Insurance inquiry %s (%s) sent to %s.',
                        rec.name,
                        rec.insurance_line_id.name,
                        recipient.display_name if recipient else '-',
                    )
                )
        return True

    def action_resend_to_agent(self):
        """Execute workflow action: resend to agent."""
        return self.action_send_to_agent()

    def _check_agent_decision_recorder_permission(self):
        """Restrict manual Agent Accept/Reject recording to Salesperson, Sales Manager, and Administrators."""
        if not (
            self.env.su
            or self.env.user.has_group('automobile_sales.group_automobile_salesperson')
            or self.env.user.has_group('automobile_sales.group_automobile_sales_manager')
            or self.env.user.has_group('automobile_sales.group_automobile_admin')
            or self.env.user.has_group('base.group_system')
        ):
            raise AccessError(_(
                'Only a Showroom Salesperson, Sales Manager, or Administrator can record an Insurance Agent Accept or Reject decision.'
            ))

    def action_agent_accept(self):
        """Execute workflow action: agent accept."""
        self._check_agent_decision_recorder_permission()
        recorder_note = '' if self.env.su else _(' (recorded by %s)', self.env.user.name)
        for rec in self:
            if rec.state != 'requested':
                raise UserError(_('Insurance inquiry %s is not awaiting agent response.', rec.name))
            rec.sudo().write({
                'state': 'accepted',
                'agent_response_date': fields.Datetime.now(),
            })
            rec.sudo().activity_feedback(['mail.mail_activity_data_call'])
            rec.sudo().message_post(
                body=_(
                    'Insurance inquiry accepted by agent (%s)%s.',
                    rec.agent_id.display_name or rec.insurance_company_id.display_name or '-',
                    recorder_note,
                )
            )
            if rec.sale_order_id:
                rec.sale_order_id.sudo().message_post(
                    body=_(
                        'Insurance Policy %s accepted by %s%s. Ready for payment and policy issuance.',
                        rec.name,
                        rec.insurance_company_id.display_name or '-',
                        recorder_note,
                    )
                )
        return True

    def action_agent_accept_and_issue(self, policy_number, start_date=None, expiry_date=None, attachment_ids=None):
        """Execute workflow action: agent accept and issue."""
        clean_number = (policy_number or '').strip()
        if not clean_number:
            raise ValidationError(_('Insurance Policy Number is required.'))
        for rec in self:
            if rec.state != 'requested':
                raise UserError(_('Insurance inquiry %s is not awaiting agent response.', rec.name))
            s_date = fields.Date.to_date(start_date) if start_date else fields.Date.context_today(rec)
            years = int(rec.duration_years or 1)
            e_date = fields.Date.to_date(expiry_date) if expiry_date else fields.Date.add(s_date, years=years)
            vals = {
                'agent_response_date': fields.Datetime.now(),
                'policy_number': clean_number,
                'start_date': s_date,
                'expiry_date': e_date,
            }
            if attachment_ids:
                vals['policy_attachment_ids'] = [Command.link(att_id) for att_id in attachment_ids]
            rec.sudo().write(vals)
            rec._validate_and_finalize_issue()
        return True

    def _schedule_rejection_call_activity(self, reason):
        """Internal helper to schedule rejection call activity."""
        self.ensure_one()
        salesperson = self.user_id or self.sale_order_id.user_id or self.env.user
        today = fields.Date.context_today(self)
        summary = _(
            'Immediate Call with %s: Insurance Rejected (%s)',
            self.partner_id.display_name or '-',
            self.name,
        )
        so_item = (
            Markup('<li><strong>%s</strong> %s</li>') % (_('Sales Order:'), self.sale_order_id.name)
            if self.sale_order_id else Markup('')
        )
        note = Markup(
            '<p><strong>%s</strong></p>'
            '<ul>'
            '<li><strong>%s</strong> %s (%s #%s)</li>'
            '%s'
            '<li><strong>%s</strong> %s (%s / %s)</li>'
            '<li><strong>%s</strong> %s (VIN: %s)</li>'
            '<li><strong>%s</strong> %s (%s)</li>'
            '<li><strong>%s</strong> %s</li>'
            '</ul>'
            '<p>%s <strong>%s</strong>.</p>'
        ) % (
            _('Insurance Inquiry Rejected — Call Customer Immediately'),
            _('Policy Request:'),
            self.name or '-',
            _('Attempt'),
            self.attempt_number,
            so_item,
            _('Customer:'),
            self.partner_id.display_name or '-',
            self.customer_phone or '-',
            self.customer_email or '-',
            _('Vehicle:'),
            self._get_vehicle_summary_label(),
            self.vin_sn or '-',
            _('Rejected Plan:'),
            self.insurance_line_id.name or '-',
            self.insurance_company_id.display_name or '-',
            _('Agent Rejection Reason:'),
            reason or '-',
            _('Call the customer to agree on changes or choose another insurance plan, then click'),
            _('Choose Another Plan / Re-Request'),
        )
        self.sudo().activity_schedule(
            act_type_xmlid='mail.mail_activity_data_call',
            date_deadline=today,
            summary=summary,
            note=note,
            user_id=salesperson.id,
        )

    def action_open_reject_wizard(self):
        """Open popup wizard for RTO / Admin users to record an Insurance Agent rejection."""
        self.ensure_one()
        self._check_agent_decision_recorder_permission()
        if self.state != 'requested':
            raise UserError(_('Insurance inquiry %s is not awaiting agent response.', self.name))
        return {
            'name': _('Record Insurance Agent Rejection'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.insurance.reject.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_policy_id': self.id,
            },
        }

    def action_agent_reject(self, reason):
        """Execute workflow action: agent reject."""
        self._check_agent_decision_recorder_permission()
        clean_reason = (reason or '').strip()
        if not clean_reason:
            raise ValidationError(_('A rejection reason is required when rejecting an insurance inquiry.'))
        recorder_note = '' if self.env.su else _(' (recorded by %s)', self.env.user.name)
        for rec in self:
            if rec.state != 'requested':
                raise UserError(_('Insurance inquiry %s is not awaiting agent response.', rec.name))
            rec.sudo().write({
                'state': 'rejected',
                'rejection_reason': clean_reason,
                'agent_response_date': fields.Datetime.now(),
            })
            rec._schedule_rejection_call_activity(clean_reason)
            msg = _(
                'Insurance Policy %s rejected by %s%s. Reason: %s. Immediate Call activity scheduled for %s with customer %s.',
                rec.name,
                rec.agent_id.display_name or rec.insurance_company_id.display_name or '-',
                recorder_note,
                clean_reason,
                (rec.user_id or (rec.sale_order_id.user_id if rec.sale_order_id else False) or self.env.user).display_name or '-',
                rec.partner_id.display_name or '-',
            )
            rec.sudo().message_post(body=msg)
            if rec.sale_order_id:
                rec.sale_order_id.sudo().message_post(body=msg)
            if rec.job_card_id:
                rec.job_card_id.sudo().message_post(body=msg)
        return True

    def action_open_reapply_wizard(self):
        """Open window action for reapply wizard."""
        self.ensure_one()
        if self.state not in ('draft', 'requested', 'accepted', 'rejected'):
            raise UserError(_('You can only change plan or re-request insurance before the policy is Issued or Cancelled.'))
        if self.reapplied_policy_ids:
            raise UserError(_(
                'A follow-up insurance request (%s) has already been created for %s.',
                ', '.join(self.reapplied_policy_ids.mapped('name')),
                self.name,
            ))
        return {
            'name': _('Choose Another Plan / Re-Request Insurance'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.insurance.reapply.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_policy_id': self.id,
            },
        }

    def action_create_vendor_bill(self):
        """Execute workflow action: create vendor bill."""
        self.ensure_one()
        if self.vendor_bill_id and self.vendor_bill_id.state != 'cancel':
            return self.action_view_vendor_bill()
        if self.state not in ('accepted', 'issued'):
            raise UserError(_('Vendor Bill can only be created once the insurance inquiry is Accepted (or Issued).'))
        if not self.insurance_company_id:
            raise UserError(_('Please configure an Insurance Company on the selected plan.'))

        company = self.company_id or self.env.company
        journal = self.env['account.journal'].sudo().search([
            ('company_id', '=', company.id),
            ('type', '=', 'purchase'),
        ], order='id asc', limit=1)
        if not journal:
            raise UserError(_('No Purchase Journal found for company %s to create the insurer Vendor Bill.', company.name))

        insurance_product = self.env.ref('automobile_sales.prod_service_insurance', raise_if_not_found=False)
        expense_account = False
        if insurance_product:
            prod_co = insurance_product.sudo().with_company(company)
            expense_account = prod_co.property_account_expense_id or prod_co.categ_id.property_account_expense_categ_id
        if not expense_account:
            expense_account = self.env['account.account'].sudo().with_company(company).search([
                ('company_ids', 'in', [company.id]),
                ('account_type', 'in', ('expense', 'expense_direct_cost')),
            ], order='id asc', limit=1)

        line_vals = {
            'name': _(
                'Vehicle Insurance: %s (%s | %s)',
                self.insurance_line_id.name or self.name,
                self.sale_order_id.name if self.sale_order_id else (self.partner_id.display_name or '-'),
                self.vin_sn or self._get_vehicle_summary_label(),
            ),
            'quantity': 1.0,
            'price_unit': self.payable_amount if self.payable_amount > 0 else self.customer_amount,
        }
        if insurance_product:
            line_vals['product_id'] = insurance_product.id
        if expense_account:
            line_vals['account_id'] = expense_account.id

        bill = self.env['account.move'].sudo().with_company(company).create({
            'move_type': 'in_invoice',
            'partner_id': self.insurance_company_id.id,
            'company_id': company.id,
            'journal_id': journal.id,
            'invoice_date': fields.Date.context_today(self),
            'ref': self.name,
            'invoice_origin': self.sale_order_id.name if self.sale_order_id else self.name,
            'invoice_line_ids': [Command.create(line_vals)],
        })
        self.vendor_bill_id = bill.id
        self.message_post(
            body=_('Vendor Bill %s created for insurer %s (%s %s).', bill.name or bill.id, self.insurance_company_id.display_name, line_vals['price_unit'], self.currency_id.name)
        )
        return self.action_view_vendor_bill()

    def action_view_vendor_bill(self):
        """Open window action for vendor bill."""
        self.ensure_one()
        if not self.vendor_bill_id:
            return False
        return {
            'name': _('Insurer Vendor Bill'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'res_id': self.vendor_bill_id.id,
            'view_mode': 'form',
        }

    def _sync_issued_policy_to_sale_order(self):
        """Sync the issued insurance plan, duration, and premium onto the Sales Order and its Insurance line.

        Returns a dict mapping policy id -> bool indicating whether the issued insurance
        changed the Sales Order's approved insurance terms (plan, tenure, or premium).
        """
        changed_by_policy = {}
        for rec in self:
            order = rec.sale_order_id.sudo()
            if not order or order.state == 'cancel':
                changed_by_policy[rec.id] = False
                continue

            old_plan = order.insurance_line_id
            old_years = order.customer_insurance_years
            old_ins_line = order.order_line.filtered(
                lambda l: not l.display_type and l.automobile_line_type == 'insurance'
            )[:1]
            old_amount = old_ins_line.price_unit if old_ins_line else (order.insurance_amount or 0.0)

            years = int(rec.duration_years or 1)
            amount = rec.customer_amount or 0.0
            currency = order.currency_id or order.company_id.currency_id
            amount_changed = (
                not currency.is_zero(amount - old_amount)
                if currency
                else abs(amount - old_amount) > 0.005
            )
            plan_changed = bool(rec.insurance_line_id and old_plan != rec.insurance_line_id)
            years_changed = bool(rec.duration_years and old_years != rec.duration_years)
            line_missing_before = bool(not old_ins_line and amount > 0)
            insurance_changed = plan_changed or years_changed or amount_changed or line_missing_before
            changed_by_policy[rec.id] = insurance_changed

            so_vals = {
                'insurance_policy_id': rec.id,
                'customer_insurance_years': rec.duration_years,
                'insurance_amount': amount,
            }
            if rec.insurance_line_id:
                so_vals['insurance_line_id'] = rec.insurance_line_id.id
            order.write(so_vals)

            ins_label = (
                f'{rec.insurance_line_id.name} ({years} Yr)'
                if rec.insurance_line_id
                else _('Vehicle Insurance (%s Yr)', years)
            )
            if amount > 0:
                order.with_context(skip_line_approval_reset=True)._upsert_automobile_charge_line(
                    'insurance',
                    'insurance',
                    ins_label,
                    amount,
                    sequence=30,
                )
            else:
                ins_line = order.order_line.filtered(
                    lambda l: not l.display_type and l.automobile_line_type == 'insurance'
                )[:1]
                if ins_line and ins_line.qty_invoiced == 0:
                    was_locked = bool(order.locked)
                    if was_locked:
                        order.write({'locked': False})
                    try:
                        ins_line.sudo().with_context(
                            skip_discount_lock=True,
                            skip_line_approval_reset=True,
                        ).write({
                            'name': ins_label,
                            'price_unit': amount,
                        })
                    finally:
                        if was_locked:
                            order.write({'locked': True})

            if insurance_changed and order.state == 'sale':
                change_parts = []
                if plan_changed:
                    change_parts.append(_(
                        'Plan: %s -> %s',
                        old_plan.name if old_plan else '-',
                        rec.insurance_line_id.name if rec.insurance_line_id else '-',
                    ))
                if years_changed:
                    change_parts.append(_(
                        'Duration: %s Yr -> %s Yr',
                        old_years or '-',
                        rec.duration_years or '-',
                    ))
                if amount_changed or line_missing_before:
                    curr_name = currency.name if currency else ''
                    change_parts.append(_(
                        'Premium: %s -> %s %s',
                        f'{old_amount:,.2f}',
                        f'{amount:,.2f}',
                        curr_name,
                    ).strip())
                change_reason = _(
                    'Insurance Policy %s issued with revised terms (%s)',
                    rec.name,
                    ', '.join(change_parts) if change_parts else _('Insurance line updated'),
                )
                order._trigger_order_change_reapproval(
                    reason=change_reason,
                    schedule_activity=True,
                )
        return changed_by_policy

    def _send_customer_policy_issued_email(self):
        """Send notification email (with policy PDF attachments) to the customer when policy is Issued."""
        template = self.env.ref('automobile_sales.mail_template_insurance_issued_customer', raise_if_not_found=False)
        for rec in self:
            if not template or not rec.partner_id or not rec.partner_id.email:
                continue
            extra_vals = {}
            if rec.policy_attachment_ids:
                extra_vals['attachment_ids'] = [Command.link(att.id) for att in rec.policy_attachment_ids]
            rec.company_id._send_automobile_mail(
                template,
                rec.id,
                recipient_partner=rec.partner_id,
                sender_user=rec.user_id or (rec.sale_order_id.user_id if rec.sale_order_id else False) or self.env.user,
                force_send=False,
                extra_email_values=extra_vals or None,
            )
            rec.sudo().message_post(body=_(
                'Insurance policy issuance email sent to %s (%s).',
                rec.partner_id.display_name,
                rec.partner_id.email,
            ))

    def _get_responsible_salesperson(self):
        """Return the Salesperson responsible for the linked Sales Order."""
        self.ensure_one()
        order = self.sudo().sale_order_id
        if not order:
            return self.env['res.users']
        return order.user_id or (order.job_card_id.user_id if order.job_card_id else self.env['res.users'])

    def _send_salesperson_policy_issued_email(self):
        """Email the responsible Salesperson of the linked Sales Order when Insurance Policy is Issued."""
        template = self.env.ref('automobile_sales.mail_template_insurance_issued_salesperson', raise_if_not_found=False)
        for rec in self:
            order = rec.sudo().sale_order_id
            if not order:
                continue
            salesperson = rec._get_responsible_salesperson()
            if not template or not salesperson:
                continue
            recipient_partner = salesperson.partner_id
            target_email = salesperson.email or recipient_partner.email
            if not target_email:
                continue
            rec.company_id._send_automobile_mail(
                template,
                rec.id,
                recipient_partner=recipient_partner if recipient_partner.email else None,
                email_to=None if recipient_partner.email else target_email,
                sender_user=self.env.user,
                force_send=False,
            )
            msg = _(
                'Insurance Issued notification email sent to responsible Salesperson %s.',
                salesperson.name,
            )
            rec.sudo().message_post(body=msg)

    def _validate_and_finalize_issue(self):
        """Internal helper to validate and finalize issue."""
        for rec in self:
            if not (rec.policy_number and rec.policy_number.strip()):
                raise ValidationError(_('Please enter the Policy Number before marking as Issued.'))
            if not rec.start_date or not rec.expiry_date:
                raise ValidationError(_('Please enter Policy Start Date and Expiry Date before marking as Issued.'))
            if rec.expiry_date < rec.start_date:
                raise ValidationError(_('Policy Expiry Date cannot be earlier than Policy Start Date.'))
            if not rec.policy_attachment_ids:
                raise ValidationError(_('Please attach at least one Policy Document before marking as Issued.'))
            rec.sudo().write({'state': 'issued'})
            rec.sudo().activity_feedback(['mail.mail_activity_data_call'])
            target_vehicle = rec.fleet_vehicle_id or (
                rec.sale_order_id.fleet_vehicle_id if rec.sale_order_id else False
            )
            if target_vehicle:
                if not rec.fleet_vehicle_id:
                    rec.sudo().write({'fleet_vehicle_id': target_vehicle.id})
                target_vehicle.sudo().with_context(skip_fleet_product_sync=True).write({
                    'insurance_policy_id': rec.id,
                })
                target_vehicle.sudo().message_post(body=_(
                    'Insurance Policy %s issued (Policy No.: %s, Insurer: %s, Valid: %s to %s).',
                    rec.name,
                    rec.policy_number,
                    rec.insurance_company_id.display_name or '-',
                    rec.start_date or '-',
                    rec.expiry_date or '-',
                ))
            changed_map = rec._sync_issued_policy_to_sale_order()
            insurance_changed = changed_map.get(rec.id, False)
            rec.sudo().message_post(body=_('Insurance Policy %s marked as Issued (Policy No.: %s).', rec.name, rec.policy_number))
            rec._send_customer_policy_issued_email()
            rec._send_salesperson_policy_issued_email()
            if rec.sale_order_id:
                if insurance_changed:
                    rec.sale_order_id.sudo().message_post(body=_(
                        'Insurance Policy %s issued (Policy No.: %s, Plan: %s, Amount: %s %s). '
                        'Insurance terms changed on the Sales Order; Sales Manager approval and Customer acceptance are required before RTO submission, final invoicing, or delivery.',
                        rec.name,
                        rec.policy_number,
                        rec.insurance_line_id.name or '-',
                        rec.customer_amount,
                        rec.currency_id.name or '',
                    ))
                else:
                    rec.sale_order_id.sudo().message_post(body=_(
                        'Insurance Policy %s issued (Policy No.: %s, Plan: %s, Amount: %s %s). '
                        'Insurance terms match the approved order; RTO Registration can now proceed.',
                        rec.name,
                        rec.policy_number,
                        rec.insurance_line_id.name or '-',
                        rec.customer_amount,
                        rec.currency_id.name or '',
                    ))
        return True

    def action_mark_issued(self):
        """Execute workflow action: mark issued."""
        for rec in self:
            if rec.state != 'accepted':
                raise UserError(_('Only an Accepted insurance request can be marked as Issued.'))
        return self._validate_and_finalize_issue()

    def action_cancel(self):
        """Execute workflow action: cancel."""
        for rec in self:
            if rec.state == 'issued':
                raise UserError(_('An Issued insurance policy cannot be cancelled.'))
            rec.write({'state': 'cancelled'})
            if rec.fleet_vehicle_id and rec.fleet_vehicle_id.insurance_policy_id == rec:
                rec.fleet_vehicle_id.sudo().with_context(skip_fleet_product_sync=True).write({
                    'insurance_policy_id': False,
                })
            rec.sudo().activity_feedback(['mail.mail_activity_data_call'])
            rec.message_post(body=_('Insurance Policy %s cancelled.', rec.name))
        return True

    def action_view_sale_order(self):
        """Open window action for sale order."""
        self.ensure_one()
        if not self.sale_order_id:
            return False
        return {
            'name': _('Sales Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'sale.order',
            'res_id': self.sale_order_id.id,
            'view_mode': 'form',
        }

    def action_view_fleet_vehicle(self):
        """Open window action for the Fleet Vehicle covered by this insurance policy."""
        self.ensure_one()
        if not self.fleet_vehicle_id:
            return False
        return {
            'name': _('Fleet Vehicle'),
            'type': 'ir.actions.act_window',
            'res_model': 'fleet.vehicle',
            'res_id': self.fleet_vehicle_id.id,
            'view_mode': 'form',
        }

    def action_view_previous_policy(self):
        """Open all related insurance policy attempts as a list view."""
        self.ensure_one()
        attempts = self._get_related_attempt_policies()
        if not attempts:
            return False
        return {
            'name': _('Previous Attempts'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.insurance.policy',
            'view_mode': 'list,form',
            'domain': [('id', 'in', attempts.ids)],
            'context': {'create': False},
        }
