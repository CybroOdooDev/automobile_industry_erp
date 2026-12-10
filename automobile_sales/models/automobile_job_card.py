# -*- coding: utf-8 -*-

import re

from odoo import Command, api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError


class AutomobileJobCard(models.Model):
    _name = 'automobile.job.card'
    _description = 'Automobile Dealership Job Card'
    _inherit = ['mail.thread', 'mail.activity.mixin']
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
            ('cancelled', 'Cancelled'),
        ],
        string='Status',
        default='draft',
        required=True,
        tracking=True,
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
    )
    contact_name = fields.Char(
        string='Contact Name',
        tracking=True,
    )
    email_from = fields.Char(
        string='Customer Email',
        tracking=True,
    )
    phone = fields.Char(
        string='Phone',
        tracking=True,
    )
    user_id = fields.Many2one(
        'res.users',
        string='Salesperson',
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
    campaign_id = fields.Many2one('utm.campaign', string='Campaign')
    medium_id = fields.Many2one('utm.medium', string='Medium')
    source_id = fields.Many2one('utm.source', string='Source')
    expected_revenue = fields.Monetary(
        string='Expected Revenue',
        currency_field='currency_id',
        tracking=True,
    )
    lead_description = fields.Html(
        string='Lead Inquiry Notes',
    )

    # --- Vehicle Requirement & Budget ---
    fleet_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Vehicle Model',
        tracking=True,
    )
    vehicle_product_id = fields.Many2one(
        'product.product',
        string='Selected Variant',
        domain="[('is_vehicle', '=', True), ('fleet_model_id', '=?', fleet_model_id)]",
        tracking=True,
    )
    customer_budget = fields.Monetary(
        string='Customer Budget',
        currency_field='currency_id',
        tracking=True,
    )
    vehicle_list_price = fields.Monetary(
        string='Ex-Showroom Price',
        currency_field='currency_id',
        compute='_compute_pricing_summary',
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
    )
    customisation_notes = fields.Text(
        string='Customisation Notes & Specifications',
        tracking=True,
    )
    customisation_total = fields.Monetary(
        string='Customisation Total',
        currency_field='currency_id',
        compute='_compute_pricing_summary',
    )

    # --- Negotiation & Discount Approval (moved from CRM Lead) ---
    discount_requested_pct = fields.Float(
        string='Total Discount (%)',
        tracking=True,
    )
    requires_discount_approval = fields.Boolean(
        string='Requires Discount Approval',
        compute='_compute_requires_discount_approval',
        store=True,
    )
    discount_approval_state = fields.Selection(
        selection=[
            ('none', 'No Approval Needed / Requested'),
            ('pending', 'Pending Sales Manager Approval'),
            ('approved', 'Approved by Sales Manager'),
            ('rejected', 'Rejected by Sales Manager'),
        ],
        string='Discount Approval Status',
        default='none',
        copy=False,
        tracking=True,
    )
    discount_approved_by_id = fields.Many2one(
        'res.users',
        string='Discount Approved By',
        readonly=True,
        copy=False,
        tracking=True,
    )
    discount_manager_notes = fields.Text(
        string='Manager Approval Notes',
        tracking=True,
    )
    estimated_net_total = fields.Monetary(
        string='Estimated Vehicle & Customisation Total',
        currency_field='currency_id',
        compute='_compute_pricing_summary',
        help='Ex-showroom price after discount, plus customisations, minus approved trade-in credit (excluding statutory fees).',
    )

    # --- Trade-In Data (handled on Job Card & Trade-In Inspection) ---
    has_trade_in = fields.Boolean(
        string='Customer Has Trade-In',
        tracking=True,
    )
    trade_in_id = fields.Many2one(
        'automobile.trade.in',
        string='Trade-In Record',
        copy=False,
        tracking=True,
    )
    trade_in_state = fields.Selection(
        related='trade_in_id.state',
        string='Trade-In Status',
    )
    trade_in_brand = fields.Char(
        string='Trade-In Brand',
        tracking=True,
    )
    trade_in_model = fields.Char(
        string='Trade-In Model',
        tracking=True,
    )
    trade_in_year = fields.Char(
        string='Trade-In Year',
        size=4,
        tracking=True,
    )
    trade_in_expected_value = fields.Monetary(
        string='Customer Expected Value',
        currency_field='currency_id',
        tracking=True,
    )
    trade_in_assessed_value = fields.Monetary(
        string='Approved Trade-In Value',
        related='trade_in_id.assessed_value',
        currency_field='currency_id',
    )
    trade_in_inspection_location = fields.Char(
        string='Inspection Location',
        tracking=True,
    )
    trade_in_inspection_datetime = fields.Datetime(
        string='Inspection Date & Time',
        tracking=True,
    )

    # --- Linked Test Drives & Quotations ---
    test_drive_ids = fields.Many2many(
        'automobile.test.drive',
        string='Test Drive Appointments',
        compute='_compute_test_drives',
    )
    test_drive_count = fields.Integer(
        string='Test Drives',
        compute='_compute_test_drives',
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

    def _compute_is_editable(self):
        is_mgr = self.env.user.has_group('automobile_sales.group_automobile_sales_manager')
        for rec in self:
            rec.is_editable = is_mgr or rec.state in ('draft', 'negotiation')

    @api.depends(
        'vehicle_product_id',
        'vehicle_product_id.product_tmpl_id.fleet_model_id',
        'fleet_model_id',
        'fleet_model_id.customization_possible',
        'fleet_model_id.possible_customization_ids',
    )
    def _compute_available_customizations(self):
        all_accessories = self.env['product.product'].sudo().search([('is_vehicle_accessory', '=', True)])
        for rec in self:
            model = rec.fleet_model_id or (rec.vehicle_product_id and rec.vehicle_product_id.product_tmpl_id.fleet_model_id)
            allowed = model.possible_customization_ids if (model and model.customization_possible) else self.env['product.product']
            rec.available_customization_ids = allowed
            rec.selectable_customization_ids = allowed or all_accessories

    @api.depends('discount_requested_pct', 'company_id.discount_approval_limit')
    def _compute_requires_discount_approval(self):
        for rec in self:
            limit = (rec.company_id or self.env.company).discount_approval_limit or 0.0
            rec.requires_discount_approval = bool(rec.discount_requested_pct > limit)

    @api.depends(
        'vehicle_product_id',
        'vehicle_product_id.lst_price',
        'customisation_line_ids.price_subtotal',
        'discount_requested_pct',
        'has_trade_in',
        'trade_in_id.assessed_value',
        'trade_in_id.state',
    )
    def _compute_pricing_summary(self):
        for rec in self:
            vehicle_price = rec.vehicle_product_id.lst_price if rec.vehicle_product_id else 0.0
            custom_total = sum(rec.customisation_line_ids.mapped('price_subtotal'))
            discounted_vehicle = vehicle_price * (1.0 - (rec.discount_requested_pct or 0.0) / 100.0)
            trade_in_credit = (
                rec.trade_in_id.assessed_value
                if rec.has_trade_in and rec.trade_in_id and rec.trade_in_id.state in ('customer_accepted', 'applied')
                else 0.0
            )
            rec.vehicle_list_price = vehicle_price
            rec.customisation_total = custom_total
            rec.estimated_net_total = max(discounted_vehicle + custom_total - trade_in_credit, 0.0)

    @api.depends('lead_id', 'lead_id.test_drive_ids')
    def _compute_test_drives(self):
        for rec in self:
            tds = rec.lead_id.test_drive_ids if rec.lead_id else self.env['automobile.test.drive']
            rec.test_drive_ids = tds
            rec.test_drive_count = len(tds)

    def _compute_sale_order_count(self):
        for rec in self:
            rec.sale_order_count = len(rec.sale_order_ids)

    @api.onchange('fleet_model_id')
    def _onchange_fleet_model_id_variant(self):
        for rec in self:
            if rec.fleet_model_id:
                tmpl = rec.fleet_model_id.product_tmpl_id
                if tmpl and rec.vehicle_product_id.product_tmpl_id != tmpl:
                    variants = tmpl.product_variant_ids
                    rec.vehicle_product_id = variants[:1] if len(variants) == 1 else False
            else:
                rec.vehicle_product_id = False

    @api.constrains('trade_in_year')
    def _check_trade_in_year(self):
        max_year = fields.Date.context_today(self).year + 1
        for rec in self.filtered('trade_in_year'):
            year_str = (rec.trade_in_year or '').strip()
            if not re.fullmatch(r'\d{4}', year_str) or not (1900 <= int(year_str) <= max_year):
                raise ValidationError(_(
                    'Trade-In Year must be a valid 4-digit year (e.g. 2020, between 1900 and %s).',
                    max_year,
                ))

    @api.constrains('discount_requested_pct')
    def _check_discount_requested_pct(self):
        for rec in self:
            if rec.discount_requested_pct < 0 or rec.discount_requested_pct > 100:
                raise ValidationError(_('Total Discount (%) must be between 0 and 100.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals.get('name') == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('automobile.job.card') or _('New')
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.context.get('skip_state_lock') and not self.env.user.has_group('automobile_sales.group_automobile_sales_manager'):
            locked = self.filtered(lambda r: r.state in ('quoted', 'cancelled'))
            if locked:
                raise AccessError(_(
                    'Job Card %s is locked once Quoted or Cancelled. Only a Sales Manager can modify it.',
                    ', '.join(locked.mapped('name')),
                ))
        if not self.env.context.get('skip_trade_in_intake_lock'):
            protected = {
                'has_trade_in',
                'trade_in_brand',
                'trade_in_model',
                'trade_in_year',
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
        if 'discount_requested_pct' in vals and not self.env.context.get('skip_discount_reset'):
            if not self.env.user.has_group('automobile_sales.group_automobile_sales_manager'):
                vals = {**vals, 'discount_approval_state': 'none', 'discount_approved_by_id': False}
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        if any(rec.state != 'draft' for rec in self):
            raise UserError(_('Job Cards cannot be deleted once moved out of Draft status.'))

    def action_start_negotiation(self):
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('Only Draft Job Cards can be moved to Negotiation & Customisation.'))
            rec.with_context(skip_state_lock=True).write({'state': 'negotiation'})
        return True

    def action_request_discount_approval(self):
        for rec in self:
            if not rec.requires_discount_approval:
                raise UserError(_(
                    'Requested discount (%s%%) is within the allowed limit; no approval needed.',
                    rec.discount_requested_pct,
                ))
            updates = {'discount_approval_state': 'pending'}
            if rec.state == 'draft':
                updates['state'] = 'negotiation'
            rec.with_context(skip_state_lock=True).write(updates)
            rec.message_post(body=_(
                'Discount approval requested for %s%% (threshold: %s%%). Pending Sales Manager review.',
                rec.discount_requested_pct,
                (rec.company_id or self.env.company).discount_approval_limit,
            ))
        return True

    def action_approve_discount(self):
        if not self.env.user.has_group('automobile_sales.group_automobile_sales_manager'):
            raise UserError(_('Only a Sales Manager can approve Job Card negotiation discounts.'))
        for rec in self:
            rec.with_context(skip_discount_reset=True, skip_state_lock=True).write({
                'discount_approval_state': 'approved',
                'discount_approved_by_id': self.env.user.id,
            })
            rec.message_post(body=_(
                'Sales Manager %s approved total discount of %s%%.',
                self.env.user.name,
                rec.discount_requested_pct,
            ))
        return True

    def action_reject_discount(self):
        if not self.env.user.has_group('automobile_sales.group_automobile_sales_manager'):
            raise UserError(_('Only a Sales Manager can reject Job Card negotiation discounts.'))
        for rec in self:
            rec.with_context(skip_discount_reset=True, skip_state_lock=True).write({
                'discount_approval_state': 'rejected',
                'discount_approved_by_id': False,
            })
            rec.message_post(body=_(
                'Sales Manager %s rejected the requested discount of %s%%.',
                self.env.user.name,
                rec.discount_requested_pct,
            ))
        return True

    def action_create_trade_in_record(self):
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
            if not (self.trade_in_brand or self.trade_in_model):
                raise UserError(_('Please enter the Trade-In Brand and Model before creating the inspection record.'))
            trade_in = self.env['automobile.trade.in'].sudo().create({
                'lead_id': self.lead_id.id if self.lead_id else False,
                'job_card_id': self.id,
                'partner_id': self.partner_id.id,
                'company_id': (self.company_id or self.env.company).id,
                'trade_in_brand': (self.trade_in_brand or '').strip() or False,
                'trade_in_model': (self.trade_in_model or '').strip() or False,
                'vehicle_year': (self.trade_in_year or '').strip() or False,
                'expected_value': self.trade_in_expected_value or 0.0,
                'inspection_location': self.trade_in_inspection_location,
                'inspection_datetime': self.trade_in_inspection_datetime or fields.Datetime.now(),
            })
            self.with_context(skip_trade_in_intake_lock=True, skip_state_lock=True).sudo().write({
                'has_trade_in': True,
                'trade_in_id': trade_in.id,
            })
        return self.action_view_trade_in()

    def _check_quotation_creation_gates(self):
        self.ensure_one()
        if not self.partner_id:
            raise UserError(_('Please select a Customer on Job Card %s before creating a Quotation.', self.name))
        if self.requires_discount_approval and self.discount_approval_state != 'approved':
            raise UserError(_(
                'Total Discount (%s%%) exceeds the allowed limit (%s%%). Obtain Sales Manager approval on Job Card %s before creating a Quotation.',
                self.discount_requested_pct,
                (self.company_id or self.env.company).discount_approval_limit,
                self.name,
            ))
        if self.has_trade_in:
            if not self.trade_in_id or self.trade_in_id.state not in ('customer_accepted', 'applied'):
                raise UserError(_(
                    'Trade-In must be accepted by the customer (or removed/cancelled) before creating a Quotation from Job Card %s.',
                    self.name,
                ))

    def _prepare_quotation_vals(self):
        self.ensure_one()
        vals = {
            'partner_id': self.partner_id.id,
            'company_id': (self.company_id or self.env.company).id,
            'job_card_id': self.id,
            'opportunity_id': self.lead_id.id if self.lead_id else False,
            'user_id': self.user_id.id or self.env.uid,
            'team_id': self.team_id.id if self.team_id else False,
            'origin': self.name,
            'campaign_id': self.campaign_id.id if self.campaign_id else False,
            'medium_id': self.medium_id.id if self.medium_id else False,
            'source_id': self.source_id.id if self.source_id else False,
            'tag_ids': [Command.set(self.tag_ids.ids)] if self.tag_ids else [],
            'fleet_model_id': self.fleet_model_id.id if self.fleet_model_id else False,
            'vehicle_product_id': self.vehicle_product_id.id if self.vehicle_product_id else False,
            'crm_approved_discount_pct': self.discount_requested_pct if self.discount_requested_pct > 0 else 0.0,
        }
        if self.has_trade_in and self.trade_in_id and self.trade_in_id.state in ('customer_accepted', 'applied'):
            vals.update({
                'has_trade_in': True,
                'trade_in_id': self.trade_in_id.id,
            })
        return vals

    def action_create_quotation(self):
        self.ensure_one()
        if self.state == 'cancelled':
            raise UserError(_('Cannot create a Quotation from a Cancelled Job Card.'))
        self._check_quotation_creation_gates()
        order = self.env['sale.order'].create(self._prepare_quotation_vals())
        # Ensure all automobile lines (vehicle, statutory, customisations, trade-in) are populated
        order.action_build_automobile_lines()
        self.with_context(skip_state_lock=True).write({'state': 'quoted'})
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

    def action_reopen_negotiation(self):
        for rec in self:
            if rec.state not in ('quoted', 'cancelled'):
                continue
            rec.with_context(skip_state_lock=True).write({'state': 'negotiation'})
        return True

    def action_cancel(self):
        for rec in self:
            rec.with_context(skip_state_lock=True).write({'state': 'cancelled'})
        return True

    def action_view_lead(self):
        self.ensure_one()
        return {
            'name': _('CRM Opportunity'),
            'type': 'ir.actions.act_window',
            'res_model': 'crm.lead',
            'res_id': self.lead_id.id,
            'view_mode': 'form',
        }

    def action_view_trade_in(self):
        self.ensure_one()
        return {
            'name': _('Trade-In Inspection'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.trade.in',
            'res_id': self.trade_in_id.id,
            'view_mode': 'form',
        }

    def action_view_test_drives(self):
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
    )
    price_subtotal = fields.Monetary(
        string='Subtotal',
        currency_field='currency_id',
        compute='_compute_price_subtotal',
        store=True,
    )
    notes = fields.Char(string='Customisation / Fitting Notes')

    @api.depends('quantity', 'price_unit')
    def _compute_price_subtotal(self):
        for line in self:
            line.price_subtotal = (line.quantity or 0.0) * (line.price_unit or 0.0)

    @api.onchange('product_id')
    def _onchange_product_id(self):
        for line in self:
            if line.product_id:
                line.name = line.product_id.display_name
                line.price_unit = line.product_id.lst_price
