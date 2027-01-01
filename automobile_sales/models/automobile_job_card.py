# -*- coding: utf-8 -*-

import re

from odoo import Command, api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError

from .automobile_insurance import INSURANCE_DURATION_SELECTION


_JOB_CARD_SYSTEM_WRITE_FIELDS = frozenset({
    'message_main_attachment_id',
    'message_follower_ids',
    'message_ids',
    'activity_ids',
})


class AutomobileJobCard(models.Model):
    """Automobile Dealership Job Card model."""

    _name = 'automobile.job.card'
    _description = 'Automobile Dealership Job Card'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'automobile.kanban.fold.mixin']
    _order = 'id desc'

    name = fields.Char(
        string='Job Card Reference',
        required=True,
        copy=False,
        default=lambda self: _('New'),
        tracking=True,
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        default=lambda self: self.env.company,
        index=True,
        tracking=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='company_id.currency_id',
        store=True,
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('negotiation', 'Negotiation & Customisation'),
            ('quoted', 'Quotation Created'),
            ('done', 'Done'),
            ('cancelled', 'Cancelled'),
        ],
        string='Status',
        default='draft',
        required=True,
        tracking=True,
        copy=False,
        group_expand=True,
    )
    is_editable = fields.Boolean(compute='_compute_is_editable')

    # --- Lead & Customer Information (collected from CRM Lead) ---
    lead_id = fields.Many2one(
        'crm.lead',
        string='CRM Opportunity',
        ondelete='set null',
        copy=False,
        tracking=True,
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        tracking=True,
        required=True,
        help='Customer linked to this record.',
    )
    email_from = fields.Char(
        string='Customer Email',
        compute='_compute_partner_contact_info',
        precompute=True,
        store=True,
        readonly=False,
        tracking=True,
    )
    phone = fields.Char(
        string='Phone',
        compute='_compute_partner_contact_info',
        precompute=True,
        store=True,
        readonly=False,
        tracking=True,
    )
    @api.model
    def _get_salesperson_domain(self):
        """Return domain filtering users by the Showroom Salesperson group."""
        group = self.env.ref('automobile_sales.group_automobile_salesperson', raise_if_not_found=False)
        if group:
            return [('share', '=', False), ('all_group_ids', 'in', [group.id])]
        return [('share', '=', False)]

    user_id = fields.Many2one(
        'res.users',
        string='Salesperson',
        domain=lambda self: self._get_salesperson_domain(),
        default=lambda self: self.env.user,
        tracking=True,
    )
    team_id = fields.Many2one(
        'crm.team',
        string='Sales Team',
        tracking=True,
    )
    tag_ids = fields.Many2many(
        'crm.tag',
        'automobile_job_card_crm_tag_rel',
        'job_card_id',
        'tag_id',
        string='Tags',
    )
    # --- Vehicle Requirement & Budget ---
    parent_fleet_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Parent Vehicle Model',
        domain="[('parent_model', '=', False)]",
        tracking=True,
        help='Select the Parent Vehicle Model to filter Child Models and variants.',
    )
    fleet_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Child Vehicle Model',
        domain="[('parent_model', '!=', False), ('parent_model', '=', parent_fleet_model_id)]",
        tracking=True,
        help='Select the Child Model trim/specification; determines available customisations and Vehicle Type.',
    )
    vehicle_product_id = fields.Many2one(
        'product.product',
        string='Selected Variant',
        domain="[('is_vehicle', '=', True), ('fleet_model_id', '=?', fleet_model_id)]",
        tracking=True,
        help='Exact vehicle variant to quote; sets the base Ex-Showroom Price on the Job Card and resulting Quotation.',
    )
    customer_budget = fields.Monetary(
        string='Customer Budget',
        currency_field='currency_id',
        tracking=True,
        copy=False,
        help="Customer's stated budget for comparing against the estimated net total.",
    )
    vehicle_list_price = fields.Monetary(
        string='Ex-Showroom Price',
        currency_field='currency_id',
        compute='_compute_pricing_summary',
        help='Base selling price of the Selected Variant before discounts, customisations, statutory fees, or trade-in deductions.',
    )

    # --- Vehicle Customisation & Accessories ---
    available_customization_ids = fields.Many2many(
        'product.product',
        string='Possible Customizations for Vehicle',
        compute='_compute_available_customizations',
    )
    selectable_customization_ids = fields.Many2many(
        'product.product',
        string='Selectable Customizations',
        compute='_compute_available_customizations',
    )
    customisation_line_ids = fields.One2many(
        'automobile.job.card.line',
        'job_card_id',
        string='Vehicle Customisations & Accessories',
        help='Accessories and fitments chosen by the customer; automatically copied as order lines when generating the Quotation.',
    )
    customisation_total = fields.Monetary(
        string='Customisation Total',
        currency_field='currency_id',
        compute='_compute_pricing_summary',
    )

    # --- Discount ---
    discount_requested_pct = fields.Float(
        string='Discount (%)',
        tracking=True,
        copy=False,
        help="Enter the discount percentage requested on the vehicle's Ex-Showroom Price (does not apply to accessories, insurance, or RTO fees).",
    )
    discount_amount = fields.Monetary(
        string='Discount Amount (on Ex-Showroom)',
        currency_field='currency_id',
        compute='_compute_pricing_summary',
        copy=False,
        help='Discount amount calculated strictly from the model Ex-Showroom Price.',
    )
    estimated_net_total = fields.Monetary(
        string='Estimated Vehicle & Customisation Total',
        currency_field='currency_id',
        compute='_compute_pricing_summary',
        copy=False,
        help='Ex-showroom price after discount, plus customisations, minus approved trade-in credit (excluding statutory fees).',
    )

    # --- Fancy / Choice License Number Preference ---
    is_fancy_number = fields.Boolean(
        string='Fancy / Choice Number Requested',
        tracking=True,
        copy=False,
        help='Enable if the customer wants a specific fancy/choice registration number; creates a Fancy Number request during RTO registration.',
    )
    fancy_requested_no = fields.Char(
        string='Requested Fancy / Choice No.',
        tracking=True,
        copy=False,
        help="Enter the customer's preferred registration number or last 4 digits to be requested at RTO.",
    )
    fancy_number_fee = fields.Monetary(
        string='Estimated Fancy Number Fee',
        currency_field='currency_id',
        tracking=True,
        copy=False,
        help='Estimated RTO fee for reserving the fancy number; carried to the Quotation if billed through the dealership.',
    )

    # --- Trade-In Data (handled on Job Card & Trade-In Inspection) ---
    has_trade_in = fields.Boolean(
        string='Customer Has Trade-In',
        tracking=True,
        copy=False,
        help='Enable if the customer is exchanging an existing vehicle so a Trade-In Evaluation can be scheduled and credited.',
    )
    trade_in_ids = fields.Many2many(
        'automobile.trade.in',
        'automobile_job_card_trade_in_rel',
        'job_card_id',
        'trade_in_id',
        string='Trade-In Records',
        copy=False,
        tracking=True,
    )
    trade_in_count = fields.Integer(
        string='Trade-Ins',
        compute='_compute_trade_in_count',
    )
    trade_in_id = fields.Many2one(
        'automobile.trade.in',
        string='Trade-In Record',
        copy=False,
        tracking=True,
    )
    can_create_another_trade_in = fields.Boolean(
        string='Can Trade In Another Vehicle',
        compute='_compute_can_create_another_trade_in',
        compute_sudo=True,
    )
    @api.model
    def _get_trade_in_year_selection(self):
        current_year = fields.Date.context_today(self).year
        return [(str(i), str(i)) for i in range(current_year, 1969, -1)]

    trade_in_brand_id = fields.Many2one(
        'fleet.vehicle.model.brand',
        string='Trade-In Brand',
        tracking=True,
        help='Manufacturer (Brand) from Fleet Models for the trade-in vehicle.',
    )
    trade_in_brand = fields.Char(
        string='Trade-In Brand Name',
        compute='_compute_trade_in_brand',
        store=True,
        readonly=False,
        tracking=True,
    )
    trade_in_model = fields.Char(
        string='Trade-In Model',
        tracking=True,
    )
    trade_in_year = fields.Selection(
        selection='_get_trade_in_year_selection',
        string='Model Year',
        tracking=True,
    )
    trade_in_registration_number = fields.Char(
        string='Registration Number',
        tracking=True,
        copy=False,
        help="Registration / license plate number of the customer's trade-in vehicle (required when Trade-In is enabled).",
    )
    trade_in_expected_value = fields.Monetary(
        string='Customer Expected Value',
        currency_field='currency_id',
        tracking=True,
        help='Initial exchange price expected by the customer before physical inspection.',
    )
    trade_in_assessed_value = fields.Monetary(
        string='Approved Trade-In Value',
        compute='_compute_trade_in_summary',
        compute_sudo=True,
        currency_field='currency_id',
        help='Final valuation approved by the Trade-In Inspector and accepted by the customer; deducted from the Quotation total.',
    )
    trade_in_inspection_location = fields.Char(
        string='Inspection Location',
        tracking=True,
    )
    trade_in_inspection_datetime = fields.Datetime(
        string='Inspection Date & Time',
        tracking=True,
    )

    # --- Insurance Selection & Calculation ---
    vehicle_type_model_id = fields.Many2one(
        'fleet.vehicle.type',
        string='Vehicle Type',
        compute='_compute_vehicle_type_model_id',
        store=True,
    )
    customer_insurance_years = fields.Selection(
        selection=INSURANCE_DURATION_SELECTION,
        string='Insurance Duration (Years)',
        default='1',
        tracking=True,
        copy=False,
        help="Number of policy years requested by the customer; used to multiply annual premium and filter plans by their minimum tenure.",
    )
    available_insurance_company_ids = fields.Many2many(
        'res.partner',
        string='Available Insurance Companies',
        compute='_compute_applicable_insurance_lines',
    )
    applicable_insurance_line_ids = fields.Many2many(
        'automobile.vehicle.insurance.line',
        string='Applicable Insurance Plans',
        compute='_compute_applicable_insurance_lines',
    )
    insurance_company_id = fields.Many2one(
        'res.partner',
        string='Insurance Company',
        domain="[('id', 'in', available_insurance_company_ids)]",
        tracking=True,
        copy=False,
        help='Select an Insurance Company to filter applicable Insurance Policies.',
    )
    insurance_line_id = fields.Many2one(
        'automobile.vehicle.insurance.line',
        string='Selected Insurance Policy',
        domain="[('id', 'in', applicable_insurance_line_ids)]",
        tracking=True,
        copy=False,
        help='Choose an applicable insurance plan (filtered by Insurance Company, Vehicle Type, and minimum duration) to estimate insurance cost on the Quotation.',
    )
    insurance_agent_id = fields.Many2one(
        'res.partner',
        related='insurance_line_id.agent_id',
        string='Agent',
        readonly=True,
    )
    insurance_branch_location = fields.Char(
        related='insurance_line_id.branch_location',
        string='Branch Location',
        readonly=True,
    )

    coverage_type_id = fields.Many2one(
        'automobile.insurance.coverage.type',
        related='insurance_line_id.coverage_type_id',
        string='Coverage Type',
        readonly=True,
    )
    insurance_min_years = fields.Selection(
        related='insurance_line_id.min_years',
        string='Plan Min. Years',
        readonly=True,
    )
    insurance_rate_pct = fields.Float(
        related='insurance_line_id.rate_pct',
        string='Insurance Rate (%)',
        readonly=True,
    )
    insurance_base_amount = fields.Monetary(
        string='Base Ex-Showroom Amount',
        currency_field='currency_id',
        compute='_compute_insurance_amounts',
        help='Ex-Showroom Price used as the base amount for calculating the percentage-based insurance premium.',
    )
    insurance_annual_amount = fields.Monetary(
        string='Annual Insurance Premium',
        currency_field='currency_id',
        compute='_compute_insurance_amounts',
        help='Estimated yearly insurance premium calculated as Ex-Showroom Price × Insurance Rate (%).',
    )
    insurance_calculated_amount = fields.Monetary(
        string='Total Insurance Amount',
        currency_field='currency_id',
        compute='_compute_insurance_amounts',
        help='Total estimated insurance premium across the selected Insurance Duration (Years).',
    )
    insurance_calculation_note = fields.Char(
        string='Calculation Breakdown',
        compute='_compute_insurance_amounts',
        help='Formula breakdown showing how the total insurance premium was computed.',
    )
    road_tax_rate = fields.Float(
        related='vehicle_type_model_id.road_tax_rate',
        string='Road Tax Rate (%)',
        readonly=True,
    )

    # --- Linked Test Drives & Quotations ---
    test_drive_ids = fields.Many2many(
        'automobile.test.drive',
        string='Test Drive Appointments',
        compute='_compute_test_drives',
        compute_sudo=True,
    )
    test_drive_count = fields.Integer(
        string='Test Drives',
        compute='_compute_test_drives',
        compute_sudo=True,
    )
    sale_order_ids = fields.One2many(
        'sale.order',
        'job_card_id',
        string='Quotations / Sales Orders',
    )
    sale_order_count = fields.Integer(
        string='Quotations',
        compute='_compute_sale_order_count',
    )
    active_sale_order_id = fields.Many2one(
        'sale.order',
        string='Current Quotation',
        compute='_compute_sale_order_count',
    )

    @api.depends('state')
    def _compute_is_editable(self):
        """Compute is editable."""
        for rec in self:
            rec.is_editable = rec.state in ('draft', 'negotiation')

    @api.depends(
        'vehicle_product_id',
        'vehicle_product_id.fleet_model_id',
        'fleet_model_id',
        'fleet_model_id.customization_possible',
        'fleet_model_id.possible_customization_ids',
        'customisation_line_ids',
        'customisation_line_ids.product_id',
    )
    def _compute_available_customizations(self):
        """Compute available customizations."""
        for rec in self:
            model = rec.fleet_model_id or (rec.vehicle_product_id and rec.vehicle_product_id.fleet_model_id)
            allowed = model.possible_customization_ids if (model and model.customization_possible) else self.env['product.product']
            selected = rec.customisation_line_ids.mapped('product_id')
            rec.available_customization_ids = allowed
            rec.selectable_customization_ids = allowed - selected

    @api.depends(
        'trade_in_ids',
        'trade_in_ids.assessed_value',
        'trade_in_ids.state',
        'trade_in_id',
        'trade_in_id.assessed_value',
        'trade_in_id.state',
    )
    @api.depends('trade_in_brand_id', 'trade_in_brand_id.name')
    def _compute_trade_in_brand(self):
        for card in self:
            if card.trade_in_brand_id:
                card.trade_in_brand = card.trade_in_brand_id.name

    @api.onchange('trade_in_brand_id')
    def _onchange_trade_in_brand_id(self):
        for card in self:
            if card.trade_in_brand_id:
                card.trade_in_brand = card.trade_in_brand_id.name

    @api.depends('trade_in_ids', 'trade_in_id')
    def _compute_trade_in_count(self):
        """Count only Trade-In records accessible to the current user (respecting record rules)."""
        TradeIn = self.env['automobile.trade.in']
        can_read = TradeIn.has_access('read')
        for rec in self:
            if not can_read:
                rec.trade_in_count = 0
                continue
            all_ids = (rec.sudo().trade_in_ids | rec.sudo().trade_in_id).ids
            rec.trade_in_count = TradeIn.search_count([('id', 'in', all_ids)]) if all_ids else 0

    @api.depends('has_trade_in', 'state', 'trade_in_id', 'trade_in_id.state', 'trade_in_ids', 'trade_in_ids.state')
    def _compute_can_create_another_trade_in(self):
        """Allow creating a new Trade-In for another vehicle when a prior Trade-In was rejected and none is currently open."""
        for rec in self:
            if not rec.has_trade_in or rec.state in ('quoted', 'done', 'cancelled'):
                rec.can_create_another_trade_in = False
                continue
            all_ti = rec.trade_in_ids | rec.trade_in_id
            has_rejected = any(t.state in ('rejected', 'customer_rejected') for t in all_ti)
            has_open = any(t.state in ('draft', 'pending_inspection', 'submitted', 'passed') for t in all_ti)
            rec.can_create_another_trade_in = bool(has_rejected and not has_open)

    def _compute_trade_in_summary(self):
        """Compute trade in assessed value summary."""
        for rec in self:
            all_trade_ins = rec.trade_in_ids | rec.trade_in_id
            accepted = all_trade_ins.filtered(lambda t: t.state in ('customer_accepted', 'applied'))
            rec.trade_in_assessed_value = sum((accepted or all_trade_ins).mapped('assessed_value'))

    @api.depends(
        'vehicle_product_id',
        'vehicle_product_id.lst_price',
        'fleet_model_id',
        'fleet_model_id.base_list_price',
        'fleet_model_id.product_id',
        'fleet_model_id.product_id.lst_price',
        'customisation_line_ids.price_subtotal',
        'discount_requested_pct',
        'has_trade_in',
        'trade_in_ids',
        'trade_in_ids.assessed_value',
        'trade_in_ids.state',
        'trade_in_id.assessed_value',
        'trade_in_id.state',
    )
    def _compute_pricing_summary(self):
        """Compute pricing summary."""
        for rec in self:
            vehicle_price = (
                rec.fleet_model_id.base_list_price
                if rec.fleet_model_id and rec.fleet_model_id.base_list_price
                else (
                    rec.vehicle_product_id.lst_price
                    if rec.vehicle_product_id
                    else (
                        rec.fleet_model_id.product_id.lst_price
                        if rec.fleet_model_id and rec.fleet_model_id.product_id
                        else 0.0
                    )
                )
            )
            custom_total = sum(rec.customisation_line_ids.mapped('price_subtotal'))
            discount_amount = vehicle_price * ((rec.discount_requested_pct or 0.0) / 100.0)
            discounted_subtotal = (vehicle_price - discount_amount) + custom_total
            all_trade_ins = rec.sudo().trade_in_ids | rec.sudo().trade_in_id
            accepted_trade_ins = all_trade_ins.filtered(lambda t: t.state in ('customer_accepted', 'applied'))
            trade_in_credit = sum(accepted_trade_ins.mapped('assessed_value')) if accepted_trade_ins else 0.0
            rec.vehicle_list_price = vehicle_price
            rec.discount_amount = discount_amount
            rec.customisation_total = custom_total
            rec.estimated_net_total = max(discounted_subtotal - trade_in_credit, 0.0)

    @api.depends(
        'fleet_model_id',
        'fleet_model_id.vehicle_type_model_id',
        'parent_fleet_model_id',
        'parent_fleet_model_id.vehicle_type_model_id',
    )
    def _compute_vehicle_type_model_id(self):
        """Compute vehicle type model."""
        for rec in self:
            rec.vehicle_type_model_id = (
                rec.fleet_model_id.vehicle_type_model_id
                or rec.parent_fleet_model_id.vehicle_type_model_id
                or False
            )

    @api.depends('vehicle_type_model_id', 'customer_insurance_years', 'company_id', 'insurance_company_id')
    def _compute_applicable_insurance_lines(self):
        """Compute available insurance companies and applicable insurance plans filtered by selected company."""
        Line = self.env['automobile.vehicle.insurance.line']
        Partner = self.env['res.partner']
        for rec in self:
            vtype = rec.vehicle_type_model_id
            if not vtype:
                rec.available_insurance_company_ids = Partner
                rec.applicable_insurance_line_ids = Line
                continue
            years = int(rec.customer_insurance_years or '1')
            domain = [
                ('active', '=', True),
                ('insurance_id.active', '=', True),
                ('vehicle_type_id', '=', vtype.id),
                ('company_id', 'in', [(rec.company_id or self.env.company).id, False]),
            ]
            lines = Line.search(domain).filtered(lambda l: int(l.min_years or '1') <= years)
            rec.available_insurance_company_ids = lines.mapped('insurance_company_id')
            if rec.insurance_company_id:
                lines = lines.filtered(lambda l: l.insurance_company_id == rec.insurance_company_id)
            rec.applicable_insurance_line_ids = lines

    @api.depends(
        'insurance_line_id',
        'insurance_line_id.rate_pct',
        'customer_insurance_years',
        'vehicle_list_price',
        'currency_id',
    )
    def _compute_insurance_amounts(self):
        """Compute insurance amounts."""
        for rec in self:
            base = rec.vehicle_list_price or 0.0
            rec.insurance_base_amount = base
            if not rec.insurance_line_id:
                rec.insurance_annual_amount = 0.0
                rec.insurance_calculated_amount = 0.0
                rec.insurance_calculation_note = False
                continue
            rate = rec.insurance_line_id.rate_pct or 0.0
            years = int(rec.customer_insurance_years or '1')
            annual = base * (rate / 100.0)
            total = annual * years
            if rec.currency_id:
                annual = rec.currency_id.round(annual)
                total = rec.currency_id.round(total)
            rec.insurance_annual_amount = annual
            rec.insurance_calculated_amount = total
            rec.insurance_calculation_note = _(
                'Ex-Showroom (%s) × %s%% = %s / yr × %s yr(s) = %s',
                f'{base:,.2f}',
                f'{rate:g}',
                f'{annual:,.2f}',
                years,
                f'{total:,.2f}',
            )

    @api.depends('lead_id', 'lead_id.test_drive_ids')
    def _compute_test_drives(self):
        """Compute test drives."""
        for rec in self:
            tds = rec.lead_id.test_drive_ids if rec.lead_id else self.env['automobile.test.drive']
            rec.test_drive_ids = tds
            rec.test_drive_count = len(tds)

    @api.depends('sale_order_ids', 'sale_order_ids.state')
    def _compute_sale_order_count(self):
        """Compute sale order count."""
        for rec in self:
            rec.sale_order_count = len(rec.sale_order_ids)
            rec.active_sale_order_id = rec.sale_order_ids.filtered(
                lambda o: o.state in ('draft', 'sent')
            ).sorted('id', reverse=True)[:1]

    @api.depends('partner_id', 'partner_id.email', 'partner_id.phone', 'lead_id', 'lead_id.email_from', 'lead_id.phone')
    def _compute_partner_contact_info(self):
        """Always update email and phone from the selected Customer, falling back to CRM Opportunity."""
        for rec in self:
            if rec.partner_id:
                rec.email_from = rec.partner_id.email or (rec.lead_id.email_from if rec.lead_id else False)
                rec.phone = rec.partner_id.phone or (rec.lead_id.phone if rec.lead_id else False)
            elif rec.lead_id:
                rec.email_from = rec.lead_id.email_from
                rec.phone = rec.lead_id.phone
            else:
                rec.email_from = False
                rec.phone = False

    @api.onchange('lead_id')
    def _onchange_lead_id(self):
        """Update dependent fields when lead changes."""
        for rec in self:
            lead = rec.lead_id
            if not lead:
                continue
            rec.partner_id = lead.partner_id
            rec.email_from = lead.email_from or (lead.partner_id.email if lead.partner_id else False)
            rec.phone = lead.phone or (lead.partner_id.phone if lead.partner_id else False)
            if lead.user_id:
                rec.user_id = lead.user_id
            rec.team_id = lead.team_id
            if lead.tag_ids:
                rec.tag_ids = [Command.set(lead.tag_ids.ids)]
            rec.customer_budget = lead.customer_budget
            model = lead.fleet_model_id or (lead.vehicle_product_id and lead.vehicle_product_id.fleet_model_id)
            rec.parent_fleet_model_id = lead.parent_fleet_model_id or (model.parent_model if model else False)
            rec.fleet_model_id = model
            if lead.vehicle_product_id:
                rec.vehicle_product_id = lead.vehicle_product_id
            elif model and model.product_id:
                rec.vehicle_product_id = model.product_id
            elif model and model.product_variant_ids:
                variants = model.product_variant_ids
                rec.vehicle_product_id = variants[:1] if len(variants) == 1 else False
            else:
                rec.vehicle_product_id = False

    @api.onchange('parent_fleet_model_id')
    def _onchange_parent_fleet_model_id(self):
        """Update dependent fields when parent fleet model changes."""
        for rec in self:
            if rec.fleet_model_id and rec.fleet_model_id.parent_model != rec.parent_fleet_model_id:
                rec.fleet_model_id = False
                rec.vehicle_product_id = False
            if not rec.fleet_model_id:
                rec.vehicle_product_id = rec.parent_fleet_model_id.product_id if rec.parent_fleet_model_id else False
            if rec.insurance_company_id and rec.insurance_company_id not in rec.available_insurance_company_ids:
                rec.insurance_company_id = False
                rec.insurance_line_id = False
            elif rec.insurance_line_id and rec.insurance_line_id not in rec.applicable_insurance_line_ids:
                rec.insurance_line_id = False

    @api.onchange('fleet_model_id')
    def _onchange_fleet_model_id_variant(self):
        """Update dependent fields when fleet model id variant changes."""
        for rec in self:
            if rec.fleet_model_id:
                if rec.fleet_model_id.parent_model:
                    rec.parent_fleet_model_id = rec.fleet_model_id.parent_model
                if rec.fleet_model_id.product_id:
                    rec.vehicle_product_id = rec.fleet_model_id.product_id
                else:
                    variants = rec.fleet_model_id.product_variant_ids
                    if rec.vehicle_product_id not in variants:
                        rec.vehicle_product_id = variants[:1] if len(variants) == 1 else False
                allowed = (
                    rec.fleet_model_id.possible_customization_ids
                    if rec.fleet_model_id.customization_possible
                    else self.env['product.product']
                )
                invalid_lines = rec.customisation_line_ids.filtered(lambda l: l.product_id and l.product_id not in allowed)
                if invalid_lines:
                    rec.customisation_line_ids = [Command.unlink(l.id) for l in invalid_lines]
            else:
                rec.vehicle_product_id = False
                rec.customisation_line_ids = [Command.clear()]
            if rec.insurance_company_id and rec.insurance_company_id not in rec.available_insurance_company_ids:
                rec.insurance_company_id = False
                rec.insurance_line_id = False
            elif rec.insurance_line_id and rec.insurance_line_id not in rec.applicable_insurance_line_ids:
                rec.insurance_line_id = False

    @api.onchange('customer_insurance_years')
    def _onchange_customer_insurance_years(self):
        """Update dependent fields when customer insurance years changes."""
        for rec in self:
            if rec.insurance_company_id and rec.insurance_company_id not in rec.available_insurance_company_ids:
                rec.insurance_company_id = False
                rec.insurance_line_id = False
            elif rec.insurance_line_id and rec.insurance_line_id not in rec.applicable_insurance_line_ids:
                rec.insurance_line_id = False

    @api.onchange('insurance_company_id')
    def _onchange_insurance_company_id(self):
        """Clear selected policy when Insurance Company changes or is removed."""
        for rec in self:
            if rec.insurance_line_id and (
                not rec.insurance_company_id
                or rec.insurance_line_id.insurance_company_id != rec.insurance_company_id
            ):
                rec.insurance_line_id = False

    @api.onchange('insurance_line_id')
    def _onchange_insurance_line_id(self):
        """Sync Insurance Company when an Insurance Policy is chosen directly."""
        for rec in self:
            if rec.insurance_line_id and rec.insurance_company_id != rec.insurance_line_id.insurance_company_id:
                rec.insurance_company_id = rec.insurance_line_id.insurance_company_id

    @api.onchange('is_fancy_number')
    def _onchange_is_fancy_number(self):
        """Update dependent fields when is fancy number changes."""
        for rec in self:
            if not rec.is_fancy_number:
                rec.fancy_requested_no = False
                rec.fancy_number_fee = 0.0

    @api.constrains('trade_in_year')
    def _check_trade_in_year(self):
        """Validate constraints on trade in year."""
        max_year = fields.Date.context_today(self).year + 1
        for rec in self.filtered('trade_in_year'):
            year_str = (rec.trade_in_year or '').strip()
            if not re.fullmatch(r'\d{4}', year_str) or not (1900 <= int(year_str) <= max_year):
                raise ValidationError(_(
                    'Trade-In Year must be a valid 4-digit year (e.g. 2020, between 1900 and %s).',
                    max_year,
                ))

    @api.constrains('has_trade_in', 'trade_in_registration_number')
    def _check_trade_in_registration_number(self):
        """Require and validate the Trade-In vehicle Registration Number when Trade-In is enabled."""
        for rec in self:
            if not rec.has_trade_in:
                continue
            reg = (rec.trade_in_registration_number or '').strip().upper()
            if not reg:
                raise ValidationError(_(
                    'Trade-In Vehicle Registration Number is required when "Customer Has Trade-In" is enabled.'
                ))


    @api.constrains('discount_requested_pct')
    def _check_discount_requested_pct(self):
        """Validate constraints on discount requested pct."""
        for rec in self:
            if rec.discount_requested_pct < 0 or rec.discount_requested_pct > 100:
                raise ValidationError(_('Discount (%) must be between 0 and 100.'))

    def _resolve_vehicle_product(self):
        """Internal helper to resolve vehicle product."""
        self.ensure_one()
        if self.fleet_model_id:
            if (
                self.vehicle_product_id
                and self.vehicle_product_id.active
                and self.vehicle_product_id.fleet_model_id == self.fleet_model_id
            ):
                return self.vehicle_product_id
            return self.fleet_model_id._get_default_vehicle_product()
        if self.vehicle_product_id and self.vehicle_product_id.active:
            return self.vehicle_product_id
        if self.parent_fleet_model_id:
            return self.parent_fleet_model_id._get_default_vehicle_product()
        return self.env['product.product']

    def _get_all_trade_ins(self):
        """Return all trade ins."""
        self.ensure_one()
        return self.trade_in_ids | self.trade_in_id

    def _get_quotation_trade_ins(self, order=None):
        """Return all Trade-In records linked to this Job Card that are customer-accepted (or already applied to order)."""
        self.ensure_one()
        all_trade_ins = self._get_all_trade_ins()
        if not all_trade_ins:
            return self.env['automobile.trade.in']
        return all_trade_ins.filtered(lambda ti: ti._is_available_for_quotation(order))

    @api.model
    def default_get(self, fields_list):
        """Populate defaults from Trade-In record and Customer when created from Trade-In."""
        res = super().default_get(fields_list)
        if res.get('trade_in_id'):
            ti = self.env['automobile.trade.in'].sudo().browse(res['trade_in_id'])
            if ti.exists():
                if 'has_trade_in' in fields_list:
                    res['has_trade_in'] = True
                if 'partner_id' in fields_list and not res.get('partner_id') and ti.partner_id:
                    res['partner_id'] = ti.partner_id.id
                if 'company_id' in fields_list and not res.get('company_id') and ti.company_id:
                    res['company_id'] = ti.company_id.id
                if 'trade_in_brand_id' in fields_list and not res.get('trade_in_brand_id') and ti.brand_id:
                    res['trade_in_brand_id'] = ti.brand_id.id
                if 'trade_in_brand' in fields_list and not res.get('trade_in_brand') and (ti.brand_id or ti.trade_in_brand):
                    res['trade_in_brand'] = ti.brand_id.name if ti.brand_id else ti.trade_in_brand
                if 'trade_in_model' in fields_list and not res.get('trade_in_model') and ti.trade_in_model:
                    res['trade_in_model'] = ti.trade_in_model
                if 'trade_in_year' in fields_list and not res.get('trade_in_year') and ti.vehicle_year:
                    res['trade_in_year'] = ti.vehicle_year
                if 'trade_in_registration_number' in fields_list and not res.get('trade_in_registration_number') and ti.registration_number:
                    res['trade_in_registration_number'] = ti.registration_number
                if 'trade_in_expected_value' in fields_list and not res.get('trade_in_expected_value') and ti.expected_value:
                    res['trade_in_expected_value'] = ti.expected_value
                if 'trade_in_inspection_location' in fields_list and not res.get('trade_in_inspection_location') and ti.inspection_location:
                    res['trade_in_inspection_location'] = ti.inspection_location
                if 'trade_in_inspection_datetime' in fields_list and not res.get('trade_in_inspection_datetime') and ti.inspection_datetime:
                    res['trade_in_inspection_datetime'] = ti.inspection_datetime
        if res.get('partner_id'):
            partner = self.env['res.partner'].sudo().browse(res['partner_id'])
            if partner.exists():
                if 'email_from' in fields_list and not res.get('email_from') and partner.email:
                    res['email_from'] = partner.email
                if 'phone' in fields_list and not res.get('phone') and partner.phone:
                    res['phone'] = partner.phone
        return res

    @api.model_create_multi
    def create(self, vals_list):
        """Create records with automobile dealership defaults and validations."""
        Model = self.env['fleet.vehicle.model']
        for vals in vals_list:
            if vals.get('discount_requested_pct') and vals.get('state', 'draft') != 'negotiation':
                raise UserError(_('Discount can only be added in the Negotiation & Customisation stage.'))
            if vals.get('trade_in_id'):
                ti = self.env['automobile.trade.in'].sudo().browse(vals['trade_in_id'])
                if ti.exists():
                    vals['has_trade_in'] = True
                    if 'trade_in_ids' not in vals:
                        vals['trade_in_ids'] = [Command.link(ti.id)]
                    if not vals.get('partner_id') and ti.partner_id:
                        vals['partner_id'] = ti.partner_id.id
                    if not vals.get('company_id') and ti.company_id:
                        vals['company_id'] = ti.company_id.id
                    if not vals.get('trade_in_brand_id') and ti.brand_id:
                        vals['trade_in_brand_id'] = ti.brand_id.id
                    if not vals.get('trade_in_brand') and (ti.brand_id or ti.trade_in_brand):
                        vals['trade_in_brand'] = ti.brand_id.name if ti.brand_id else ti.trade_in_brand
                    if not vals.get('trade_in_model') and ti.trade_in_model:
                        vals['trade_in_model'] = ti.trade_in_model
                    if not vals.get('trade_in_year') and ti.vehicle_year:
                        vals['trade_in_year'] = ti.vehicle_year
                    if not vals.get('trade_in_registration_number') and ti.registration_number:
                        vals['trade_in_registration_number'] = ti.registration_number
                    if not vals.get('trade_in_expected_value') and ti.expected_value:
                        vals['trade_in_expected_value'] = ti.expected_value
                    if not vals.get('trade_in_inspection_location') and ti.inspection_location:
                        vals['trade_in_inspection_location'] = ti.inspection_location
                    if not vals.get('trade_in_inspection_datetime') and ti.inspection_datetime:
                        vals['trade_in_inspection_datetime'] = ti.inspection_datetime
            if vals.get('trade_in_registration_number') and isinstance(vals['trade_in_registration_number'], str):
                vals['trade_in_registration_number'] = vals['trade_in_registration_number'].strip().upper() or False
            if vals.get('partner_id'):
                partner = self.env['res.partner'].sudo().browse(vals['partner_id'])
                if partner.exists():
                    if not vals.get('email_from') and partner.email:
                        vals['email_from'] = partner.email
                    if not vals.get('phone') and partner.phone:
                        vals['phone'] = partner.phone
            if vals.get('lead_id'):
                lead = self.env['crm.lead'].browse(vals['lead_id'])
                model = lead.fleet_model_id or (lead.vehicle_product_id and lead.vehicle_product_id.fleet_model_id)
                if not vals.get('partner_id') and lead.partner_id:
                    vals['partner_id'] = lead.partner_id.id
                if not vals.get('email_from') and (lead.email_from or lead.partner_id.email):
                    vals['email_from'] = lead.email_from or lead.partner_id.email
                if not vals.get('phone') and (lead.phone or lead.partner_id.phone):
                    vals['phone'] = lead.phone or lead.partner_id.phone
                if not vals.get('user_id') and lead.user_id:
                    vals['user_id'] = lead.user_id.id
                if not vals.get('team_id') and lead.team_id:
                    vals['team_id'] = lead.team_id.id
                if not vals.get('tag_ids') and lead.tag_ids:
                    vals['tag_ids'] = [Command.set(lead.tag_ids.ids)]
                if not vals.get('customer_budget') and lead.customer_budget:
                    vals['customer_budget'] = lead.customer_budget
                if not vals.get('fleet_model_id') and model:
                    vals['fleet_model_id'] = model.id
                if not vals.get('parent_fleet_model_id'):
                    parent_m = lead.parent_fleet_model_id or (model.parent_model if model else False)
                    if parent_m:
                        vals['parent_fleet_model_id'] = parent_m.id
                if not vals.get('vehicle_product_id'):
                    lead_product = lead._resolve_vehicle_product()
                    if lead_product:
                        vals['vehicle_product_id'] = lead_product.id
            if vals.get('fleet_model_id'):
                child = Model.browse(vals['fleet_model_id'])
                if not vals.get('parent_fleet_model_id') and child.parent_model:
                    vals['parent_fleet_model_id'] = child.parent_model.id
                if not vals.get('vehicle_product_id'):
                    product = child._get_default_vehicle_product()
                    if product:
                        vals['vehicle_product_id'] = product.id
            elif vals.get('parent_fleet_model_id') and not vals.get('vehicle_product_id'):
                parent = Model.browse(vals['parent_fleet_model_id'])
                product = parent._get_default_vehicle_product()
                if product:
                    vals['vehicle_product_id'] = product.id
            if vals.get('insurance_line_id') and not vals.get('insurance_company_id'):
                ins_line = self.env['automobile.vehicle.insurance.line'].sudo().browse(vals['insurance_line_id'])
                if ins_line.exists() and ins_line.insurance_company_id:
                    vals['insurance_company_id'] = ins_line.insurance_company_id.id
            if vals.get('trade_in_id') and 'trade_in_ids' not in vals:
                vals['trade_in_ids'] = [Command.link(vals['trade_in_id'])]
            if not vals.get('name') or vals.get('name') == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('automobile.job.card') or _('New')
        records = super().create(vals_list)
        for rec in records:
            if rec.trade_in_ids:
                sync_vals = {}
                if not rec.has_trade_in:
                    sync_vals['has_trade_in'] = True
                if not rec.trade_in_id or rec.trade_in_id not in rec.trade_in_ids:
                    sync_vals['trade_in_id'] = rec.trade_in_ids[:1].id
                if sync_vals:
                    super(AutomobileJobCard, rec.with_context(skip_so_sync=True)).write(sync_vals)
            if rec.trade_in_id and not rec.trade_in_id.job_card_id:
                rec.trade_in_id.sudo().with_context(skip_state_lock=True).write({'job_card_id': rec.id})
        return records

    def write(self, vals):
        """Update records while enforcing dealership workflow locks and syncs."""
        vals = dict(vals)
        if vals.get('insurance_line_id') and 'insurance_company_id' not in vals:
            ins_line = self.env['automobile.vehicle.insurance.line'].sudo().browse(vals['insurance_line_id'])
            if ins_line.exists() and ins_line.insurance_company_id:
                vals['insurance_company_id'] = ins_line.insurance_company_id.id
        if 'trade_in_registration_number' in vals and isinstance(vals['trade_in_registration_number'], str):
            vals['trade_in_registration_number'] = vals['trade_in_registration_number'].strip().upper() or False
        if not self.env.context.get('skip_state_lock'):
            non_system_fields = set(vals) - _JOB_CARD_SYSTEM_WRITE_FIELDS
            if non_system_fields and not self.env.su:
                locked_ro = self.filtered(lambda r: r.state in ('quoted', 'done'))
                if locked_ro:
                    raise AccessError(_(
                        'Job Card %s is read-only once Quoted or Done.',
                        ', '.join(locked_ro.mapped('name')),
                    ))
                if not self.env.user.has_group('automobile_sales.group_automobile_sales_manager'):
                    cancelled = self.filtered(lambda r: r.state == 'cancelled')
                    if cancelled:
                        raise AccessError(_(
                            'Job Card %s is locked once Cancelled. Only a Sales Manager can modify it.',
                            ', '.join(cancelled.mapped('name')),
                        ))
            if 'discount_requested_pct' in vals:
                new_discount = vals['discount_requested_pct'] or 0.0
                for rec in self:
                    target_state = vals.get('state') or rec.state
                    if target_state != 'negotiation' and new_discount != (rec.discount_requested_pct or 0.0):
                        raise UserError(_('Discount can only be added in the Negotiation & Customisation stage.'))
        if not self.env.context.get('skip_trade_in_intake_lock'):
            protected = {
                'has_trade_in',
                'trade_in_brand_id',
                'trade_in_brand',
                'trade_in_model',
                'trade_in_year',
                'trade_in_registration_number',
                'trade_in_expected_value',
                'trade_in_inspection_location',
                'trade_in_inspection_datetime',
            }
            if protected & set(vals):
                locked_cards = self.filtered('trade_in_id')
                if locked_cards:
                    raise UserError(_(
                        'Trade-In vehicle details and inspection schedule cannot be edited once Trade-In Inspection (%s) has been created.',
                        ', '.join(locked_cards.mapped('trade_in_id.name')),
                    ))
        partial_product_cards = self.env['automobile.job.card']
        partial_product_id = False
        if 'fleet_model_id' in vals:
            if vals['fleet_model_id']:
                child = self.env['fleet.vehicle.model'].browse(vals['fleet_model_id'])
                if 'parent_fleet_model_id' not in vals and child.parent_model:
                    vals['parent_fleet_model_id'] = child.parent_model.id
                if 'vehicle_product_id' not in vals:
                    needs_product = self.filtered(
                        lambda r: not r.vehicle_product_id or r.vehicle_product_id.fleet_model_id.id != child.id
                    )
                    if needs_product:
                        product = child._get_default_vehicle_product()
                        if len(needs_product) == len(self):
                            vals['vehicle_product_id'] = product.id if product else False
                        else:
                            partial_product_cards = needs_product
                            partial_product_id = product.id if product else False
            elif 'vehicle_product_id' not in vals:
                if vals.get('parent_fleet_model_id'):
                    parent = self.env['fleet.vehicle.model'].browse(vals['parent_fleet_model_id'])
                    product = parent._get_default_vehicle_product()
                    vals['vehicle_product_id'] = product.id if product else False
                else:
                    vals['vehicle_product_id'] = False
        elif 'parent_fleet_model_id' in vals and 'vehicle_product_id' not in vals:
            if vals['parent_fleet_model_id']:
                parent = self.env['fleet.vehicle.model'].browse(vals['parent_fleet_model_id'])
                no_child_cards = self.filtered(lambda r: not r.fleet_model_id)
                if no_child_cards:
                    product = parent._get_default_vehicle_product()
                    if len(no_child_cards) == len(self):
                        vals['vehicle_product_id'] = product.id if product else False
                    else:
                        partial_product_cards = no_child_cards
                        partial_product_id = product.id if product else False
            else:
                no_child_cards = self.filtered(lambda r: not r.fleet_model_id)
                if len(no_child_cards) == len(self):
                    vals['vehicle_product_id'] = False
                elif no_child_cards:
                    partial_product_cards = no_child_cards
                    partial_product_id = False
        if vals.get('trade_in_id') and 'trade_in_ids' not in vals:
            vals['trade_in_ids'] = [Command.link(vals['trade_in_id'])]
        res = super(AutomobileJobCard, self.with_context(skip_so_sync=True)).write(vals)
        if partial_product_cards:
            super(AutomobileJobCard, partial_product_cards.with_context(skip_so_sync=True)).write({
                'vehicle_product_id': partial_product_id,
            })
        if 'trade_in_ids' in vals:
            for rec in self:
                sync_vals = {}
                if rec.trade_in_ids:
                    if not rec.has_trade_in and 'has_trade_in' not in vals:
                        sync_vals['has_trade_in'] = True
                    if not rec.trade_in_id or rec.trade_in_id not in rec.trade_in_ids:
                        sync_vals['trade_in_id'] = rec.trade_in_ids[:1].id
                elif rec.trade_in_id and 'trade_in_id' not in vals:
                    sync_vals['trade_in_id'] = False
                if sync_vals:
                    super(AutomobileJobCard, rec.with_context(skip_so_sync=True)).write(sync_vals)
        if not self.env.context.get('skip_so_sync') and (set(vals) - _JOB_CARD_SYSTEM_WRITE_FIELDS):
            self._sync_to_active_quotation()
        return res

    def _sync_to_active_quotation(self):
        """Internal helper to sync to active quotation."""
        for rec in self:
            order = rec.active_sale_order_id
            if order and order.state in ('draft', 'sent') and rec.state == 'negotiation':
                order.action_sync_from_job_card()

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        """Enforce deletion rule: draft only."""
        if any(rec.state != 'draft' for rec in self):
            raise UserError(_('Job Cards cannot be deleted once moved out of Draft status.'))

    def action_start_negotiation(self):
        """Execute workflow action: start negotiation."""
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('Only Draft Job Cards can be moved to Negotiation & Customisation.'))
            rec.with_context(skip_state_lock=True).write({'state': 'negotiation'})
        return True

    def action_create_trade_in_record(self):
        """Execute workflow action: create trade in record."""
        self.ensure_one()
        if not (
            self.env.user.has_group('automobile_sales.group_automobile_salesperson')
            or self.env.user.has_group('automobile_sales.group_automobile_sales_manager')
        ):
            raise AccessError(_('Only Sales Person or Manager can create Trade-In Inspection records.'))
        if not self.has_trade_in:
            raise UserError(_('Enable "Customer Has Trade-In" before creating a Trade-In Inspection.'))
        if not self.partner_id:
            raise UserError(_('Please select a Customer before creating a Trade-In Inspection.'))
        if not self.trade_in_id:
            if not (self.trade_in_brand_id or self.trade_in_brand or self.trade_in_model):
                raise UserError(_('Please enter the Trade-In Brand and Model before creating the inspection record.'))
            reg_no = (self.trade_in_registration_number or '').strip().upper()
            if not reg_no:
                raise ValidationError(_('Please enter the Trade-In Vehicle Registration Number before creating the inspection record.'))
            brand_name = (self.trade_in_brand_id.name if self.trade_in_brand_id else (self.trade_in_brand or '')).strip() or False
            trade_in = self.env['automobile.trade.in'].sudo().create({
                'job_card_id': self.id,
                'partner_id': self.partner_id.id,
                'company_id': (self.company_id or self.env.company).id,
                'brand_id': self.trade_in_brand_id.id if self.trade_in_brand_id else False,
                'trade_in_brand': brand_name,
                'trade_in_model': (self.trade_in_model or '').strip() or False,
                'vehicle_year': (self.trade_in_year or '').strip() or False,
                'registration_number': reg_no,
                'expected_value': self.trade_in_expected_value or 0.0,
                'inspection_location': self.trade_in_inspection_location,
                'inspection_datetime': self.trade_in_inspection_datetime or fields.Datetime.now(),
            })
            self.with_context(skip_trade_in_intake_lock=True, skip_state_lock=True).sudo().write({
                'has_trade_in': True,
                'trade_in_id': trade_in.id,
                'trade_in_ids': [Command.link(trade_in.id)],
            })
        return self.action_view_trade_in()

    def action_create_another_trade_in(self):
        """Create a new Draft Trade-In record for another vehicle with Customer & Job Card pre-filled."""
        self.ensure_one()
        if not (
            self.env.user.has_group('automobile_sales.group_automobile_salesperson')
            or self.env.user.has_group('automobile_sales.group_automobile_sales_manager')
            or self.env.user.has_group('automobile_sales.group_trade_in_inspector')
            or self.env.user.has_group('automobile_sales.group_automobile_admin')
        ):
            raise AccessError(_('Only Salesperson, Sales Manager, Trade-In Inspector, or Administrator can create a new Trade-In record.'))
        if not self.partner_id:
            raise UserError(_('Please select a Customer before creating a Trade-In Inspection.'))
        all_ti = self.sudo().trade_in_ids | self.sudo().trade_in_id
        latest_rejected = all_ti.filtered(
            lambda t: t.state in ('rejected', 'customer_rejected')
        ).sorted('id', reverse=True)[:1]
        new_vals = {
            'company_id': (self.company_id or self.env.company).id,
            'job_card_id': self.id,
            'sale_order_id': self.active_sale_order_id.id if self.active_sale_order_id else False,
            'partner_id': self.partner_id.id,
            'attempt_number': 1,
            'state': 'draft',
        }
        if latest_rejected:
            new_vals.update({
                'inspector_id': latest_rejected.inspector_id.id if latest_rejected.inspector_id else False,
                'previous_trade_in_id': latest_rejected.id,
                'previous_trade_in_ids': [Command.set((latest_rejected.previous_trade_in_ids | latest_rejected).ids)],
            })
        new_trade_in = self.env['automobile.trade.in'].sudo().with_context(
            skip_state_lock=True,
            skip_job_card_vehicle_autofill=True,
        ).create(new_vals)
        self.with_context(skip_trade_in_intake_lock=True, skip_state_lock=True).sudo().write({
            'has_trade_in': True,
            'trade_in_id': new_trade_in.id,
            'trade_in_ids': [Command.link(new_trade_in.id)],
        })
        self.message_post(body=_(
            'Created new Draft Trade-In %s for another vehicle (Customer: %s).',
            new_trade_in.name,
            self.partner_id.display_name,
        ))
        return {
            'name': _('New Trade-In Evaluation'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.trade.in',
            'res_id': new_trade_in.id,
            'view_mode': 'form',
        }

    def _check_quotation_creation_gates(self):
        """Validate constraints on quotation creation gates."""
        self.ensure_one()

        if not self.insurance_line_id:
            raise UserError(_(
                'Please select an Insurance Policy on the Insurance tab of Job Card %s before creating a Quotation.',
                self.name,
            ))
        if self.vehicle_type_model_id and self.insurance_line_id.vehicle_type_id != self.vehicle_type_model_id:
            raise UserError(_(
                'Selected Insurance Policy "%s" is not applicable to vehicle type "%s".',
                self.insurance_line_id.name,
                self.vehicle_type_model_id.display_name,
            ))
        years = int(self.customer_insurance_years or '1')
        if int(self.insurance_line_id.min_years or '1') > years:
            raise UserError(_(
                'Selected Insurance Policy "%s" requires at least %s year(s).',
                self.insurance_line_id.name,
                self.insurance_line_id.min_years,
            ))

    def _prepare_quotation_vals(self):
        """Prepare dictionary values for quotation vals."""
        self.ensure_one()
        vehicle_product = self._resolve_vehicle_product()
        eligible_trade_ins = self._get_quotation_trade_ins()
        vals = {
            'partner_id': self.partner_id.id,
            'company_id': (self.company_id or self.env.company).id,
            'job_card_id': self.id,
            'opportunity_id': self.lead_id.id if self.lead_id else False,
            'user_id': self.user_id.id or self.env.uid,
            'team_id': self.team_id.id if self.team_id else False,
            'origin': self.name,
            'tag_ids': [Command.set(self.tag_ids.ids)] if self.tag_ids else [],
            'parent_fleet_model_id': (self.parent_fleet_model_id or (self.fleet_model_id.parent_model if self.fleet_model_id else False)).id if (self.parent_fleet_model_id or (self.fleet_model_id and self.fleet_model_id.parent_model)) else False,
            'fleet_model_id': self.fleet_model_id.id if self.fleet_model_id else False,
            'vehicle_product_id': vehicle_product.id if vehicle_product else False,
            'crm_approved_discount_pct': self.discount_requested_pct if self.discount_requested_pct > 0 else 0.0,
            'insurance_line_id': self.insurance_line_id.id if self.insurance_line_id else False,
            'customer_insurance_years': self.customer_insurance_years or '1',
            'insurance_amount': self.insurance_calculated_amount if self.insurance_line_id else 0.0,
            'is_fancy_number': self.is_fancy_number,
            'fancy_requested_no': self.fancy_requested_no if self.is_fancy_number else False,
            'fancy_number_fee': self.fancy_number_fee if self.is_fancy_number else 0.0,
        }
        if eligible_trade_ins:
            vals.update({
                'has_trade_in': True,
                'trade_in_id': eligible_trade_ins[:1].id,
                'trade_in_ids': [Command.set(eligible_trade_ins.ids)],
            })
        else:
            vals.update({
                'has_trade_in': False,
                'trade_in_id': False,
                'trade_in_ids': [Command.clear()],
            })
        return vals

    def _prepare_quotation_update_vals(self, order):
        """Prepare dictionary values for quotation update vals."""
        self.ensure_one()
        vehicle_product = self._resolve_vehicle_product()
        eligible_trade_ins = self._get_quotation_trade_ins(order)
        vals = {
            'opportunity_id': self.lead_id.id if self.lead_id else False,
            'user_id': self.user_id.id or self.env.uid,
            'team_id': self.team_id.id if self.team_id else False,
            'tag_ids': [Command.set(self.tag_ids.ids)] if self.tag_ids else [Command.clear()],
            'parent_fleet_model_id': (self.parent_fleet_model_id or (self.fleet_model_id.parent_model if self.fleet_model_id else False)).id if (self.parent_fleet_model_id or (self.fleet_model_id and self.fleet_model_id.parent_model)) else False,
            'fleet_model_id': self.fleet_model_id.id if self.fleet_model_id else False,
            'vehicle_product_id': vehicle_product.id if vehicle_product else False,
            'crm_approved_discount_pct': self.discount_requested_pct if self.discount_requested_pct > 0 else 0.0,
            'insurance_line_id': self.insurance_line_id.id if self.insurance_line_id else False,
            'customer_insurance_years': self.customer_insurance_years or '1',
            'insurance_amount': self.insurance_calculated_amount if self.insurance_line_id else 0.0,
            'is_fancy_number': self.is_fancy_number,
            'fancy_requested_no': self.fancy_requested_no if self.is_fancy_number else False,
            'fancy_number_fee': self.fancy_number_fee if self.is_fancy_number else 0.0,
        }
        if self.partner_id and order.partner_id != self.partner_id:
            vals['partner_id'] = self.partner_id.id
        if eligible_trade_ins:
            vals.update({
                'has_trade_in': True,
                'trade_in_id': eligible_trade_ins[:1].id,
                'trade_in_ids': [Command.set(eligible_trade_ins.ids)],
            })
        else:
            vals.update({
                'has_trade_in': False,
                'trade_in_id': False,
                'trade_in_ids': [Command.clear()],
            })
        return vals

    def action_create_quotation(self):
        """Execute workflow action: create quotation."""
        self.ensure_one()
        if self.state in ('done', 'cancelled'):
            raise UserError(_('Cannot create a Quotation from a Done or Cancelled Job Card.'))

        self._check_quotation_creation_gates()
        vehicle_product = self._resolve_vehicle_product()
        if vehicle_product and self.vehicle_product_id != vehicle_product:
            self.with_context(skip_state_lock=True, skip_so_sync=True).write({
                'vehicle_product_id': vehicle_product.id,
            })
        order = self.env['sale.order'].create(self._prepare_quotation_vals())
        # Ensure all automobile lines (vehicle, statutory, customisations, trade-in) are populated
        order.action_build_automobile_lines()
        self.with_context(skip_state_lock=True, skip_so_sync=True).write({'state': 'quoted'})
        self.message_post(body=_('Quotation %s created from Job Card.', order.name))
        if self.lead_id:
            self.lead_id.message_post(body=_('Quotation %s created via Job Card %s.', order.name, self.name))
        return {
            'name': _('Quotation'),
            'type': 'ir.actions.act_window',
            'res_model': 'sale.order',
            'res_id': order.id,
            'view_mode': 'form',
        }

    def action_update_quotation(self):
        """Execute workflow action: update quotation."""
        self.ensure_one()
        if self.state in ('done', 'cancelled'):
            raise UserError(_('Cannot update a Quotation from a Done or Cancelled Job Card.'))
        order = self.active_sale_order_id
        if not order:
            raise UserError(_('No active draft/sent Quotation found for Job Card %s to update.', self.name))
        self._check_quotation_creation_gates()
        vehicle_product = self._resolve_vehicle_product()
        if vehicle_product and self.vehicle_product_id != vehicle_product:
            self.with_context(skip_state_lock=True, skip_so_sync=True).write({
                'vehicle_product_id': vehicle_product.id,
            })
        order.action_sync_from_job_card()
        self.with_context(skip_state_lock=True, skip_so_sync=True).write({'state': 'quoted'})
        self.message_post(body=_('Quotation %s updated from Job Card.', order.name))
        order.message_post(body=_('Quotation updated from reopened Job Card %s.', self.name))
        if self.lead_id:
            self.lead_id.message_post(body=_('Quotation %s updated via Job Card %s.', order.name, self.name))
        return {
            'name': _('Quotation'),
            'type': 'ir.actions.act_window',
            'res_model': 'sale.order',
            'res_id': order.id,
            'view_mode': 'form',
        }

    def action_confirm(self):
        """Execute workflow action: confirm."""
        for rec in self:
            if rec.state != 'quoted':
                raise UserError(_('Only Job Cards with a Quotation Created can be confirmed.'))
            rec.with_context(skip_state_lock=True, skip_so_sync=True).write({'state': 'done'})
            rec.message_post(body=_('Job Card confirmed and marked as Done.'))
        return True

    def action_reopen_negotiation(self):
        """Execute workflow action: reopen negotiation."""
        for rec in self:
            if rec.state not in ('quoted', 'cancelled'):
                continue
            confirmed_orders = rec.sale_order_ids.filtered(lambda o: o.state == 'sale')
            if confirmed_orders:
                raise UserError(_(
                    'Cannot reopen negotiation for Job Card %s because Sales Order %s is already confirmed.',
                    rec.name,
                    ', '.join(confirmed_orders.mapped('name')),
                ))
            rec.with_context(skip_state_lock=True, skip_so_sync=True).write({'state': 'negotiation'})
        return True

    def action_cancel(self):
        """Execute workflow action: cancel."""
        for rec in self:
            if rec.state == 'done':
                raise UserError(_('Cannot cancel a Done Job Card.'))
            rec.with_context(skip_state_lock=True, skip_so_sync=True).write({'state': 'cancelled'})
        return True

    def action_view_lead(self):
        """Open window action for lead."""
        self.ensure_one()
        return {
            'name': _('CRM Opportunity'),
            'type': 'ir.actions.act_window',
            'res_model': 'crm.lead',
            'res_id': self.lead_id.id,
            'view_mode': 'form',
        }

    def action_view_trade_in(self):
        """Open window action for trade in."""
        self.ensure_one()
        all_ids = (self.sudo().trade_in_ids | self.sudo().trade_in_id).ids
        all_trade_ins = self.env['automobile.trade.in'].search([('id', 'in', all_ids)]) if all_ids else self.env['automobile.trade.in']
        action = {
            'name': _('Trade-In Inspections'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.trade.in',
            'view_mode': 'list,form',
            'domain': [('id', 'in', all_trade_ins.ids)],
            'context': {
                'default_job_card_id': self.id,
                'default_partner_id': self.partner_id.id if self.partner_id else False,
                'default_company_id': (self.company_id or self.env.company).id,
            },
        }
        if len(all_trade_ins) == 1:
            action['name'] = _('Trade-In Inspection')
            action['view_mode'] = 'form'
            action['res_id'] = all_trade_ins.id
        return action

    def action_view_test_drives(self):
        """Open window action for test drives."""
        self.ensure_one()
        return {
            'name': _('Test Drive Appointments'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.test.drive',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.test_drive_ids.ids)],
            'context': {
                'default_lead_id': self.lead_id.id if self.lead_id else False,
                'default_partner_id': self.partner_id.id if self.partner_id else False,
            },
        }

    def action_view_quotations(self):
        """Open window action for quotations."""
        self.ensure_one()
        action = {
            'name': _('Quotations / Sales Orders'),
            'type': 'ir.actions.act_window',
            'res_model': 'sale.order',
            'view_mode': 'list,form',
            'domain': [('job_card_id', '=', self.id)],
            'context': {
                'default_job_card_id': self.id,
                'default_partner_id': self.partner_id.id if self.partner_id else False,
            },
        }
        if len(self.sale_order_ids) == 1:
            action['view_mode'] = 'form'
            action['res_id'] = self.sale_order_ids.id
        return action


class AutomobileJobCardLine(models.Model):
    """Job Card Vehicle Customisation / Accessory Line model."""

    _name = 'automobile.job.card.line'
    _description = 'Job Card Vehicle Customisation / Accessory Line'
    _order = 'sequence, id'

    job_card_id = fields.Many2one(
        'automobile.job.card',
        string='Job Card',
        required=True,
        ondelete='cascade',
        index=True,
    )
    company_id = fields.Many2one(
        'res.company',
        related='job_card_id.company_id',
        store=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='job_card_id.currency_id',
        store=True,
    )
    sequence = fields.Integer(string='Sequence', default=10)
    product_id = fields.Many2one(
        'product.product',
        string='Accessory / Customisation',
        required=True,
        domain="[('is_vehicle_accessory', '=', True)]",
    )
    name = fields.Char(
        string='Description',
        required=True,
    )
    quantity = fields.Float(
        string='Quantity',
        default=1.0,
        required=True,
    )
    price_unit = fields.Monetary(
        string='Unit Price',
        currency_field='currency_id',
        help='Unit selling price for this accessory/customisation carried over to the Quotation.',
    )
    price_subtotal = fields.Monetary(
        string='Subtotal',
        currency_field='currency_id',
        compute='_compute_price_subtotal',
        store=True,
    )
    notes = fields.Html(
        string='Customisation / Fitting Notes',
        help='Specify fitting instructions, color/finish details, or workshop remarks for this accessory.',
    )

    @api.depends('quantity', 'price_unit')
    def _compute_price_subtotal(self):
        """Compute price subtotal."""
        for line in self:
            line.price_subtotal = (line.quantity or 0.0) * (line.price_unit or 0.0)

    @api.constrains('product_id', 'job_card_id')
    def _check_allowed_model_customization(self):
        """Validate constraints on allowed model customization."""
        for line in self:
            model = line.job_card_id.fleet_model_id or (
                line.job_card_id.vehicle_product_id and line.job_card_id.vehicle_product_id.fleet_model_id
            )
            if not model:
                continue
            if not model.customization_possible:
                raise ValidationError(_(
                    'Customisations are not allowed for vehicle model "%s".',
                    model.display_name,
                ))
            if line.product_id and line.product_id not in model.possible_customization_ids:
                raise ValidationError(_(
                    'Accessory "%s" is not in the allowed customisations for vehicle model "%s".',
                    line.product_id.display_name,
                    model.display_name,
                ))

    @api.constrains('product_id', 'job_card_id')
    def _check_unique_customization_product(self):
        """Validate constraints on unique customization product."""
        for line in self.filtered(lambda l: l.product_id and l.job_card_id):
            dup = line.job_card_id.customisation_line_ids.filtered(
                lambda l: l.id != line.id and l.product_id == line.product_id
            )
            if dup:
                raise ValidationError(_(
                    'Customisation "%s" is already added on Job Card %s. Update its quantity instead of adding it again.',
                    line.product_id.display_name,
                    line.job_card_id.name,
                ))

    @api.onchange('product_id')
    def _onchange_product_id(self):
        """Update dependent fields when product changes."""
        for line in self:
            if line.product_id:
                line.name = line.product_id.display_name
                line.price_unit = line.product_id.lst_price

    @api.model_create_multi
    def create(self, vals_list):
        """Create records with automobile dealership defaults and validations."""
        if not self.env.su and not self.env.context.get('skip_state_lock'):
            card_ids = [vals['job_card_id'] for vals in vals_list if vals.get('job_card_id')]
            if card_ids:
                locked_ro = self.env['automobile.job.card'].browse(card_ids).filtered(lambda r: r.state in ('quoted', 'done'))
                if locked_ro:
                    raise AccessError(_(
                        'Job Card %s is read-only once Quoted or Done.',
                        ', '.join(locked_ro.mapped('name')),
                    ))
        lines = super().create(vals_list)
        if not self.env.context.get('skip_so_sync'):
            lines.mapped('job_card_id')._sync_to_active_quotation()
        return lines

    def write(self, vals):
        """Update records while enforcing dealership workflow locks and syncs."""
        if not self.env.su and not self.env.context.get('skip_state_lock'):
            locked_ro = self.mapped('job_card_id').filtered(lambda r: r.state in ('quoted', 'done'))
            if locked_ro:
                raise AccessError(_(
                    'Job Card %s is read-only once Quoted or Done.',
                    ', '.join(locked_ro.mapped('name')),
                ))
        res = super().write(vals)
        if not self.env.context.get('skip_so_sync'):
            self.mapped('job_card_id')._sync_to_active_quotation()
        return res

    def unlink(self):
        """Delete records after validating dealership deletion constraints."""
        if not self.env.su and not self.env.context.get('skip_state_lock'):
            locked_ro = self.mapped('job_card_id').filtered(lambda r: r.state in ('quoted', 'done'))
            if locked_ro:
                raise AccessError(_(
                    'Job Card %s is read-only once Quoted or Done.',
                    ', '.join(locked_ro.mapped('name')),
                ))
        linked_so_lines = self.env['sale.order.line'].sudo().search([
            ('job_card_line_id', 'in', self.ids),
            ('order_id.state', 'in', ('draft', 'sent')),
        ])
        if linked_so_lines:
            linked_so_lines.unlink()
        return super().unlink()
