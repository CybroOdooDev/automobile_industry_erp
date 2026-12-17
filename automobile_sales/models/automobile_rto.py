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
        default=lambda self: self.env.company,
        index=True,
        tracking=True,
    )
    currency_id = fields.Many2one(related='company_id.currency_id', store=True)
    sale_order_id = fields.Many2one(
        'sale.order',
        string='Sales Order',
        required=True,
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
        default=lambda self: self.env.user,
        tracking=True,
    )
    rto_office = fields.Char(string='RTO Office', tracking=True)
    application_no = fields.Char(string='RTO Application Number', tracking=True)
    perm_reg_no = fields.Char(string='Registration No.', tracking=True)
    rto_fee_paid = fields.Monetary(string='RTO Fee Paid', currency_field='currency_id', tracking=True)
    registration_date = fields.Date(string='Registration Date', tracking=True)
    attachment_ids = fields.Many2many(
        'ir.attachment',
        'automobile_rto_attachment_rel',
        'rto_id',
        'attachment_id',
        string='RTO Documents',
        tracking=True,
    )
    notes = fields.Text(string='RTO Notes', tracking=True)
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('rc_pending', 'RC Pending'),
            ('registered', 'Registered'),
            ('cancelled', 'Cancelled'),
        ],
        string='Registration Status',
        default='draft',
        required=True,
        tracking=True,
    )

    # --- Fancy / Choice Number ---
    is_fancy_number = fields.Boolean(string='Fancy / Choice Number Requested', tracking=True)
    fancy_requested_no = fields.Char(string='Requested Fancy / Choice No.', tracking=True)
    fancy_status = fields.Selection(
        selection=[
            ('not_applicable', 'Not Applicable'),
            ('requested', 'Requested'),
            ('auction_pending', 'Booked / Auction Pending'),
            ('allotted', 'Allotted'),
            ('fallback_regular', 'Fallback to Regular Number'),
        ],
        string='Fancy Number Status',
        default='not_applicable',
        required=True,
        tracking=True,
    )
    fancy_booking_ref = fields.Char(string='Fancy Booking / Allotment Ref.', tracking=True)
    fancy_allotment_expiry = fields.Date(string='Allotment Valid Upto', tracking=True)
    fancy_fee_paid_by = fields.Selection(
        selection=[
            ('customer', 'Paid Directly by Customer'),
            ('dealership', 'Paid by Dealership (Bill Customer)'),
        ],
        string='Fancy Fee Paid By',
        default='customer',
        tracking=True,
    )
    fancy_number_fee = fields.Monetary(string='Fancy Number Fee', currency_field='currency_id', tracking=True)
    fancy_allotment_doc = fields.Binary(string='Allotment Letter (PDF)', attachment=True)
    fancy_allotment_filename = fields.Char(string='Allotment Letter Filename')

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
    is_post_submit_editable = fields.Boolean(compute='_compute_is_editable')
    is_delivery_vehicle_in_stock = fields.Boolean(
        related='sale_order_id.is_delivery_vehicle_in_stock',
        string='Delivery Vehicles On Hand',
    )

    def _compute_is_editable(self):
        for rec in self:
            is_draft = rec.state == 'draft'
            rec.is_editable = is_draft
            rec.is_post_submit_editable = is_draft

    @staticmethod
    def _normalize_vals(vals):
        for fname in ('perm_reg_no', 'fancy_requested_no', 'application_no', 'fancy_booking_ref'):
            if fname in vals and isinstance(vals[fname], str):
                vals[fname] = vals[fname].strip().upper() or False
        if 'rto_office' in vals and isinstance(vals['rto_office'], str):
            vals['rto_office'] = vals['rto_office'].strip() or False
        return vals

    @api.onchange('is_fancy_number')
    def _onchange_is_fancy_number(self):
        for rec in self:
            if rec.is_fancy_number and rec.fancy_status == 'not_applicable':
                rec.fancy_status = 'requested'
            elif not rec.is_fancy_number:
                rec.fancy_status = 'not_applicable'
                rec.fancy_requested_no = False
                rec.fancy_number_fee = 0.0

    # --- Model Validations ---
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

    @api.constrains('rto_fee_paid', 'fancy_number_fee')
    def _check_fees_non_negative(self):
        for rec in self:
            if rec.rto_fee_paid < 0:
                raise ValidationError(_('RTO Fee Paid cannot be negative.'))
            if rec.fancy_number_fee < 0:
                raise ValidationError(_('Fancy Number Fee cannot be negative.'))

    @api.constrains('attachment_ids', 'state')
    def _check_required_rto_documents(self):
        for rec in self:
            if rec.state in ('rc_pending', 'registered') and not rec.attachment_ids:
                raise ValidationError(_(
                    'At least one RTO Document is required for RTO Registration %s once in RC Pending or Registered state.',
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

    def _ensure_plate_and_rc_records(self):
        LicensePlate = self.env['automobile.license.plate'].sudo()
        RcBook = self.env['automobile.rc.book'].sudo()
        for rec in self:
            updates = {}
            plate = rec.license_plate_id or LicensePlate.search([('rto_id', '=', rec.id)], limit=1)
            if not plate:
                plate = LicensePlate.create({'rto_id': rec.id})
            if rec.license_plate_id != plate:
                updates['license_plate_id'] = plate.id

            rc = rec.rc_book_id or RcBook.search([('rto_id', '=', rec.id)], limit=1)
            if not rc:
                rc = RcBook.create({'rto_id': rec.id})
            if rec.rc_book_id != rc:
                updates['rc_book_id'] = rc.id

            if updates:
                rec.with_context(skip_state_lock=True).write(updates)

    @api.model_create_multi
    def create(self, vals_list):
        cleaned = []
        for vals in vals_list:
            vals = self._normalize_vals(dict(vals))
            if not vals.get('name') or vals.get('name') == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('automobile.rto.registration') or _('New')
            if vals.get('is_fancy_number') and vals.get('fancy_status', 'not_applicable') == 'not_applicable':
                vals['fancy_status'] = 'requested'
            cleaned.append(vals)
        records = super().create(cleaned)
        records.filtered('is_delivery_vehicle_in_stock')._send_customer_rto_ready_email()
        return records

    def write(self, vals):
        vals = self._normalize_vals(dict(vals))
        if not self.env.context.get('skip_state_lock') and not self.env.su:
            written = set(vals.keys()) - _RTO_SYSTEM_WRITE_FIELDS
            if written and not (written <= {'notes'}):
                locked = self.filtered(lambda r: r.state != 'draft')
                if locked:
                    raise AccessError(_(
                        'RTO Registration %s is locked once moved out of Draft. Only the Notes field can be updated.',
                        ', '.join(locked.mapped('name')),
                    ))
        if 'is_fancy_number' in vals and 'fancy_status' not in vals:
            if vals['is_fancy_number']:
                if all(r.fancy_status == 'not_applicable' for r in self):
                    vals['fancy_status'] = 'requested'
            else:
                vals.update({
                    'fancy_status': 'not_applicable',
                    'fancy_requested_no': False,
                    'fancy_booking_ref': False,
                    'fancy_allotment_expiry': False,
                    'fancy_number_fee': 0.0,
                    'fancy_allotment_doc': False,
                    'fancy_allotment_filename': False,
                })
        res = super().write(vals)
        if vals.get('is_fancy_number'):
            stuck = self.filtered(lambda r: r.is_fancy_number and r.fancy_status == 'not_applicable')
            if stuck:
                super(AutomobileRtoRegistration, stuck.with_context(skip_state_lock=True)).write({'fancy_status': 'requested'})
        if 'is_fancy_number' in vals and not vals['is_fancy_number']:
            self._remove_unbilled_fancy_so_line()
        if 'attachment_ids' in vals or 'state' in vals:
            self._check_required_rto_documents()
        if {'rto_fee_paid', 'fancy_number_fee', 'fancy_fee_paid_by', 'fancy_status'} & set(vals):
            self.filtered(lambda r: r.state in ('rc_pending', 'registered'))._sync_charges_to_sale_order()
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
        """Validate RTO details & Registration No., move directly to RC Pending, create License Plate & RC Book, and sync charges."""
        self._check_rto_group()
        self._check_delivery_vehicles_in_stock()
        reg_state = self.env.ref('fleet.fleet_vehicle_state_registered', raise_if_not_found=False)
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('Only Draft RTO registrations can be submitted.'))
            if not (rec.rto_office and rec.rto_office.strip()):
                raise UserError(_('Please enter the RTO Office before submitting %s.', rec.name))
            if not rec.attachment_ids:
                raise UserError(_('Please upload at least one RTO Document before submitting %s.', rec.name))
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
            if not (rec.perm_reg_no and rec.perm_reg_no.strip()):
                raise UserError(_('Please enter the Permanent Registration No. before submitting %s.', rec.name))
            rec._check_perm_reg_no()
            plate = rec.perm_reg_no.strip().upper()
            rec.with_context(skip_state_lock=True).write({
                'state': 'rc_pending',
                'perm_reg_no': plate,
                'registration_date': rec.registration_date or today,
                'rto_user_id': self.env.user.id,
            })
            if rec.fleet_vehicle_id:
                fleet_vals = {'license_plate': plate, 'acquisition_date': today}
                if reg_state:
                    fleet_vals['state_id'] = reg_state.id
                rec.fleet_vehicle_id.sudo().with_context(skip_fleet_product_sync=True).write(fleet_vals)
            rec._sync_charges_to_sale_order()
            rec._ensure_plate_and_rc_records()
            if rec.company_id.automobile_hsrp_vendor_id and rec.license_plate_id.state == 'not_ordered':
                rec.license_plate_id.action_order_plate()
            rec.message_post(body=_(
                'RTO application submitted with Registration No. %s by %s — moved to RC Pending. License Plate (%s) and RC Book (%s) created.',
                plate,
                self.env.user.name,
                rec.license_plate_id.name,
                rec.rc_book_id.name,
            ))
            rec.license_plate_id.sudo()._send_customer_plate_email(stage='allotted')
        return True

    def _complete_rto_from_rc(self):
        """Finish RTO Registration (rc_pending -> registered) once Digital RC PDF is issued."""
        for rec in self:
            if rec.state != 'rc_pending':
                continue
            if not rec.rc_book_id or rec.rc_book_id.state != 'digital_issued' or not rec.rc_book_id.rc_digital_copy:
                raise UserError(_(
                    'RC Book must be marked Digital RC Issued with a valid RC PDF before finishing RTO Registration %s.',
                    rec.name,
                ))
            rec.with_context(skip_state_lock=True).write({
                'state': 'registered',
                'rto_user_id': self.env.user.id,
            })
            rec.message_post(body=_(
                'RTO Registration %s finished (Registered) upon Digital RC (%s) issuance.',
                rec.name,
                rec.rc_book_id.rc_number,
            ))
            rec.sale_order_id.sudo()._check_and_send_delivery_ready_email()

    def action_mark_registered(self):
        if not self.env.user.has_group('automobile_sales.group_rto_registration'):
            raise AccessError(_('Only Registration Group or Sales Manager can finish RTO Registration.'))
        self._check_delivery_vehicles_in_stock()
        for rec in self:
            if rec.state != 'rc_pending':
                raise UserError(_(
                    'RTO Registration %s must be in RC Pending state (with Digital RC Issued) before finishing Registration.',
                    rec.name,
                ))
            rec._complete_rto_from_rc()
        return True

    def action_cancel(self):
        if not self.env.user.has_group('automobile_sales.group_automobile_sales_manager'):
            raise AccessError(_('Only a Sales Manager can cancel an RTO registration record.'))
        for rec in self:
            rec.with_context(skip_state_lock=True).write({'state': 'cancelled'})
        return True

    # --- Fancy / Choice Number Actions ---
    def action_fancy_start_auction(self):
        self._check_rto_group()
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('Fancy number booking can only be updated while RTO Registration is in Draft.'))
            if not rec.is_fancy_number or not (rec.fancy_requested_no and rec.fancy_requested_no.strip()):
                raise UserError(_('Please enter the Requested Fancy / Choice Number first.'))
            rec.with_context(skip_state_lock=True).write({'fancy_status': 'auction_pending'})
            rec.message_post(body=_('Fancy number booking/auction initiated for %s.', rec.fancy_requested_no))
        return True

    def action_fancy_mark_allotted(self):
        self._check_rto_group()
        today = fields.Date.context_today(self)
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('Fancy number allotment can only be confirmed while RTO Registration is in Draft.'))
            if not rec.is_fancy_number or not (rec.fancy_requested_no or rec.perm_reg_no):
                raise UserError(_('Please enter the Allotted Fancy Number before confirming allotment.'))
            if rec.fancy_allotment_expiry and rec.fancy_allotment_expiry < today:
                raise UserError(_('Fancy Allotment Valid Upto date (%s) cannot be in the past.', rec.fancy_allotment_expiry))
            if rec.fancy_fee_paid_by == 'dealership' and rec.fancy_number_fee <= 0:
                raise UserError(_('Please enter the Fancy Number Fee paid by the dealership before confirming allotment.'))
            allotted_no = (rec.perm_reg_no or rec.fancy_requested_no).strip().upper()
            rec.with_context(skip_state_lock=True).write({
                'fancy_status': 'allotted',
                'perm_reg_no': allotted_no,
            })
            rec._sync_charges_to_sale_order()
            rec.message_post(body=_(
                'Fancy number %s allotted (Ref: %s).',
                allotted_no,
                rec.fancy_booking_ref or '-',
            ))
        return True

    def action_fancy_fallback_regular(self):
        self._check_rto_group()
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('Fancy number fallback can only be set while RTO Registration is in Draft.'))
            vals = {
                'fancy_status': 'fallback_regular',
                'fancy_booking_ref': False,
                'fancy_allotment_expiry': False,
                'fancy_number_fee': 0.0,
                'fancy_allotment_doc': False,
                'fancy_allotment_filename': False,
            }
            if rec.perm_reg_no and rec.fancy_requested_no and rec.perm_reg_no.strip().upper() == rec.fancy_requested_no.strip().upper():
                vals['perm_reg_no'] = False
            rec.with_context(skip_state_lock=True).write(vals)
            rec._remove_unbilled_fancy_so_line()
            rec.message_post(body=_('Fancy number request cancelled/not won. Falling back to regular RTO number.'))
        return True

    def action_fancy_retry(self):
        self._check_rto_group()
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('Fancy number request can only be retried while RTO Registration is in Draft.'))
            if not rec.is_fancy_number or rec.fancy_status != 'fallback_regular':
                raise UserError(_('Only Fallback to Regular fancy requests can be retried.'))
            rec.with_context(skip_state_lock=True).write({'fancy_status': 'requested'})
            rec.message_post(body=_('Fancy number request reopened to try another choice number.'))
        return True

    # --- Smart Button Navigation ---
    def action_open_license_plate(self):
        self.ensure_one()
        if not self.license_plate_id:
            if self.state not in ('rc_pending', 'registered'):
                raise UserError(_('License Plate (HSRP) is available once Permanent Registration No. is allotted (RC Pending / Registered).'))
            self.sudo()._ensure_plate_and_rc_records()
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
            if self.state not in ('rc_pending', 'registered'):
                raise UserError(_('RC Book is available once Permanent Registration No. is allotted (RC Pending / Registered).'))
            self.sudo()._ensure_plate_and_rc_records()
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
