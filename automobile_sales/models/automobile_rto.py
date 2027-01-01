# -*- coding: utf-8 -*-

import base64
import binascii
import re

from lxml import etree
from markupsafe import Markup

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError


_RTO_SYSTEM_WRITE_FIELDS = frozenset({
    'message_main_attachment_id',
    'message_follower_ids',
    'message_ids',
    'activity_ids',
})

_RTO_ELIGIBLE_VEHICLE_ROLES = ('showroom_stock', 'demo_test_drive', 'internal_fleet')

class AutomobileRtoRegistration(models.Model):
    """Vehicle RTO Registration model."""

    _name = 'automobile.rto.registration'
    _description = 'Vehicle RTO Registration'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(
        string='RTO Reference',
        required=True,
        copy=False,
        default=lambda self: _('New'),
        tracking=True,
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        copy=False,
        default=lambda self: self.env.company,
        index=True,
        tracking=True,
    )
    currency_id = fields.Many2one(related='company_id.currency_id', store=True)
    sale_order_id = fields.Many2one(
        'sale.order',
        string='Sales Order',
        copy=False,
        ondelete='cascade',
        domain="[('is_automobile_order', '=', True), ('state', '=', 'sale'), '|', ('rto_id', '=', False), ('rto_state', '=', 'cancelled')]",
        tracking=True,
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        compute='_compute_partner_id',
        store=True,
        readonly=False,
        tracking=True,
    )
    available_fleet_vehicle_ids = fields.Many2many(
        'fleet.vehicle',
        string='Available Customer Vehicles',
        compute='_compute_available_fleet_vehicle_ids',
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Fleet Vehicle (VIN)',
        domain="[('id', 'in', available_fleet_vehicle_ids)]",
        compute='_compute_fleet_vehicle_id',
        store=True,
        readonly=False,
        copy=False,
        tracking=True,
    )
    parent_fleet_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Parent Model',
        compute='_compute_vehicle_models',
        store=True,
        readonly=True,
        tracking=True,
    )
    fleet_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Vehicle Variant',
        compute='_compute_vehicle_models',
        store=True,
        readonly=True,
        tracking=True,
    )
    vin_sn = fields.Char(
        related='fleet_vehicle_id.vin_sn',
        string='VIN / Chassis No.',
        readonly=True,
    )
    license_plate = fields.Char(
        related='fleet_vehicle_id.license_plate',
        string='Current License Plate',
        readonly=True,
    )
    vehicle_product_id = fields.Many2one(
        'product.product',
        string='Vehicle Product',
        domain="[('is_vehicle', '=', True)]",
        compute='_compute_vehicle_product_id',
        store=True,
        readonly=False,
        tracking=True,
    )
    rto_user_id = fields.Many2one(
        'res.users',
        string='Assigned RTO Member',
        domain=lambda self: self._get_rto_user_domain(),
        default=lambda self: self._default_rto_user_id(),
        copy=False,
        tracking=True,
        help='RTO team member responsible for submitting registration documents and tracking approval.',
    )
    rto_assigned_notified = fields.Boolean(
        string='Assigned RTO Member Notified',
        copy=False,
        tracking=True,
    )
    rto_office = fields.Char(
        string='RTO Office',
        copy=False,
        tracking=True,
        help="Name or code of the Regional Transport Office handling this vehicle's registration.",
    )
    application_no = fields.Char(
        string='RTO Application Number',
        copy=False,
        tracking=True,
        help='Official application/file reference number returned by the RTO portal upon submission.',
    )
    rto_application_pdf = fields.Binary(
        string='RTO Application (PDF)',
        attachment=True,
        copy=False,
        help='Upload the submitted RTO application acknowledgment in PDF format.',
    )
    rto_application_filename = fields.Char(
        string='RTO Application PDF Filename',
        copy=False,
    )
    perm_reg_no = fields.Char(
        string='Permanent Registration No.',
        copy=False,
        tracking=True,
        help='Official permanent registration number allotted by the RTO; automatically updates the Fleet Vehicle and HSRP License Plate.',
    )
    rto_fee_paid = fields.Monetary(
        string='RTO Fee Paid',
        currency_field='currency_id',
        default=lambda self: self.env.company.automobile_rto_registration_fee or 0.0,
        copy=False,
        tracking=True,
        help='Official registration charges paid to the RTO (defaults to the RTO Registration Fee in Dealership Settings).',
    )
    registration_date = fields.Date(
        string='Registration Date',
        copy=False,
        tracking=True,
        help='Official date on which the vehicle was registered at the RTO.',
    )
    attachment_ids = fields.Many2many(
        'ir.attachment',
        'automobile_rto_attachment_rel',
        'rto_id',
        'attachment_id',
        string='ID Proof',
        copy=False,
        tracking=True,
        help='Customer ID proof documents required for RTO registration.',
    )
    notes = fields.Html(string='RTO Notes', copy=False, tracking=True)

    # --- Insurance Details (Auto-Fetched from SO/Policy or Entered Manually for Standalone RTO) ---
    available_insurance_policy_ids = fields.Many2many(
        'automobile.insurance.policy',
        string='Available Insurance Policies',
        compute='_compute_available_insurance_policy_ids',
        compute_sudo=True,
    )
    insurance_history_ids = fields.Many2many(
        'automobile.insurance.policy',
        string='Insurance History',
        compute='_compute_insurance_history_ids',
        compute_sudo=True,
    )
    insurance_policy_id = fields.Many2one(
        'automobile.insurance.policy',
        string='Insurance Policy',
        domain="[('id', 'in', available_insurance_policy_ids)]",
        compute='_compute_insurance_policy_id',
        compute_sudo=True,
        store=True,
        readonly=False,
        tracking=True,
    )
    has_linked_insurance_policy = fields.Boolean(
        string='Has Linked Insurance Policy',
        compute='_compute_has_linked_insurance_policy',
        compute_sudo=True,
    )
    insurance_policy_ref = fields.Char(
        related='insurance_policy_id.name',
        string='Policy Reference',
        readonly=True,
    )
    insurance_policy_state = fields.Selection(
        related='insurance_policy_id.state',
        string='Insurance Status',
        readonly=True,
    )
    insurance_agent_id = fields.Many2one(
        'res.partner',
        related='insurance_policy_id.agent_id',
        string='Insurance Agent',
        readonly=True,
    )
    insurance_line_id = fields.Many2one(
        'automobile.vehicle.insurance.line',
        related='insurance_policy_id.insurance_line_id',
        string='Insurance Plan',
        readonly=True,
    )
    insurance_coverage_type_id = fields.Many2one(
        'automobile.insurance.coverage.type',
        related='insurance_policy_id.coverage_type_id',
        string='Coverage Type',
        readonly=True,
    )
    insurance_duration_years = fields.Selection(
        related='insurance_policy_id.duration_years',
        string='Duration (Years)',
        readonly=True,
    )
    insurance_start_date = fields.Date(
        related='insurance_policy_id.start_date',
        string='Policy Start Date',
        readonly=True,
    )
    insurance_expiry_date = fields.Date(
        related='insurance_policy_id.expiry_date',
        string='Policy Expiry Date',
        readonly=True,
    )
    insurance_rate_pct = fields.Float(
        related='insurance_policy_id.rate_pct',
        string='Insurance Rate (%)',
        readonly=True,
    )
    insurance_ex_showroom_price = fields.Monetary(
        related='insurance_policy_id.ex_showroom_price',
        string='Ex-Showroom Price',
        currency_field='currency_id',
        readonly=True,
    )
    insurance_customer_amount = fields.Monetary(
        related='insurance_policy_id.customer_amount',
        string='Customer Premium',
        currency_field='currency_id',
        readonly=True,
    )
    insurance_payment_state = fields.Selection(
        related='insurance_policy_id.payment_state',
        string='Insurer Payment Status',
        readonly=True,
    )
    insurance_policy_attachment_ids = fields.Many2many(
        'ir.attachment',
        related='insurance_policy_id.policy_attachment_ids',
        string='All Policy Documents',
        readonly=True,
    )
    is_insurance_ready = fields.Boolean(
        string='Insurance Ready for RTO',
        compute='_compute_is_insurance_ready',
        compute_sudo=True,
        help='True when an Issued Insurance Policy (with Policy Number and PDF) is attached; required before submitting to RTO.',
    )
    is_customer_invoice_paid = fields.Boolean(
        related='sale_order_id.is_customer_invoice_paid',
        string='Customer Payment Completed',
        readonly=True,
    )
    insurance_company_id = fields.Many2one(
        'res.partner',
        string='Insurance Company',
        compute='_compute_insurance_details',
        compute_sudo=True,
        store=True,
        readonly=False,
        tracking=True,
    )
    insurance_policy_number = fields.Char(
        string='Insurance Number',
        readonly=False,
        compute='_compute_insurance_details',
        compute_sudo=True,
        store=True,
        tracking=True,
    )
    insurance_policy_pdf = fields.Binary(
        string='Insurance Policy (PDF)',
        attachment=True,
        compute='_compute_insurance_policy_pdf',
        compute_sudo=True,
        store=True,
        readonly=False,
    )
    insurance_policy_filename = fields.Char(
        string='Insurance Policy Filename',
        compute='_compute_insurance_policy_pdf',
        compute_sudo=True,
        store=True,
        readonly=False,
    )

    # --- Road Tax Receipt & Sales Manager Payment Approval ---
    road_tax_amount = fields.Monetary(
        string='Road Tax Amount',
        currency_field='currency_id',
        copy=False,
        tracking=True,
        help='Actual Road Tax amount payable to the government transport portal for this registration.',
    )
    road_tax_request_receipt_pdf = fields.Binary(
        string='Road Tax Request Receipt (PDF)',
        attachment=True,
        copy=False,
        help='Upload the RTO Road Tax challan/demand slip (PDF) for Sales Manager payment approval.',
    )
    road_tax_request_receipt_filename = fields.Char(
        string='Road Tax Request Receipt Filename',
        copy=False,
    )
    road_tax_payment_state = fields.Selection(
        selection=[
            ('draft', 'Not Requested'),
            ('requested', 'Pending Sales Manager Approval'),
            ('payment_initiated', 'Payment Initiated'),
            ('completed', 'Paid & Completed'),
        ],
        string='Road Tax Payment Status',
        default='draft',
        copy=False,
        tracking=True,
        help='Tracks manager approval and disbursement of Road Tax payment before final RTO registration can be completed.',
    )
    road_tax_requested_by_id = fields.Many2one(
        'res.users',
        string='Road Tax Requested By',
        readonly=True,
        copy=False,
    )
    road_tax_requested_date = fields.Datetime(
        string='Road Tax Requested On',
        readonly=True,
        copy=False,
    )
    road_tax_approved_by_id = fields.Many2one(
        'res.users',
        string='Payment Approved & Initiated By',
        readonly=True,
        copy=False,
        tracking=True,
    )
    road_tax_approved_date = fields.Datetime(
        string='Payment Initiated On',
        readonly=True,
        copy=False,
        tracking=True,
    )
    road_tax_payment_id = fields.Many2one(
        'account.payment',
        string='Road Tax Payment',
        readonly=True,
        copy=False,
        tracking=True,
    )
    road_tax_payment_ref = fields.Char(
        string='Road Tax Payment Reference',
        copy=False,
        tracking=True,
        help='Enter the bank, portal, or transaction reference number for the completed Road Tax payment.',
    )
    road_tax_paid_receipt_pdf = fields.Binary(
        string='Paid Road Tax Receipt (PDF)',
        attachment=True,
        copy=False,
        help='Upload the government-acknowledged paid Road Tax receipt (PDF).',
    )
    road_tax_paid_receipt_filename = fields.Char(
        string='Paid Road Tax Receipt Filename',
        copy=False,
    )

    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('submitted', 'Submitted to RTO'),
            ('payment_requested', 'Payment Requested'),
            ('payment_initiated', 'Payment Initiated'),
            ('registration', 'Registration'),
            ('registered', 'Registered'),
            ('completed', 'Completed'),
            ('cancelled', 'Cancelled'),
        ],
        string='Registration Status',
        default='draft',
        required=True,
        copy=False,
        tracking=True,
    )

    # --- Fancy / Choice Number (Standalone Form & Smart Button) ---
    is_fancy_number = fields.Boolean(
        string='Fancy / Choice Number Requested',
        copy=False,
        tracking=True,
        help='Enable if the customer requested a fancy/choice number; links a Fancy Number Request that must be allotted or fallen back before registration.',
    )
    fancy_number_id = fields.Many2one(
        'automobile.fancy.number',
        string='Fancy Number Request',
        copy=False,
        tracking=True,
    )
    fancy_status = fields.Selection(
        selection=[
            ('not_applicable', 'Not Applicable'),
            ('requested', 'Requested'),
            ('auction_pending', 'Booked / Auction Pending'),
            ('allotted', 'Allotted'),
            ('fallback_regular', 'Fallback to Regular Number'),
        ],
        string='Fancy Number Status',
        compute='_compute_fancy_status',
        compute_sudo=True,
        store=True,
        tracking=True,
        help='Tracks the linked Fancy Number Request; must be "Allotted" or "Fallback to Regular Number" before final registration.',
    )
    fancy_requested_no = fields.Char(
        string='Requested Fancy / Choice No.',
        compute='_compute_fancy_requested_no',
        inverse='_inverse_fancy_requested_no',
        compute_sudo=True,
        readonly=False,
        help='Requested fancy/choice registration number carried over from the Job Card / Sales Order and synced with the Fancy Number Request.',
    )
    fancy_allotted_no = fields.Char(
        related='fancy_number_id.allotted_number',
        string='Allotted Fancy Number',
        readonly=True,
        compute_sudo=True,
    )
    fancy_booking_ref = fields.Char(
        related='fancy_number_id.fancy_booking_ref',
        string='Fancy Booking / Allotment Ref.',
        readonly=True,
        compute_sudo=True,
    )
    fancy_fee_paid_by = fields.Selection(
        related='fancy_number_id.fancy_fee_paid_by',
        string='Fancy Fee Paid By',
        readonly=True,
        compute_sudo=True,
    )
    fancy_number_fee = fields.Monetary(
        string='Fancy Number Fee',
        currency_field='currency_id',
        compute='_compute_fancy_number_fee',
        inverse='_inverse_fancy_number_fee',
        compute_sudo=True,
        readonly=False,
        help='Estimated or actual fancy number fee carried over from the Job Card / Sales Order and synced with the Fancy Number Request.',
    )
    fancy_allotment_doc = fields.Binary(
        related='fancy_number_id.fancy_allotment_doc',
        string='Allotment Letter (PDF)',
        readonly=True,
        compute_sudo=True,
    )
    fancy_allotment_filename = fields.Char(
        related='fancy_number_id.fancy_allotment_filename',
        string='Allotment Letter Filename',
        readonly=True,
        compute_sudo=True,
    )

    # --- Linked License Plate (HSRP) & RC Book Records (Smart Buttons) ---
    license_plate_id = fields.Many2one(
        'automobile.license.plate',
        string='License Plate (HSRP)',
        copy=False,
        tracking=True,
    )
    plate_state = fields.Selection(
        related='license_plate_id.state',
        string='License Plate Status',
        store=True,
        compute_sudo=True,
    )
    rc_state = fields.Selection(
        selection=[
            ('pending', 'Pending'),
            ('digital_issued', 'Digital RC Issued'),
        ],
        string='RC Book Status',
        default='pending',
        copy=False,
        tracking=True,
        help='Current issuance status of the RC Book for this RTO Registration.',
    )
    rc_number = fields.Char(
        string='RC Number',
        copy=False,
        tracking=True,
        help='Government Registration Certificate (RC) number.',
    )
    rc_issue_date = fields.Date(
        string='RC Issue Date',
        copy=False,
        tracking=True,
        help='Date on which the Digital RC was issued.',
    )
    rc_valid_upto = fields.Date(
        string='RC Valid Upto',
        copy=False,
        tracking=True,
        help='Expiry / validity date of the RC Book.',
    )
    rc_digital_copy = fields.Binary(
        string='RC Document (PDF)',
        attachment=True,
        copy=False,
        help='Uploaded government Digital RC document in PDF format.',
    )
    rc_digital_filename = fields.Char(
        string='RC PDF Filename',
        copy=False,
    )
    rc_notes = fields.Text(
        string='RC Notes',
        copy=False,
        tracking=True,
    )
    plate_allotted_email_sent = fields.Boolean(
        related='license_plate_id.plate_allotted_email_sent',
        string='Plate Allotted Email Sent',
        compute_sudo=True,
    )

    # --- Notification Tracking & Helpers ---
    rto_ready_email_sent = fields.Boolean(
        string='RTO Ready Email Sent',
        copy=False,
        tracking=True,
    )
    is_editable = fields.Boolean(compute='_compute_is_editable')
    is_rc_editable = fields.Boolean(compute='_compute_is_editable')
    is_reg_no_editable = fields.Boolean(compute='_compute_is_editable')
    can_do_rto_registration_rc = fields.Boolean(
        string='Can Perform Registration & RC Issuance',
        compute='_compute_is_editable',
    )
    has_active_rto = fields.Boolean(compute='_compute_has_active_rto')
    is_delivery_vehicle_in_stock = fields.Boolean(
        string='Delivery Vehicles On Hand',
        compute='_compute_is_delivery_vehicle_in_stock',
    )

    def _get_rto_user_domain(self):
        """Return rto user domain."""
        group = self.env.ref('automobile_sales.group_rto_registration', raise_if_not_found=False)
        if group:
            return [('share', '=', False), ('all_group_ids', 'in', [group.id])]
        return [('share', '=', False)]

    @api.depends(
        'sale_order_id',
        'sale_order_id.fleet_vehicle_id',
        'sale_order_id.vehicle_product_id',
        'partner_id',
    )
    def _compute_available_fleet_vehicle_ids(self):
        """Filter selectable Fleet Vehicles to stock, demo, and internal vehicles without an active RTO.

        - If a Customer is selected: only vehicles belonging to that customer.
        - If no Customer is selected: all eligible vehicles (selecting one auto-populates Customer).
        """
        FleetVehicle = self.env['fleet.vehicle']
        base_domain = [
            ('vehicle_role', 'in', _RTO_ELIGIBLE_VEHICLE_ROLES),
            '|',
            ('rto_id', '=', False),
            ('rto_id.state', '=', 'cancelled'),
            '|', '|',
            ('sale_order_id', '=', False),
            ('sale_order_id.rto_id', '=', False),
            ('sale_order_id.rto_id.state', '=', 'cancelled'),
        ]
        for rec in self:
            order = rec.sale_order_id._origin
            partner = rec.partner_id._origin
            current_vehicle = rec.fleet_vehicle_id._origin
            if order:
                vehicles = order.fleet_vehicle_id | FleetVehicle.search([
                    ('sale_order_id', '=', order.id),
                ])
                if not vehicles and order.vehicle_product_id:
                    vehicles = FleetVehicle.search([
                        ('product_id', '=', order.vehicle_product_id.id),
                        ('vehicle_role', 'in', _RTO_ELIGIBLE_VEHICLE_ROLES),
                    ])
                vehicles = vehicles.filtered(
                    lambda v: (
                        v.vehicle_role in _RTO_ELIGIBLE_VEHICLE_ROLES
                        or (rec._origin and v.rto_id == rec._origin)
                    )
                    and (
                        not v.rto_id
                        or v.rto_id.state == 'cancelled'
                        or (rec._origin and v.rto_id == rec._origin)
                    )
                )
                if current_vehicle and (
                    not current_vehicle.sale_order_id or current_vehicle.sale_order_id == order
                ):
                    vehicles |= current_vehicle
                rec.available_fleet_vehicle_ids = vehicles
            elif partner:
                vehicles = FleetVehicle.search([
                    *base_domain,
                    '|', '|',
                    ('customer_id', '=', partner.id),
                    ('driver_id', '=', partner.id),
                    ('sale_order_id.partner_id', '=', partner.id),
                ])
                if current_vehicle and rec._origin and current_vehicle.rto_id == rec._origin:
                    vehicles |= current_vehicle
                rec.available_fleet_vehicle_ids = vehicles
            else:
                vehicles = FleetVehicle.search(base_domain)
                if current_vehicle and rec._origin and current_vehicle.rto_id == rec._origin:
                    vehicles |= current_vehicle
                rec.available_fleet_vehicle_ids = vehicles

    @api.depends('sale_order_id', 'sale_order_id.fleet_vehicle_id')
    def _compute_fleet_vehicle_id(self):
        """Auto-populate Fleet Vehicle from the linked Sales Order."""
        FleetVehicle = self.env['fleet.vehicle'].sudo()
        for rec in self:
            if rec.sale_order_id and (rec.state in ('draft', False) or not rec.fleet_vehicle_id):
                vehicle = rec.sale_order_id.fleet_vehicle_id
                if not vehicle and rec.sale_order_id._origin.id:
                    vehicle = FleetVehicle.search([
                        ('sale_order_id', '=', rec.sale_order_id._origin.id),
                    ], order='id asc', limit=1)
                if vehicle:
                    rec.fleet_vehicle_id = vehicle

    @api.depends(
        'fleet_vehicle_id',
        'fleet_vehicle_id.parent_model_id',
        'fleet_vehicle_id.model_id',
        'fleet_vehicle_id.model_id.parent_model',
        'sale_order_id',
        'sale_order_id.parent_fleet_model_id',
        'sale_order_id.fleet_model_id',
        'sale_order_id.fleet_model_id.parent_model',
        'insurance_policy_id',
        'insurance_policy_id.parent_fleet_model_id',
        'insurance_policy_id.fleet_model_id',
        'insurance_policy_id.fleet_vehicle_id.parent_model_id',
        'insurance_policy_id.fleet_vehicle_id.model_id',
        'vehicle_product_id',
        'vehicle_product_id.fleet_model_id',
        'vehicle_product_id.parent_fleet_model_id',
    )
    def _compute_vehicle_models(self):
        """Derive Parent Model and Vehicle Variant from the selected Fleet Vehicle, Insurance Policy, or Sales Order."""
        for rec in self:
            policy = rec.sudo().insurance_policy_id
            fleet_model = (
                rec.fleet_vehicle_id.model_id
                or rec.sale_order_id.fleet_model_id
                or policy.fleet_model_id
                or policy.fleet_vehicle_id.model_id
                or rec.vehicle_product_id.fleet_model_id
                or False
            )
            parent_model = (
                rec.fleet_vehicle_id.parent_model_id
                or (rec.fleet_vehicle_id.model_id.parent_model if rec.fleet_vehicle_id.model_id else False)
                or rec.sale_order_id.parent_fleet_model_id
                or (rec.sale_order_id.fleet_model_id.parent_model if rec.sale_order_id.fleet_model_id else False)
                or policy.parent_fleet_model_id
                or policy.fleet_vehicle_id.parent_model_id
                or rec.vehicle_product_id.parent_fleet_model_id
                or (fleet_model.parent_model if fleet_model else False)
                or False
            )
            rec.fleet_model_id = fleet_model
            rec.parent_fleet_model_id = parent_model

    @api.depends(
        'sale_order_id',
        'sale_order_id.partner_id',
        'fleet_vehicle_id',
        'fleet_vehicle_id.customer_id',
        'fleet_vehicle_id.driver_id',
        'fleet_vehicle_id.sale_order_id.partner_id',
        'insurance_policy_id',
        'insurance_policy_id.partner_id',
    )
    def _compute_partner_id(self):
        for rec in self:
            policy = rec.sudo().insurance_policy_id
            if rec.sale_order_id:
                rec.partner_id = rec.sale_order_id.partner_id
            elif rec.fleet_vehicle_id:
                owner = (
                    rec.fleet_vehicle_id.customer_id
                    or rec.fleet_vehicle_id.sale_order_id.partner_id
                    or rec.fleet_vehicle_id.driver_id
                )
                if owner:
                    rec.partner_id = owner
            elif policy and policy.partner_id and not rec.partner_id:
                rec.partner_id = policy.partner_id

    @api.depends(
        'sale_order_id',
        'sale_order_id.vehicle_product_id',
        'fleet_vehicle_id',
        'fleet_vehicle_id.product_id',
        'fleet_vehicle_id.model_id.product_id',
        'insurance_policy_id',
        'insurance_policy_id.vehicle_product_id',
    )
    def _compute_vehicle_product_id(self):
        for rec in self:
            policy = rec.sudo().insurance_policy_id
            if rec.sale_order_id and rec.sale_order_id.vehicle_product_id:
                rec.vehicle_product_id = rec.sale_order_id.vehicle_product_id
            elif rec.fleet_vehicle_id and (rec.fleet_vehicle_id.product_id or rec.fleet_vehicle_id.model_id.product_id):
                rec.vehicle_product_id = rec.fleet_vehicle_id.product_id or rec.fleet_vehicle_id.model_id.product_id
            elif policy and policy.vehicle_product_id:
                rec.vehicle_product_id = policy.vehicle_product_id
            else:
                rec.vehicle_product_id = False

    @api.depends('insurance_policy_id')
    def _compute_has_linked_insurance_policy(self):
        for rec in self:
            rec.has_linked_insurance_policy = bool(rec.sudo().insurance_policy_id)

    @api.depends('partner_id', 'fleet_vehicle_id', 'sale_order_id')
    def _compute_available_insurance_policy_ids(self):
        """Filter selectable insurance policies to Issued policies for the Sales Order, Fleet Vehicle, or Customer."""
        Policy = self.env['automobile.insurance.policy']
        for rec in self:
            order_id = rec.sale_order_id._origin.id
            vehicle_id = rec.fleet_vehicle_id._origin.id
            partner_id = rec.partner_id._origin.id
            if order_id:
                domain = [
                    ('state', '=', 'issued'),
                    ('sale_order_id', '=', order_id),
                ]
            elif vehicle_id:
                domain = [
                    ('state', '=', 'issued'),
                    ('fleet_vehicle_id', '=', vehicle_id),
                ]
            elif partner_id:
                domain = [
                    ('state', '=', 'issued'),
                    ('partner_id', '=', partner_id),
                ]
            else:
                domain = [('state', '=', 'issued')]
            rec.available_insurance_policy_ids = Policy.search(domain, order='id desc')

    @api.depends('partner_id', 'fleet_vehicle_id', 'sale_order_id')
    def _compute_insurance_history_ids(self):
        """Compute full insurance policy history for the selected Fleet Vehicle, Sales Order, or Customer."""
        Policy = self.env['automobile.insurance.policy']
        for rec in self:
            order_id = rec.sale_order_id._origin.id
            vehicle_id = rec.fleet_vehicle_id._origin.id
            partner_id = rec.partner_id._origin.id
            if vehicle_id and order_id:
                domain = [
                    '|',
                    ('fleet_vehicle_id', '=', vehicle_id),
                    ('sale_order_id', '=', order_id),
                ]
            elif vehicle_id:
                domain = [('fleet_vehicle_id', '=', vehicle_id)]
            elif order_id:
                domain = [('sale_order_id', '=', order_id)]
            elif partner_id:
                domain = [('partner_id', '=', partner_id)]
            else:
                rec.insurance_history_ids = Policy.browse()
                continue
            rec.insurance_history_ids = Policy.search(domain, order='id desc')

    @api.depends('sale_order_id', 'sale_order_id.insurance_policy_id', 'fleet_vehicle_id', 'fleet_vehicle_id.insurance_policy_id')
    def _compute_insurance_policy_id(self):
        Policy = self.env['automobile.insurance.policy']
        for rec in self:
            if rec.sale_order_id:
                rec.insurance_policy_id = rec.sale_order_id.insurance_policy_id
            elif rec.fleet_vehicle_id:
                vehicle_id = rec.fleet_vehicle_id._origin.id
                policy = rec.fleet_vehicle_id.insurance_policy_id
                if policy and policy.state != 'issued':
                    policy = False
                if not policy and vehicle_id:
                    policy = Policy.search([
                        ('fleet_vehicle_id', '=', vehicle_id),
                        ('state', '=', 'issued'),
                    ], order='id desc', limit=1)
                rec.insurance_policy_id = policy
            else:
                rec.insurance_policy_id = False

    @api.depends(
        'insurance_policy_id',
        'insurance_policy_id.insurance_company_id',
        'insurance_policy_id.policy_number',
    )
    def _compute_insurance_details(self):
        for rec in self:
            if rec.insurance_policy_id:
                rec.insurance_company_id = rec.insurance_policy_id.insurance_company_id
                rec.insurance_policy_number = rec.insurance_policy_id.policy_number
            else:
                rec.insurance_company_id = False
                rec.insurance_policy_number = False

    @api.depends('insurance_policy_id', 'insurance_policy_id.policy_attachment_ids')
    def _compute_insurance_policy_pdf(self):
        """Compute insurance policy pdf."""
        for rec in self:
            if rec.insurance_policy_id:
                att = rec.insurance_policy_id.sudo().policy_attachment_ids[:1]
                raw = att.raw if att else False
                rec.insurance_policy_pdf = base64.b64encode(bytes(raw)).decode() if raw else False
                rec.insurance_policy_filename = att.name if att else False
            else:
                rec.insurance_policy_pdf = False
                rec.insurance_policy_filename = False

    @api.depends('sale_order_id', 'sale_order_id.is_delivery_vehicle_in_stock')
    def _compute_is_delivery_vehicle_in_stock(self):
        for rec in self:
            rec.is_delivery_vehicle_in_stock = (
                rec.sale_order_id.sudo().is_delivery_vehicle_in_stock if rec.sale_order_id else True
            )

    @api.depends(
        'sale_order_id',
        'sale_order_id.is_automobile_order',
        'insurance_policy_id',
        'insurance_policy_id.state',
        'insurance_company_id',
        'insurance_policy_number',
    )
    def _compute_is_insurance_ready(self):
        for rec in self:
            if rec.sale_order_id and rec.sale_order_id.is_automobile_order:
                rec.is_insurance_ready = bool(
                    rec.insurance_policy_id and rec.insurance_policy_id.state == 'issued'
                )
            else:
                rec.is_insurance_ready = bool(
                    (rec.insurance_policy_id and rec.insurance_policy_id.state == 'issued')
                    or (rec.insurance_company_id and (rec.insurance_policy_number or '').strip())
                )

    @api.depends(
        'sale_order_id',
        'sale_order_id.rto_id',
        'sale_order_id.rto_id.state',
        'fleet_vehicle_id',
        'fleet_vehicle_id.rto_id',
        'fleet_vehicle_id.rto_id.state',
        'state',
    )
    def _compute_has_active_rto(self):
        """Compute has active rto."""
        for rec in self:
            rec_id = rec._origin.id
            if rec.sale_order_id:
                rec.has_active_rto = bool(self.sudo().search_count([
                    ('id', '!=', rec_id),
                    ('sale_order_id', '=', rec.sale_order_id._origin.id),
                    ('state', '!=', 'cancelled'),
                ]))
            elif rec.fleet_vehicle_id:
                rec.has_active_rto = bool(self.sudo().search_count([
                    ('id', '!=', rec_id),
                    ('fleet_vehicle_id', '=', rec.fleet_vehicle_id._origin.id),
                    ('state', '!=', 'cancelled'),
                ]))
            else:
                rec.has_active_rto = False

    @api.depends('is_fancy_number', 'fancy_number_id.state')
    def _compute_fancy_status(self):
        """Compute fancy status."""
        for rec in self:
            if not rec.is_fancy_number:
                rec.fancy_status = 'not_applicable'
            elif rec.fancy_number_id:
                rec.fancy_status = rec.fancy_number_id.state
            else:
                rec.fancy_status = 'requested'

    def _get_job_card_fancy_defaults(self, order=None):
        """Safely resolve (is_fancy, requested_no, fee) from Sales Order and its linked Job Card."""
        self.ensure_one()
        order_sudo = (order or self.sale_order_id).sudo()
        if not order_sudo:
            return False, False, 0.0
        job_card = order_sudo.job_card_id
        is_fancy = bool(order_sudo.is_fancy_number or (job_card.is_fancy_number if job_card else False))
        requested_no = (
            order_sudo.fancy_requested_no
            or (job_card.fancy_requested_no if job_card else False)
            or False
        )
        fee = (
            order_sudo.fancy_number_fee
            or (job_card.fancy_number_fee if job_card else 0.0)
            or 0.0
        )
        return is_fancy, requested_no, fee

    @api.depends(
        'is_fancy_number',
        'fancy_number_id',
        'fancy_number_id.state',
        'fancy_number_id.fancy_requested_no',
        'sale_order_id',
        'sale_order_id.is_fancy_number',
        'sale_order_id.fancy_requested_no',
        'sale_order_id.job_card_id',
        'sale_order_id.job_card_id.is_fancy_number',
        'sale_order_id.job_card_id.fancy_requested_no',
    )
    def _compute_fancy_requested_no(self):
        """Display Requested Fancy Number from the linked Fancy Number Request, falling back to Sales Order / Job Card."""
        for rec in self:
            if not rec.is_fancy_number and not rec.fancy_number_id:
                rec.fancy_requested_no = False
                continue
            fancy = rec.sudo().fancy_number_id
            _is_fancy, jc_req_no, _jc_fee = rec._get_job_card_fancy_defaults()
            if fancy:
                rec.fancy_requested_no = fancy.fancy_requested_no or jc_req_no or False
            else:
                rec.fancy_requested_no = jc_req_no

    def _inverse_fancy_requested_no(self):
        """Copy Requested Fancy Number from RTO Registration to the linked Fancy Number Request."""
        for rec in self:
            if not rec.is_fancy_number:
                continue
            req_no = (rec.fancy_requested_no or '').strip().upper() or False
            rec.sudo()._ensure_fancy_number_record(initial_vals={'fancy_requested_no': req_no})

    @api.depends(
        'is_fancy_number',
        'fancy_number_id',
        'fancy_number_id.state',
        'fancy_number_id.fancy_number_fee',
        'sale_order_id',
        'sale_order_id.is_fancy_number',
        'sale_order_id.fancy_number_fee',
        'sale_order_id.job_card_id',
        'sale_order_id.job_card_id.is_fancy_number',
        'sale_order_id.job_card_id.fancy_number_fee',
    )
    def _compute_fancy_number_fee(self):
        """Display Fancy Number Fee from the linked Fancy Number Request, falling back to Sales Order / Job Card."""
        for rec in self:
            if not rec.is_fancy_number and not rec.fancy_number_id:
                rec.fancy_number_fee = 0.0
                continue
            fancy = rec.sudo().fancy_number_id
            _is_fancy, _jc_req_no, jc_fee = rec._get_job_card_fancy_defaults()
            if fancy:
                if fancy.state == 'fallback_regular':
                    rec.fancy_number_fee = 0.0
                else:
                    rec.fancy_number_fee = fancy.fancy_number_fee if fancy.fancy_number_fee else jc_fee
            else:
                rec.fancy_number_fee = jc_fee

    def _inverse_fancy_number_fee(self):
        """Copy Fancy Number Fee from RTO Registration to the linked Fancy Number Request."""
        for rec in self:
            if not rec.is_fancy_number:
                continue
            fee = rec.fancy_number_fee or 0.0
            if fee < 0:
                raise ValidationError(_('Fancy Number Fee cannot be negative.'))
            rec.sudo()._ensure_fancy_number_record(initial_vals={'fancy_number_fee': fee})

    @api.onchange('sale_order_id')
    def _onchange_sale_order_id(self):
        for rec in self:
            order = rec.sale_order_id
            if not order:
                rec.partner_id = False
                rec.fleet_vehicle_id = False
                rec.parent_fleet_model_id = False
                rec.fleet_model_id = False
                rec.vehicle_product_id = False
                rec.insurance_policy_id = False
                rec.insurance_company_id = False
                rec.insurance_policy_number = False
                rec.insurance_policy_pdf = False
                rec.insurance_policy_filename = False
                rec.road_tax_amount = 0.0
                rec.is_fancy_number = False
                continue
            order_sudo = order.sudo()
            rec.company_id = order_sudo.company_id
            rec.partner_id = order_sudo.partner_id
            vehicle = order_sudo.fleet_vehicle_id
            if not vehicle and order._origin.id:
                vehicle = self.env['fleet.vehicle'].sudo().search([
                    ('sale_order_id', '=', order._origin.id),
                ], order='id asc', limit=1)
            rec.fleet_vehicle_id = vehicle
            rec.vehicle_product_id = order_sudo.vehicle_product_id or (vehicle.product_id if vehicle else False)
            rec.insurance_policy_id = order_sudo.insurance_policy_id
            if order_sudo.rto_user_id:
                rec.rto_user_id = order_sudo.rto_user_id
            road_tax_line = order_sudo.order_line.filtered(
                lambda l: not l.display_type and l.automobile_line_type == 'road_tax'
            )[:1]
            if road_tax_line and not rec.road_tax_amount:
                rec.road_tax_amount = road_tax_line.price_subtotal
            is_fancy, _jc_req_no, _jc_fee = rec._get_job_card_fancy_defaults(order=order_sudo)
            rec.is_fancy_number = is_fancy

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        """Filter and sync customer fleet vehicle and insurance details when Customer changes or is removed."""
        for rec in self:
            if not rec.partner_id:
                rec.sale_order_id = False
                rec.fleet_vehicle_id = False
                rec.parent_fleet_model_id = False
                rec.fleet_model_id = False
                rec.vehicle_product_id = False
                rec.insurance_policy_id = False
                rec.insurance_company_id = False
                rec.insurance_policy_number = False
                rec.insurance_policy_pdf = False
                rec.insurance_policy_filename = False
                continue
            if rec.sale_order_id and rec.sale_order_id.partner_id._origin != rec.partner_id._origin:
                rec.sale_order_id = False
            if rec.fleet_vehicle_id and rec.fleet_vehicle_id._origin not in rec.available_fleet_vehicle_ids._origin:
                rec.fleet_vehicle_id = False
                rec.parent_fleet_model_id = False
                rec.fleet_model_id = False
                rec.vehicle_product_id = False
                rec.insurance_policy_id = False
                rec.insurance_company_id = False
                rec.insurance_policy_number = False
                rec.insurance_policy_pdf = False
                rec.insurance_policy_filename = False
            if not rec.fleet_vehicle_id and len(rec.available_fleet_vehicle_ids) == 1:
                rec.fleet_vehicle_id = rec.available_fleet_vehicle_ids[:1]
                rec._onchange_fleet_vehicle_id()
            elif rec.insurance_policy_id and rec.insurance_policy_id._origin not in rec.available_insurance_policy_ids._origin:
                rec.insurance_policy_id = False
                rec.insurance_company_id = False
                rec.insurance_policy_number = False
                rec.insurance_policy_pdf = False
                rec.insurance_policy_filename = False

    @api.onchange('fleet_vehicle_id')
    def _onchange_fleet_vehicle_id(self):
        Policy = self.env['automobile.insurance.policy'].sudo()
        for rec in self:
            vehicle = rec.fleet_vehicle_id
            if rec.sale_order_id:
                continue
            if not vehicle:
                rec.parent_fleet_model_id = False
                rec.fleet_model_id = False
                rec.vehicle_product_id = False
                rec.insurance_policy_id = False
                rec.insurance_company_id = False
                rec.insurance_policy_number = False
                rec.insurance_policy_pdf = False
                rec.insurance_policy_filename = False
                continue
            rec.vehicle_product_id = vehicle.product_id or vehicle.model_id.product_id or False
            owner = vehicle.customer_id or vehicle.sale_order_id.partner_id or vehicle.driver_id
            if owner:
                rec.partner_id = owner
            policy = vehicle.sudo().insurance_policy_id
            if policy and policy.state != 'issued':
                policy = False
            vehicle_id = vehicle._origin.id
            if not policy and vehicle_id:
                policy = Policy.search([
                    ('fleet_vehicle_id', '=', vehicle_id),
                    ('state', '=', 'issued'),
                ], order='id desc', limit=1)
            rec.insurance_policy_id = policy
            if policy:
                rec._onchange_insurance_policy_id()
            else:
                rec.insurance_company_id = False
                rec.insurance_policy_number = False
                rec.insurance_policy_pdf = False
                rec.insurance_policy_filename = False

    @api.onchange('insurance_policy_id')
    def _onchange_insurance_policy_id(self):
        for rec in self:
            policy = rec.sudo().insurance_policy_id
            if not policy:
                if not rec.sale_order_id:
                    rec.insurance_company_id = False
                    rec.insurance_policy_number = False
                    rec.insurance_policy_pdf = False
                    rec.insurance_policy_filename = False
                    if not rec.fleet_vehicle_id:
                        rec.vehicle_product_id = False
                        rec.fleet_model_id = False
                        rec.parent_fleet_model_id = False
                continue
            rec.insurance_company_id = policy.insurance_company_id
            rec.insurance_policy_number = policy.policy_number
            att = policy.policy_attachment_ids[:1]
            raw = att.raw if att else False
            rec.insurance_policy_pdf = base64.b64encode(bytes(raw)).decode() if raw else False
            rec.insurance_policy_filename = att.name if att else False
            if not rec.sale_order_id:
                if policy.partner_id and not rec.partner_id:
                    rec.partner_id = policy.partner_id
                if policy.fleet_vehicle_id and not rec.fleet_vehicle_id:
                    rec.fleet_vehicle_id = policy.fleet_vehicle_id
                vehicle = rec.fleet_vehicle_id or policy.fleet_vehicle_id
                if not rec.vehicle_product_id:
                    rec.vehicle_product_id = (
                        policy.vehicle_product_id
                        or (vehicle.product_id if vehicle else False)
                        or (vehicle.model_id.product_id if vehicle and vehicle.model_id else False)
                        or False
                    )
                rec.fleet_model_id = (
                    (vehicle.model_id if vehicle else False)
                    or policy.fleet_model_id
                    or False
                )
                rec.parent_fleet_model_id = (
                    (vehicle.parent_model_id if vehicle else False)
                    or (vehicle.model_id.parent_model if vehicle and vehicle.model_id else False)
                    or policy.parent_fleet_model_id
                    or (policy.fleet_model_id.parent_model if policy.fleet_model_id else False)
                    or False
                )

    def init(self):
        """Migrate legacy automobile_rc_book data directly onto automobile_rto_registration if present."""
        super().init()
        self.env.cr.execute("SELECT to_regclass('public.automobile_rc_book')")
        if self.env.cr.fetchone()[0]:
            self.env.cr.execute("""
                UPDATE automobile_rto_registration rto
                SET
                    rc_state = COALESCE(rto.rc_state, rc.state, 'pending'),
                    rc_number = COALESCE(rto.rc_number, rc.rc_number),
                    rc_issue_date = COALESCE(rto.rc_issue_date, rc.rc_issue_date),
                    rc_valid_upto = COALESCE(rto.rc_valid_upto, rc.rc_valid_upto),
                    rc_digital_filename = COALESCE(rto.rc_digital_filename, rc.rc_digital_filename),
                    rc_notes = COALESCE(rto.rc_notes, rc.notes)
                FROM automobile_rc_book rc
                WHERE rc.rto_id = rto.id
            """)

    def _is_rto_officer_user(self):
        """Return True if current user is an RTO Registration Officer (not Sales Manager, unless Admin/System)."""
        if self.env.su:
            return True
        user = self.env.user
        is_rto = user.has_group('automobile_sales.group_rto_registration')
        is_sales_mgr = user.has_group('automobile_sales.group_automobile_sales_manager')
        is_admin = user.has_group('automobile_sales.group_automobile_admin') or user.has_group('base.group_system')
        return bool((is_rto and not is_sales_mgr) or is_admin)

    @api.model
    def _restrict_rto_create_in_view(self, arch):
        """Hide the New / Create action on RTO views for non-RTO-officer users (such as Sales Manager)."""
        if not arch or self._is_rto_officer_user():
            return arch
        doc = etree.fromstring(arch)
        if doc.tag in ('form', 'list', 'tree', 'kanban'):
            doc.set('create', '0')
        return etree.tostring(doc, encoding='unicode')

    @api.model
    def get_view(self, view_id=None, view_type='form', **options):
        """Restrict RTO view creation to RTO Registration Officers (and Admin/System)."""
        res = super().get_view(view_id=view_id, view_type=view_type, **options)
        if res and res.get('arch') and view_type in ('form', 'list', 'kanban'):
            res['arch'] = self._restrict_rto_create_in_view(res['arch'])
        return res

    @api.model
    def get_views(self, views, options=None):
        """Restrict RTO view creation across list/kanban/form to RTO Registration Officers (and Admin/System)."""
        res = super().get_views(views, options=options)
        if not self._is_rto_officer_user():
            for view_type in ('list', 'kanban', 'form'):
                view_info = res.get('views', {}).get(view_type)
                if view_info and view_info.get('arch'):
                    view_info['arch'] = self._restrict_rto_create_in_view(view_info['arch'])
        return res

    @api.depends('state', 'rc_state', 'perm_reg_no')
    @api.depends_context('uid')
    def _compute_is_editable(self):
        """Compute editable flags; Registration & RC issuance are restricted to RTO Officers (not Sales Manager)."""
        is_rto_officer = self._is_rto_officer_user()
        is_admin = (
            self.env.su
            or self.env.user.has_group('automobile_sales.group_automobile_admin')
            or self.env.user.has_group('base.group_system')
        )
        for rec in self:
            rec.can_do_rto_registration_rc = is_rto_officer
            rec.is_editable = rec.state == 'draft'
            saved_perm_reg_no = rec._origin.perm_reg_no if rec._origin else rec.perm_reg_no
            rec.is_reg_no_editable = bool(
                rec.state == 'registration' and not saved_perm_reg_no and is_rto_officer
            )
            rec.is_rc_editable = bool(
                (rec.state == 'registered' and rec.rc_state == 'pending' and is_rto_officer)
                or (rec.state in ('registered', 'completed') and is_admin)
            )

    @staticmethod
    def _normalize_vals(vals):
        """Internal helper to normalize vals."""
        for fname in ('perm_reg_no', 'application_no', 'rc_number', 'fancy_requested_no'):
            if fname in vals and isinstance(vals[fname], str):
                vals[fname] = vals[fname].strip().upper() or False
        if 'rto_office' in vals and isinstance(vals['rto_office'], str):
            vals['rto_office'] = vals['rto_office'].strip() or False
        return vals

    # --- Model Validations ---
    @api.constrains('sale_order_id', 'state')
    def _check_unique_active_sale_order(self):
        """Validate constraints on unique active sale order."""
        for rec in self:
            if rec.sale_order_id and rec.state != 'cancelled':
                dup = self.sudo().search([
                    ('id', '!=', rec.id),
                    ('sale_order_id', '=', rec.sale_order_id.id),
                    ('state', '!=', 'cancelled'),
                ], limit=1)
                if dup:
                    raise ValidationError(_(
                        'Only one active RTO Registration is allowed per Sales Order. Sales Order %s already has %s (%s).',
                        rec.sale_order_id.name,
                        dup.name,
                        dict(dup._fields['state'].selection).get(dup.state, dup.state),
                    ))

    @api.constrains('fleet_vehicle_id', 'state')
    def _check_fleet_vehicle_rto_eligibility(self):
        """Allow RTO Registration only for Showroom Stock, Demo, or Internal Fleet vehicles without another active RTO."""
        if self.env.context.get('install_mode'):
            return
        for rec in self:
            if not rec.fleet_vehicle_id or rec.state == 'cancelled':
                continue
            if rec.state == 'draft' and rec.fleet_vehicle_id.vehicle_role not in _RTO_ELIGIBLE_VEHICLE_ROLES:
                raise ValidationError(_(
                    'RTO Registration can only be created for Showroom Stock, Demo / Test Drive, or Internal Fleet vehicles (%s has role "%s").',
                    rec.fleet_vehicle_id.display_name,
                    dict(rec.fleet_vehicle_id._fields['vehicle_role'].selection).get(
                        rec.fleet_vehicle_id.vehicle_role, rec.fleet_vehicle_id.vehicle_role
                    ),
                ))
            dup = self.sudo().search([
                ('id', '!=', rec.id),
                ('fleet_vehicle_id', '=', rec.fleet_vehicle_id.id),
                ('state', '!=', 'cancelled'),
            ], limit=1)
            if dup:
                raise ValidationError(_(
                    'Fleet Vehicle %s already has an active RTO Registration (%s).',
                    rec.fleet_vehicle_id.display_name,
                    dup.name,
                ))

    @api.constrains('perm_reg_no', 'company_id', 'state')
    def _check_perm_reg_no(self):
        """Validate constraints on perm reg no."""
        for rec in self.filtered('perm_reg_no'):
            plate = rec.perm_reg_no.strip().upper()
            if rec.state != 'cancelled':
                dup = self.sudo().search([
                    ('id', '!=', rec.id),
                    ('company_id', '=', rec.company_id.id),
                    ('state', '!=', 'cancelled'),
                    ('perm_reg_no', '=', plate),
                ], limit=1)
                if dup:
                    raise ValidationError(_(
                        'Permanent Registration No. "%s" is already assigned to RTO Registration %s.',
                        plate,
                        dup.name,
                    ))

    @api.constrains('rc_number', 'company_id', 'state')
    def _check_rc_number(self):
        """Validate RC Number format and uniqueness per company."""
        for rec in self.filtered('rc_number'):
            code = rec.rc_number.strip().upper()

            if rec.state != 'cancelled':
                dup = self.sudo().search([
                    ('id', '!=', rec.id),
                    ('company_id', '=', rec.company_id.id),
                    ('state', '!=', 'cancelled'),
                    ('rc_number', '=', code),
                ], limit=1)
                if dup:
                    raise ValidationError(_(
                        'RC Number "%s" is already assigned to %s.',
                        code,
                        dup.name,
                    ))

    @api.constrains('rc_issue_date', 'rc_valid_upto', 'registration_date')
    def _check_rc_dates(self):
        """Validate RC Issue Date and RC Valid Upto."""
        today = fields.Date.context_today(self)
        for rec in self:
            reg_date = rec.registration_date
            if rec.rc_issue_date:
                if rec.rc_issue_date > today:
                    raise ValidationError(_('RC Issue Date cannot be in the future.'))
                if reg_date and rec.rc_issue_date < reg_date:
                    raise ValidationError(_(
                        'RC Issue Date (%s) cannot be earlier than the RTO Registration Date (%s).',
                        rec.rc_issue_date,
                        reg_date,
                    ))
            if rec.rc_valid_upto:
                base_date = rec.rc_issue_date or reg_date or today
                if rec.rc_valid_upto <= base_date:
                    raise ValidationError(_(
                        'RC Valid Upto (%s) must be strictly after %s.',
                        rec.rc_valid_upto,
                        base_date,
                    ))

    def _validate_rc_pdf(self):
        """Validate RC Document PDF magic bytes and filename."""
        for rec in self:
            if rec.rc_digital_copy:
                rec._validate_pdf_binary(
                    rec.rc_digital_copy,
                    rec.rc_digital_filename,
                    _('RC Document'),
                )
            elif rec.rc_state == 'digital_issued':
                raise ValidationError(_(
                    'RC Document (PDF) is required for %s once Digital RC is Issued.',
                    rec.name,
                ))

    @api.constrains('rc_digital_copy', 'rc_digital_filename', 'rc_state')
    def _check_rc_pdf(self):
        """Validate constraints on RC PDF."""
        self._validate_rc_pdf()

    @api.constrains('rto_fee_paid', 'road_tax_amount')
    def _check_fees_non_negative(self):
        """Validate constraints on fees non negative."""
        for rec in self:
            if rec.rto_fee_paid < 0:
                raise ValidationError(_('RTO Fee Paid cannot be negative.'))
            if rec.road_tax_amount < 0:
                raise ValidationError(_('Road Tax Amount cannot be negative.'))

    @staticmethod
    def _validate_pdf_binary(binary_val, filename, label):
        """Internal helper to validate pdf binary."""
        if not binary_val:
            return
        fname = (filename or '').strip()
        if fname and not fname.lower().endswith('.pdf'):
            raise ValidationError(_('%s "%s" must be a PDF file (.pdf).', label, fname))
        if hasattr(binary_val, 'content'):
            raw_bytes = binary_val.content or b''
        elif isinstance(binary_val, (bytes, bytearray)) and bytes(binary_val).startswith(b'%PDF'):
            raw_bytes = bytes(binary_val)
        else:
            try:
                raw_bytes = base64.b64decode(binary_val)
            except (binascii.Error, TypeError, ValueError) as err:
                raise ValidationError(_('%s must be a valid PDF file.', label)) from err
        if not raw_bytes.startswith(b'%PDF'):
            raise ValidationError(_('Invalid %s. Only valid PDF files are allowed.', label))

    @api.constrains(
        'application_no',
        'rto_application_pdf',
        'rto_application_filename',
        'road_tax_request_receipt_pdf',
        'road_tax_request_receipt_filename',
        'road_tax_paid_receipt_pdf',
        'road_tax_paid_receipt_filename',
        'state',
    )
    def _check_required_rto_documents(self):
        """Validate constraints on required rto documents."""
        for rec in self:
            if rec.rto_application_pdf:
                rec._validate_pdf_binary(
                    rec.rto_application_pdf,
                    rec.rto_application_filename,
                    _('RTO Application PDF'),
                )
            if rec.road_tax_request_receipt_pdf:
                rec._validate_pdf_binary(
                    rec.road_tax_request_receipt_pdf,
                    rec.road_tax_request_receipt_filename,
                    _('Road Tax Request Receipt PDF'),
                )
            if rec.road_tax_paid_receipt_pdf:
                rec._validate_pdf_binary(
                    rec.road_tax_paid_receipt_pdf,
                    rec.road_tax_paid_receipt_filename,
                    _('Paid Road Tax Receipt PDF'),
                )
            if rec.state == 'completed':
                if not (rec.application_no and rec.application_no.strip()):
                    raise ValidationError(_(
                        'RTO Application Number is required before completing RTO Registration %s.',
                        rec.name,
                    ))
                if not rec.rto_application_pdf:
                    raise ValidationError(_(
                        'RTO Application PDF is required before completing RTO Registration %s.',
                        rec.name,
                    ))

    @api.constrains('registration_date')
    def _check_registration_date(self):
        """Validate constraints on registration date."""
        today = fields.Date.context_today(self)
        for rec in self.filtered('registration_date'):
            if rec.registration_date > today:
                raise ValidationError(_('Registration Date cannot be in the future.'))

    def _check_rto_officer_only(self, action_label=None):
        """Restrict Vehicle Registration and RC Issuance actions strictly to RTO Officers (not Sales Manager)."""
        if self.env.su:
            return
        if not self._is_rto_officer_user():
            raise AccessError(_(
                'Only an RTO Registration Officer can perform %s. Sales Managers cannot perform vehicle registration or RC issuance.',
                action_label or _('this RTO action'),
            ))
        is_admin = (
            self.env.user.has_group('automobile_sales.group_automobile_admin')
            or self.env.user.has_group('base.group_system')
        )
        if not is_admin:
            for rec in self:
                if rec.rto_user_id and rec.rto_user_id != self.env.user:
                    raise AccessError(_(
                        'Only the assigned RTO Officer (%s) can perform %s for RTO Registration %s.',
                        rec.rto_user_id.display_name,
                        action_label or _('this action'),
                        rec.name,
                    ))

    def _check_rto_group(self, check_assigned=True):
        """Validate constraints on rto group."""
        if self.env.su:
            return
        if self.env.user.has_group('automobile_sales.group_automobile_sales_manager'):
            return
        if not self.env.user.has_group('automobile_sales.group_rto_registration'):
            raise AccessError(_('Only Registration Group members can manage RTO registrations.'))
        if check_assigned:
            for rec in self:
                if rec.rto_user_id and rec.rto_user_id != self.env.user:
                    raise AccessError(_(
                        'Only the assigned RTO Member (%s) or a Sales Manager can process RTO Registration %s.',
                        rec.rto_user_id.display_name,
                        rec.name,
                    ))

    def _notify_assigned_rto_member(self):
        """Send notification: notify assigned rto member."""
        template = self.env.ref('automobile_sales.mail_template_rto_assigned_member', raise_if_not_found=False)
        rto_group = self.env.ref('automobile_sales.group_rto_registration', raise_if_not_found=False)
        today = fields.Date.context_today(self)
        for rec in self:
            if rec.rto_assigned_notified:
                continue
            target_user = rec.rto_user_id
            recipients = target_user.partner_id if target_user else (
                rto_group.user_ids.filtered(lambda u: not u.share and u.email).mapped('partner_id')
                if rto_group else self.env['res.partner']
            )
            if template:
                for partner in recipients.filtered('email'):
                    rec.company_id._send_automobile_mail(
                        template,
                        rec.id,
                        recipient_partner=partner,
                        sender_user=rec.sale_order_id.user_id or self.env.user,
                        force_send=False,
                    )
            activity_user = target_user or (
                rto_group.user_ids.filtered(lambda u: not u.share)[:1] if rto_group else self.env.user
            )
            if activity_user:
                ref_label = rec.sale_order_id.name or rec.partner_id.display_name
                assigned_summary = (
                    _('Vehicle RTO Registration Assigned: %s (%s)', rec.name, ref_label)
                    if ref_label
                    else _('Vehicle RTO Registration Assigned: %s', rec.name)
                )
                rec.sudo().activity_schedule(
                    act_type_xmlid='mail.mail_activity_data_todo',
                    date_deadline=today,
                    summary=assigned_summary,
                    note=Markup(
                        '<p>%s <strong>%s</strong> %s <strong>%s</strong>.</p>'
                        '<p>%s <strong>%s</strong> %s</p>'
                    ) % (
                        _('Insurance policy'),
                        rec.insurance_policy_number or '-',
                        _('has been issued for'),
                        rec.vehicle_product_id.display_name or rec.fleet_vehicle_id.display_name or rec.sale_order_id.name or '-',
                        _('Please review the fetched insurance details, upload the RTO Application Number & PDF, and submit registration'),
                        rec.name or '-',
                        _('to RTO.'),
                    ),
                    user_id=activity_user.id,
                )
            rec.with_context(skip_state_lock=True).write({'rto_assigned_notified': True})

    def _send_customer_rto_ready_email(self, force_resend=False):
        """Send notification: send customer rto ready email."""
        template = self.env.ref('automobile_sales.mail_template_rto_ready_customer', raise_if_not_found=False)
        for rec in self:
            if rec.rto_ready_email_sent and not force_resend:
                continue
            if template and rec.partner_id.email:
                rec.company_id._send_automobile_mail(
                    template,
                    rec.id,
                    recipient_partner=rec.partner_id,
                    sender_user=rec.sale_order_id.user_id or self.env.user,
                    force_send=False,
                )
                rec.with_context(skip_state_lock=True).write({'rto_ready_email_sent': True})
                rec.message_post(body=_(
                    'RTO registration readiness email sent to %s (%s).',
                    rec.partner_id.display_name,
                    rec.partner_id.email,
                ))

    def action_send_rto_ready_email(self):
        """Send RTO registration readiness email to the customer manually (Draft stage only)."""
        self._check_rto_group()
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('RTO readiness email can only be sent while in Draft stage.'))
            if not rec.partner_id:
                raise ValidationError(_('Please select a Customer before sending the RTO readiness email.'))
            if not rec.partner_id.email:
                raise ValidationError(_(
                    'Customer %s does not have an email address configured.',
                    rec.partner_id.display_name,
                ))
            rec._send_customer_rto_ready_email(force_resend=True)
        return True

    def _ensure_fancy_number_record(self, initial_vals=None):
        """Ensure fancy number record exists and is synchronized with Job Card / Sales Order defaults."""
        FancyNumber = self.env['automobile.fancy.number'].sudo()
        for rec in self:
            _is_fancy, jc_req_no, jc_fee = rec._get_job_card_fancy_defaults()
            defaults = {}
            if jc_req_no:
                defaults['fancy_requested_no'] = jc_req_no
            if jc_fee:
                defaults['fancy_number_fee'] = jc_fee
            if initial_vals:
                defaults.update({k: v for k, v in initial_vals.items() if v is not None and v is not False})

            fancy = rec.sudo().fancy_number_id or FancyNumber.search([('rto_id', '=', rec.id)], limit=1)
            if not fancy:
                vals = {'rto_id': rec.id}
                vals.update(defaults)
                fancy = FancyNumber.create(vals)
            elif fancy.state != 'fallback_regular':
                backfill = {}
                if initial_vals and fancy.state in ('requested', 'auction_pending'):
                    if 'fancy_requested_no' in initial_vals and (fancy.fancy_requested_no or False) != (initial_vals['fancy_requested_no'] or False):
                        backfill['fancy_requested_no'] = initial_vals['fancy_requested_no']
                    if 'fancy_number_fee' in initial_vals and (fancy.fancy_number_fee or 0.0) != (initial_vals['fancy_number_fee'] or 0.0):
                        backfill['fancy_number_fee'] = initial_vals['fancy_number_fee']
                if not fancy.fancy_requested_no and defaults.get('fancy_requested_no') and 'fancy_requested_no' not in backfill:
                    backfill['fancy_requested_no'] = defaults['fancy_requested_no']
                if not fancy.fancy_number_fee and defaults.get('fancy_number_fee') and 'fancy_number_fee' not in backfill:
                    backfill['fancy_number_fee'] = defaults['fancy_number_fee']
                if backfill:
                    fancy.with_context(skip_state_lock=True).write(backfill)
            if rec.sudo().fancy_number_id != fancy:
                rec.sudo().with_context(skip_state_lock=True).write({'fancy_number_id': fancy.id})

    def _ensure_license_plate_record(self):
        """Ensure license plate record exists and is synchronized."""
        LicensePlate = self.env['automobile.license.plate'].sudo()
        for rec in self:
            rec_sudo = rec.sudo()
            plate = rec_sudo.license_plate_id or LicensePlate.search([('rto_id', '=', rec.id)], limit=1)
            if not plate:
                plate = LicensePlate.create({'rto_id': rec.id})
            if rec_sudo.license_plate_id != plate:
                rec_sudo.with_context(skip_state_lock=True).write({'license_plate_id': plate.id})

    @api.model_create_multi
    def create(self, vals_list):
        """Create records with automobile dealership defaults and validations."""
        if (
            not self.env.su
            and not self._is_rto_officer_user()
            and not self.env.user.has_group('automobile_sales.group_quality_inspector')
        ):
            raise AccessError(_('Only RTO Registration Officers can create RTO Registration records.'))
        SaleOrder = self.env['sale.order'].sudo()
        fancy_init_fields = (
            'fancy_requested_no',
            'fancy_booking_ref',
            'fancy_fee_paid_by',
            'fancy_number_fee',
            'fancy_allotment_doc',
            'fancy_allotment_filename',
        )
        cleaned = []
        fancy_inits = []
        seen_active_orders = set()
        for vals in vals_list:
            vals = self._normalize_vals(dict(vals))
            if not self.env.su and not self.env.context.get('skip_state_lock'):
                if vals.get('perm_reg_no') and vals.get('state', 'draft') != 'registration':
                    raise AccessError(_('Permanent Registration No. can only be set during the Registration stage.'))
            for pdf_field, fname_field in (
                ('rto_application_pdf', 'rto_application_filename'),
                ('road_tax_request_receipt_pdf', 'road_tax_request_receipt_filename'),
                ('road_tax_paid_receipt_pdf', 'road_tax_paid_receipt_filename'),
                ('insurance_policy_pdf', 'insurance_policy_filename'),
                ('rc_digital_copy', 'rc_digital_filename'),
            ):
                if pdf_field in vals and not vals[pdf_field] and fname_field not in vals:
                    vals[fname_field] = False
            vals.pop('fancy_status', None)
            fancy_init = {f: vals.pop(f) for f in fancy_init_fields if f in vals}
            if vals.get('sale_order_id'):
                order = SaleOrder.browse(vals['sale_order_id'])
                if vals.get('state', 'draft') != 'cancelled':
                    if order.id in seen_active_orders:
                        raise ValidationError(_(
                            'Multiple active RTO Registration records cannot be created for Sales Order %s.',
                            order.name,
                        ))
                    existing_rto = self.sudo().search([
                        ('sale_order_id', '=', order.id),
                        ('state', '!=', 'cancelled'),
                    ], limit=1)
                    if existing_rto:
                        raise ValidationError(_(
                            'Only one active RTO Registration is allowed per Sales Order. Sales Order %s already has %s.',
                            order.name,
                            existing_rto.name,
                        ))
                    seen_active_orders.add(order.id)
                if not vals.get('fleet_vehicle_id'):
                    vehicle = order.fleet_vehicle_id or order._assign_or_create_fleet_unit()
                    if vehicle:
                        vals['fleet_vehicle_id'] = vehicle.id
                if not vals.get('partner_id') and order.partner_id:
                    vals['partner_id'] = order.partner_id.id
                if not vals.get('vehicle_product_id') and order.vehicle_product_id:
                    vals['vehicle_product_id'] = order.vehicle_product_id.id
                job_card = order.job_card_id
                order_is_fancy = bool(order.is_fancy_number or (job_card.is_fancy_number if job_card else False))
                if 'is_fancy_number' not in vals and order_is_fancy:
                    vals['is_fancy_number'] = True
                if vals.get('is_fancy_number'):
                    if not fancy_init.get('fancy_requested_no'):
                        req_no = order.fancy_requested_no or (job_card.fancy_requested_no if job_card else False)
                        if req_no:
                            fancy_init['fancy_requested_no'] = req_no
                    if not fancy_init.get('fancy_number_fee'):
                        fee = order.fancy_number_fee or (job_card.fancy_number_fee if job_card else 0.0)
                        if fee:
                            fancy_init['fancy_number_fee'] = fee
            if vals.get('fleet_vehicle_id') and not vals.get('partner_id'):
                fv = self.env['fleet.vehicle'].sudo().browse(vals['fleet_vehicle_id'])
                if fv.exists():
                    owner = fv.customer_id or fv.sale_order_id.partner_id or fv.driver_id
                    if owner:
                        vals['partner_id'] = owner.id
            if vals.get('insurance_policy_id') and not vals.get('sale_order_id'):
                pol = self.env['automobile.insurance.policy'].sudo().browse(vals['insurance_policy_id'])
                if pol.exists():
                    if not vals.get('partner_id') and pol.partner_id:
                        vals['partner_id'] = pol.partner_id.id
                    if not vals.get('fleet_vehicle_id') and pol.fleet_vehicle_id:
                        vals['fleet_vehicle_id'] = pol.fleet_vehicle_id.id
                    if not vals.get('vehicle_product_id') and pol.vehicle_product_id:
                        vals['vehicle_product_id'] = pol.vehicle_product_id.id
            if not vals.get('rto_user_id'):
                default_rto_uid = (
                    (SaleOrder.browse(vals['sale_order_id']).rto_user_id.id if vals.get('sale_order_id') else False)
                    or self._default_rto_user_id()
                )
                if default_rto_uid:
                    vals['rto_user_id'] = default_rto_uid
            if not vals.get('name') or vals.get('name') == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('automobile.rto.registration') or _('New')
            cleaned.append(vals)
            fancy_inits.append(fancy_init)
        records = super().create(cleaned)
        for rec, fancy_init in zip(records, fancy_inits):
            order = rec.sale_order_id.sudo()
            if order and rec.state != 'cancelled':
                if not rec.fleet_vehicle_id:
                    vehicle = order.fleet_vehicle_id or order._assign_or_create_fleet_unit()
                    if vehicle:
                        rec.sudo().with_context(skip_state_lock=True).write({'fleet_vehicle_id': vehicle.id})
                if not order.rto_id or order.rto_id.state == 'cancelled':
                    order.write({'rto_id': rec.id})
                out_pickings = order.picking_ids.filtered(
                    lambda p: p.picking_type_code == 'outgoing' and p.state != 'cancel' and not p.automobile_rto_id
                )
                if out_pickings:
                    out_pickings.sudo().write({'automobile_rto_id': rec.id})
            if rec.is_fancy_number:
                rec._ensure_fancy_number_record(initial_vals=fancy_init)
        records._sync_fleet_vehicle_rto()
        return records

    def _sync_fleet_vehicle_rto(self):
        """Link this RTO Registration onto its Fleet Vehicle if none is active, or replace a cancelled one."""
        for rec in self:
            if rec.state == 'cancelled':
                continue
            vehicle = rec.fleet_vehicle_id
            if not vehicle:
                continue
            current = vehicle.rto_id
            if not current or current == rec or current.state == 'cancelled':
                if current != rec:
                    vehicle.sudo().with_context(skip_fleet_product_sync=True).write({
                        'rto_id': rec.id,
                    })

    def write(self, vals):
        """Update records while enforcing dealership workflow locks and syncs."""
        vals = self._normalize_vals(dict(vals))
        for pdf_field, fname_field in (
            ('rto_application_pdf', 'rto_application_filename'),
            ('road_tax_request_receipt_pdf', 'road_tax_request_receipt_filename'),
            ('road_tax_paid_receipt_pdf', 'road_tax_paid_receipt_filename'),
            ('insurance_policy_pdf', 'insurance_policy_filename'),
            ('rc_digital_copy', 'rc_digital_filename'),
        ):
            if pdf_field in vals and not vals[pdf_field] and fname_field not in vals:
                vals[fname_field] = False
        old_vehicles = (
            {rec.id: rec.fleet_vehicle_id for rec in self}
            if 'fleet_vehicle_id' in vals
            else {}
        )
        if not self.env.context.get('skip_state_lock') and not self.env.su:
            self._check_rto_group()
            written = set(vals.keys()) - _RTO_SYSTEM_WRITE_FIELDS
            is_mgr = self.env.user.has_group('automobile_sales.group_automobile_sales_manager')
            is_rto_officer = self._is_rto_officer_user()
            is_admin = (
                self.env.user.has_group('automobile_sales.group_automobile_admin')
                or self.env.user.has_group('base.group_system')
            )
            if written:
                for rec in self:
                    if 'perm_reg_no' in vals:
                        if rec.state != 'registration':
                            raise AccessError(_(
                                'Permanent Registration No. can only be edited during the Registration stage on %s.',
                                rec.name,
                            ))
                        if rec.perm_reg_no and vals.get('perm_reg_no') != rec.perm_reg_no:
                            raise AccessError(_(
                                'Permanent Registration No. (%s) is already saved on %s and cannot be modified.',
                                rec.perm_reg_no,
                                rec.name,
                            ))
                    if rec.state == 'submitted':
                        allowed = {
                            'notes',
                            'registration_date',
                            'road_tax_amount',
                            'road_tax_request_receipt_pdf',
                            'road_tax_request_receipt_filename',
                            'rto_office',
                            'application_no',
                            'rto_application_pdf',
                            'rto_application_filename',
                        }
                        if is_mgr:
                            allowed.add('rto_user_id')
                        if not (written <= allowed):
                            raise AccessError(_(
                                'RTO Registration %s is in Submitted to RTO stage. Only RTO details, Road Tax amount/challan, and Notes can be edited.',
                                rec.name,
                            ))
                    elif rec.state == 'payment_requested':
                        allowed = {
                            'notes',
                            'road_tax_request_receipt_pdf',
                            'road_tax_request_receipt_filename',
                        }
                        if is_mgr:
                            allowed |= {'road_tax_amount', 'road_tax_payment_ref', 'rto_user_id'}
                        if not (written <= allowed):
                            raise AccessError(_(
                                'RTO Registration %s is awaiting Sales Manager payment approval.',
                                rec.name,
                            ))
                    elif rec.state == 'payment_initiated':
                        allowed = {
                            'notes',
                            'road_tax_paid_receipt_pdf',
                            'road_tax_paid_receipt_filename',
                        }
                        if is_mgr:
                            allowed |= {'road_tax_payment_ref', 'rto_user_id'}
                        if not (written <= allowed):
                            raise AccessError(_(
                                'RTO Registration %s is in Payment Initiated stage. Upload the Paid Road Tax Receipt PDF to proceed to Registration.',
                                rec.name,
                            ))
                    elif rec.state == 'registration':
                        if is_rto_officer:
                            allowed = {
                                'notes',
                                'perm_reg_no',
                                'registration_date',
                                'rto_office',
                                'application_no',
                                'rto_application_pdf',
                                'rto_application_filename',
                                'road_tax_paid_receipt_pdf',
                                'road_tax_paid_receipt_filename',
                            }
                        else:
                            allowed = {'notes'}
                        if is_mgr:
                            allowed.add('rto_user_id')
                        if not (written <= allowed):
                            raise AccessError(_(
                                'Only an RTO Registration Officer can update vehicle registration details during Registration stage for %s.',
                                rec.name,
                            ))
                    elif rec.state == 'registered':
                        rc_fields = {
                            'rc_number',
                            'rc_issue_date',
                            'rc_valid_upto',
                            'rc_digital_copy',
                            'rc_digital_filename',
                            'rc_notes',
                        }
                        if is_rto_officer:
                            allowed = {
                                'notes',
                                'rto_office',
                                'application_no',
                                'rto_application_pdf',
                                'rto_application_filename',
                                'road_tax_paid_receipt_pdf',
                                'road_tax_paid_receipt_filename',
                            }
                            if rec.rc_state == 'pending' or is_admin:
                                allowed |= rc_fields
                        else:
                            allowed = {'notes'}
                        if is_mgr:
                            allowed |= {'road_tax_payment_ref', 'rto_user_id'}
                        if not (written <= allowed):
                            raise AccessError(_(
                                'Only an RTO Registration Officer can update RC Book and registration details for %s.',
                                rec.name,
                            ))
                    elif rec.state != 'draft':
                        allowed = {'notes'}
                        if rec.state == 'completed' and is_admin:
                            allowed |= {
                                'rc_number',
                                'rc_issue_date',
                                'rc_valid_upto',
                                'rc_digital_copy',
                                'rc_digital_filename',
                                'rc_notes',
                            }
                        if not (written <= allowed):
                            raise AccessError(_(
                                'RTO Registration %s is locked once Completed or Cancelled. Only the Notes field can be updated.',
                                rec.name,
                            ))
        if 'is_fancy_number' in vals and not vals['is_fancy_number']:
            for rec in self:
                if rec.fancy_number_id and rec.fancy_number_id.state == 'allotted':
                    raise UserError(_(
                        'Cannot disable Fancy / Choice Number on %s after it has already been allotted.',
                        rec.name,
                    ))
        fancy_write_vals = {}
        if 'fancy_requested_no' in vals:
            fancy_write_vals['fancy_requested_no'] = vals.pop('fancy_requested_no')
        if 'fancy_number_fee' in vals:
            fee_val = vals.pop('fancy_number_fee') or 0.0
            if fee_val < 0:
                raise ValidationError(_('Fancy Number Fee cannot be negative.'))
            fancy_write_vals['fancy_number_fee'] = fee_val
        res = super().write(vals)
        if vals.get('is_fancy_number') or fancy_write_vals:
            self.filtered('is_fancy_number')._ensure_fancy_number_record(
                initial_vals=fancy_write_vals or None,
            )
        if 'is_fancy_number' in vals and not vals['is_fancy_number']:
            to_unlink = self.mapped('fancy_number_id').filtered(lambda f: f.state != 'allotted')
            if to_unlink:
                self.with_context(skip_state_lock=True).write({'fancy_number_id': False})
                to_unlink.sudo().unlink()
            self._remove_unbilled_fancy_so_line()
        if {
            'rto_application_pdf',
            'rto_application_filename',
            'road_tax_request_receipt_pdf',
            'road_tax_request_receipt_filename',
            'road_tax_paid_receipt_pdf',
            'road_tax_paid_receipt_filename',
            'application_no',
            'state',
        } & set(vals):
            self._check_required_rto_documents()
        if {'rc_digital_copy', 'rc_digital_filename', 'rc_state'} & set(vals):
            self._validate_rc_pdf()
        if 'rto_fee_paid' in vals:
            self.filtered(lambda r: r.state not in ('draft', 'cancelled'))._sync_charges_to_sale_order()
        if 'fleet_vehicle_id' in vals:
            for rec in self:
                old_veh = old_vehicles.get(rec.id)
                if old_veh and old_veh != rec.fleet_vehicle_id and old_veh.rto_id == rec:
                    old_veh.sudo().with_context(skip_fleet_product_sync=True).write({
                        'rto_id': False,
                    })
            self._sync_fleet_vehicle_rto()
        return res

    def _remove_unbilled_fancy_so_line(self):
        """Internal helper to remove unbilled fancy so line."""
        for rec in self:
            order = rec.sale_order_id
            if not order or order.state == 'cancel':
                continue
            fancy_lines = order.order_line.filtered(
                lambda l: not l.display_type and l.automobile_line_type == 'fancy_number' and l.qty_invoiced == 0
            )
            if fancy_lines:
                was_locked = bool(order.locked)
                if was_locked:
                    order.sudo().write({'locked': False})
                try:
                    fancy_lines.sudo().unlink()
                finally:
                    if was_locked:
                        order.sudo().write({'locked': True})

    def _sync_charges_to_sale_order(self):
        """Sync RTO Registration Fee and company-paid allotted Fancy Number Fee to Sales Order lines."""
        for rec in self:
            order = rec.sale_order_id
            if not order or order.state == 'cancel':
                continue
            if rec.rto_fee_paid > 0:
                label = (
                    _('RTO Registration Charges (%s)', rec.perm_reg_no)
                    if rec.perm_reg_no
                    else _('RTO Registration Charges')
                )
                order.sudo().with_context(skip_line_approval_reset=True)._upsert_automobile_charge_line(
                    'rto_charge',
                    'rto_charge',
                    label,
                    rec.rto_fee_paid,
                    sequence=40,
                )
            if (
                rec.is_fancy_number
                and rec.fancy_status == 'allotted'
                and rec.fancy_fee_paid_by == 'dealership'
                and rec.fancy_number_fee > 0
            ):
                fancy_label = _(
                    'Fancy / Choice Number Fee (%s)',
                    rec.perm_reg_no or rec.fancy_requested_no or rec.name,
                )
                order.sudo().with_context(skip_line_approval_reset=True)._upsert_automobile_charge_line(
                    'fancy_number',
                    'fancy_number',
                    fancy_label,
                    rec.fancy_number_fee,
                    sequence=42,
                )

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        """Enforce deletion rule: draft only."""
        if any(rec.state != 'draft' for rec in self):
            raise UserError(_('RTO Registration records cannot be deleted when not in Draft state.'))

    def _check_delivery_vehicles_in_stock(self):
        """Validate constraints on delivery vehicles in stock."""
        for rec in self:
            if not rec.is_delivery_vehicle_in_stock:
                raise UserError(_(
                    'All vehicles in the Delivery Order for %s must have on-hand stock before submitting or registering RTO %s.',
                    rec.sale_order_id.name or rec.name,
                    rec.name,
                ))

    def _check_insurance_and_payment_ready(self):
        """Validate constraints on insurance and payment ready."""
        for rec in self:
            order = rec.sale_order_id.sudo()
            if order and order.is_automobile_order:
                if not order.insurance_policy_id or order.insurance_policy_id.state != 'issued':
                    raise UserError(_(
                        'Vehicle Insurance Policy must be marked Issued before processing RTO Registration %s for %s.',
                        rec.name,
                        order.name,
                    ))
                if order.needs_order_change_approval:
                    raise UserError(_(
                        'Sales Order %s has pending Sales Manager / Customer revision approval. Obtain approval before processing RTO Registration %s.',
                        order.name,
                        rec.name,
                    ))
            else:
                if not rec.partner_id:
                    raise UserError(_(
                        'Please select a Customer before processing standalone RTO Registration %s.',
                        rec.name,
                    ))
                if not rec.fleet_vehicle_id and not rec.vehicle_product_id:
                    raise UserError(_(
                        'Please select a Vehicle Variant or Fleet Vehicle (VIN) before processing standalone RTO Registration %s.',
                        rec.name,
                    ))
                if not rec.is_insurance_ready:
                    raise UserError(_(
                        'Please link an Issued Insurance Policy or enter Insurance Company and Insurance Number before processing RTO Registration %s.',
                        rec.name,
                    ))

    # --- Core RTO Actions ---
    def action_submit_rto(self):
        """Submit RTO record (draft -> submitted) so assigned RTO member can request Road Tax payment."""
        self._check_rto_group()
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('Only Draft RTO registrations can be submitted to RTO.'))
            missing_fields = []
            if not rec.partner_id:
                missing_fields.append(_('Customer'))
            if not rec.fleet_vehicle_id:
                missing_fields.append(_('Fleet Vehicle (VIN)'))
            if not rec.parent_fleet_model_id:
                missing_fields.append(_('Parent Model'))
            if not rec.fleet_model_id:
                missing_fields.append(_('Vehicle Variant'))
            if not (rec.rto_office and rec.rto_office.strip()):
                missing_fields.append(_('RTO Office'))
            if not (rec.application_no and rec.application_no.strip()):
                missing_fields.append(_('RTO Application Number'))
            if not rec.rto_application_pdf:
                missing_fields.append(_('RTO Application (PDF)'))
            if not rec.attachment_ids:
                missing_fields.append(_('ID Proof'))
            if missing_fields:
                raise ValidationError(_(
                    'The following fields are required in the Draft stage before submitting RTO Registration %s:\n- %s',
                    rec.name,
                    '\n- '.join(missing_fields),
                ))
        self._check_insurance_and_payment_ready()
        self._check_delivery_vehicles_in_stock()
        for rec in self:
            rec._validate_pdf_binary(
                rec.rto_application_pdf,
                rec.rto_application_filename,
                _('RTO Application PDF'),
            )
            if rec.perm_reg_no:
                rec._check_perm_reg_no()
            updates = {'state': 'submitted'}
            if not rec.rto_user_id:
                updates['rto_user_id'] = self.env.user.id
            rec.with_context(skip_state_lock=True).write(updates)
            rec.sudo().activity_feedback(['mail.mail_activity_data_todo'])
            rec._sync_charges_to_sale_order()
            rec.message_post(body=_(
                'RTO Registration %s moved to Submitted to RTO by %s. Request Road Tax payment to proceed.',
                rec.name,
                self.env.user.name,
            ))
        return True

    @api.model
    def _default_rto_user_id(self):
        """Return default active RTO Officer (preferring dedicated RTO Registration Team members)."""
        rto_group = self.env.ref('automobile_sales.group_rto_registration', raise_if_not_found=False)
        if not rto_group:
            return False
        candidates = self.env['res.users'].sudo().search([
            ('active', '=', True),
            ('share', '=', False),
            ('all_group_ids', 'in', [rto_group.id]),
        ], order='id asc')
        dedicated = candidates.filtered(
            lambda u: not u._is_system() and not u.has_group('automobile_sales.group_automobile_sales_manager')
        )
        if dedicated:
            return dedicated[:1].id
        non_sys = candidates.filtered(lambda u: not u._is_system())
        if non_sys:
            return non_sys[:1].id
        return candidates[:1].id if candidates else False

    def _get_assigned_rto_officer(self):
        """Return assigned RTO Officer (falling back to default active RTO Officer)."""
        self.ensure_one()
        if self.rto_user_id and self.rto_user_id.active:
            return self.rto_user_id
        default_uid = self._default_rto_user_id()
        return self.env['res.users'].sudo().browse(default_uid) if default_uid else self.env['res.users']

    def _get_road_tax_manager(self):
        """Resolve the Dealership Sales Manager responsible for approving Road Tax payment."""
        self.ensure_one()
        order = self.sudo().sale_order_id
        if order and order.manager_approved_by_id and order.manager_approved_by_id.active:
            return order.manager_approved_by_id
        mgr_group = self.env.ref('automobile_sales.group_automobile_sales_manager', raise_if_not_found=False)
        if mgr_group:
            candidates = self.env['res.users'].sudo().search([
                ('active', '=', True),
                ('share', '=', False),
                ('all_group_ids', 'in', [mgr_group.id]),
            ], order='id asc')
            non_sys = candidates.filtered(lambda u: not u._is_system())
            if non_sys:
                return non_sys[:1]
            if candidates:
                return candidates[:1]
        return self.env.user

    def action_request_road_tax_payment(self):
        """Assigned RTO member requests Road Tax payment approval from Sales Manager (submitted -> payment_requested)."""
        self._check_rto_group()
        template = self.env.ref('automobile_sales.mail_template_rto_road_tax_payment_request_manager', raise_if_not_found=False)
        today = fields.Date.context_today(self)
        now = fields.Datetime.now()
        for rec in self:
            if rec.state != 'submitted':
                raise UserError(_(
                    'Road Tax payment can only be requested while RTO Registration %s is Submitted to RTO.',
                    rec.name,
                ))
            if rec.road_tax_payment_state in ('requested', 'payment_initiated', 'completed'):
                raise UserError(_(
                    'Road Tax payment for %s is already "%s".',
                    rec.name,
                    dict(rec._fields['road_tax_payment_state'].selection).get(rec.road_tax_payment_state),
                ))
            if not rec.road_tax_amount or rec.road_tax_amount <= 0:
                raise UserError(_('Please enter the Road Tax Amount (> 0) before requesting payment for %s.', rec.name))
            if rec.road_tax_request_receipt_pdf:
                rec._validate_pdf_binary(
                    rec.road_tax_request_receipt_pdf,
                    rec.road_tax_request_receipt_filename,
                    _('Road Tax Request Receipt PDF'),
                )
            rec.with_context(skip_state_lock=True).write({
                'state': 'payment_requested',
                'road_tax_payment_state': 'requested',
                'road_tax_requested_by_id': self.env.user.id,
                'road_tax_requested_date': now,
            })
            mgr_user = rec._get_road_tax_manager()
            ref_label = rec.sudo().sale_order_id.name or rec.partner_id.display_name
            req_summary = (
                _('Approve & Pay Road Tax: %s (%s)', rec.name, ref_label)
                if ref_label
                else _('Approve & Pay Road Tax: %s', rec.name)
            )
            rec.sudo().activity_schedule(
                act_type_xmlid='mail.mail_activity_data_todo',
                date_deadline=today,
                summary=req_summary,
                note=Markup(
                    '<p>%s <strong>%s</strong> %s <strong>%s</strong> (%s %s).</p>'
                ) % (
                    _('Assigned RTO member'),
                    self.env.user.display_name or '-',
                    _('requested Road Tax payment for'),
                    rec.name or '-',
                    f'{rec.road_tax_amount:,.2f}',
                    rec.currency_id.name or '',
                ),
                user_id=mgr_user.id,
            )
            email_sent_to = False
            if template and mgr_user:
                recipient_partner = mgr_user.partner_id
                target_email = mgr_user.email or recipient_partner.email
                if target_email:
                    rec.company_id._send_automobile_mail(
                        template,
                        rec.id,
                        recipient_partner=recipient_partner if recipient_partner.email else None,
                        email_to=None if recipient_partner.email else target_email,
                        sender_user=self.env.user,
                        force_send=False,
                    )
                    email_sent_to = mgr_user.name
            if email_sent_to:
                rec.message_post(body=_(
                    'Road Tax payment request (%s %s) submitted by %s for Sales Manager approval. Email notification sent to %s.',
                    rec.road_tax_amount,
                    rec.currency_id.name or '',
                    self.env.user.name,
                    email_sent_to,
                ))
            else:
                rec.message_post(body=_(
                    'Road Tax payment request (%s %s) submitted by %s for Sales Manager approval.',
                    rec.road_tax_amount,
                    rec.currency_id.name or '',
                    self.env.user.name,
                ))
        return True

    def _create_road_tax_account_payment(self):
        """Create and post an outbound account.payment to the assigned RTO member for the approved Road Tax."""
        self.ensure_one()
        if self.road_tax_payment_id and self.road_tax_payment_id.state != 'cancel':
            return self.road_tax_payment_id
        company = self.company_id or self.env.company
        Journal = self.env['account.journal'].sudo().with_company(company)
        journal = Journal.search([
            ('company_id', '=', company.id),
            ('type', 'in', ('bank', 'cash')),
        ], limit=1)
        if not journal:
            raise UserError(_(
                'No Bank or Cash journal is configured for company %s to create the Road Tax payment.',
                company.name,
            ))
        method_line = (
            journal.outbound_payment_method_line_ids.filtered(lambda l: l.code == 'manual')[:1]
            or journal.outbound_payment_method_line_ids[:1]
        )
        partner = (
            self.rto_user_id.partner_id
            or self.env.user.partner_id
        )
        memo = f'{self.name} ({self.sale_order_id.name}) - Road Tax' if self.sale_order_id else f'{self.name} - Road Tax'
        pay_vals = {
            'company_id': company.id,
            'payment_type': 'outbound',
            'partner_type': 'supplier',
            'partner_id': partner.id,
            'amount': self.road_tax_amount,
            'currency_id': self.currency_id.id or company.currency_id.id,
            'date': fields.Date.context_today(self),
            'journal_id': journal.id,
            'memo': memo,
        }
        if method_line:
            pay_vals['payment_method_line_id'] = method_line.id
        payment = self.env['account.payment'].sudo().with_company(company).create(pay_vals)
        payment.action_post()
        return payment

    def action_approve_and_initiate_road_tax_payment(self):
        """Sales Manager approves Road Tax request, creates & pays account.payment, and moves RTO to Payment Initiated."""
        if not self.env.user.has_group('automobile_sales.group_automobile_sales_manager'):
            raise AccessError(_('Only a Sales Manager can approve and initiate Road Tax payment.'))
        today = fields.Date.context_today(self)
        now = fields.Datetime.now()
        for rec in self:
            if rec.state != 'payment_requested':
                raise UserError(_('RTO Registration %s must be in Payment Requested stage before approval.', rec.name))
            payment = rec._create_road_tax_account_payment()
            rec.with_context(skip_state_lock=True).write({
                'state': 'payment_initiated',
                'road_tax_payment_state': 'payment_initiated',
                'road_tax_payment_id': payment.id,
                'road_tax_payment_ref': rec.road_tax_payment_ref or payment.name,
                'road_tax_approved_by_id': self.env.user.id,
                'road_tax_approved_date': now,
            })
            rec.sudo().activity_feedback(['mail.mail_activity_data_todo'])
            if rec.rto_user_id:
                rec.sudo().activity_schedule(
                    act_type_xmlid='mail.mail_activity_data_todo',
                    date_deadline=today,
                    summary=_('Upload Road Tax Receipt & Start Registration: %s', rec.name),
                    note=Markup(
                        '<p>%s <strong>%s</strong> %s <strong>%s</strong> (%s %s).</p>'
                        '<p>%s <strong>%s</strong> %s</p>'
                    ) % (
                        _('Sales Manager'),
                        self.env.user.display_name or '-',
                        _('approved the Road Tax request and posted payment'),
                        payment.name or '-',
                        f'{rec.road_tax_amount:,.2f}',
                        rec.currency_id.name or '',
                        _('Please upload the Paid Road Tax Receipt (PDF) and move'),
                        rec.name or '-',
                        _('to Registration.'),
                    ),
                    user_id=rec.rto_user_id.id,
                )
            rec.message_post(body=_(
                'Approved: Road Tax payment (%s %s) created and paid (%s) by Sales Manager %s for RTO member %s.',
                rec.road_tax_amount,
                rec.currency_id.name or '',
                payment.name,
                self.env.user.name,
                (rec.rto_user_id.name or self.env.user.name),
            ))
        return True

    def action_move_to_registration(self):
        """Upload Paid Road Tax Receipt PDF, move to Registration stage, and email the assigned RTO Officer."""
        self._check_rto_group()
        template = self.env.ref('automobile_sales.mail_template_rto_moved_to_registration_officer', raise_if_not_found=False)
        for rec in self:
            if rec.state != 'payment_initiated':
                raise UserError(_(
                    'RTO Registration %s must be in Payment Initiated stage before moving to Registration.',
                    rec.name,
                ))
            if not rec.road_tax_paid_receipt_pdf:
                raise UserError(_(
                    'Please upload the Paid Road Tax Receipt (PDF) before moving %s to Registration.',
                    rec.name,
                ))
            rec._validate_pdf_binary(
                rec.road_tax_paid_receipt_pdf,
                rec.road_tax_paid_receipt_filename,
                _('Paid Road Tax Receipt PDF'),
            )
            rto_officer = rec._get_assigned_rto_officer()
            updates = {
                'state': 'registration',
                'road_tax_payment_state': 'completed',
            }
            if not rec.rto_user_id and rto_officer:
                updates['rto_user_id'] = rto_officer.id
            rec.with_context(skip_state_lock=True).write(updates)
            rec.sudo().activity_feedback(['mail.mail_activity_data_todo'])
            email_sent_to = False
            if template and rto_officer:
                recipient_partner = rto_officer.partner_id
                target_email = rto_officer.email or recipient_partner.email
                if target_email:
                    rec.company_id._send_automobile_mail(
                        template,
                        rec.id,
                        recipient_partner=recipient_partner if recipient_partner.email else None,
                        email_to=None if recipient_partner.email else target_email,
                        sender_user=self.env.user,
                        force_send=False,
                    )
                    email_sent_to = rto_officer.name
            if email_sent_to:
                rec.message_post(body=_(
                    'Paid Road Tax Receipt uploaded and RTO Registration %s moved to Registration by %s. Notification email sent to RTO Officer %s.',
                    rec.name,
                    self.env.user.name,
                    email_sent_to,
                ))
            else:
                rec.message_post(body=_(
                    'Paid Road Tax Receipt uploaded and RTO Registration %s moved to Registration by %s.',
                    rec.name,
                    self.env.user.name,
                ))
        return True

    def action_mark_registered(self):
        """Assign Permanent Reg No. (registration -> registered), update fleet unit, create HSRP Plate and RC Book."""
        self._check_rto_officer_only(_('Vehicle Registration (Mark Registered)'))
        self._check_insurance_and_payment_ready()
        self._check_delivery_vehicles_in_stock()
        reg_state = self.env.ref('fleet.fleet_vehicle_state_registered', raise_if_not_found=False)
        for rec in self:
            if rec.state != 'registration':
                raise UserError(_('RTO Registration %s must be in Registration stage before marking Registered.', rec.name))
            today = fields.Date.context_today(rec)
            if rec.is_fancy_number:
                if rec.fancy_status not in ('allotted', 'fallback_regular'):
                    status_label = dict(rec._fields['fancy_status'].selection).get(rec.fancy_status, rec.fancy_status)
                    raise UserError(_(
                        'Fancy number request for %s is still "%s". Confirm Fancy Allotted or Fallback to Regular before marking Registered.',
                        rec.name,
                        status_label,
                    ))
                if rec.fancy_status == 'allotted' and rec.fancy_fee_paid_by == 'dealership' and rec.fancy_number_fee <= 0:
                    raise UserError(_(
                        'Please enter the Fancy Number Fee paid by the dealership for %s so it can be billed on the Sales Order.',
                        rec.name,
                    ))
            if not (rec.perm_reg_no and rec.perm_reg_no.strip()):
                raise UserError(_('Please enter the Permanent Registration No. before marking %s as Registered.', rec.name))
            rec._check_perm_reg_no()
            plate = rec.perm_reg_no.strip().upper()
            updates = {
                'state': 'registered',
                'perm_reg_no': plate,
                'registration_date': rec.registration_date or today,
            }
            if not rec.rto_user_id:
                updates['rto_user_id'] = self.env.user.id
            updates['rc_state'] = 'pending'
            if not rec.rc_issue_date:
                updates['rc_issue_date'] = today
            if not rec.rc_valid_upto:
                rc_issue = updates.get('rc_issue_date') or rec.rc_issue_date or today
                updates['rc_valid_upto'] = fields.Date.add(rc_issue, years=15)
            rec.with_context(skip_state_lock=True).write(updates)
            if rec.fleet_vehicle_id:
                fleet_vals = {'license_plate': plate, 'acquisition_date': today}
                if reg_state:
                    fleet_vals['state_id'] = reg_state.id
                rec.fleet_vehicle_id.sudo().with_context(
                    skip_fleet_product_sync=True,
                    allow_fleet_stage_transition=True,
                ).write(fleet_vals)
            rec._sync_charges_to_sale_order()
            rec.sudo()._ensure_license_plate_record()
            lp = rec.sudo().license_plate_id
            if rec.company_id.automobile_hsrp_vendor_id and lp.state == 'not_ordered':
                lp.action_order_plate()
            rec.message_post(body=_(
                'RTO Registered with plate %s by %s. License Plate (%s) created and RC Book tab unlocked.',
                plate,
                self.env.user.name,
                lp.name,
            ))
            lp._send_customer_plate_email()
        return True

    def _validate_rto_completion_documents(self):
        """Validate RTO Office, Application No/PDF, and Paid Road Tax Receipt PDF required for RTO completion."""
        for rec in self:
            if not (rec.rto_office and rec.rto_office.strip()):
                raise UserError(_('Please enter the RTO Office before completing RTO Registration %s.', rec.name))
            if not (rec.application_no and rec.application_no.strip()):
                raise UserError(_('Please enter the RTO Application Number before completing RTO Registration %s.', rec.name))
            if not rec.rto_application_pdf:
                raise UserError(_('Please upload the RTO Application (PDF) before completing RTO Registration %s.', rec.name))
            rec._validate_pdf_binary(
                rec.rto_application_pdf,
                rec.rto_application_filename,
                _('RTO Application PDF'),
            )
            if not rec.road_tax_paid_receipt_pdf:
                raise UserError(_('Paid Road Tax Receipt (PDF) is required before completing %s.', rec.name))
            rec._validate_pdf_binary(
                rec.road_tax_paid_receipt_pdf,
                rec.road_tax_paid_receipt_filename,
                _('Paid Road Tax Receipt PDF'),
            )

    def action_rc_digital_issued(self):
        """Mark the RC Book tab as Digital RC Issued and automatically complete RTO Registration."""
        self._check_rto_officer_only(_('Digital RC Issuance'))
        for rec in self:
            if rec.state not in ('registered', 'completed'):
                raise UserError(_('RTO Registration must be in Registered or Completed state before issuing Digital RC.'))
            if rec.rc_state != 'pending':
                raise UserError(_('RC Book for %s is already marked Digital RC Issued.', rec.name))
            missing_fields = []
            if not rec.partner_id:
                missing_fields.append(_('Customer'))
            if not rec.vehicle_product_id:
                missing_fields.append(_('Vehicle Variant'))
            if not rec.fleet_vehicle_id:
                missing_fields.append(_('Fleet Vehicle (VIN)'))
            if not (rec.perm_reg_no and rec.perm_reg_no.strip()):
                missing_fields.append(_('Permanent Registration No.'))
            if not (rec.rc_number and rec.rc_number.strip()):
                missing_fields.append(_('RC Number'))
            if not rec.rc_issue_date:
                missing_fields.append(_('RC Issue Date'))
            if not rec.rc_valid_upto:
                missing_fields.append(_('RC Valid Upto'))
            if not rec.rc_digital_copy:
                missing_fields.append(_('RC Document (PDF)'))
            if missing_fields:
                raise ValidationError(_(
                    'The following fields are required before marking RC Book on %s as Digital RC Issued:\n- %s',
                    rec.name,
                    '\n- '.join(missing_fields),
                ))
            rec._validate_rc_pdf()
            auto_complete = rec.state == 'registered'
            if auto_complete:
                rec._validate_rto_completion_documents()
            rc_no = rec.rc_number.strip().upper()
            updates = {
                'rc_state': 'digital_issued',
                'rc_number': rc_no,
            }
            if auto_complete:
                updates['state'] = 'completed'
                updates['road_tax_payment_state'] = 'completed'
            rec.with_context(skip_state_lock=True).write(updates)
            if auto_complete:
                rec.sudo().activity_feedback(['mail.mail_activity_data_todo'])
                rec.message_post(body=_(
                    'Digital RC issued (RC No: %s, Valid Upto: %s) by %s. RTO Registration %s is automatically marked Completed.',
                    rc_no,
                    rec.rc_valid_upto,
                    self.env.user.name,
                    rec.name,
                ))
                rec.sudo()._ensure_license_plate_record()
                if rec.sale_order_id:
                    rec.sale_order_id.sudo()._sync_automobile_delivery_readiness()
                rec._send_salesperson_rto_completed_email()
            else:
                rec.message_post(body=_(
                    'Digital RC issued (RC No: %s, Valid Upto: %s) by %s.',
                    rc_no,
                    rec.rc_valid_upto,
                    self.env.user.name,
                ))
        return True

    def action_complete_rto(self):
        """Complete RTO Registration once Digital RC is issued (HSRP fitment is gated before vehicle delivery)."""
        self._check_rto_officer_only(_('RTO Registration Completion'))
        for rec in self:
            if rec.state != 'registered':
                raise UserError(_('RTO Registration %s must be Registered (with Digital RC issued) before marking Completed.', rec.name))
            if rec.rc_state != 'digital_issued' or not rec.rc_digital_copy:
                raise UserError(_('Digital RC must be issued in the RC Book tab before completing RTO Registration %s.', rec.name))
            rec._validate_rto_completion_documents()
            rec.with_context(skip_state_lock=True).write({
                'state': 'completed',
                'road_tax_payment_state': 'completed',
            })
            rec.sudo().activity_feedback(['mail.mail_activity_data_todo'])
            rec.message_post(body=_(
                'RTO details, Application PDF (%s), and Digital RC verified; RTO Registration %s marked Completed by %s.',
                rec.application_no,
                rec.name,
                self.env.user.name,
            ))
            rec.sudo()._ensure_license_plate_record()
            if rec.sale_order_id:
                rec.sale_order_id.sudo()._sync_automobile_delivery_readiness()
            rec._send_salesperson_rto_completed_email()
        return True

    def _get_responsible_salesperson(self):
        """Return the Salesperson responsible for the linked Sales Order."""
        self.ensure_one()
        order = self.sudo().sale_order_id
        if not order:
            return self.env['res.users']
        return order.user_id or (order.job_card_id.user_id if order.job_card_id else self.env['res.users'])

    @api.model
    def _get_sales_managers(self):
        """Return active internal users in the Sales Manager group."""
        mgr_group = self.env.ref('automobile_sales.group_automobile_sales_manager', raise_if_not_found=False)
        if not mgr_group:
            return self.env['res.users']
        return self.env['res.users'].sudo().search([
            ('active', '=', True),
            ('share', '=', False),
            ('all_group_ids', 'in', [mgr_group.id]),
        ])

    def _send_salesperson_rto_completed_email(self):
        """Email the responsible Salesperson and Sales Manager(s) when RTO Registration completes."""
        template = self.env.ref('automobile_sales.mail_template_rto_completed_salesperson', raise_if_not_found=False)
        if not template:
            return
        for rec in self:
            salesperson = rec._get_responsible_salesperson()
            sales_managers = rec._get_sales_managers()
            if rec.sale_order_id and rec.sale_order_id.sudo().manager_approved_by_id:
                sales_managers |= rec.sale_order_id.sudo().manager_approved_by_id
            recipients = (salesperson | sales_managers).filtered(lambda u: u.active and not u.share)
            sent_emails = set()
            notified_names = []
            for user_rec in recipients:
                recipient_partner = user_rec.partner_id
                target_email = (recipient_partner.email or user_rec.email or '').strip()
                if not target_email or target_email.casefold() in sent_emails:
                    continue
                rec.company_id._send_automobile_mail(
                    template.with_context(rto_recipient_name=user_rec.name),
                    rec.id,
                    recipient_partner=recipient_partner if recipient_partner.email else None,
                    email_to=None if recipient_partner.email else target_email,
                    sender_user=self.env.user,
                    force_send=False,
                )
                sent_emails.add(target_email.casefold())
                notified_names.append(user_rec.name)
            if notified_names:
                msg = _(
                    'RTO Completed notification email sent to Salesperson / Sales Manager (%s).',
                    ', '.join(notified_names),
                )
                rec.sudo().message_post(body=msg)
                if rec.sale_order_id:
                    rec.sale_order_id.sudo().message_post(body=msg)

    def copy(self, default=None):
        """Handle copy."""
        raise UserError(_(
            'RTO Registration records cannot be duplicated. Only one active RTO Registration is allowed per Sales Order.'
        ))

    def action_cancel(self):
        """Execute workflow action: cancel."""
        if not self.env.user.has_group('automobile_sales.group_automobile_sales_manager'):
            raise AccessError(_('Only a Sales Manager can cancel an RTO registration record.'))
        for rec in self:
            rec.with_context(skip_state_lock=True).write({'state': 'cancelled'})
        return True

    def action_create_new_rto(self):
        """Create a fresh Draft RTO Registration after the previous one was Cancelled."""
        self.ensure_one()
        if not self._is_rto_officer_user():
            raise AccessError(_('Only RTO Registration Officers can create a new RTO Registration.'))
        if self.state != 'cancelled':
            raise UserError(_('A new RTO Registration can only be created from a Cancelled RTO Registration.'))
        order = self.sale_order_id
        if order:
            if order.state == 'cancel':
                raise UserError(_('Cannot create a new RTO Registration for a cancelled Sales Order.'))
            existing = self.sudo().search([
                ('id', '!=', self.id),
                ('sale_order_id', '=', order.id),
                ('state', '!=', 'cancelled'),
            ], limit=1)
            if existing:
                raise UserError(_(
                    'Sales Order %s already has an active RTO Registration (%s). Multiple RTO records per Sales Order are not allowed.',
                    order.name,
                    existing.name,
                ))
            vehicle = self.fleet_vehicle_id or order.sudo()._assign_or_create_fleet_unit()
            new_rto = self.env['automobile.rto.registration'].sudo().create(
                order._prepare_rto_vals(vehicle=vehicle)
            )
            order.sudo().write({'rto_id': new_rto.id})
            out_pickings = order.picking_ids.filtered(
                lambda p: p.picking_type_code == 'outgoing' and p.state != 'cancel'
            )
            if out_pickings:
                out_pickings.sudo().write({'automobile_rto_id': new_rto.id})
        else:
            new_vals = {
                'company_id': self.company_id.id,
                'partner_id': self.partner_id.id if self.partner_id else False,
                'fleet_vehicle_id': self.fleet_vehicle_id.id if self.fleet_vehicle_id else False,
                'vehicle_product_id': self.vehicle_product_id.id if self.vehicle_product_id else False,
                'rto_user_id': self.rto_user_id.id if self.rto_user_id else False,
                'insurance_policy_id': self.insurance_policy_id.id if self.insurance_policy_id else False,
                'insurance_company_id': self.insurance_company_id.id if self.insurance_company_id else False,
                'insurance_policy_number': self.insurance_policy_number or False,
                'insurance_policy_pdf': self.insurance_policy_pdf or False,
                'insurance_policy_filename': self.insurance_policy_filename or False,
                'road_tax_amount': self.road_tax_amount or 0.0,
                'is_fancy_number': self.is_fancy_number,
            }
            if self.is_fancy_number:
                if self.fancy_requested_no:
                    new_vals['fancy_requested_no'] = self.fancy_requested_no
                if self.fancy_number_fee:
                    new_vals['fancy_number_fee'] = self.fancy_number_fee
            new_rto = self.env['automobile.rto.registration'].sudo().create(new_vals)
        msg = _(
            'New RTO Registration %s created following cancelled %s by %s.',
            new_rto.name,
            self.name,
            self.env.user.name,
        )
        self.message_post(body=msg)
        new_rto.message_post(body=msg)
        if order:
            order.sudo().message_post(body=msg)
        return {
            'name': _('RTO Registration'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.rto.registration',
            'res_id': new_rto.id,
            'view_mode': 'form',
        }

    # --- Smart Button Navigation ---
    def action_open_fancy_number(self):
        """Open window action for fancy number."""
        self.ensure_one()
        init_vals = {}
        if self.fancy_requested_no:
            init_vals['fancy_requested_no'] = self.fancy_requested_no
        if self.fancy_number_fee:
            init_vals['fancy_number_fee'] = self.fancy_number_fee
        if not self.fancy_number_id:
            if not self.is_fancy_number:
                raise UserError(_('Fancy / Choice Number is not requested for %s.', self.name))
            self.sudo()._ensure_fancy_number_record(initial_vals=init_vals or None)
        elif init_vals and self.fancy_number_id.state in ('requested', 'auction_pending'):
            updates = {}
            if not self.fancy_number_id.fancy_requested_no and init_vals.get('fancy_requested_no'):
                updates['fancy_requested_no'] = init_vals['fancy_requested_no']
            if not self.fancy_number_id.fancy_number_fee and init_vals.get('fancy_number_fee'):
                updates['fancy_number_fee'] = init_vals['fancy_number_fee']
            if updates:
                self.fancy_number_id.sudo().with_context(skip_state_lock=True).write(updates)
        return {
            'name': _('Fancy / Choice Number Request'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.fancy.number',
            'res_id': self.fancy_number_id.id,
            'view_mode': 'form',
        }

    def action_open_license_plate(self):
        """Open window action for license plate."""
        self.ensure_one()
        if not self.license_plate_id:
            if self.state not in ('registered', 'completed'):
                raise UserError(_('License Plate (HSRP) is available only after RTO Registration is marked Registered.'))
            self.sudo()._ensure_license_plate_record()
        return {
            'name': _('License Plate (HSRP)'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.license.plate',
            'res_id': self.license_plate_id.id,
            'view_mode': 'form',
        }

    def action_view_road_tax_payment(self):
        """Open window action for road tax payment."""
        self.ensure_one()
        if not self.road_tax_payment_id:
            raise UserError(_('No Road Tax payment record has been initiated for %s yet.', self.name))
        return {
            'name': _('Road Tax Payment'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.payment',
            'res_id': self.road_tax_payment_id.id,
            'view_mode': 'form',
        }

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
        """Open window action for fleet vehicle."""
        self.ensure_one()
        return {
            'name': _('Fleet Vehicle'),
            'type': 'ir.actions.act_window',
            'res_model': 'fleet.vehicle',
            'res_id': self.fleet_vehicle_id.id,
            'view_mode': 'form',
        }
