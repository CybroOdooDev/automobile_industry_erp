# -*- coding: utf-8 -*-

import base64
import binascii
import re

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import html_escape


_RTO_SYSTEM_WRITE_FIELDS = frozenset({
    'message_main_attachment_id',
    'message_follower_ids',
    'message_ids',
    'activity_ids',
})

_REG_NO_RE = re.compile(r'^[A-Z0-9][A-Z0-9\s-]{3,20}[A-Z0-9]$')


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
        help='RTO Reference for this record.',
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        copy=False,
        default=lambda self: self.env.company,
        index=True,
        tracking=True,
        help='Company linked to this record.',
    )
    currency_id = fields.Many2one(related='company_id.currency_id', store=True, help='Currency referenced from company_id.currency_id.')
    sale_order_id = fields.Many2one(
        'sale.order',
        string='Sales Order',
        required=True,
        copy=False,
        ondelete='cascade',
        tracking=True,
        help='Sales Order linked to this record.',
    )
    partner_id = fields.Many2one(
        'res.partner',
        related='sale_order_id.partner_id',
        string='Customer',
        store=True,
        help='Customer referenced from sale_order_id.partner_id.',
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Fleet Vehicle (VIN)',
        copy=False,
        tracking=True,
        help='Fleet Vehicle (VIN) linked to this record.',
    )
    vehicle_product_id = fields.Many2one(
        'product.product',
        related='sale_order_id.vehicle_product_id',
        string='Vehicle Variant',
        store=True,
        help='Vehicle Variant referenced from sale_order_id.vehicle_product_id.',
    )
    rto_user_id = fields.Many2one(
        'res.users',
        string='Assigned RTO Member',
        domain=lambda self: self._get_rto_user_domain(),
        copy=False,
        tracking=True,
        help='Assigned RTO Member linked to this record.',
    )
    rto_assigned_notified = fields.Boolean(
        string='Assigned RTO Member Notified',
        copy=False,
        tracking=True,
        help='Indicates whether assigned rto member notified is enabled or active.',
    )
    rto_office = fields.Char(string='RTO Office', copy=False, tracking=True, help='RTO Office for this record.')
    application_no = fields.Char(string='RTO Application Number', copy=False, tracking=True, help='RTO Application Number for this record.')
    rto_application_pdf = fields.Binary(
        string='RTO Application (PDF)',
        attachment=True,
        copy=False,
        help='RTO Application (PDF) for this record.',
    )
    rto_application_filename = fields.Char(
        string='RTO Application PDF Filename',
        copy=False,
        help='RTO Application PDF Filename for this record.',
    )
    perm_reg_no = fields.Char(string='Permanent Registration No.', copy=False, tracking=True, help='Permanent Registration No. for this record.')
    rto_fee_paid = fields.Monetary(string='RTO Fee Paid', currency_field='currency_id', copy=False, tracking=True, help='RTO Fee Paid value recorded for this record.')
    registration_date = fields.Date(string='Registration Date', copy=False, tracking=True, help='Registration Date for this record.')
    attachment_ids = fields.Many2many(
        'ir.attachment',
        'automobile_rto_attachment_rel',
        'rto_id',
        'attachment_id',
        string='RTO Supporting Documents',
        copy=False,
        tracking=True,
        help='Related rto supporting documents associated with this record.',
    )
    notes = fields.Text(string='RTO Notes', copy=False, tracking=True, help='RTO Notes for this record.')

    # --- Auto-Fetched Insurance Details (from Issued Policy) ---
    insurance_policy_id = fields.Many2one(
        'automobile.insurance.policy',
        related='sale_order_id.insurance_policy_id',
        string='Insurance Policy',
        store=True,
        readonly=True,
        help='Insurance Policy referenced from sale_order_id.insurance_policy_id.',
    )
    insurance_policy_state = fields.Selection(
        related='insurance_policy_id.state',
        string='Insurance Status',
        readonly=True,
        help='Insurance Status referenced from insurance_policy_id.state.',
    )
    is_customer_invoice_paid = fields.Boolean(
        related='sale_order_id.is_customer_invoice_paid',
        string='Customer Payment Completed',
        readonly=True,
        help='Customer Payment Completed referenced from sale_order_id.is_customer_invoice_paid.',
    )
    insurance_company_id = fields.Many2one(
        'res.partner',
        related='insurance_policy_id.insurance_company_id',
        string='Insurance Company',
        store=True,
        readonly=True,
        help='Insurance Company referenced from insurance_policy_id.insurance_company_id.',
    )
    insurance_policy_number = fields.Char(
        related='insurance_policy_id.policy_number',
        string='Insurance Number',
        readonly=True,
        help='Insurance Number referenced from insurance_policy_id.policy_number.',
    )
    insurance_policy_pdf = fields.Binary(
        string='Insurance Policy (PDF)',
        compute='_compute_insurance_policy_pdf',
        help='Insurance Policy (PDF) for this record.',
    )
    insurance_policy_filename = fields.Char(
        string='Insurance Policy Filename',
        compute='_compute_insurance_policy_pdf',
        help='Insurance Policy Filename for this record.',
    )

    # --- Road Tax Receipt & Sales Manager Payment Approval ---
    road_tax_amount = fields.Monetary(
        string='Road Tax Amount',
        currency_field='currency_id',
        copy=False,
        tracking=True,
        help='Road Tax Amount value recorded for this record.',
    )
    road_tax_request_receipt_pdf = fields.Binary(
        string='Road Tax Request Receipt (PDF)',
        attachment=True,
        copy=False,
        help='Road Tax Request Receipt (PDF) for this record.',
    )
    road_tax_request_receipt_filename = fields.Char(
        string='Road Tax Request Receipt Filename',
        copy=False,
        help='Road Tax Request Receipt Filename for this record.',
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
        help='Current selection for road tax payment status.',
    )
    road_tax_requested_by_id = fields.Many2one(
        'res.users',
        string='Road Tax Requested By',
        readonly=True,
        copy=False,
        help='Road Tax Requested By linked to this record.',
    )
    road_tax_requested_date = fields.Datetime(
        string='Road Tax Requested On',
        readonly=True,
        copy=False,
        help='Road Tax Requested On for this record.',
    )
    road_tax_approved_by_id = fields.Many2one(
        'res.users',
        string='Payment Approved & Initiated By',
        readonly=True,
        copy=False,
        tracking=True,
        help='Payment Approved & Initiated By linked to this record.',
    )
    road_tax_approved_date = fields.Datetime(
        string='Payment Initiated On',
        readonly=True,
        copy=False,
        tracking=True,
        help='Payment Initiated On for this record.',
    )
    road_tax_payment_id = fields.Many2one(
        'account.payment',
        string='Road Tax Payment',
        readonly=True,
        copy=False,
        tracking=True,
        help='Road Tax Payment linked to this record.',
    )
    road_tax_payment_ref = fields.Char(
        string='Road Tax Payment Reference',
        copy=False,
        tracking=True,
        help='Road Tax Payment Reference for this record.',
    )
    road_tax_paid_receipt_pdf = fields.Binary(
        string='Paid Road Tax Receipt (PDF)',
        attachment=True,
        copy=False,
        help='Paid Road Tax Receipt (PDF) for this record.',
    )
    road_tax_paid_receipt_filename = fields.Char(
        string='Paid Road Tax Receipt Filename',
        copy=False,
        help='Paid Road Tax Receipt Filename for this record.',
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
        help='Current selection for registration status.',
    )

    # --- Fancy / Choice Number (Standalone Form & Smart Button) ---
    is_fancy_number = fields.Boolean(string='Fancy / Choice Number Requested', copy=False, tracking=True, help='Indicates whether fancy / choice number requested is enabled or active.')
    fancy_number_id = fields.Many2one(
        'automobile.fancy.number',
        string='Fancy Number Request',
        copy=False,
        tracking=True,
        help='Fancy Number Request linked to this record.',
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
        help='Current selection for fancy number status.',
    )
    fancy_requested_no = fields.Char(
        related='fancy_number_id.fancy_requested_no',
        string='Requested Fancy / Choice No.',
        readonly=True,
        help='Requested Fancy / Choice No. referenced from fancy_number_id.fancy_requested_no.',
    )
    fancy_booking_ref = fields.Char(
        related='fancy_number_id.fancy_booking_ref',
        string='Fancy Booking / Allotment Ref.',
        readonly=True,
        help='Fancy Booking / Allotment Ref. referenced from fancy_number_id.fancy_booking_ref.',
    )
    fancy_allotment_expiry = fields.Date(
        related='fancy_number_id.fancy_allotment_expiry',
        string='Allotment Valid Upto',
        readonly=True,
        help='Allotment Valid Upto referenced from fancy_number_id.fancy_allotment_expiry.',
    )
    fancy_fee_paid_by = fields.Selection(
        related='fancy_number_id.fancy_fee_paid_by',
        string='Fancy Fee Paid By',
        readonly=True,
        help='Fancy Fee Paid By referenced from fancy_number_id.fancy_fee_paid_by.',
    )
    fancy_number_fee = fields.Monetary(
        related='fancy_number_id.fancy_number_fee',
        string='Fancy Number Fee',
        currency_field='currency_id',
        readonly=True,
        help='Fancy Number Fee referenced from fancy_number_id.fancy_number_fee.',
    )
    fancy_allotment_doc = fields.Binary(
        related='fancy_number_id.fancy_allotment_doc',
        string='Allotment Letter (PDF)',
        readonly=True,
        help='Allotment Letter (PDF) referenced from fancy_number_id.fancy_allotment_doc.',
    )
    fancy_allotment_filename = fields.Char(
        related='fancy_number_id.fancy_allotment_filename',
        string='Allotment Letter Filename',
        readonly=True,
        help='Allotment Letter Filename referenced from fancy_number_id.fancy_allotment_filename.',
    )

    # --- Linked License Plate (HSRP) & RC Book Records (Smart Buttons) ---
    license_plate_id = fields.Many2one(
        'automobile.license.plate',
        string='License Plate (HSRP)',
        copy=False,
        tracking=True,
        help='License Plate (HSRP) linked to this record.',
    )
    rc_book_id = fields.Many2one(
        'automobile.rc.book',
        string='RC Book',
        copy=False,
        tracking=True,
        help='RC Book linked to this record.',
    )
    plate_state = fields.Selection(
        related='license_plate_id.state',
        string='License Plate Status',
        store=True,
        help='License Plate Status referenced from license_plate_id.state.',
    )
    rc_state = fields.Selection(
        related='rc_book_id.state',
        string='RC Book Status',
        store=True,
        help='RC Book Status referenced from rc_book_id.state.',
    )
    rc_number = fields.Char(
        related='rc_book_id.rc_number',
        string='RC Number',
        readonly=True,
        help='RC Number referenced from rc_book_id.rc_number.',
    )
    rc_issue_date = fields.Date(
        related='rc_book_id.rc_issue_date',
        string='RC Issue Date',
        readonly=True,
        help='RC Issue Date referenced from rc_book_id.rc_issue_date.',
    )
    rc_valid_upto = fields.Date(
        related='rc_book_id.rc_valid_upto',
        string='RC Valid Upto',
        readonly=True,
        help='RC Valid Upto referenced from rc_book_id.rc_valid_upto.',
    )
    rc_digital_copy = fields.Binary(
        related='rc_book_id.rc_digital_copy',
        string='RC Document (PDF)',
        readonly=True,
        help='RC Document (PDF) referenced from rc_book_id.rc_digital_copy.',
    )
    rc_digital_filename = fields.Char(
        related='rc_book_id.rc_digital_filename',
        string='RC PDF Filename',
        readonly=True,
        help='RC PDF Filename referenced from rc_book_id.rc_digital_filename.',
    )
    plate_allotted_email_sent = fields.Boolean(
        related='license_plate_id.plate_allotted_email_sent',
        string='Plate Allotted Email Sent',
        help='Plate Allotted Email Sent referenced from license_plate_id.plate_allotted_email_sent.',
    )

    # --- Notification Tracking & Helpers ---
    rto_ready_email_sent = fields.Boolean(
        string='RTO Ready Email Sent',
        copy=False,
        tracking=True,
        help='Indicates whether rto ready email sent is enabled or active.',
    )
    is_editable = fields.Boolean(compute='_compute_is_editable', help='Indicates whether is editable is enabled or active.')
    is_reg_no_editable = fields.Boolean(compute='_compute_is_editable', help='Indicates whether is reg no editable is enabled or active.')
    has_active_rto = fields.Boolean(compute='_compute_has_active_rto', help='Indicates whether has active rto is enabled or active.')
    is_delivery_vehicle_in_stock = fields.Boolean(
        related='sale_order_id.is_delivery_vehicle_in_stock',
        string='Delivery Vehicles On Hand',
        help='Delivery Vehicles On Hand referenced from sale_order_id.is_delivery_vehicle_in_stock.',
    )

    def _get_rto_user_domain(self):
        """Return rto user domain."""
        group = self.env.ref('automobile_sales.group_rto_registration', raise_if_not_found=False)
        if group:
            return [('share', '=', False), ('all_group_ids', 'in', [group.id])]
        return [('share', '=', False)]

    @api.depends('insurance_policy_id', 'insurance_policy_id.policy_attachment_ids')
    def _compute_insurance_policy_pdf(self):
        """Compute insurance policy pdf."""
        for rec in self:
            att = rec.insurance_policy_id.sudo().policy_attachment_ids[:1] if rec.insurance_policy_id else False
            raw = att.raw if att else False
            rec.insurance_policy_pdf = base64.b64encode(bytes(raw)).decode() if raw else False
            rec.insurance_policy_filename = att.name if att else False

    @api.depends('sale_order_id', 'sale_order_id.rto_id', 'sale_order_id.rto_id.state', 'state')
    def _compute_has_active_rto(self):
        """Compute has active rto."""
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
        """Compute fancy status."""
        for rec in self:
            if not rec.is_fancy_number:
                rec.fancy_status = 'not_applicable'
            elif rec.fancy_number_id:
                rec.fancy_status = rec.fancy_number_id.state
            else:
                rec.fancy_status = 'requested'

    def _compute_is_editable(self):
        """Compute is editable."""
        for rec in self:
            rec.is_editable = rec.state == 'draft'
            rec.is_reg_no_editable = rec.state in ('draft', 'submitted', 'registration')

    @staticmethod
    def _normalize_vals(vals):
        """Internal helper to normalize vals."""
        for fname in ('perm_reg_no', 'application_no'):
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

    @api.constrains('perm_reg_no', 'company_id', 'state')
    def _check_perm_reg_no(self):
        """Validate constraints on perm reg no."""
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
                rec.sudo().activity_schedule(
                    act_type_xmlid='mail.mail_activity_data_todo',
                    date_deadline=today,
                    summary=_('Vehicle RTO Registration Assigned: %s (%s)', rec.name, rec.sale_order_id.name or '-'),
                    note=_(
                        '<p>Insurance policy <strong>%s</strong> has been issued for <strong>%s</strong>.</p>'
                        '<p>Please review the fetched insurance details, upload the RTO Application Number &amp; PDF, and submit registration <strong>%s</strong>.</p>',
                        html_escape(rec.insurance_policy_number or '-'),
                        html_escape(rec.vehicle_product_id.display_name or rec.sale_order_id.name or '-'),
                        html_escape(rec.name or '-'),
                    ),
                    user_id=activity_user.id,
                )
            rec.with_context(skip_state_lock=True).write({'rto_assigned_notified': True})

    def _send_customer_rto_ready_email(self):
        """Send notification: send customer rto ready email."""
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
        """Ensure fancy number record exists and is synchronized."""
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
        """Ensure rc book record exists and is synchronized."""
        RcBook = self.env['automobile.rc.book'].sudo()
        for rec in self:
            rc = rec.rc_book_id or RcBook.search([('rto_id', '=', rec.id)], limit=1)
            if not rc:
                rc = RcBook.create({'rto_id': rec.id})
            if rec.rc_book_id != rc:
                rec.with_context(skip_state_lock=True).write({'rc_book_id': rc.id})

    def _ensure_license_plate_record(self):
        """Ensure license plate record exists and is synchronized."""
        LicensePlate = self.env['automobile.license.plate'].sudo()
        for rec in self:
            plate = rec.license_plate_id or LicensePlate.search([('rto_id', '=', rec.id)], limit=1)
            if not plate:
                plate = LicensePlate.create({'rto_id': rec.id})
            if rec.license_plate_id != plate:
                rec.with_context(skip_state_lock=True).write({'license_plate_id': plate.id})

    @api.model_create_multi
    def create(self, vals_list):
        """Create records with automobile dealership defaults and validations."""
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
                if order.is_automobile_order:
                    if not order.pdi_id or order.pdi_id.state != 'passed':
                        raise UserError(_(
                            'RTO Registration can only be created after PDI Checklist is marked PASSED for Sales Order %s.',
                            order.name,
                        ))
                    if not order.insurance_policy_id or order.insurance_policy_id.state != 'issued':
                        raise UserError(_(
                            'RTO Registration can only be created after Vehicle Insurance Policy is Issued for Sales Order %s.',
                            order.name,
                        ))
                    if not order.is_customer_invoice_paid:
                        raise UserError(_(
                            'RTO Registration can only be created after full customer payment is completed for Sales Order %s.',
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
        """Update records while enforcing dealership workflow locks and syncs."""
        vals = self._normalize_vals(dict(vals))
        if not self.env.context.get('skip_state_lock') and not self.env.su:
            self._check_rto_group()
            written = set(vals.keys()) - _RTO_SYSTEM_WRITE_FIELDS
            is_mgr = self.env.user.has_group('automobile_sales.group_automobile_sales_manager')
            if written:
                for rec in self:
                    if rec.state == 'submitted':
                        allowed = {
                            'perm_reg_no',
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
                        if is_mgr:
                            allowed.add('rto_user_id')
                        if not (written <= allowed):
                            raise AccessError(_(
                                'RTO Registration %s is in Registration stage. Enter Permanent Registration No. and RTO details.',
                                rec.name,
                            ))
                    elif rec.state == 'registered':
                        allowed = {
                            'notes',
                            'rto_office',
                            'application_no',
                            'rto_application_pdf',
                            'rto_application_filename',
                            'road_tax_paid_receipt_pdf',
                            'road_tax_paid_receipt_filename',
                        }
                        if is_mgr:
                            allowed |= {'road_tax_payment_ref', 'rto_user_id'}
                        if not (written <= allowed):
                            raise AccessError(_(
                                'RTO Registration %s is in Registered stage. Submit RTO details, RTO Application PDF, and Paid Road Tax Receipt to complete.',
                                rec.name,
                            ))
                    elif rec.state != 'draft':
                        if not (written <= {'notes'}):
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
        res = super().write(vals)
        if vals.get('is_fancy_number'):
            self.filtered('is_fancy_number')._ensure_fancy_number_record()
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
        if 'rto_fee_paid' in vals:
            self.filtered(lambda r: r.state not in ('draft', 'cancelled'))._sync_charges_to_sale_order()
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
                    rec.sale_order_id.name,
                    rec.name,
                ))

    def _check_insurance_and_payment_ready(self):
        """Validate constraints on insurance and payment ready."""
        for rec in self:
            order = rec.sale_order_id.sudo()
            if not order or not order.is_automobile_order:
                continue
            if not order.insurance_policy_id or order.insurance_policy_id.state != 'issued':
                raise UserError(_(
                    'Vehicle Insurance Policy must be marked Issued before processing RTO Registration %s for %s.',
                    rec.name,
                    order.name,
                ))
            if not order.is_customer_invoice_paid:
                raise UserError(_(
                    'Full customer payment must be completed on Sales Order %s before processing RTO Registration %s.',
                    order.name,
                    rec.name,
                ))

    # --- Core RTO Actions ---
    def action_submit_rto(self):
        """Submit RTO record (draft -> submitted) so assigned RTO member can request Road Tax payment."""
        self._check_rto_group()
        self._check_insurance_and_payment_ready()
        self._check_delivery_vehicles_in_stock()
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('Only Draft RTO registrations can be submitted to RTO.'))
            if rec.rto_application_pdf:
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

    def action_request_road_tax_payment(self):
        """Assigned RTO member requests Road Tax payment approval from Sales Manager (submitted -> payment_requested)."""
        self._check_rto_group()
        mgr_group = self.env.ref('automobile_sales.group_automobile_sales_manager', raise_if_not_found=False)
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
            mgr_user = (
                rec.sale_order_id.manager_approved_by_id
                or (mgr_group.user_ids.filtered(lambda u: not u.share)[:1] if mgr_group else False)
                or self.env.user
            )
            rec.sudo().activity_schedule(
                act_type_xmlid='mail.mail_activity_data_todo',
                date_deadline=today,
                summary=_('Approve & Pay Road Tax: %s (%s)', rec.name, rec.sale_order_id.name or '-'),
                note=_(
                    '<p>Assigned RTO member <strong>%s</strong> requested Road Tax payment for <strong>%s</strong> (%s %s).</p>',
                    html_escape(self.env.user.display_name),
                    html_escape(rec.name),
                    rec.road_tax_amount,
                    html_escape(rec.currency_id.name or ''),
                ),
                user_id=mgr_user.id,
            )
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
                    note=_(
                        '<p>Sales Manager <strong>%s</strong> approved the Road Tax request and posted payment <strong>%s</strong> (%s %s).</p>'
                        '<p>Please upload the Road Tax Receipt (PDF) and move Registration <strong>%s</strong> to Registration.</p>',
                        html_escape(self.env.user.display_name),
                        html_escape(payment.name or '-'),
                        rec.road_tax_amount,
                        html_escape(rec.currency_id.name or ''),
                        html_escape(rec.name),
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
        """Assigned RTO member uploads Paid Road Tax Receipt PDF and moves to Registration stage (payment_initiated -> registration)."""
        self._check_rto_group()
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
            rec.with_context(skip_state_lock=True).write({
                'state': 'registration',
                'road_tax_payment_state': 'completed',
            })
            rec.sudo().activity_feedback(['mail.mail_activity_data_todo'])
            rec.message_post(body=_(
                'Paid Road Tax Receipt uploaded and RTO Registration %s moved to Registration by %s.',
                rec.name,
                self.env.user.name,
            ))
        return True

    def action_mark_registered(self):
        """Assign Permanent Reg No. (registration -> registered), update fleet unit, create HSRP Plate and RC Book."""
        self._check_rto_group()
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
            rec.with_context(skip_state_lock=True).write(updates)
            if rec.fleet_vehicle_id:
                fleet_vals = {'license_plate': plate, 'acquisition_date': today}
                if reg_state:
                    fleet_vals['state_id'] = reg_state.id
                rec.fleet_vehicle_id.sudo().with_context(skip_fleet_product_sync=True).write(fleet_vals)
            rec._sync_charges_to_sale_order()
            rec._ensure_license_plate_record()
            rec._ensure_rc_book_record()
            if rec.rc_book_id and not rec.rc_book_id.rc_number:
                rec.rc_book_id.sudo().with_context(skip_state_lock=True).write({'rc_number': plate})
            if rec.company_id.automobile_hsrp_vendor_id and rec.license_plate_id.state == 'not_ordered':
                rec.license_plate_id.action_order_plate()
            rec.message_post(body=_(
                'RTO Registered with plate %s by %s. License Plate (%s) and RC Book (%s) created.',
                plate,
                self.env.user.name,
                rec.license_plate_id.name,
                rec.rc_book_id.name,
            ))
            rec.license_plate_id.sudo()._send_customer_plate_email()
        return True

    def action_complete_rto(self):
        """Assigned RTO member submits RTO details & PDF and completes Registration after HSRP affixed & Digital RC issued."""
        self._check_rto_group()
        for rec in self:
            if rec.state != 'registered':
                raise UserError(_('RTO Registration %s must be Registered (with Plate & RC Book) before marking Completed.', rec.name))
            if rec.plate_state != 'affixed':
                raise UserError(_('HSRP License Plate must be affixed before completing RTO Registration %s.', rec.name))
            if not rec.rc_book_id or rec.rc_book_id.state != 'digital_issued' or not rec.rc_book_id.rc_digital_copy:
                raise UserError(_('Digital RC must be issued in RC Book before completing RTO Registration %s.', rec.name))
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
            rec.with_context(skip_state_lock=True).write({
                'state': 'completed',
                'road_tax_payment_state': 'completed',
            })
            rec.sudo().activity_feedback(['mail.mail_activity_data_todo'])
            rec.message_post(body=_(
                'RTO details, Application PDF (%s), HSRP, and Digital RC verified; RTO Registration %s marked Completed by %s. Creating Delivery Order.',
                rec.application_no,
                rec.name,
                self.env.user.name,
            ))
            rec.sale_order_id.sudo()._create_automobile_delivery_order()
        return True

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
        """Open window action for fancy number."""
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

    def action_open_rc_book(self):
        """Open window action for rc book."""
        self.ensure_one()
        if not self.rc_book_id:
            if self.state not in ('registered', 'completed'):
                raise UserError(_('RC Book is available once RTO Registration is marked Registered.'))
            self.sudo()._ensure_rc_book_record()
        return {
            'name': _('RC Book'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.rc.book',
            'res_id': self.rc_book_id.id,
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
