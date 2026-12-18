# -*- coding: utf-8 -*-

import re

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError


_RTO_SYSTEM_WRITE_FIELDS = frozenset({
    'message_main_attachment_id',
    'message_follower_ids',
    'message_ids',
    'activity_ids',
})

_REG_NO_RE = re.compile(r'^[A-Z0-9][A-Z0-9\s-]{3,20}[A-Z0-9]$')


class AutomobileRtoRegistration(models.Model):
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
        required=True,
        copy=False,
        ondelete='cascade',
        tracking=True,
    )
    partner_id = fields.Many2one(
        'res.partner',
        related='sale_order_id.partner_id',
        string='Customer',
        store=True,
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Fleet Vehicle (VIN)',
        copy=False,
        tracking=True,
    )
    vehicle_product_id = fields.Many2one(
        'product.product',
        related='sale_order_id.vehicle_product_id',
        string='Vehicle Variant',
        store=True,
    )
    rto_user_id = fields.Many2one(
        'res.users',
        string='Registration Officer',
        copy=False,
        default=lambda self: self.env.user,
        tracking=True,
    )
    rto_office = fields.Char(string='RTO Office', copy=False, tracking=True)
    application_no = fields.Char(string='RTO Application Number', copy=False, tracking=True)
    perm_reg_no = fields.Char(string='Permanent Registration No.', copy=False, tracking=True)
    rto_fee_paid = fields.Monetary(string='RTO Fee Paid', currency_field='currency_id', copy=False, tracking=True)
    registration_date = fields.Date(string='Registration Date', copy=False, tracking=True)
    attachment_ids = fields.Many2many(
        'ir.attachment',
        'automobile_rto_attachment_rel',
        'rto_id',
        'attachment_id',
        string='RTO Documents',
        copy=False,
        tracking=True,
    )
    notes = fields.Text(string='RTO Notes', copy=False, tracking=True)
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('submitted', 'Submitted'),
            ('registered', 'Registered'),
            ('cancelled', 'Cancelled'),
        ],
        string='Registration Status',
        default='draft',
        required=True,
        copy=False,
        tracking=True,
    )

    # --- Fancy / Choice Number (Standalone Form & Smart Button) ---
    is_fancy_number = fields.Boolean(string='Fancy / Choice Number Requested', copy=False, tracking=True)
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
        store=True,
        tracking=True,
    )
    fancy_requested_no = fields.Char(
        related='fancy_number_id.fancy_requested_no',
        string='Requested Fancy / Choice No.',
        readonly=True,
    )
    fancy_booking_ref = fields.Char(
        related='fancy_number_id.fancy_booking_ref',
        string='Fancy Booking / Allotment Ref.',
        readonly=True,
    )
    fancy_allotment_expiry = fields.Date(
        related='fancy_number_id.fancy_allotment_expiry',
        string='Allotment Valid Upto',
        readonly=True,
    )
    fancy_fee_paid_by = fields.Selection(
        related='fancy_number_id.fancy_fee_paid_by',
        string='Fancy Fee Paid By',
        readonly=True,
    )
    fancy_number_fee = fields.Monetary(
        related='fancy_number_id.fancy_number_fee',
        string='Fancy Number Fee',
        currency_field='currency_id',
        readonly=True,
    )
    fancy_allotment_doc = fields.Binary(
        related='fancy_number_id.fancy_allotment_doc',
        string='Allotment Letter (PDF)',
        readonly=True,
    )
    fancy_allotment_filename = fields.Char(
        related='fancy_number_id.fancy_allotment_filename',
        string='Allotment Letter Filename',
        readonly=True,
    )

    # --- Linked License Plate (HSRP) & RC Book Records (Smart Buttons) ---
    license_plate_id = fields.Many2one(
        'automobile.license.plate',
        string='License Plate (HSRP)',
        copy=False,
        tracking=True,
    )
    rc_book_id = fields.Many2one(
        'automobile.rc.book',
        string='RC Book',
        copy=False,
        tracking=True,
    )
    plate_state = fields.Selection(
        related='license_plate_id.state',
        string='License Plate Status',
        store=True,
    )
    rc_state = fields.Selection(
        related='rc_book_id.state',
        string='RC Book Status',
        store=True,
    )
    rc_number = fields.Char(
        related='rc_book_id.rc_number',
        string='RC Number',
        readonly=True,
    )
    rc_issue_date = fields.Date(
        related='rc_book_id.rc_issue_date',
        string='RC Issue Date',
        readonly=True,
    )
    rc_valid_upto = fields.Date(
        related='rc_book_id.rc_valid_upto',
        string='RC Valid Upto',
        readonly=True,
    )
    rc_digital_copy = fields.Binary(
        related='rc_book_id.rc_digital_copy',
        string='RC Document (PDF)',
        readonly=True,
    )
    rc_digital_filename = fields.Char(
        related='rc_book_id.rc_digital_filename',
        string='RC PDF Filename',
        readonly=True,
    )
    plate_allotted_email_sent = fields.Boolean(
        related='license_plate_id.plate_allotted_email_sent',
        string='Plate Allotted Email Sent',
    )

    # --- Notification Tracking & Helpers ---
    rto_ready_email_sent = fields.Boolean(
        string='RTO Ready Email Sent',
        copy=False,
        tracking=True,
    )
    is_editable = fields.Boolean(compute='_compute_is_editable')
    is_reg_no_editable = fields.Boolean(compute='_compute_is_editable')
    has_active_rto = fields.Boolean(compute='_compute_has_active_rto')
    is_delivery_vehicle_in_stock = fields.Boolean(
        related='sale_order_id.is_delivery_vehicle_in_stock',
        string='Delivery Vehicles On Hand',
    )

    @api.depends('sale_order_id', 'sale_order_id.rto_id', 'sale_order_id.rto_id.state', 'state')
    def _compute_has_active_rto(self):
        for rec in self:
            if not rec.sale_order_id:
                rec.has_active_rto = False
                continue
            rec.has_active_rto = bool(self.sudo().search_count([
                ('id', '!=', rec.id),
                ('sale_order_id', '=', rec.sale_order_id.id),
                ('state', '!=', 'cancelled'),
            ]))

    @api.depends('is_fancy_number', 'fancy_number_id.state')
    def _compute_fancy_status(self):
        for rec in self:
            if not rec.is_fancy_number:
                rec.fancy_status = 'not_applicable'
            elif rec.fancy_number_id:
                rec.fancy_status = rec.fancy_number_id.state
            else:
                rec.fancy_status = 'requested'

    def _compute_is_editable(self):
        for rec in self:
            rec.is_editable = rec.state == 'draft'
            rec.is_reg_no_editable = rec.state in ('draft', 'submitted')

    @staticmethod
    def _normalize_vals(vals):
        for fname in ('perm_reg_no', 'application_no'):
            if fname in vals and isinstance(vals[fname], str):
                vals[fname] = vals[fname].strip().upper() or False
        if 'rto_office' in vals and isinstance(vals['rto_office'], str):
            vals['rto_office'] = vals['rto_office'].strip() or False
        return vals

    # --- Model Validations ---
    @api.constrains('sale_order_id', 'state')
    def _check_unique_active_sale_order(self):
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

    @api.constrains('perm_reg_no', 'company_id', 'state')
    def _check_perm_reg_no(self):
        for rec in self.filtered('perm_reg_no'):
            plate = rec.perm_reg_no.strip().upper()
            if not _REG_NO_RE.fullmatch(plate):
                raise ValidationError(_(
                    'Permanent Registration No. "%s" must be 5-22 alphanumeric characters (letters, digits, hyphens, or spaces; e.g. KL-07-CD-1234).',
                    plate,
                ))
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

    @api.constrains('rto_fee_paid', 'state')
    def _check_fees_non_negative(self):
        for rec in self:
            if rec.rto_fee_paid < 0:
                raise ValidationError(_('RTO Fee Paid cannot be negative.'))
            if rec.state in ('submitted', 'registered') and rec.rto_fee_paid <= 0:
                raise ValidationError(_(
                    'RTO Fee Paid must be greater than zero for RTO Registration %s once Submitted or Registered.',
                    rec.name,
                ))

    @api.constrains('attachment_ids', 'state')
    def _check_required_rto_documents(self):
        for rec in self:
            if rec.state in ('submitted', 'registered') and not rec.attachment_ids:
                raise ValidationError(_(
                    'At least one RTO Document is required for RTO Registration %s once Submitted or Registered.',
                    rec.name,
                ))

    @api.constrains('registration_date')
    def _check_registration_date(self):
        today = fields.Date.context_today(self)
        for rec in self.filtered('registration_date'):
            if rec.registration_date > today:
                raise ValidationError(_('Registration Date cannot be in the future.'))

    def _check_rto_group(self):
        if not self.env.user.has_group('automobile_sales.group_rto_registration'):
            raise AccessError(_('Only Registration Group members can manage RTO registrations.'))

    def _send_customer_rto_ready_email(self):
        template = self.env.ref('automobile_sales.mail_template_rto_ready_customer', raise_if_not_found=False)
        for rec in self:
            if rec.rto_ready_email_sent:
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

    def _ensure_fancy_number_record(self, initial_vals=None):
        FancyNumber = self.env['automobile.fancy.number'].sudo()
        for rec in self:
            fancy = rec.fancy_number_id or FancyNumber.search([('rto_id', '=', rec.id)], limit=1)
            if not fancy:
                vals = {'rto_id': rec.id}
                if initial_vals:
                    vals.update({k: v for k, v in initial_vals.items() if v is not None})
                fancy = FancyNumber.create(vals)
            if rec.fancy_number_id != fancy:
                rec.with_context(skip_state_lock=True).write({'fancy_number_id': fancy.id})

    def _ensure_rc_book_record(self):
        RcBook = self.env['automobile.rc.book'].sudo()
        for rec in self:
            rc = rec.rc_book_id or RcBook.search([('rto_id', '=', rec.id)], limit=1)
            if not rc:
                rc = RcBook.create({'rto_id': rec.id})
            if rec.rc_book_id != rc:
                rec.with_context(skip_state_lock=True).write({'rc_book_id': rc.id})

    def _ensure_license_plate_record(self):
        LicensePlate = self.env['automobile.license.plate'].sudo()
        for rec in self:
            plate = rec.license_plate_id or LicensePlate.search([('rto_id', '=', rec.id)], limit=1)
            if not plate:
                plate = LicensePlate.create({'rto_id': rec.id})
            if rec.license_plate_id != plate:
                rec.with_context(skip_state_lock=True).write({'license_plate_id': plate.id})

    @api.model_create_multi
    def create(self, vals_list):
        SaleOrder = self.env['sale.order'].sudo()
        fancy_init_fields = (
            'fancy_requested_no',
            'fancy_booking_ref',
            'fancy_allotment_expiry',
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
                if order.is_automobile_order and (not order.pdi_id or order.pdi_id.state != 'passed'):
                    raise UserError(_(
                        'RTO Registration can only be created after PDI Checklist is marked PASSED for Sales Order %s.',
                        order.name,
                    ))
            if not vals.get('name') or vals.get('name') == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('automobile.rto.registration') or _('New')
            cleaned.append(vals)
            fancy_inits.append(fancy_init)
        records = super().create(cleaned)
        for rec, fancy_init in zip(records, fancy_inits):
            if rec.is_fancy_number:
                rec._ensure_fancy_number_record(initial_vals=fancy_init)
        records.filtered('is_delivery_vehicle_in_stock')._send_customer_rto_ready_email()
        return records

    def write(self, vals):
        vals = self._normalize_vals(dict(vals))
        if not self.env.context.get('skip_state_lock') and not self.env.su:
            written = set(vals.keys()) - _RTO_SYSTEM_WRITE_FIELDS
            if written:
                for rec in self:
                    if rec.state == 'submitted':
                        if not (written <= {'perm_reg_no', 'notes'}):
                            raise AccessError(_(
                                'RTO Registration %s is in Submitted stage. Only Permanent Registration No. and Notes can be edited.',
                                rec.name,
                            ))
                    elif rec.state != 'draft':
                        if not (written <= {'notes'}):
                            raise AccessError(_(
                                'RTO Registration %s is locked once Registered or Cancelled. Only the Notes field can be updated.',
                                rec.name,
                            ))
        if 'is_fancy_number' in vals and not vals['is_fancy_number']:
            for rec in self:
                if rec.fancy_number_id and rec.fancy_number_id.state == 'allotted':
                    raise UserError(_(
                        'Cannot disable Fancy / Choice Number on %s after it has already been allotted.',
                        rec.name,
                    ))
        res = super().write(vals)
        if vals.get('is_fancy_number'):
            self.filtered('is_fancy_number')._ensure_fancy_number_record()
        if 'is_fancy_number' in vals and not vals['is_fancy_number']:
            to_unlink = self.mapped('fancy_number_id').filtered(lambda f: f.state != 'allotted')
            if to_unlink:
                self.with_context(skip_state_lock=True).write({'fancy_number_id': False})
                to_unlink.sudo().unlink()
            self._remove_unbilled_fancy_so_line()
        if 'attachment_ids' in vals or 'state' in vals:
            self._check_required_rto_documents()
        if 'rto_fee_paid' in vals:
            self.filtered(lambda r: r.state in ('submitted', 'registered'))._sync_charges_to_sale_order()
        return res

    def _remove_unbilled_fancy_so_line(self):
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
                order.sudo()._upsert_automobile_charge_line(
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
                order.sudo()._upsert_automobile_charge_line(
                    'fancy_number',
                    'fancy_number',
                    fancy_label,
                    rec.fancy_number_fee,
                    sequence=42,
                )

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        if any(rec.state != 'draft' for rec in self):
            raise UserError(_('RTO Registration records cannot be deleted when not in Draft state.'))

    def _check_delivery_vehicles_in_stock(self):
        for rec in self:
            if not rec.is_delivery_vehicle_in_stock:
                raise UserError(_(
                    'All vehicles in the Delivery Order for %s must have on-hand stock before submitting or registering RTO %s.',
                    rec.sale_order_id.name,
                    rec.name,
                ))

    # --- Core RTO Actions ---
    def action_submit_rto(self):
        """Submit RTO application (draft -> submitted) and create RC Book record so Digital RC can be issued."""
        self._check_rto_group()
        self._check_delivery_vehicles_in_stock()
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('Only Draft RTO registrations can be submitted.'))
            if not (rec.rto_office and rec.rto_office.strip()):
                raise UserError(_('Please enter the RTO Office before submitting %s.', rec.name))
            if not rec.attachment_ids:
                raise UserError(_('Please upload at least one RTO Document before submitting %s.', rec.name))
            if not rec.rto_fee_paid or rec.rto_fee_paid <= 0:
                raise UserError(_('Please enter the RTO Fee Paid (greater than 0) before submitting %s.', rec.name))
            today = fields.Date.context_today(rec)
            if rec.is_fancy_number:
                if rec.fancy_status not in ('allotted', 'fallback_regular'):
                    status_label = dict(rec._fields['fancy_status'].selection).get(rec.fancy_status, rec.fancy_status)
                    raise UserError(_(
                        'Fancy number request for %s is still "%s". Confirm Fancy Allotted or Fallback to Regular before submitting.',
                        rec.name,
                        status_label,
                    ))
                if rec.fancy_status == 'allotted' and rec.fancy_allotment_expiry and rec.fancy_allotment_expiry < today:
                    raise UserError(_(
                        'Fancy number allotment for %s expired on %s. Renew allotment or switch to Regular Number.',
                        rec.name,
                        rec.fancy_allotment_expiry,
                    ))
                if rec.fancy_status == 'allotted' and rec.fancy_fee_paid_by == 'dealership' and rec.fancy_number_fee <= 0:
                    raise UserError(_(
                        'Please enter the Fancy Number Fee paid by the dealership for %s so it can be billed on the Sales Order.',
                        rec.name,
                    ))
            if rec.perm_reg_no:
                rec._check_perm_reg_no()
            rec.with_context(skip_state_lock=True).write({
                'state': 'submitted',
                'rto_user_id': self.env.user.id,
            })
            rec._sync_charges_to_sale_order()
            rec._ensure_rc_book_record()
            rec.message_post(body=_(
                'RTO application submitted by %s. RC Book (%s) created — enter Permanent Registration No. and issue Digital RC PDF to enable Registration.',
                self.env.user.name,
                rec.rc_book_id.name,
            ))
        return True

    def action_mark_registered(self):
        """Complete RTO Registration (submitted -> registered) after Digital RC is issued and Permanent Reg No. is entered."""
        if not self.env.user.has_group('automobile_sales.group_rto_registration'):
            raise AccessError(_('Only Registration Group or Sales Manager can mark a vehicle as Registered.'))
        self._check_delivery_vehicles_in_stock()
        reg_state = self.env.ref('fleet.fleet_vehicle_state_registered', raise_if_not_found=False)
        for rec in self:
            if rec.state != 'submitted':
                raise UserError(_('RTO Registration %s must be in Submitted state before marking Registered.', rec.name))
            if not rec.rc_book_id or rec.rc_book_id.state != 'digital_issued' or not rec.rc_book_id.rc_digital_copy:
                raise UserError(_(
                    'Digital RC PDF must be issued in RC Book before marking RTO Registration %s as Registered.',
                    rec.name,
                ))
            if not (rec.perm_reg_no and rec.perm_reg_no.strip()):
                raise UserError(_('Please enter the Permanent Registration No. before marking %s as Registered.', rec.name))
            rec._check_perm_reg_no()
            plate = rec.perm_reg_no.strip().upper()
            today = fields.Date.context_today(rec)
            rec.with_context(skip_state_lock=True).write({
                'state': 'registered',
                'perm_reg_no': plate,
                'registration_date': rec.registration_date or today,
                'rto_user_id': self.env.user.id,
            })
            if not rec.rc_book_id.rc_number:
                rec.rc_book_id.sudo().with_context(skip_state_lock=True).write({'rc_number': plate})
            if rec.fleet_vehicle_id:
                fleet_vals = {'license_plate': plate, 'acquisition_date': today}
                if reg_state:
                    fleet_vals['state_id'] = reg_state.id
                rec.fleet_vehicle_id.sudo().with_context(skip_fleet_product_sync=True).write(fleet_vals)
            rec._sync_charges_to_sale_order()
            rec._ensure_license_plate_record()
            if rec.company_id.automobile_hsrp_vendor_id and rec.license_plate_id.state == 'not_ordered':
                rec.license_plate_id.action_order_plate()
            rec.message_post(body=_(
                'RTO Registered with plate %s by %s. License Plate (%s) created.',
                plate,
                self.env.user.name,
                rec.license_plate_id.name,
            ))
            rec.license_plate_id.sudo()._send_customer_plate_email()
            rec.sale_order_id.sudo()._check_and_send_delivery_ready_email()
        return True

    def copy(self, default=None):
        raise UserError(_(
            'RTO Registration records cannot be duplicated. Only one active RTO Registration is allowed per Sales Order.'
        ))

    def action_cancel(self):
        if not self.env.user.has_group('automobile_sales.group_automobile_sales_manager'):
            raise AccessError(_('Only a Sales Manager can cancel an RTO registration record.'))
        for rec in self:
            rec.with_context(skip_state_lock=True).write({'state': 'cancelled'})
        return True

    def action_create_new_rto(self):
        """Create a fresh Draft RTO Registration for the same Sales Order after the previous one was Cancelled."""
        self.ensure_one()
        self._check_rto_group()
        if self.state != 'cancelled':
            raise UserError(_('A new RTO Registration can only be created from a Cancelled RTO Registration.'))
        order = self.sale_order_id
        if not order or order.state == 'cancel':
            raise UserError(_('Cannot create a new RTO Registration for a cancelled or missing Sales Order.'))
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
        msg = _(
            'New RTO Registration %s created following cancelled %s by %s.',
            new_rto.name,
            self.name,
            self.env.user.name,
        )
        self.message_post(body=msg)
        new_rto.message_post(body=msg)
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
        self.ensure_one()
        if not self.fancy_number_id:
            if not self.is_fancy_number:
                raise UserError(_('Fancy / Choice Number is not requested for %s.', self.name))
            self.sudo()._ensure_fancy_number_record()
        return {
            'name': _('Fancy / Choice Number Request'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.fancy.number',
            'res_id': self.fancy_number_id.id,
            'view_mode': 'form',
        }

    def action_open_license_plate(self):
        self.ensure_one()
        if not self.license_plate_id:
            if self.state != 'registered':
                raise UserError(_('License Plate (HSRP) is available only after RTO Registration is marked Registered.'))
            self.sudo()._ensure_license_plate_record()
        return {
            'name': _('License Plate (HSRP)'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.license.plate',
            'res_id': self.license_plate_id.id,
            'view_mode': 'form',
        }

    def action_open_rc_book(self):
        self.ensure_one()
        if not self.rc_book_id:
            if self.state not in ('submitted', 'registered'):
                raise UserError(_('RC Book is available once RTO Application is Submitted.'))
            self.sudo()._ensure_rc_book_record()
        return {
            'name': _('RC Book'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.rc.book',
            'res_id': self.rc_book_id.id,
            'view_mode': 'form',
        }

    def action_view_sale_order(self):
        self.ensure_one()
        return {
            'name': _('Sales Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'sale.order',
            'res_id': self.sale_order_id.id,
            'view_mode': 'form',
        }

    def action_view_fleet_vehicle(self):
        self.ensure_one()
        return {
            'name': _('Fleet Vehicle'),
            'type': 'ir.actions.act_window',
            'res_model': 'fleet.vehicle',
            'res_id': self.fleet_vehicle_id.id,
            'view_mode': 'form',
        }
