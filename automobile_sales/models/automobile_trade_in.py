# -*- coding: utf-8 -*-

import base64
import binascii
from datetime import datetime, timedelta
import re
import uuid

from markupsafe import Markup
import pytz

from odoo import Command, api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import html_escape


class AutomobileTradeIn(models.Model):
    """Vehicle Trade-In Evaluation model."""

    _name = 'automobile.trade.in'
    _description = 'Vehicle Trade-In Evaluation'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(
        string='Reference',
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
    job_card_id = fields.Many2one(
        'automobile.job.card',
        string='Job Card',
        domain="[('partner_id', '=', partner_id), ('state', 'not in', ('done', 'cancelled'))]",
        ondelete='set null',
        tracking=True,
        copy=False,
    )
    sale_order_id = fields.Many2one(
        'sale.order',
        string='Sales Order',
        ondelete='set null',
        tracking=True,
        copy=False,
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        required=True,
        tracking=True,
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Trade-In Fleet Unit',
        copy=False,
        tracking=True,
        help='Fleet vehicle record automatically created when this trade-in evaluation is accepted and acquired.',
    )
    @api.model
    def _get_year_selection(self):
        current_year = datetime.now().year
        return [(str(i), str(i)) for i in range(current_year, 1969, -1)]

    brand_id = fields.Many2one(
        'fleet.vehicle.model.brand',
        string='Trade-In Brand',
        tracking=True,
        help='Vehicle Manufacturer (Brand) from Fleet Models.',
    )
    trade_in_brand = fields.Char(
        string='Trade-In Brand Name',
        compute='_compute_trade_in_brand',
        store=True,
        readonly=False,
        tracking=True,
        help='Trade-In Brand name synchronized with Manufacturer.',
    )
    trade_in_model = fields.Char(
        string='Trade-In Model',
        tracking=True,
        help="Enter the model and variant name of the customer's existing vehicle.",
    )
    vehicle_display = fields.Char(
        string='Trade-In Vehicle',
        compute='_compute_vehicle_display',
    )
    vehicle_year = fields.Selection(
        selection='_get_year_selection',
        string='Model Year',
        tracking=True,
        help='Manufacturing / Model Year matching Fleet Model Year.',
    )
    registration_number = fields.Char(
        string='Registration Number',
        tracking=True,
        copy=False,
        help="Enter the existing license plate / registration number of the customer's trade-in vehicle.",
    )
    vin_number = fields.Char(
        string='VIN / Chassis Number',
        tracking=True,
        copy=False,
        help='Enter the 17-character VIN or chassis number verified during physical inspection (required before submitting for approval).',
    )
    engine_number = fields.Char(
        string='Engine Number',
        tracking=True,
        copy=False,
        help='Enter the engine number verified on the trade-in vehicle during physical inspection.',
    )
    odometer_km = fields.Float(
        string='Odometer (km)',
        tracking=True,
        help='Enter the current odometer reading in kilometres verified on the trade-in vehicle during inspection.',
    )

    inspection_location = fields.Char(
        string='Inspection Location',
        tracking=True,
    )
    inspection_datetime = fields.Datetime(
        string='Inspection Date & Time',
        default=fields.Datetime.now,
        tracking=True,
    )
    inspection_deadline = fields.Datetime(
        string='Inspection Deadline',
        tracking=True,
        copy=False,
        help='Deadline (must be greater than Inspection Date & Time) by which the Trade Employee must submit the inspection to the Trade-In Inspector.',
    )
    deadline_missed_activity_scheduled = fields.Boolean(
        string='Overdue Call Activity Scheduled',
        copy=False,
        readonly=True,
        help='True once a Call activity has been scheduled for the Trade-In Inspector after a missed inspection deadline.',
    )
    trade_employee_id = fields.Many2one(
        'res.users',
        string='Assigned Trade Employee',
        domain=lambda self: self._get_trade_employee_domain(),
        tracking=True,
    )
    inspector_id = fields.Many2one(
        'res.users',
        string='Trade-In Inspector',
        domain="[('share', '=', False)]",
        default=lambda self: self._default_inspector_id(),
        tracking=True,
    )
    expected_value = fields.Monetary(
        string='Customer Expected Value',
        currency_field='currency_id',
        tracking=True,
        copy=False,
        help='Enter the trade-in price requested by the customer before technical valuation.',
    )
    assessed_value = fields.Monetary(
        string='Approved Trade-In Value',
        currency_field='currency_id',
        tracking=True,
        help='Valuation approved by the Trade-In Inspector; once accepted by the customer, this amount is deducted on the linked Job Card and Quotation.',
    )
    attachment_ids = fields.Many2many(
        'ir.attachment',
        'automobile_trade_in_attachment_rel',
        'trade_in_id',
        'attachment_id',
        string='Inspection Photos & Documents',
        tracking=True,
        copy=False,
    )
    rc_pdf = fields.Binary(
        string='RC Document (PDF)',
        attachment=True,
        copy=False,
        help='Upload the trade-in vehicle Registration Certificate (RC) in PDF format.',
    )
    rc_filename = fields.Char(
        string='RC PDF Filename',
        copy=False,
    )
    insurance_pdf = fields.Binary(
        string='Insurance Document (PDF)',
        attachment=True,
        copy=False,
        help='Upload the trade-in vehicle Insurance Policy in PDF format.',
    )
    insurance_filename = fields.Char(
        string='Insurance PDF Filename',
        copy=False,
    )
    insurance_expiry_date = fields.Date(
        string='Insurance Expiry Date',
        tracking=True,
        copy=False,
        help='Expiry date of the trade-in vehicle insurance policy.',
    )
    fitness_pdf = fields.Binary(
        string='Fitness Certificate (PDF)',
        attachment=True,
        copy=False,
        help='Upload the trade-in vehicle Fitness Certificate in PDF format.',
    )
    fitness_filename = fields.Char(
        string='Fitness Certificate Filename',
        copy=False,
    )
    fitness_end_date = fields.Date(
        string='Fitness End Date',
        tracking=True,
        copy=False,
        help='Validity end date of the trade-in vehicle Fitness Certificate.',
    )
    pollution_certificate_pdf = fields.Binary(
        string='Pollution Certificate (PDF)',
        attachment=True,
        copy=False,
        help='Upload the trade-in vehicle Pollution Under Control (PUC) Certificate in PDF format.',
    )
    pollution_certificate_filename = fields.Char(
        string='Pollution Certificate Filename',
        copy=False,
    )
    pollution_certificate_end_date = fields.Date(
        string='Pollution Certificate End Date',
        tracking=True,
        copy=False,
        help='Validity end date of the trade-in vehicle Pollution Certificate.',
    )
    employee_notes = fields.Html(
        string='Trade Employee Inspection Notes',
        tracking=True,
        copy=False,
        help='Record physical condition findings (body, engine, tyres, service history, and defects) observed during appraisal.',
    )
    inspector_remarks = fields.Text(
        string='Inspector Approval / Rejection Remarks',
        tracking=True,
        copy=False,
        help="Inspector's justification for the approved valuation or reason for rejecting the submission.",
    )
    access_token = fields.Char(string='Customer Response Token', copy=False)
    customer_response_date = fields.Datetime(string='Customer Response Date', readonly=True, tracking=True)
    customer_rejection_reason = fields.Text(
        string='Customer Rejection Reason',
        readonly=True,
        tracking=True,
        copy=False,
    )
    customer_followup_action = fields.Selection(
        selection=[
            ('none', 'No Follow-Up'),
            ('re_examine', 'Re-Examine Same Vehicle'),
            ('extra_trade_in', 'Trade In Another Vehicle'),
        ],
        string='Customer Follow-Up Request',
        default='none',
        readonly=True,
        tracking=True,
        copy=False,
        help='Next step chosen after customer rejection: Re-Examine Same Vehicle creates a new inspection attempt for the same vehicle, or Trade In Another Vehicle creates a new Trade-In record linked to the Job Card & Customer and schedules a call.',
    )
    attempt_number = fields.Integer(
        string='Inspection Attempt #',
        default=1,
        readonly=True,
        copy=False,
        tracking=True,
        help='Sequential counter incremented automatically each time a rejected trade-in is re-examined.',
    )
    previous_trade_in_id = fields.Many2one(
        'automobile.trade.in',
        string='Previous Trade-In Attempt',
        readonly=True,
        copy=False,
        tracking=True,
    )
    previous_trade_in_ids = fields.Many2many(
        'automobile.trade.in',
        'automobile_trade_in_previous_rel',
        'trade_in_id',
        'previous_trade_in_id',
        string='Previous Trade-In Records',
        readonly=True,
        copy=False,
    )
    reexamination_ids = fields.One2many(
        'automobile.trade.in',
        'previous_trade_in_id',
        string='Re-Examination Attempts',
    )
    reexamination_count = fields.Integer(
        string='Re-Examinations',
        compute='_compute_reexamination_count',
    )
    extra_trade_in_call_event_id = fields.Many2one(
        'calendar.event',
        string='Extra Trade-In Call Event',
        readonly=True,
        copy=False,
        tracking=True,
    )

    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('pending_inspection', 'Pending Employee Inspection'),
            ('submitted', 'Submitted for Inspector Review'),
            ('passed', 'Passed by Inspector (Awaiting Customer)'),
            ('rejected', 'Rejected by Inspector'),
            ('customer_accepted', 'Accepted by Customer'),
            ('customer_rejected', 'Rejected by Customer'),
            ('applied', 'Applied to Quotation'),
            ('cancelled', 'Cancelled'),
        ],
        string='Status',
        default='draft',
        required=True,
        tracking=True,
        copy=False,
    )
    is_editable = fields.Boolean(compute='_compute_is_editable')

    def _compute_is_editable(self):
        """Compute is editable based on workflow stage and user role."""
        user = self.env.user
        is_inspector = user.has_group('automobile_sales.group_trade_in_inspector')
        is_trade_emp = user.has_group('automobile_sales.group_trade_employee')
        for rec in self:
            if is_inspector:
                rec.is_editable = rec.state in ('draft', 'pending_inspection', 'submitted')
            elif is_trade_emp:
                rec.is_editable = rec.state in ('draft', 'pending_inspection')
            else:
                rec.is_editable = rec.state == 'draft'

    def _compute_reexamination_count(self):
        """Compute follow-up / re-examination trade-in count accessible to the current user."""
        for rec in self:
            rec.reexamination_count = self.search_count([('previous_trade_in_id', '=', rec.id)])

    @api.model
    def _get_trade_employee_domain(self):
        """Return domain filtering users by the Trade Employee group."""
        group = self.env.ref('automobile_sales.group_trade_employee', raise_if_not_found=False)
        if group:
            return [('share', '=', False), ('all_group_ids', 'in', [group.id])]
        return [('share', '=', False)]

    @api.onchange('inspection_deadline', 'inspection_datetime')
    def _onchange_inspection_deadline(self):
        """Warn immediately if Inspection Deadline is not greater than Inspection Date & Time."""
        for rec in self:
            if rec.inspection_deadline and rec.inspection_datetime and rec.inspection_deadline <= rec.inspection_datetime:
                rec.inspection_deadline = False
                return {
                    'warning': {
                        'title': _('Invalid Inspection Deadline'),
                        'message': _('Inspection Deadline must be greater than Inspection Date & Time.'),
                    }
                }

    @api.constrains('inspection_deadline', 'inspection_datetime')
    def _check_inspection_deadline_after_datetime(self):
        """Ensure Inspection Deadline is strictly greater than Inspection Date & Time."""
        for rec in self:
            if rec.inspection_deadline and rec.inspection_datetime and rec.inspection_deadline <= rec.inspection_datetime:
                raise ValidationError(_(
                    'Inspection Deadline must be greater than Inspection Date & Time on Trade-In %s.',
                    rec.name,
                ))

    @api.constrains('trade_employee_id')
    def _check_trade_employee_group(self):
        """Ensure Assigned Trade Employee belongs to the Trade Employee group."""
        group = self.env.ref('automobile_sales.group_trade_employee', raise_if_not_found=False)
        if not group:
            return
        for rec in self.filtered('trade_employee_id'):
            if not rec.trade_employee_id.sudo().has_group('automobile_sales.group_trade_employee'):
                raise ValidationError(_(
                    'User %s must belong to the Trade Employee group to be assigned on Trade-In %s.',
                    rec.trade_employee_id.display_name,
                    rec.name,
                ))

    @api.model
    def _default_inspector_id(self):
        """Return default value for inspector."""
        group = self.env.ref('automobile_sales.group_trade_in_inspector', raise_if_not_found=False)
        if group and group.user_ids:
            return group.user_ids.filtered(lambda u: not u.share)[:1].id
        return self.env.user.id

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        """Clear linked Job Card and Sales Order (and dependent fields) if Customer is removed or mismatched."""
        for rec in self:
            jc_cleared = False
            if rec.job_card_id and (not rec.partner_id or rec.job_card_id.sudo().partner_id != rec.partner_id):
                rec.job_card_id = False
                jc_cleared = True
            if rec.sale_order_id and (not rec.partner_id or rec.sale_order_id.sudo().partner_id != rec.partner_id):
                rec.sale_order_id = False
            if jc_cleared:
                rec._onchange_job_card_id()

    @api.onchange('job_card_id')
    def _onchange_job_card_id(self):
        """Auto-fill Trade-In fields from the selected Job Card, or clear them when Job Card is removed."""
        valid_years = {key for key, _label in self._get_year_selection()}
        for rec in self:
            if not rec.job_card_id:
                rec.sale_order_id = False
                if rec.state == 'draft':
                    rec.brand_id = False
                    rec.trade_in_brand = False
                    rec.trade_in_model = False
                    rec.vehicle_year = False
                    rec.registration_number = False
                    rec.expected_value = 0.0
                    rec.inspection_location = False
                    rec.inspection_datetime = False
                continue
            jc = rec.job_card_id.sudo()
            if jc.active_sale_order_id and not rec.sale_order_id:
                rec.sale_order_id = jc.active_sale_order_id.id
            if rec.state != 'draft':
                continue
            if jc.partner_id:
                rec.partner_id = jc.partner_id.id
            if jc.company_id:
                rec.company_id = jc.company_id.id
            if jc.trade_in_brand_id:
                rec.brand_id = jc.trade_in_brand_id.id
                rec.trade_in_brand = jc.trade_in_brand_id.name
            elif jc.trade_in_brand:
                brand = self.env['fleet.vehicle.model.brand'].sudo().search(
                    [('name', '=ilike', jc.trade_in_brand.strip())], limit=1
                )
                if brand:
                    rec.brand_id = brand.id
                rec.trade_in_brand = jc.trade_in_brand
            if jc.trade_in_model:
                rec.trade_in_model = jc.trade_in_model
            if jc.trade_in_year and jc.trade_in_year in valid_years:
                rec.vehicle_year = jc.trade_in_year
            if jc.trade_in_registration_number:
                rec.registration_number = jc.trade_in_registration_number
            if jc.trade_in_expected_value:
                rec.expected_value = jc.trade_in_expected_value
            if jc.trade_in_inspection_location:
                rec.inspection_location = jc.trade_in_inspection_location
            if jc.trade_in_inspection_datetime:
                rec.inspection_datetime = jc.trade_in_inspection_datetime

    @api.depends('brand_id', 'brand_id.name')
    def _compute_trade_in_brand(self):
        for rec in self:
            rec.trade_in_brand = rec.brand_id.name if rec.brand_id else False

    @api.onchange('brand_id')
    def _onchange_brand_id(self):
        for rec in self:
            rec.trade_in_brand = rec.brand_id.name if rec.brand_id else False

    @api.model
    def _resolve_brand_from_name(self, brand_name):
        clean = (brand_name or '').strip()
        if not clean:
            return self.env['fleet.vehicle.model.brand']
        Brand = self.env['fleet.vehicle.model.brand'].sudo()
        brand = Brand.search([('name', '=ilike', clean)], limit=1)
        if not brand:
            brand = Brand.create({'name': clean})
        return brand

    def init(self):
        super().init()
        missing = self.sudo().search([('brand_id', '=', False), ('trade_in_brand', '!=', False)])
        for rec in missing:
            brand = rec._resolve_brand_from_name(rec.trade_in_brand)
            if brand:
                rec.with_context(skip_state_lock=True).write({'brand_id': brand.id})

    @api.depends('brand_id', 'brand_id.name', 'trade_in_brand', 'trade_in_model', 'name')
    def _compute_vehicle_display(self):
        """Compute vehicle display."""
        for rec in self:
            brand_label = rec.brand_id.name if rec.brand_id else rec.trade_in_brand
            parts = [p.strip() for p in (brand_label, rec.trade_in_model) if p and p.strip()]
            rec.vehicle_display = ' '.join(parts) or rec.name

    @api.constrains('vehicle_year')
    def _check_vehicle_year(self):
        """Validate constraints on vehicle year."""
        max_year = fields.Date.context_today(self).year + 1
        for rec in self.filtered('vehicle_year'):
            year_str = (rec.vehicle_year or '').strip()
            if not re.fullmatch(r'\d{4}', year_str) or not (1900 <= int(year_str) <= max_year):
                raise ValidationError(_('Model Year must be a valid 4-digit year (between 1900 and %s).', max_year))

    @staticmethod
    def _validate_pdf_binary(binary_val, filename, label):
        """Validate that an uploaded binary file is a valid PDF (.pdf + %PDF header)."""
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
        'rc_pdf',
        'rc_filename',
        'insurance_pdf',
        'insurance_filename',
        'fitness_pdf',
        'fitness_filename',
        'pollution_certificate_pdf',
        'pollution_certificate_filename',
    )
    def _check_vehicle_document_pdfs(self):
        """Validate uploaded RC, Insurance, Fitness, and Pollution Certificate PDFs."""
        for rec in self:
            rec._validate_pdf_binary(rec.rc_pdf, rec.rc_filename, _('RC Document'))
            rec._validate_pdf_binary(rec.insurance_pdf, rec.insurance_filename, _('Insurance Document'))
            rec._validate_pdf_binary(rec.fitness_pdf, rec.fitness_filename, _('Fitness Certificate'))
            rec._validate_pdf_binary(
                rec.pollution_certificate_pdf,
                rec.pollution_certificate_filename,
                _('Pollution Certificate'),
            )

    @api.constrains('odometer_km')
    def _check_odometer_km(self):
        """Ensure odometer reading is never negative."""
        for rec in self:
            if rec.odometer_km and rec.odometer_km < 0:
                raise ValidationError(_('Odometer (km) cannot be negative.'))

    @api.constrains('job_card_id', 'partner_id')
    def _check_job_card_partner(self):
        """Ensure the linked Job Card belongs to the selected Customer."""
        for rec in self.filtered('job_card_id'):
            jc_partner = rec.job_card_id.sudo().partner_id
            if jc_partner and rec.partner_id and jc_partner != rec.partner_id:
                raise ValidationError(_(
                    'Selected Job Card (%s) belongs to %s, not %s. Please select a Job Card for the selected customer.',
                    rec.job_card_id.name,
                    jc_partner.display_name,
                    rec.partner_id.display_name,
                ))

    def _notify_inspector_new_trade_in(self):
        """Notify Trade-In Inspector when a new draft Trade-In is created from UI or Job Card."""
        template = self.env.ref('automobile_sales.mail_template_trade_in_inspector_new', raise_if_not_found=False)
        for rec in self:
            inspector = rec.inspector_id or self.env['res.users'].sudo().browse(rec._default_inspector_id())
            if not inspector:
                continue
            target_email = inspector.email or inspector.partner_id.email
            if template and target_email:
                rec.company_id._send_automobile_mail(
                    template,
                    rec.id,
                    recipient_partner=inspector.partner_id if inspector.partner_id.email else None,
                    email_to=None if inspector.partner_id.email else target_email,
                    sender_user=self.env.user,
                    force_send=False,
                )
            rec.sudo().activity_schedule(
                act_type_xmlid='mail.mail_activity_data_todo',
                date_deadline=fields.Date.context_today(rec),
                summary=_('Assign Trade Employee for %s', rec.name),
                note=_(
                    'New Trade-In record %s (%s) created for %s. Please assign a Trade Employee to complete the inspection.',
                    rec.name,
                    rec.vehicle_display or '-',
                    rec.partner_id.display_name or '-',
                ),
                user_id=inspector.id,
            )
            rec.sudo().message_post(body=_(
                'New Trade-In %s created. Inspector %s notified to assign a Trade Employee.',
                rec.name,
                inspector.name,
            ))

    def _sync_trade_in_data_to_job_card(self):
        """Sync Trade-In linkage and current Trade-In vehicle/schedule data onto the linked Job Card."""
        for rec in self.filtered('job_card_id'):
            jc = rec.job_card_id.sudo()
            sync_vals = {}
            if not jc.has_trade_in:
                sync_vals['has_trade_in'] = True
            if rec not in jc.trade_in_ids:
                sync_vals['trade_in_ids'] = [Command.link(rec.id)]
            if not jc.trade_in_id:
                sync_vals['trade_in_id'] = rec.id
            if rec.brand_id and jc.trade_in_brand_id != rec.brand_id:
                sync_vals['trade_in_brand_id'] = rec.brand_id.id
            if rec.trade_in_brand and jc.trade_in_brand != rec.trade_in_brand:
                sync_vals['trade_in_brand'] = rec.trade_in_brand
            if rec.trade_in_model and jc.trade_in_model != rec.trade_in_model:
                sync_vals['trade_in_model'] = rec.trade_in_model
            if rec.vehicle_year and jc.trade_in_year != rec.vehicle_year:
                sync_vals['trade_in_year'] = rec.vehicle_year
            if rec.expected_value and jc.trade_in_expected_value != rec.expected_value:
                sync_vals['trade_in_expected_value'] = rec.expected_value
            if rec.inspection_location and jc.trade_in_inspection_location != rec.inspection_location:
                sync_vals['trade_in_inspection_location'] = rec.inspection_location
            if rec.inspection_datetime and jc.trade_in_inspection_datetime != rec.inspection_datetime:
                sync_vals['trade_in_inspection_datetime'] = rec.inspection_datetime
            if sync_vals:
                jc.with_context(
                    skip_trade_in_intake_lock=True,
                    skip_state_lock=True,
                    skip_so_sync=True,
                ).write(sync_vals)

    @api.model_create_multi
    def create(self, vals_list):
        """Create records with automobile dealership defaults and validations."""
        for vals in vals_list:
            if not vals.get('name') or vals.get('name') == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('automobile.trade.in') or _('New')
            if vals.get('job_card_id'):
                jc = self.env['automobile.job.card'].sudo().browse(vals['job_card_id'])
                if jc.exists():
                    if not vals.get('partner_id') and jc.partner_id:
                        vals['partner_id'] = jc.partner_id.id
                    if not vals.get('company_id') and jc.company_id:
                        vals['company_id'] = jc.company_id.id
                    if not vals.get('sale_order_id') and jc.active_sale_order_id:
                        vals['sale_order_id'] = jc.active_sale_order_id.id
                    if not self.env.context.get('skip_job_card_vehicle_autofill'):
                        valid_years = {key for key, _label in self._get_year_selection()}
                        if not vals.get('brand_id') and jc.trade_in_brand_id:
                            vals['brand_id'] = jc.trade_in_brand_id.id
                        if not vals.get('trade_in_brand') and (jc.trade_in_brand_id or jc.trade_in_brand):
                            vals['trade_in_brand'] = jc.trade_in_brand_id.name if jc.trade_in_brand_id else jc.trade_in_brand
                        if not vals.get('trade_in_model') and jc.trade_in_model:
                            vals['trade_in_model'] = jc.trade_in_model
                        if not vals.get('vehicle_year') and jc.trade_in_year and jc.trade_in_year in valid_years:
                            vals['vehicle_year'] = jc.trade_in_year
                        if not vals.get('registration_number') and jc.trade_in_registration_number:
                            vals['registration_number'] = jc.trade_in_registration_number
                        if not vals.get('expected_value') and jc.trade_in_expected_value:
                            vals['expected_value'] = jc.trade_in_expected_value
                        if not vals.get('inspection_location') and jc.trade_in_inspection_location:
                            vals['inspection_location'] = jc.trade_in_inspection_location
                        if not vals.get('inspection_datetime') and jc.trade_in_inspection_datetime:
                            vals['inspection_datetime'] = jc.trade_in_inspection_datetime
            if vals.get('brand_id') and not vals.get('trade_in_brand'):
                brand = self.env['fleet.vehicle.model.brand'].sudo().browse(vals['brand_id'])
                if brand.exists():
                    vals['trade_in_brand'] = brand.name
            elif vals.get('trade_in_brand') and not vals.get('brand_id'):
                brand = self._resolve_brand_from_name(vals['trade_in_brand'])
                if brand:
                    vals['brand_id'] = brand.id
        records = super().create(vals_list)
        records.filtered('job_card_id')._sync_trade_in_data_to_job_card()
        records.filtered(lambda r: r.state == 'draft')._notify_inspector_new_trade_in()
        return records

    def write(self, vals):
        """Update records while enforcing dealership workflow locks and syncs."""
        vals = dict(vals)
        if 'inspection_deadline' in vals and 'deadline_missed_activity_scheduled' not in vals:
            new_dl = fields.Datetime.to_datetime(vals['inspection_deadline']) if vals['inspection_deadline'] else False
            if not new_dl or new_dl > fields.Datetime.now():
                vals['deadline_missed_activity_scheduled'] = False
        is_job_card_only_link = bool(vals) and set(vals) <= {'job_card_id', 'sale_order_id'}
        if 'job_card_id' in vals and not self.env.context.get('skip_state_lock'):
            locked_jc = self.filtered(lambda r: r.state in ('applied', 'cancelled'))
            if locked_jc:
                raise UserError(_(
                    'Job Card cannot be modified on Trade-In %s once it is Applied to Quotation or Cancelled.',
                    ', '.join(locked_jc.mapped('name')),
                ))
        if not self.env.context.get('skip_state_lock') and not self.env.user.has_group('automobile_sales.group_trade_in_inspector'):
            if is_job_card_only_link and all(r.state not in ('applied', 'cancelled') for r in self):
                locked = self.env['automobile.trade.in']
            elif self.env.user.has_group('automobile_sales.group_trade_employee'):
                locked = self.filtered(lambda r: r.state not in ('draft', 'pending_inspection'))
            else:
                locked = self.filtered(lambda r: r.state != 'draft')
            if locked:
                raise AccessError(_(
                    'Trade-In %s cannot be modified once submitted. Only a Trade-In Inspector can edit it (all edits are tracked).',
                    ', '.join(locked.mapped('name')),
                ))
        old_job_cards = {rec.id: rec.job_card_id for rec in self} if 'job_card_id' in vals else {}
        if 'job_card_id' in vals:
            if vals['job_card_id'] and 'sale_order_id' not in vals:
                jc = self.env['automobile.job.card'].sudo().browse(vals['job_card_id'])
                if jc.exists() and jc.active_sale_order_id and not any(self.mapped('sale_order_id')):
                    vals['sale_order_id'] = jc.active_sale_order_id.id
            elif not vals['job_card_id'] and 'sale_order_id' not in vals:
                vals['sale_order_id'] = False
        if 'brand_id' in vals:
            if vals['brand_id'] and 'trade_in_brand' not in vals:
                brand = self.env['fleet.vehicle.model.brand'].sudo().browse(vals['brand_id'])
                if brand.exists():
                    vals['trade_in_brand'] = brand.name
            elif not vals['brand_id'] and 'trade_in_brand' not in vals:
                vals['trade_in_brand'] = False
        elif vals.get('trade_in_brand') and 'brand_id' not in vals:
            brand = self._resolve_brand_from_name(vals['trade_in_brand'])
            if brand:
                vals['brand_id'] = brand.id
        res = super().write(vals)
        if 'job_card_id' in vals:
            for rec in self:
                old_jc = old_job_cards.get(rec.id)
                if old_jc and old_jc != rec.job_card_id and rec in old_jc.trade_in_ids:
                    old_jc.sudo().with_context(
                        skip_trade_in_intake_lock=True,
                        skip_state_lock=True,
                        skip_so_sync=True,
                    ).write({
                        'trade_in_ids': [Command.unlink(rec.id)],
                    })
            self.filtered('job_card_id')._sync_trade_in_data_to_job_card()
        return res

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        """Enforce deletion rule: draft only."""
        if any(rec.state != 'draft' for rec in self):
            raise UserError(_('Trade-In records cannot be deleted once moved out of Draft status.'))

    def _sanitize_trade_in_mail_template(self, template):
        """Internal helper to sanitize trade in mail template."""
        if template and template.body_html and 'vehicle_make_model' in template.body_html:
            template.sudo().write({
                'body_html': template.body_html.replace('vehicle_make_model', 'vehicle_display'),
            })

    def _send_employee_inspection_email(self, template=None):
        """Send notification: send employee inspection email."""
        self.ensure_one()
        template = template or self.env.ref('automobile_sales.mail_template_trade_in_employee_notify', raise_if_not_found=False)
        self._sanitize_trade_in_mail_template(template)
        recipient_partner = self.trade_employee_id.partner_id
        target_email = self.trade_employee_id.email or recipient_partner.email
        if template and target_email:
            self.company_id._send_automobile_mail(
                template,
                self.id,
                recipient_partner=recipient_partner if recipient_partner.email else None,
                email_to=None if recipient_partner.email else target_email,
                sender_user=self.inspector_id or self.env.user,
                force_send=False,
            )

    def action_send_for_inspection(self):
        """Execute workflow action: send for inspection."""
        template = self.env.ref('automobile_sales.mail_template_trade_in_employee_notify', raise_if_not_found=False)
        self._sanitize_trade_in_mail_template(template)
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('Only Draft trade-ins can be assigned for inspection.'))
            missing_vehicle_fields = []
            if not rec.brand_id:
                missing_vehicle_fields.append(_('Trade-In Brand'))
            if not (rec.trade_in_model or '').strip():
                missing_vehicle_fields.append(_('Trade-In Model'))
            if not rec.vehicle_year:
                missing_vehicle_fields.append(_('Model Year'))
            if not (rec.registration_number or '').strip():
                missing_vehicle_fields.append(_('Registration Number'))
            if missing_vehicle_fields:
                raise UserError(_(
                    'Please fill in %s for Trade-In %s before assigning a Trade Employee.',
                    ', '.join(missing_vehicle_fields),
                    rec.name,
                ))
            if not rec.trade_employee_id:
                raise UserError(_('Please assign a Trade Employee before sending %s for inspection.', rec.name))

            rec.with_context(skip_state_lock=True).write({'state': 'pending_inspection'})
            rec.sudo().activity_feedback(['mail.mail_activity_data_todo'])
            rec._send_employee_inspection_email(template=template)
            rec.message_post(body=_(
                'Assigned to Trade Employee %s for inspection at %s on %s. Notification email queued.',
                rec.trade_employee_id.name,
                rec.inspection_location or '-',
                rec.inspection_datetime or '-',
            ))
        return True

    def action_submit_inspection(self):
        """Execute workflow action: submit inspection."""
        if not self.env.user.has_group('automobile_sales.group_trade_employee'):
            raise AccessError(_('Only Trade Employees or Trade-In Inspectors can submit inspection documents.'))
        for rec in self:
            if rec.state != 'pending_inspection':
                raise UserError(_('Trade-In %s must be in Pending Employee Inspection state to submit.', rec.name))
            missing_inspection_fields = []
            if not (rec.vin_number or '').strip():
                missing_inspection_fields.append(_('VIN / Chassis Number'))
            if not rec.odometer_km or rec.odometer_km <= 0:
                missing_inspection_fields.append(_('Odometer (km)'))
            if not rec.assessed_value or rec.assessed_value <= 0:
                missing_inspection_fields.append(_('Approved Trade-In Value'))
            if missing_inspection_fields:
                raise UserError(_(
                    'Please enter %s before submitting inspection documents for %s.',
                    ', '.join(missing_inspection_fields),
                    rec.name,
                ))
            has_any_doc = bool(
                rec.attachment_ids
                or rec.message_attachment_count
                or rec.rc_pdf
                or rec.insurance_pdf
                or rec.fitness_pdf
                or rec.pollution_certificate_pdf
            )
            if not has_any_doc:
                raise UserError(_('Please upload at least one inspection document or photo before submitting %s.', rec.name))
            rec.with_context(skip_state_lock=True).write({'state': 'submitted'})
            rec.sudo().activity_feedback(['mail.mail_activity_data_call'])
            rec.message_post(body=_('Trade-in documents submitted by %s for Inspector review. Record is now locked for employees.', self.env.user.name))
        return True

    @api.model
    def _cron_check_trade_in_inspection_deadlines(self):
        """Scheduled check: if Trade Employee has not submitted before Inspection Deadline, schedule a Call activity for the Trade-In Inspector (Manager)."""
        now = fields.Datetime.now()
        today = fields.Date.context_today(self)
        overdue = self.sudo().search([
            ('state', '=', 'pending_inspection'),
            ('inspection_deadline', '!=', False),
            ('inspection_deadline', '<', now),
            ('deadline_missed_activity_scheduled', '=', False),
        ])
        for rec in overdue:
            manager = rec.inspector_id or self.env['res.users'].sudo().browse(self._default_inspector_id())
            if not manager or not manager.exists():
                continue
            employee = rec.trade_employee_id
            emp_name = employee.name if employee else _('Trade Employee')
            emp_contact = ' / '.join(
                part for part in (
                    employee.partner_id.phone if employee and employee.partner_id else False,
                    employee.email or (employee.partner_id.email if employee and employee.partner_id else False),
                ) if part
            ) or '-'
            dl_str = fields.Datetime.to_string(rec.inspection_deadline)
            note = Markup(
                '<p><strong>%s</strong></p>'
                '<ul>'
                '<li><strong>%s</strong> %s</li>'
                '<li><strong>%s</strong> %s (%s)</li>'
                '<li><strong>%s</strong> %s</li>'
                '<li><strong>%s</strong> %s</li>'
                '</ul>'
                '<p>%s</p>'
            ) % (
                _('Trade-In Inspection Deadline Missed — Call Employee'),
                _('Trade-In:'), rec.name or '-',
                _('Assigned Trade Employee:'), emp_name, emp_contact,
                _('Vehicle:'), rec.vehicle_display or '-',
                _('Inspection Deadline:'), dl_str,
                _('The assigned Trade Employee has not submitted the inspection documents before the deadline. Please call the employee to follow up.'),
            )
            rec.sudo().activity_schedule(
                act_type_xmlid='mail.mail_activity_data_call',
                date_deadline=today,
                summary=_('Call %s: Missed Inspection Deadline for %s', emp_name, rec.name),
                note=note,
                user_id=manager.id,
            )
            rec.sudo().with_context(skip_state_lock=True).write({
                'deadline_missed_activity_scheduled': True,
            })
            rec.sudo().message_post(body=_(
                'Inspection Deadline (%s) passed without submission by %s. '
                'Scheduled a Call activity for %s to follow up with the employee.',
                dl_str,
                emp_name,
                manager.name,
            ))
        return True

    def _ensure_trade_in_fleet_unit(self):
        """Ensure a Fleet Vehicle record exists for an accepted Trade-In (creating the fleet model if needed)."""
        self.ensure_one()
        if self.fleet_vehicle_id:
            return self.fleet_vehicle_id
        brand = self.brand_id or self._resolve_brand_from_name(self.trade_in_brand)
        if not brand:
            brand = self._resolve_brand_from_name('Other')
        model_name = (self.trade_in_model or '').strip() or self.name
        Model = self.env['fleet.vehicle.model'].sudo()
        domain = [('name', '=ilike', model_name)]
        if brand:
            domain.append(('brand_id', '=', brand.id))
        fleet_model = (
            Model.search(domain + [('parent_model', '!=', False)], limit=1)
            or Model.search(domain, limit=1)
        )
        if not fleet_model:
            car_type = self.env.ref('automobile_sales.vehicle_type_car', raise_if_not_found=False)
            model_vals = {
                'name': model_name,
                'brand_id': brand.id,
                'vehicle_type': 'car',
            }
            if car_type:
                model_vals['vehicle_type_model_id'] = car_type.id
            if self.vehicle_year:
                model_vals['model_year'] = self.vehicle_year
            fleet_model = Model.with_context(skip_model_variant_sync=True).create(model_vals)

        tradein_state = self.env.ref('automobile_sales.fleet_vehicle_state_trade_in', raise_if_not_found=False)
        veh_vals = {
            'model_id': fleet_model.id,
            'company_id': self.company_id.id,
            'vehicle_role': 'trade_in',
            'trade_in_id': self.id,
            'customer_id': self.partner_id.id,
            'driver_id': self.partner_id.id,
            'vin_sn': self.vin_number or False,
            'engine_number': self.engine_number or False,
            'license_plate': self.registration_number.strip() if self.registration_number else False,
            'odometer': self.odometer_km or 0.0,
            'car_value': self.assessed_value or 0.0,
            'net_car_value': self.assessed_value or 0.0,
            'state_id': tradein_state.id if tradein_state else False,
        }
        if fleet_model.parent_model:
            veh_vals['parent_model_id'] = fleet_model.parent_model.id
        if self.vehicle_year:
            veh_vals['model_year'] = self.vehicle_year
        vehicle = self.env['fleet.vehicle'].sudo().with_context(
            skip_fleet_product_sync=True,
            skip_auto_stock_receive=True,
            allow_system_fleet_create=True,
            allow_fleet_stage_transition=True,
        ).create(veh_vals)
        self.with_context(skip_state_lock=True).write({'fleet_vehicle_id': vehicle.id})
        return vehicle

    def _ensure_report_on_mail_template(self, template):
        """Ensure report on mail template exists and is synchronized."""
        self._sanitize_trade_in_mail_template(template)
        report = self.env.ref('automobile_sales.action_report_trade_in_evaluation', raise_if_not_found=False)
        if template and report and report not in template.report_template_ids:
            template.sudo().write({'report_template_ids': [Command.link(report.id)]})

    def _get_responsible_salesperson(self):
        """Return the Salesperson responsible for the linked Sales Order (or Job Card)."""
        self.ensure_one()
        rec_sudo = self.sudo()
        order = rec_sudo.sale_order_id or (rec_sudo.job_card_id.active_sale_order_id if rec_sudo.job_card_id else False)
        if order and order.user_id:
            return order.user_id
        if rec_sudo.job_card_id and rec_sudo.job_card_id.user_id:
            return rec_sudo.job_card_id.user_id
        return self.env['res.users']

    def _send_salesperson_trade_in_passed_email(self):
        """Email the responsible Salesperson of the linked Sales Order / Job Card when Trade-In passes."""
        template = self.env.ref('automobile_sales.mail_template_trade_in_passed_salesperson', raise_if_not_found=False)
        for rec in self:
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
            rec.sudo().message_post(body=_(
                'Trade-In Passed notification email sent to responsible Salesperson %s.',
                salesperson.name,
            ))

    def action_pass_trade_in(self):
        """Execute workflow action: pass trade in."""
        if not self.env.user.has_group('automobile_sales.group_trade_in_inspector'):
            raise AccessError(_('Only a Trade-In Inspector can pass a Trade-In evaluation.'))
        template = self.env.ref('automobile_sales.mail_template_trade_in_customer_offer', raise_if_not_found=False)
        self._ensure_report_on_mail_template(template)
        for rec in self:
            if rec.state != 'submitted':
                raise UserError(_('Only Submitted trade-in evaluations can be passed.'))
            if rec.assessed_value <= 0:
                raise UserError(_('Approved Trade-In Value must be greater than zero before passing %s.', rec.name))
            token = rec.access_token or uuid.uuid4().hex
            rec.with_context(skip_state_lock=True).write({
                'state': 'passed',
                'inspector_id': self.env.user.id,
                'access_token': token,
                'customer_response_date': False,
            })
            if template and rec.partner_id.email:
                rec.company_id._send_automobile_mail(
                    template,
                    rec.id,
                    recipient_partner=rec.partner_id,
                    sender_user=self.env.user,
                    force_send=False,
                )
            rec._send_salesperson_trade_in_passed_email()
            rec.message_post(body=_(
                'Trade-In %s PASSED by Inspector %s at value %s. Offer email with Accept/Reject options sent to customer.',
                rec.name,
                self.env.user.name,
                rec.assessed_value,
            ))
        return True

    def action_reject_trade_in(self):
        """Execute workflow action: reject trade in."""
        if not self.env.user.has_group('automobile_sales.group_trade_in_inspector'):
            raise AccessError(_('Only a Trade-In Inspector can reject a Trade-In evaluation.'))
        template = self.env.ref('automobile_sales.mail_template_trade_in_customer_rejected', raise_if_not_found=False)
        self._ensure_report_on_mail_template(template)
        for rec in self:
            if rec.state != 'submitted':
                raise UserError(_('Only Submitted trade-in evaluations can be rejected.'))
            if not rec.inspector_remarks:
                raise UserError(_('Please enter Inspector Remarks explaining the rejection of %s.', rec.name))
            token = rec.access_token or uuid.uuid4().hex
            rec.with_context(skip_state_lock=True).write({
                'state': 'rejected',
                'inspector_id': self.env.user.id,
                'access_token': token,
                'customer_response_date': False,
            })
            if template and rec.partner_id.email:
                rec.company_id._send_automobile_mail(
                    template,
                    rec.id,
                    recipient_partner=rec.partner_id,
                    sender_user=self.env.user,
                    force_send=False,
                )
            rec.message_post(body=_(
                'Trade-In %s REJECTED by Inspector %s. Customer notification sent.',
                rec.name,
                self.env.user.name,
            ))
        return True

    def _check_customer_decision_recorder_permission(self):
        if not (
            self.env.su
            or self.env.user.has_group('automobile_sales.group_trade_in_inspector')
            or self.env.user.has_group('automobile_sales.group_automobile_salesperson')
            or self.env.user.has_group('automobile_sales.group_automobile_sales_manager')
            or self.env.user.has_group('automobile_sales.group_automobile_admin')
            or self.env.user.has_group('base.group_system')
        ):
            raise AccessError(_(
                'Only a Trade-In Inspector, Salesperson, Sales Manager, or Administrator can record a customer Trade-In decision.'
            ))

    def action_customer_accept(self):
        """Execute workflow action: customer accept."""
        self._check_customer_decision_recorder_permission()
        from_portal = bool(self.env.context.get('from_customer_portal'))
        recorder_note = '' if (from_portal or self.env.su) else _(' (recorded by %s)', self.env.user.name)
        for rec in self:
            if rec.state not in ('passed', 'rejected') or rec.customer_response_date:
                raise UserError(_('Only Trade-In evaluations awaiting customer response can be accepted.'))
            if rec.state == 'passed':
                rec.sudo().with_context(skip_state_lock=True).write({
                    'state': 'customer_accepted',
                    'customer_response_date': fields.Datetime.now(),
                })
                vehicle = rec._ensure_trade_in_fleet_unit()
                if vehicle:
                    rec.sudo().message_post(body=_(
                        'Customer %s ACCEPTED the Trade-In valuation of %s%s. Fleet Vehicle record %s created in Trade-In Yard.',
                        rec.partner_id.display_name,
                        rec.assessed_value,
                        recorder_note,
                        vehicle.display_name,
                    ))
                else:
                    rec.sudo().message_post(body=_(
                        'Customer %s ACCEPTED the Trade-In valuation of %s%s.',
                        rec.partner_id.display_name,
                        rec.assessed_value,
                        recorder_note,
                    ))
            else:
                # Keep state='rejected' so rejected trade-ins never qualify for quotation credit.
                rec.sudo().with_context(skip_state_lock=True).write({
                    'customer_response_date': fields.Datetime.now(),
                    'customer_followup_action': 'none',
                })
                rec.sudo().message_post(body=_(
                    'Customer %s ACCEPTED the Trade-In rejection notice%s.',
                    rec.partner_id.display_name,
                    recorder_note,
                ))
        return True

    def action_record_customer_reject(self):
        """Open wizard to record Customer Rejection reason and follow-up request."""
        self.ensure_one()
        self._check_customer_decision_recorder_permission()
        if self.state not in ('passed', 'rejected') or self.customer_response_date:
            raise UserError(_('Only Trade-In evaluations awaiting customer response can be rejected.'))
        return {
            'name': _('Record Customer Trade-In Rejection'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.trade.in.reject.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_trade_in_id': self.id,
            },
        }

    def _parse_call_datetime(self, raw_value):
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
        tz_name = (self.inspector_id.tz if self.inspector_id else False) or self.env.user.tz or 'UTC'
        try:
            local_tz = pytz.timezone(tz_name)
            return local_tz.localize(dt).astimezone(pytz.UTC).replace(tzinfo=None)
        except Exception:
            return dt

    def _create_reexamination_trade_in(self, reason):
        """Create a linked Attempt #N+1 Trade-In for the same vehicle while preserving rejection audit."""
        self.ensure_one()
        new_vals = {
            'company_id': self.company_id.id,
            'job_card_id': self.job_card_id.id if self.job_card_id else False,
            'sale_order_id': self.sale_order_id.id if self.sale_order_id else False,
            'partner_id': self.partner_id.id,
            'brand_id': self.brand_id.id if self.brand_id else False,
            'trade_in_brand': self.trade_in_brand,
            'trade_in_model': self.trade_in_model,
            'vehicle_year': self.vehicle_year,
            'registration_number': self.registration_number,
            'vin_number': self.vin_number,
            'engine_number': self.engine_number,
            'odometer_km': self.odometer_km,
            'inspection_location': self.inspection_location,
            'inspection_datetime': self.inspection_datetime,
            'trade_employee_id': self.trade_employee_id.id if self.trade_employee_id else False,
            'inspector_id': self.inspector_id.id if self.inspector_id else self._default_inspector_id(),
            'expected_value': self.expected_value,
            'previous_trade_in_id': self.id,
            'previous_trade_in_ids': [Command.set((self.previous_trade_in_ids | self).ids)],
            'attempt_number': (self.attempt_number or 1) + 1,
            'state': 'pending_inspection' if self.trade_employee_id else 'draft',
        }
        new_trade_in = self.env['automobile.trade.in'].sudo().with_context(skip_state_lock=True).create(new_vals)
        if self.job_card_id:
            jc_vals = {'trade_in_ids': [Command.link(new_trade_in.id)]}
            if self.job_card_id.trade_in_id == self:
                jc_vals['trade_in_id'] = new_trade_in.id
            self.job_card_id.sudo().with_context(
                skip_trade_in_intake_lock=True,
                skip_state_lock=True,
                skip_so_sync=True,
            ).write(jc_vals)
        if new_trade_in.state == 'pending_inspection':
            new_trade_in._send_employee_inspection_email()
        new_trade_in.sudo().message_post(body=_(
            'Re-examination Attempt #%s created from rejected Trade-In %s. Customer reason: %s',
            new_trade_in.attempt_number,
            self.name,
            reason,
        ))
        self.sudo().message_post(body=_(
            'Customer requested re-examination of the same vehicle. Created new Trade-In %s (Attempt #%s).',
            new_trade_in.name,
            new_trade_in.attempt_number,
        ))
        return new_trade_in

    def _create_extra_trade_in_record(self, reason):
        """Create a fresh Draft Trade-In record for another vehicle with Customer & Job Card pre-filled."""
        self.ensure_one()
        new_vals = {
            'company_id': self.company_id.id,
            'job_card_id': self.job_card_id.id if self.job_card_id else False,
            'sale_order_id': self.sale_order_id.id if self.sale_order_id else False,
            'partner_id': self.partner_id.id,
            'inspector_id': self.inspector_id.id if self.inspector_id else self._default_inspector_id(),
            'previous_trade_in_id': self.id,
            'previous_trade_in_ids': [Command.set((self.previous_trade_in_ids | self).ids)],
            'attempt_number': 1,
            'state': 'draft',
        }
        new_trade_in = self.env['automobile.trade.in'].sudo().with_context(
            skip_state_lock=True,
            skip_job_card_vehicle_autofill=True,
        ).create(new_vals)
        if self.job_card_id:
            jc_vals = {'trade_in_ids': [Command.link(new_trade_in.id)]}
            if self.job_card_id.trade_in_id == self:
                jc_vals['trade_in_id'] = new_trade_in.id
            self.job_card_id.sudo().with_context(
                skip_trade_in_intake_lock=True,
                skip_state_lock=True,
                skip_so_sync=True,
            ).write(jc_vals)
            self.job_card_id.sudo().message_post(body=_(
                'Customer requested to trade in another vehicle after rejecting %s. Created new Draft Trade-In %s with Customer & Job Card pre-filled.',
                self.name,
                new_trade_in.name,
            ))
        new_trade_in.sudo().message_post(body=_(
            'New Trade-In record created for another vehicle after customer rejected %s.\n'
            'Customer: %s | Job Card: %s\nRejection Reason: %s\n'
            'Please fill in the new vehicle details and assign a Trade Employee.',
            self.name,
            self.partner_id.display_name or '-',
            self.job_card_id.name if self.job_card_id else '-',
            reason,
        ))
        self.sudo().message_post(body=_(
            'Customer requested to trade in another vehicle. Created new Draft Trade-In %s linked to Customer %s and Job Card %s.',
            new_trade_in.name,
            self.partner_id.display_name or '-',
            self.job_card_id.name if self.job_card_id else '-',
        ))
        return new_trade_in

    def _schedule_extra_trade_in_call_activity(self, reason, preferred_call_datetime=None):
        """Schedule a Call activity + Calendar Event with both Customer and Trade-In Inspector."""
        self.ensure_one()
        inspector = self.inspector_id or self.env['res.users'].sudo().browse(self._default_inspector_id())
        call_start = self._parse_call_datetime(preferred_call_datetime)
        attendee_partner_ids = list(dict.fromkeys(
            pid for pid in (self.partner_id.id, inspector.partner_id.id if inspector else False) if pid
        ))
        event = self.env['calendar.event'].sudo().create({
            'name': _('Extra Trade-In Call: %s (%s)', self.partner_id.display_name or self.name, self.name),
            'start': call_start,
            'stop': call_start + timedelta(minutes=30),
            'user_id': inspector.id if inspector else self.env.user.id,
            'partner_ids': [Command.set(attendee_partner_ids)],
            'res_model_id': self.env['ir.model']._get_id('automobile.trade.in'),
            'res_id': self.id,
            'description': _(
                'Extra Trade-In consultation requested by customer %s.\n'
                'Rejected Trade-In: %s (%s)\n'
                'Rejection Reason: %s',
                self.partner_id.display_name or '-',
                self.name,
                self.vehicle_display or '-',
                reason,
            ),
        })
        self.sudo().with_context(skip_state_lock=True).write({'extra_trade_in_call_event_id': event.id})
        self.sudo().message_post(body=_(
            'Scheduled Extra Trade-In Call Activity for Inspector %s with customer %s on %s (Event: %s).',
            inspector.name if inspector else '-',
            self.partner_id.display_name or '-',
            fields.Datetime.to_string(call_start),
            event.name,
        ))
        return event

    def action_customer_reject(self, reason=None, followup_action='none', preferred_call_datetime=None):
        """Execute workflow action: customer reject."""
        self._check_customer_decision_recorder_permission()
        clean_reason = (reason or '').strip()
        if not clean_reason:
            raise UserError(_('Please provide a reason for rejecting the Trade-In valuation offer.'))
        if followup_action not in ('none', 're_examine', 'extra_trade_in'):
            followup_action = 'none'
        from_portal = bool(self.env.context.get('from_customer_portal'))
        recorder_note = '' if (from_portal or self.env.su) else _(' (recorded by %s)', self.env.user.name)
        for rec in self:
            if rec.state not in ('passed', 'rejected') or rec.customer_response_date:
                raise UserError(_('Only Trade-In results awaiting customer response can be rejected.'))
            rec.sudo().with_context(skip_state_lock=True).write({
                'state': 'customer_rejected',
                'customer_response_date': fields.Datetime.now(),
                'customer_rejection_reason': clean_reason,
                'customer_followup_action': followup_action,
            })
            rec.sudo().message_post(body=_(
                'Customer %s REJECTED the Trade-In valuation offer%s.\nReason: %s\nFollow-Up: %s',
                rec.partner_id.display_name,
                recorder_note,
                clean_reason,
                dict(rec._fields['customer_followup_action'].selection).get(followup_action, followup_action),
            ))
            if rec.job_card_id:
                rec.job_card_id.sudo().message_post(body=_(
                    'Customer %s rejected Trade-In %s.\nReason: %s\nFollow-Up: %s',
                    rec.partner_id.display_name,
                    rec.name,
                    clean_reason,
                    dict(rec._fields['customer_followup_action'].selection).get(followup_action, followup_action),
                ))
            if followup_action == 're_examine':
                rec._create_reexamination_trade_in(clean_reason)
            elif followup_action == 'extra_trade_in':
                rec._create_extra_trade_in_record(clean_reason)
                rec._schedule_extra_trade_in_call_activity(
                    clean_reason,
                    preferred_call_datetime=preferred_call_datetime,
                )
        return True

    def action_view_reexaminations(self):
        """Open window action for follow-up / re-examination trade-ins."""
        self.ensure_one()
        followups = self.search([('previous_trade_in_id', '=', self.id)])
        action = {
            'name': _('Follow-Up Trade-Ins'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.trade.in',
            'view_mode': 'list,form',
            'domain': [('previous_trade_in_id', '=', self.id)],
        }
        if len(followups) == 1:
            action['view_mode'] = 'form'
            action['res_id'] = followups.id
        return action

    def action_cancel(self):
        """Execute workflow action: cancel."""
        for rec in self:
            rec.with_context(skip_state_lock=True).write({'state': 'cancelled'})
        return True

    def _is_available_for_quotation(self, order=None):
        """Return True if this Trade-In is customer-accepted and not applied to another active quotation."""
        self.ensure_one()
        if self.state == 'customer_accepted':
            return True
        if self.state == 'applied':
            if not self.sale_order_id or self.sale_order_id.state == 'cancel':
                return True
            if order and self.sale_order_id == order:
                return True
        return False

    def action_apply_to_sale_order(self):
        """Execute workflow action: apply to sale order."""
        for rec in self:
            if rec.state != 'customer_accepted':
                raise UserError(_('Trade-In %s must be accepted by the customer before applying to a Quotation.', rec.name))
            if not rec.sale_order_id or rec.sale_order_id.state in ('sale', 'cancel'):
                raise UserError(_('A valid Draft/Sent Quotation must be linked to apply trade-in credit.'))
            product = rec.company_id._get_automobile_service_product('trade_in')
            if not product:
                raise UserError(_('Configure a Trade-In Deduction Product in Dealership Settings first.'))
            order = rec.sale_order_id
            existing_line = order.order_line.filtered(
                lambda l: l.automobile_line_type == 'trade_in' and l.trade_in_id == rec
            )[:1]
            if not existing_line:
                unlinked_lines = order.order_line.filtered(
                    lambda l: l.automobile_line_type == 'trade_in' and not l.trade_in_id
                )
                if len(unlinked_lines) == 1 and len(order.trade_in_ids | order.trade_in_id) <= 1:
                    existing_line = unlinked_lines
            vals = {
                'product_id': product.id,
                'name': _('Trade-In Credit: %s (%s)', rec.vehicle_display, rec.registration_number or rec.vin_number or rec.name),
                'product_uom_qty': 1.0,
                'price_unit': -abs(rec.assessed_value),
                'automobile_line_type': 'trade_in',
                'trade_in_id': rec.id,
            }
            if existing_line:
                existing_line.write(vals)
            else:
                vals.update({'order_id': order.id, 'sequence': 900})
                self.env['sale.order.line'].create(vals)
            if rec not in order.trade_in_ids:
                order.sudo().write({
                    'has_trade_in': True,
                    'trade_in_ids': [Command.link(rec.id)],
                    'trade_in_id': order.trade_in_id.id or rec.id,
                })
            order._sync_automobile_line_sections()
            rec.sudo().with_context(skip_state_lock=True).write({
                'sale_order_id': order.id,
                'state': 'applied',
            })
        return True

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
        """Open window action for the created Trade-In Fleet Vehicle."""
        self.ensure_one()
        if not self.fleet_vehicle_id:
            return False
        return {
            'name': _('Trade-In Fleet Vehicle'),
            'type': 'ir.actions.act_window',
            'res_model': 'fleet.vehicle',
            'res_id': self.fleet_vehicle_id.id,
            'view_mode': 'form',
        }

    def get_customer_decision_urls(self):
        """Return customer decision urls."""
        self.ensure_one()
        base_url = (
            self.get_base_url()
            or self.env['ir.config_parameter'].sudo().get_str('web.base.url')
            or ''
        ).rstrip('/')
        token = self.access_token or ''
        return {
            'accept_url': f'{base_url}/automobile/trade_in/{self.id}/accept/{token}',
            'reject_url': f'{base_url}/automobile/trade_in/{self.id}/reject/{token}',
        }
