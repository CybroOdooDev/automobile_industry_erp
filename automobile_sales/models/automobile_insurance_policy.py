# -*- coding: utf-8 -*-

import uuid

from odoo import Command, api, fields, models, _
from odoo.exceptions import UserError, ValidationError
from odoo.tools import html_escape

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
        help='Policy Reference for this record.',
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        default=lambda self: self.env.company,
        index=True,
        tracking=True,
        help='Company linked to this record.',
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='company_id.currency_id',
        store=True,
        readonly=True,
        help='Currency referenced from company_id.currency_id.',
    )
    sale_order_id = fields.Many2one(
        'sale.order',
        string='Sales Order',
        required=False,
        ondelete='cascade',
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
        help='Job Card referenced from sale_order_id.job_card_id.',
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        required=True,
        index=True,
        tracking=True,
        help='Customer insured under this policy.',
    )
    customer_phone = fields.Char(related='partner_id.phone', string='Customer Phone', help='Customer Phone referenced from partner_id.phone.')
    customer_email = fields.Char(related='partner_id.email', string='Customer Email', help='Customer Email referenced from partner_id.email.')
    user_id = fields.Many2one(
        'res.users',
        string='Salesperson',
        default=lambda self: self.env.user,
        tracking=True,
        help='Salesperson linked to this record.',
    )
    available_parent_model_ids = fields.Many2many(
        'fleet.vehicle.model',
        string='Available Customer Vehicle Models',
        compute='_compute_available_customer_vehicles',
        help='Vehicle models available from the customer\'s delivered vehicles.',
    )
    available_fleet_model_ids = fields.Many2many(
        'fleet.vehicle.model',
        string='Available Customer Vehicle Variants',
        compute='_compute_available_customer_vehicles',
        help='Vehicle variants available from the customer\'s delivered vehicles.',
    )
    parent_fleet_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Vehicle Model',
        domain="[('id', 'in', available_parent_model_ids)]",
        tracking=True,
        help='Vehicle model filtered by the customer\'s delivered vehicles.',
    )
    fleet_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Vehicle Variant',
        domain="[('id', 'in', available_fleet_model_ids)]",
        tracking=True,
        help='Vehicle variant filtered by the customer\'s delivered vehicles and chosen model.',
    )
    available_fleet_vehicle_ids = fields.Many2many(
        'fleet.vehicle',
        string='Available Customer Vehicles',
        compute='_compute_available_customer_vehicles',
        help='Delivered fleet vehicles filtered by the selected customer, model, and variant.',
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Fleet Vehicle (VIN)',
        required=True,
        domain="[('id', 'in', available_fleet_vehicle_ids)]",
        tracking=True,
        help='Customer purchased or order-allocated fleet vehicle covered by this policy.',
    )
    vin_sn = fields.Char(related='fleet_vehicle_id.vin_sn', string='VIN / Chassis No.', help='VIN / Chassis No. referenced from fleet_vehicle_id.vin_sn.')
    license_plate = fields.Char(related='fleet_vehicle_id.license_plate', string='License Plate', help='License Plate referenced from fleet_vehicle_id.license_plate.')
    vehicle_product_id = fields.Many2one(
        'product.product',
        string='Vehicle Variant',
        compute='_compute_vehicle_product_id',
        store=True,
        readonly=True,
        help='Vehicle Variant linked to this record.',
    )
    vehicle_type_model_id = fields.Many2one(
        'fleet.vehicle.type',
        string='Vehicle Type',
        compute='_compute_vehicle_type_model_id',
        store=True,
        help='Vehicle Type linked to this record.',
    )
    ex_showroom_price = fields.Monetary(
        string='Ex-Showroom Price',
        currency_field='currency_id',
        tracking=True,
        help='Ex-Showroom Price value recorded for this record.',
    )

    insurance_line_id = fields.Many2one(
        'automobile.vehicle.insurance.line',
        string='Selected Insurance Plan',
        required=True,
        domain="[('insurance_company_id', '=?', insurance_company_id)]",
        tracking=True,
        help='Selected Insurance Plan linked to this record.',
    )
    insurance_id = fields.Many2one(
        'automobile.vehicle.insurance',
        related='insurance_line_id.insurance_id',
        string='Insurance Partner',
        store=True,
        readonly=True,
        help='Insurance Partner referenced from insurance_line_id.insurance_id.',
    )
    insurance_company_id = fields.Many2one(
        'res.partner',
        string='Insurance Company',
        domain="[('is_insurance_company', '=', True)]",
        compute='_compute_insurance_company_and_agent',
        precompute=True,
        store=True,
        readonly=False,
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
        tracking=True,
        help='Agent contact associated with the chosen insurance company.',
    )
    insurance_type = fields.Selection(
        related='insurance_line_id.insurance_type',
        string='Coverage Type',
        store=True,
        readonly=True,
        help='Coverage Type referenced from insurance_line_id.insurance_type.',
    )
    rate_pct = fields.Float(
        related='insurance_line_id.rate_pct',
        string='Insurance Rate (%)',
        store=True,
        readonly=True,
        help='Insurance Rate (%) referenced from insurance_line_id.rate_pct.',
    )
    partnership_rate = fields.Float(
        related='insurance_line_id.partnership_rate',
        string='Partnership Rate (%)',
        store=True,
        readonly=True,
        help='Partnership Rate (%) referenced from insurance_line_id.partnership_rate.',
    )
    duration_years = fields.Selection(
        selection=INSURANCE_DURATION_SELECTION,
        string='Insurance Duration (Years)',
        required=True,
        default='1',
        tracking=True,
        help='Current selection for insurance duration (years).',
    )
    customer_amount = fields.Monetary(
        string='Customer Premium',
        currency_field='currency_id',
        tracking=True,
        help='Customer Premium value recorded for this record.',
    )
    commission_amount = fields.Monetary(
        string='Dealership Commission',
        currency_field='currency_id',
        compute='_compute_financial_amounts',
        store=True,
        help='Dealership Commission value recorded for this record.',
    )
    payable_amount = fields.Monetary(
        string='Net Payable to Insurer',
        currency_field='currency_id',
        compute='_compute_financial_amounts',
        store=True,
        help='Net Payable to Insurer value recorded for this record.',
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
        tracking=True,
        help='Current selection for status.',
    )
    attempt_number = fields.Integer(
        string='Attempt #',
        default=1,
        readonly=True,
        tracking=True,
        help='Attempt # value recorded for this record.',
    )
    previous_policy_id = fields.Many2one(
        'automobile.insurance.policy',
        string='Previous Attempt',
        readonly=True,
        copy=False,
        help='Previous Attempt linked to this record.',
    )
    reapplied_policy_ids = fields.One2many(
        'automobile.insurance.policy',
        'previous_policy_id',
        string='Follow-Up Requests',
        help='Related follow-up requests associated with this record.',
    )
    changes_taken = fields.Text(
        string='Customer Call Notes & Changes Taken',
        tracking=True,
        help='Customer Call Notes & Changes Taken for this record.',
    )

    access_token = fields.Char(string='Agent Portal Token', copy=False, readonly=True, help='Agent Portal Token for this record.')
    request_sent_date = fields.Datetime(string='Request Sent On', readonly=True, tracking=True, help='Request Sent On for this record.')
    agent_response_date = fields.Datetime(string='Agent Response On', readonly=True, tracking=True, help='Agent Response On for this record.')
    rejection_reason = fields.Text(string='Agent Rejection Reason', readonly=True, tracking=True, help='Agent Rejection Reason for this record.')

    policy_number = fields.Char(string='Policy Number', tracking=True, help='Policy Number for this record.')
    start_date = fields.Date(string='Policy Start Date', tracking=True, help='Policy Start Date for this record.')
    expiry_date = fields.Date(string='Policy Expiry Date', tracking=True, help='Policy Expiry Date for this record.')
    policy_attachment_ids = fields.Many2many(
        'ir.attachment',
        'automobile_insurance_policy_attachment_rel',
        'policy_id',
        'attachment_id',
        string='Policy Documents',
        tracking=True,
        help='Related policy documents associated with this record.',
    )

    vendor_bill_id = fields.Many2one(
        'account.move',
        string='Insurer Vendor Bill',
        domain="[('move_type', '=', 'in_invoice')]",
        copy=False,
        tracking=True,
        help='Insurer Vendor Bill linked to this record.',
    )
    payment_state = fields.Selection(
        related='vendor_bill_id.payment_state',
        string='Payment Status',
        readonly=True,
        help='Payment Status referenced from vendor_bill_id.payment_state.',
    )
    so_needs_revision_approval = fields.Boolean(
        related='sale_order_id.needs_order_change_approval',
        string='Sales Order Needs Revision Approval',
        readonly=True,
        help='Sales Order Needs Revision Approval referenced from sale_order_id.needs_order_change_approval.',
    )
    notes = fields.Text(string='Internal Notes', tracking=True, help='Internal Notes for this record.')

    @api.depends(
        'sale_order_id',
        'sale_order_id.fleet_vehicle_id',
        'sale_order_id.vehicle_product_id',
        'sale_order_id.parent_fleet_model_id',
        'sale_order_id.fleet_model_id',
        'partner_id',
        'parent_fleet_model_id',
        'fleet_model_id',
    )
    def _compute_available_customer_vehicles(self):
        """Filter vehicle models, variants, and VINs to all vehicles belonging to the selected customer or Sales Order."""
        FleetVehicle = self.env['fleet.vehicle']
        for rec in self:
            if rec.sale_order_id:
                order = rec.sale_order_id
                vehicles = order.fleet_vehicle_id | FleetVehicle.search([
                    ('sale_order_id', '=', order.id),
                ])
                if not vehicles and order.vehicle_product_id:
                    vehicles = FleetVehicle.search([
                        ('product_id', '=', order.vehicle_product_id.id),
                        ('vehicle_role', 'in', ('showroom_stock', 'customer_sold')),
                    ])
                parent_models = (
                    order.parent_fleet_model_id
                    | order.fleet_model_id.parent_model
                    | vehicles.mapped('parent_model_id')
                    | vehicles.mapped('model_id.parent_model')
                )
                child_models = order.fleet_model_id | vehicles.mapped('model_id')
                if rec.parent_fleet_model_id:
                    child_models = child_models.filtered(lambda m: m.parent_model == rec.parent_fleet_model_id)
                    vehicles = vehicles.filtered(
                        lambda v: v.parent_model_id == rec.parent_fleet_model_id
                        or v.model_id.parent_model == rec.parent_fleet_model_id
                    )
                if rec.fleet_model_id:
                    vehicles = vehicles.filtered(lambda v: v.model_id == rec.fleet_model_id)
                rec.available_parent_model_ids = parent_models
                rec.available_fleet_model_ids = child_models
                rec.available_fleet_vehicle_ids = vehicles
            else:
                if not rec.partner_id:
                    rec.available_parent_model_ids = self.env['fleet.vehicle.model']
                    rec.available_fleet_model_ids = self.env['fleet.vehicle.model']
                    rec.available_fleet_vehicle_ids = FleetVehicle
                    continue
                domain = [
                    '|',
                    ('customer_id', '=', rec.partner_id.id),
                    ('sale_order_id.partner_id', '=', rec.partner_id.id),
                ]
                customer_vehicles = FleetVehicle.search(domain)
                parent_models = customer_vehicles.mapped('parent_model_id') | customer_vehicles.mapped('model_id.parent_model')
                child_models = customer_vehicles.mapped('model_id')
                if rec.parent_fleet_model_id:
                    child_models = child_models.filtered(lambda m: m.parent_model == rec.parent_fleet_model_id)
                    customer_vehicles = customer_vehicles.filtered(
                        lambda v: v.parent_model_id == rec.parent_fleet_model_id
                        or v.model_id.parent_model == rec.parent_fleet_model_id
                    )
                if rec.fleet_model_id:
                    customer_vehicles = customer_vehicles.filtered(lambda v: v.model_id == rec.fleet_model_id)
                rec.available_parent_model_ids = parent_models
                rec.available_fleet_model_ids = child_models
                rec.available_fleet_vehicle_ids = customer_vehicles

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
        'sale_order_id.fleet_model_id.vehicle_type_model_id',
        'sale_order_id.parent_fleet_model_id.vehicle_type_model_id',
        'fleet_model_id.vehicle_type_model_id',
        'parent_fleet_model_id.vehicle_type_model_id',
        'fleet_vehicle_id.vehicle_type_model_id',
        'insurance_line_id.vehicle_type_id',
    )
    def _compute_vehicle_type_model_id(self):
        """Compute vehicle type model."""
        for rec in self:
            vtype = (
                rec.sale_order_id.fleet_model_id.vehicle_type_model_id
                or rec.fleet_model_id.vehicle_type_model_id
                or rec.fleet_vehicle_id.vehicle_type_model_id
                or rec.parent_fleet_model_id.vehicle_type_model_id
                or rec.sale_order_id.parent_fleet_model_id.vehicle_type_model_id
                or rec.insurance_line_id.vehicle_type_id
            )
            rec.vehicle_type_model_id = vtype.id if vtype else False

    @api.onchange('sale_order_id')
    def _onchange_sale_order_id(self):
        """Auto-fetch customer, vehicle model/variant, VIN, plan, duration, and premium when a Sales Order is chosen."""
        for rec in self:
            order = rec.sale_order_id
            if not order:
                continue
            rec.company_id = order.company_id
            rec.partner_id = order.partner_id
            rec.user_id = order.user_id or (order.job_card_id.user_id if order.job_card_id else False) or rec.user_id
            rec.parent_fleet_model_id = order.parent_fleet_model_id or (
                order.fleet_model_id.parent_model if order.fleet_model_id else False
            )
            rec.fleet_model_id = order.fleet_model_id
            if order.fleet_vehicle_id:
                rec.fleet_vehicle_id = order.fleet_vehicle_id
            elif rec.available_fleet_vehicle_ids:
                rec.fleet_vehicle_id = rec.available_fleet_vehicle_ids[:1]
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
            if order.customer_insurance_years:
                rec.duration_years = order.customer_insurance_years
            ins_line = order.order_line.filtered(lambda l: l.automobile_line_type == 'insurance')[:1]
            if order.insurance_amount or ins_line:
                rec.customer_amount = order.insurance_amount or ins_line.price_unit

    def _sync_manual_vehicle_details(self, vehicle):
        """Sync model, variant, and ex-showroom price from a selected fleet vehicle."""
        self.ensure_one()
        if not vehicle:
            return
        if vehicle.model_id:
            self.fleet_model_id = vehicle.model_id
            if vehicle.parent_model_id or vehicle.model_id.parent_model:
                self.parent_fleet_model_id = vehicle.parent_model_id or vehicle.model_id.parent_model
        elif vehicle.parent_model_id:
            self.parent_fleet_model_id = vehicle.parent_model_id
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
            self.ex_showroom_price = price

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        """Populate only customer basic details and reset selected vehicle fields on customer change."""
        for rec in self:
            if rec.sale_order_id:
                continue
            rec.parent_fleet_model_id = False
            rec.fleet_model_id = False
            rec.fleet_vehicle_id = False
            rec.ex_showroom_price = 0.0

    @api.onchange('parent_fleet_model_id')
    def _onchange_parent_fleet_model_id(self):
        """Filter variants and VINs when the Vehicle Model changes."""
        for rec in self:
            if rec.sale_order_id:
                continue
            if not rec.parent_fleet_model_id:
                rec.fleet_model_id = False
                if rec.fleet_vehicle_id and rec.fleet_vehicle_id not in rec.available_fleet_vehicle_ids:
                    rec.fleet_vehicle_id = False
                continue
            if rec.fleet_model_id and rec.fleet_model_id.parent_model != rec.parent_fleet_model_id:
                rec.fleet_model_id = False
            if rec.fleet_vehicle_id and rec.fleet_vehicle_id not in rec.available_fleet_vehicle_ids:
                rec.fleet_vehicle_id = False
            if not rec.fleet_model_id and len(rec.available_fleet_model_ids) == 1:
                rec.fleet_model_id = rec.available_fleet_model_ids[:1]
            if not rec.fleet_vehicle_id and len(rec.available_fleet_vehicle_ids) == 1:
                rec.fleet_vehicle_id = rec.available_fleet_vehicle_ids[:1]
            if rec.fleet_vehicle_id:
                rec._sync_manual_vehicle_details(rec.fleet_vehicle_id)
            elif rec.fleet_model_id and rec.fleet_model_id.base_list_price > 0:
                rec.ex_showroom_price = rec.fleet_model_id.base_list_price

    @api.onchange('fleet_model_id')
    def _onchange_fleet_model_id(self):
        """Sync parent model, filter VINs, and update price when the Vehicle Variant changes."""
        for rec in self:
            if rec.sale_order_id:
                continue
            if not rec.fleet_model_id:
                if rec.fleet_vehicle_id and rec.fleet_vehicle_id not in rec.available_fleet_vehicle_ids:
                    rec.fleet_vehicle_id = False
                continue
            if rec.fleet_model_id and rec.fleet_model_id.parent_model:
                rec.parent_fleet_model_id = rec.fleet_model_id.parent_model
            if rec.fleet_vehicle_id and rec.fleet_vehicle_id not in rec.available_fleet_vehicle_ids:
                rec.fleet_vehicle_id = False
            if not rec.fleet_vehicle_id and len(rec.available_fleet_vehicle_ids) == 1:
                rec.fleet_vehicle_id = rec.available_fleet_vehicle_ids[:1]
            if rec.fleet_model_id and rec.fleet_model_id.base_list_price > 0:
                rec.ex_showroom_price = rec.fleet_model_id.base_list_price

    @api.onchange('fleet_vehicle_id')
    def _onchange_fleet_vehicle_id(self):
        """Populate customer, model/variant, and ex-showroom price from the selected Fleet Vehicle."""
        for rec in self:
            vehicle = rec.fleet_vehicle_id
            if not vehicle or rec.sale_order_id:
                continue
            if not rec.partner_id:
                owner = vehicle.customer_id or vehicle.sale_order_id.partner_id
                if owner:
                    rec.partner_id = owner
            rec._sync_manual_vehicle_details(vehicle)

    @api.onchange('insurance_company_id')
    def _onchange_insurance_company_id(self):
        """Reset agent and insurance plan if they do not belong to the chosen insurance company."""
        for rec in self:
            if rec.agent_id and rec.insurance_company_id and rec.agent_id.parent_id != rec.insurance_company_id:
                rec.agent_id = False
            if (
                rec.insurance_line_id
                and rec.insurance_company_id
                and rec.insurance_line_id.insurance_company_id != rec.insurance_company_id
            ):
                rec.insurance_line_id = False

    @api.onchange('insurance_line_id', 'duration_years', 'ex_showroom_price')
    def _onchange_calculate_customer_amount(self):
        """Compute customer premium automatically for manual policies when plan, duration, or price changes."""
        for rec in self:
            if rec.sale_order_id or not rec.insurance_line_id or not rec.ex_showroom_price:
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
                    owner = vehicle.customer_id or vehicle.sale_order_id.partner_id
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
        return super().create(vals_list)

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

    def action_agent_accept(self):
        """Execute workflow action: agent accept."""
        for rec in self:
            if rec.state != 'requested':
                raise UserError(_('Insurance inquiry %s is not awaiting agent response.', rec.name))
            rec.sudo().write({
                'state': 'accepted',
                'agent_response_date': fields.Datetime.now(),
            })
            rec.sudo().activity_feedback(['mail.mail_activity_data_call'])
            rec.sudo().message_post(
                body=_('Insurance inquiry accepted by agent (%s).', rec.agent_id.display_name or rec.insurance_company_id.display_name or '-')
            )
            if rec.sale_order_id:
                rec.sale_order_id.sudo().message_post(
                    body=_('Insurance Policy %s accepted by %s. Ready for payment and policy issuance.', rec.name, rec.insurance_company_id.display_name or '-')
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
        note = _(
            '<p><strong>Insurance Inquiry Rejected — Call Customer Immediately</strong></p>'
            '<ul>'
            '<li><strong>Policy Request:</strong> %s (Attempt #%s)</li>'
            '<li><strong>Sales Order:</strong> %s</li>'
            '<li><strong>Customer:</strong> %s (%s / %s)</li>'
            '<li><strong>Vehicle:</strong> %s (VIN: %s)</li>'
            '<li><strong>Rejected Plan:</strong> %s (%s)</li>'
            '<li><strong>Agent Rejection Reason:</strong> %s</li>'
            '</ul>'
            '<p>Call the customer to agree on changes or choose another insurance plan, then click <strong>Choose Another Plan / Re-Request</strong>.</p>',
            html_escape(self.name or '-'),
            self.attempt_number,
            html_escape(self.sale_order_id.name or '-'),
            html_escape(self.partner_id.display_name or '-'),
            html_escape(self.customer_phone or '-'),
            html_escape(self.customer_email or '-'),
            html_escape(self._get_vehicle_summary_label()),
            html_escape(self.vin_sn or '-'),
            html_escape(self.insurance_line_id.name or '-'),
            html_escape(self.insurance_company_id.display_name or '-'),
            html_escape(reason or '-'),
        )
        self.sudo().activity_schedule(
            act_type_xmlid='mail.mail_activity_data_call',
            date_deadline=today,
            summary=summary,
            note=note,
            user_id=salesperson.id,
        )

    def action_agent_reject(self, reason):
        """Execute workflow action: agent reject."""
        clean_reason = (reason or '').strip()
        if not clean_reason:
            raise ValidationError(_('A rejection reason is required when rejecting an insurance inquiry.'))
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
                'Insurance Policy %s rejected by %s. Reason: %s. Immediate Call activity scheduled for %s with customer %s.',
                rec.name,
                rec.agent_id.display_name or rec.insurance_company_id.display_name or '-',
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
        if self.state != 'rejected':
            raise UserError(_('You can only choose another plan or re-request after an insurance request is Rejected.'))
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
            if rec.fleet_vehicle_id:
                rec.fleet_vehicle_id.sudo().with_context(skip_fleet_product_sync=True).write({
                    'insurance_policy_id': rec.id,
                })
            changed_map = rec._sync_issued_policy_to_sale_order()
            insurance_changed = changed_map.get(rec.id, False)
            rec.sudo().message_post(body=_('Insurance Policy %s marked as Issued (Policy No.: %s).', rec.name, rec.policy_number))
            if rec.sale_order_id:
                if insurance_changed:
                    rec.sale_order_id.sudo().message_post(body=_(
                        'Insurance Policy %s issued (Policy No.: %s, Plan: %s, Amount: %s %s). '
                        'Insurance terms changed on the Sales Order; Sales Manager approval and Customer acceptance are required before customer invoice creation.',
                        rec.name,
                        rec.policy_number,
                        rec.insurance_line_id.name or '-',
                        rec.customer_amount,
                        rec.currency_id.name or '',
                    ))
                else:
                    rec.sale_order_id.sudo().message_post(body=_(
                        'Insurance Policy %s issued (Policy No.: %s, Plan: %s, Amount: %s %s). '
                        'Insurance terms match the approved order; customer invoice creation is now enabled.',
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

    def action_view_previous_policy(self):
        """Open window action for previous policy."""
        self.ensure_one()
        if not self.previous_policy_id:
            return False
        return {
            'name': _('Previous Insurance Attempt'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.insurance.policy',
            'res_id': self.previous_policy_id.id,
            'view_mode': 'form',
        }
