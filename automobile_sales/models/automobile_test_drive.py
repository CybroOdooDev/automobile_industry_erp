# -*- coding: utf-8 -*-

import uuid

from odoo import Command, api, fields, models, _
from odoo.exceptions import UserError, ValidationError
from odoo.tools import format_amount, html_escape


_TEST_DRIVE_SYSTEM_WRITE_FIELDS = frozenset({
    'message_main_attachment_id',
    'message_follower_ids',
    'message_ids',
    'activity_ids',
})


class AutomobileTestDrive(models.Model):
    """Vehicle Test Drive Appointment model."""

    _name = 'automobile.test.drive'
    _description = 'Vehicle Test Drive Appointment'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'automobile.kanban.fold.mixin']
    _order = 'id desc'

    name = fields.Char(
        string='Reference',
        required=True,
        copy=False,
        default=lambda self: _('New'),
        tracking=True,
        help='Reference for this record.',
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
        string='Currency',
        readonly=True,
    )
    lead_id = fields.Many2one(
        'crm.lead',
        string='CRM Inquiry',
        ondelete='cascade',
        tracking=True,
        help='CRM Inquiry linked to this record.',
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        required=True,
        tracking=True,
        help='Customer linked to this record.',
    )
    customer_email = fields.Char(
        related='partner_id.email',
        string='Customer Email',
        readonly=True,
        help='Customer Email referenced from partner_id.email.',
    )
    customer_phone = fields.Char(
        related='partner_id.phone',
        string='Customer Phone',
        readonly=True,
        help='Customer Phone referenced from partner_id.phone.',
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Demo Fleet Vehicle',
        required=True,
        domain="[('vehicle_role', '=', 'demo_test_drive')]",
        tracking=True,
        help='Demo Fleet Vehicle linked to this record.',
    )
    employee_id = fields.Many2one(
        'hr.employee',
        string='Assigned Employee',
        required=True,
        tracking=True,
        help='Assigned Employee linked to this record.',
    )
    calendar_event_id = fields.Many2one(
        'calendar.event',
        string='Calendar Appointment',
        readonly=True,
        copy=False,
        tracking=True,
        help='Calendar Appointment linked to this record.',
    )
    location = fields.Char(
        string='Location',
        tracking=True,
        required=True,
        help='Location where the drive taken',
    )
    scheduled_start = fields.Datetime(
        string='Appointment Start',
        required=True,
        default=fields.Datetime.now,
        tracking=True,
        help='Appointment Start for this record.',
    )
    scheduled_end = fields.Datetime(
        string='Appointment End',
        required=True,
        default=lambda self: fields.Datetime.add(fields.Datetime.now(), hours=1),
        tracking=True,
        help='Appointment End for this record.',
    )
    start_odometer = fields.Float(
        string='Start Odometer (km)',
        tracking=True,
        copy=False,
        help='Start Odometer (km) value recorded for this record.',
    )
    km_limit = fields.Float(
        string='KM Limit',
        default=lambda self: self.env.company.test_drive_km_limit or 15.0,
        tracking=True,
        help='KM Limit value recorded for this record.',
    )
    extra_charge_per_km = fields.Monetary(
        string='Extra Charge per KM',
        currency_field='currency_id',
        tracking=True,
        help='Extra charge per kilometer when the test drive KM limit is exceeded.',
    )
    end_odometer = fields.Float(
        string='Ending Odometer (km)',
        tracking=True,
        copy=False,
        help='Ending Odometer (km) value recorded for this record.',
    )
    driven_km = fields.Float(
        string='Distance Driven (km)',
        compute='_compute_driven_km',
        store=True,
        tracking=True,
        help='Distance Driven (km) value recorded for this record.',
    )
    extra_km = fields.Float(
        string='Extra Distance (km)',
        compute='_compute_driven_km',
        store=True,
        help='Distance driven beyond the allowed test drive KM limit.',
    )
    extra_charge_amount = fields.Monetary(
        string='Extra KM Charge',
        currency_field='currency_id',
        compute='_compute_driven_km',
        store=True,
        tracking=True,
        help='Total extra charge for kilometers driven beyond the allowed test drive KM limit.',
    )
    extra_charge_payment_mode = fields.Selection(
        selection=[
            ('none', 'Not Required'),
            ('pending', 'Pending Payment'),
            ('direct_payment', 'Direct Payment'),
            ('quotation', 'Added to Quotation'),
        ],
        string='Extra Charge Settlement',
        default='none',
        copy=False,
        tracking=True,
        help='How the test drive extra KM charge is settled by the customer.',
    )
    extra_charge_payment_state = fields.Selection(
        selection=[
            ('not_applicable', 'Not Applicable'),
            ('unpaid', 'Unpaid'),
            ('in_quotation', 'Added to Quotation'),
            ('paid', 'Paid'),
        ],
        string='Extra Charge Payment Status',
        compute='_compute_extra_charge_payment_state',
        store=True,
        tracking=True,
        help='Current payment status of the test drive extra KM charge.',
    )
    extra_charge_journal_id = fields.Many2one(
        'account.journal',
        string='Payment Journal',
        domain="[('type', 'in', ('bank', 'cash')), ('company_id', '=', company_id)]",
        copy=False,
        tracking=True,
        help='Cash or Bank journal used to collect the direct extra KM payment.',
    )
    extra_charge_payment_ref = fields.Char(
        string='Payment Reference',
        copy=False,
        tracking=True,
        help='Optional receipt number, UPI/Card transaction ID, or memo for direct payment.',
    )
    extra_charge_payment_id = fields.Many2one(
        'account.payment',
        string='Direct Payment',
        readonly=True,
        copy=False,
        tracking=True,
        help='Inbound customer payment recorded directly from this test drive.',
    )
    extra_charge_paid_date = fields.Datetime(
        string='Paid On',
        readonly=True,
        copy=False,
        tracking=True,
        help='Date and time when the direct extra KM charge payment was recorded.',
    )
    extra_charge_sale_order_id = fields.Many2one(
        'sale.order',
        string='Extra Charge Quotation',
        readonly=True,
        copy=False,
        tracking=True,
        help='Quotation / Sales Order where the extra KM charge was added.',
    )
    extra_charge_sale_line_id = fields.Many2one(
        'sale.order.line',
        string='Extra Charge Order Line',
        readonly=True,
        copy=False,
        help='Sales Order line corresponding to this test drive extra KM charge.',
    )
    can_pay_extra_charge_directly = fields.Boolean(
        string='Can Pay Extra Charge Directly',
        compute='_compute_can_pay_extra_charge_directly',
        help='Indicates whether the extra KM charge can still be paid directly from this test drive (including while queued for Quotation before a Quotation is created).',
    )
    km_limit_exceeded = fields.Boolean(
        string='KM Limit Exceeded',
        compute='_compute_driven_km',
        store=True,
        tracking=True,
        help='Indicates whether km limit exceeded is enabled or active.',
    )
    km_limit_email_sent = fields.Boolean(
        string='KM Limit Alert Email Sent',
        copy=False,
        tracking=True,
        help='Indicates whether km limit alert email sent is enabled or active.',
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('scheduled', 'Scheduled'),
            ('done', 'Completed'),
            ('not_interested', 'Not Interested'),
            ('cancelled', 'Cancelled'),
        ],
        string='Status',
        default='draft',
        required=True,
        tracking=True,
        copy=False,
        group_expand=True,
        help='Current selection for status.',
    )
    notes = fields.Text(string='Test Drive Notes', tracking=True, help='Test Drive Notes for this record.')
    followup_access_token = fields.Char(string='Follow-Up Portal Token', copy=False, readonly=True, help='Follow-Up Portal Token for this record.')
    followup_email_sent = fields.Boolean(string='Follow-Up Email Sent', copy=False, readonly=True, tracking=True, help='Indicates whether follow-up email sent is enabled or active.')
    customer_experience_rating = fields.Selection(
        selection=[
            ('excellent', 'Excellent'),
            ('good', 'Good'),
            ('average', 'Average'),
            ('poor', 'Poor'),
        ],
        string='Test Drive Experience',
        tracking=True,
        copy=False,
        help='Current selection for test drive experience.',
    )
    customer_feedback = fields.Text(string='Customer Experience Feedback', tracking=True, copy=False, help='Customer Experience Feedback for this record.')
    customer_response_date = fields.Datetime(string='Customer Response On', readonly=True, tracking=True, copy=False, help='Customer Response On for this record.')
    conversion_status = fields.Selection(
        selection=[
            ('pending', 'Awaiting Customer Response'),
            ('converted', 'Interested / Converted'),
            ('not_interested', 'Not Interested'),
        ],
        string='Lead Conversion Status',
        default='pending',
        copy=False,
        tracking=True,
        help='Current selection for lead conversion status.',
    )
    job_card_id = fields.Many2one(
        'automobile.job.card',
        string='Job Card',
        readonly=True,
        copy=False,
        tracking=True,
        help='Job Card linked to this record.',
    )
    is_editable = fields.Boolean(compute='_compute_is_editable', help='Indicates whether is editable is enabled or active.')

    def _compute_is_editable(self):
        """Compute is editable."""
        for rec in self:
            rec.is_editable = rec.state == 'draft'

    @api.depends('start_odometer', 'end_odometer', 'km_limit', 'extra_charge_per_km')
    def _compute_driven_km(self):
        """Compute driven km, extra distance, and extra KM charge."""
        for rec in self:
            driven = max((rec.end_odometer or 0.0) - (rec.start_odometer or 0.0), 0.0) if rec.end_odometer else 0.0
            rec.driven_km = driven
            exceeded = bool(rec.km_limit and driven > rec.km_limit)
            rec.km_limit_exceeded = exceeded
            extra_km = (driven - rec.km_limit) if exceeded else 0.0
            rec.extra_km = extra_km
            rec.extra_charge_amount = extra_km * (rec.extra_charge_per_km or 0.0)

    @api.depends(
        'state',
        'km_limit_exceeded',
        'extra_charge_amount',
        'extra_charge_payment_mode',
        'extra_charge_payment_id',
        'extra_charge_payment_id.state',
        'extra_charge_sale_order_id',
        'extra_charge_sale_order_id.state',
        'extra_charge_sale_order_id.is_customer_invoice_paid',
    )
    def _compute_extra_charge_payment_state(self):
        """Compute extra KM charge payment status from direct payment or linked quotation."""
        for rec in self:
            if rec.state not in ('done', 'not_interested') or not rec.km_limit_exceeded or rec.extra_charge_amount <= 0:
                rec.extra_charge_payment_state = 'not_applicable'
            elif rec.extra_charge_payment_id and rec.extra_charge_payment_id.state not in ('draft', 'canceled', 'rejected'):
                rec.extra_charge_payment_state = 'paid'
            elif rec.extra_charge_payment_mode == 'quotation':
                order = rec.extra_charge_sale_order_id
                if order and order.state == 'cancel':
                    rec.extra_charge_payment_state = 'unpaid'
                elif order and order.state == 'sale' and order.is_customer_invoice_paid:
                    rec.extra_charge_payment_state = 'paid'
                else:
                    rec.extra_charge_payment_state = 'in_quotation'
            else:
                rec.extra_charge_payment_state = 'unpaid'

    @api.depends(
        'state',
        'km_limit_exceeded',
        'extra_charge_amount',
        'extra_charge_payment_id',
        'extra_charge_payment_id.state',
        'extra_charge_sale_order_id',
        'extra_charge_sale_order_id.state',
    )
    def _compute_can_pay_extra_charge_directly(self):
        """Allow direct payment from the test drive until either paid directly or linked to an active Quotation."""
        for rec in self:
            has_active_payment = bool(
                rec.extra_charge_payment_id
                and rec.extra_charge_payment_id.state not in ('draft', 'canceled', 'rejected')
            )
            has_active_quotation = bool(
                rec.extra_charge_sale_order_id
                and rec.extra_charge_sale_order_id.state != 'cancel'
            )
            rec.can_pay_extra_charge_directly = bool(
                rec.state in ('done', 'not_interested')
                and rec.km_limit_exceeded
                and rec.extra_charge_amount > 0
                and not has_active_payment
                and not has_active_quotation
            )

    @api.constrains('extra_charge_per_km')
    def _check_extra_charge_per_km(self):
        """Validate that extra charge per km is non-negative."""
        for rec in self:
            if rec.extra_charge_per_km < 0:
                raise ValidationError(_('Extra Charge per KM cannot be negative.'))

    @api.constrains('scheduled_start', 'scheduled_end')
    def _check_scheduled_dates(self):
        """Validate constraints on scheduled dates."""
        for rec in self:
            if rec.scheduled_start and rec.scheduled_end and rec.scheduled_end < rec.scheduled_start:
                raise ValidationError(_('Appointment End must be after Appointment Start.'))

    @api.onchange('fleet_vehicle_id')
    def _onchange_fleet_vehicle_id(self):
        """Update dependent fields when fleet vehicle changes."""
        for rec in self:
            if rec.fleet_vehicle_id and rec.state == 'draft':
                rec.start_odometer = rec.fleet_vehicle_id.odometer or 0.0
                rec.extra_charge_per_km = rec.fleet_vehicle_id.test_drive_extra_charge_per_km or 0.0

    @api.model_create_multi
    def create(self, vals_list):
        """Create records with automobile dealership defaults and validations."""
        FleetVehicle = self.env['fleet.vehicle'].sudo()
        for vals in vals_list:
            if vals.get('end_odometer') and vals.get('state', 'draft') == 'draft':
                raise UserError(_('Ending Odometer can only be entered once the Test Drive appointment is Scheduled.'))
            if not vals.get('name') or vals.get('name') == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('automobile.test.drive') or _('New')
            if vals.get('fleet_vehicle_id'):
                vehicle = FleetVehicle.browse(vals['fleet_vehicle_id'])
                if not vals.get('start_odometer'):
                    vals['start_odometer'] = vehicle.odometer or 0.0
                if 'extra_charge_per_km' not in vals:
                    vals['extra_charge_per_km'] = vehicle.test_drive_extra_charge_per_km or 0.0
        return super().create(vals_list)

    def write(self, vals):
        """Update records while enforcing dealership workflow locks and syncs."""
        if not self.env.su and not self.env.context.get('skip_state_lock'):
            non_system_fields = set(vals) - _TEST_DRIVE_SYSTEM_WRITE_FIELDS
            if non_system_fields:
                always_editable_fields = {'notes', 'customer_experience_rating', 'customer_feedback'}
                payment_input_fields = {'extra_charge_journal_id', 'extra_charge_payment_ref'}
                for rec in self:
                    if rec.state in ('done', 'not_interested', 'cancelled'):
                        allowed = set(always_editable_fields)
                        if rec.can_pay_extra_charge_directly:
                            allowed |= payment_input_fields
                        if non_system_fields <= allowed:
                            continue
                        raise UserError(_('Completed, Not Interested, or Cancelled test drives are read-only and cannot be modified.'))
                if (non_system_fields - ({'end_odometer'} | always_editable_fields)) and any(rec.state == 'scheduled' for rec in self):
                    raise UserError(_('When a Test Drive is Scheduled, only the Ending Odometer, Notes, and Customer Feedback can be edited.'))
                if 'end_odometer' in vals and vals['end_odometer']:
                    if any(rec.state == 'draft' for rec in self) and vals.get('state') != 'scheduled':
                        raise UserError(_('Ending Odometer can only be entered once the Test Drive appointment is Scheduled.'))
        res = super().write(vals)
        if 'location' in vals:
            for rec in self.filtered('calendar_event_id'):
                rec.calendar_event_id.sudo().write({'location': rec.location or False})
        return res

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        """Enforce deletion rule: draft only."""
        if any(rec.state != 'draft' for rec in self):
            raise UserError(_('You cannot delete a Test Drive appointment that is not in Draft state.'))

    def _get_assigned_staff_email(self):
        """Return assigned staff email."""
        self.ensure_one()
        emp = self.employee_id.sudo()
        if not emp:
            return ''
        for candidate in (
            emp.work_email,
            emp.user_id.email if emp.user_id else '',
            emp.work_contact_id.email if emp.work_contact_id else '',
        ):
            if candidate and candidate.strip():
                return candidate.strip()
        return ''

    def action_schedule(self):
        """Execute workflow action: schedule."""
        CalendarEvent = self.env['calendar.event'].sudo()
        customer_template = self.env.ref('automobile_sales.mail_template_test_drive_scheduled_customer', raise_if_not_found=False)
        staff_template = self.env.ref('automobile_sales.mail_template_test_drive_scheduled_staff', raise_if_not_found=False)
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('Only Draft test drives can be scheduled.'))
            start_odo = rec.start_odometer or rec.fleet_vehicle_id.odometer or 0.0
            attendee_partner_ids = list(set(
                rec.partner_id.ids
                + (rec.employee_id.user_id.partner_id.ids if rec.employee_id.user_id else [])
                + (rec.employee_id.work_contact_id.ids if rec.employee_id.work_contact_id else [])
            ))
            event = CalendarEvent.create({
                'name': _('Test Drive %s: %s (%s)', rec.name, rec.fleet_vehicle_id.display_name, rec.partner_id.display_name),
                'start': rec.scheduled_start,
                'stop': rec.scheduled_end,
                'location': rec.location or False,
                'partner_ids': [Command.set(attendee_partner_ids)] if attendee_partner_ids else [],
                'user_id': (rec.employee_id.user_id.id if rec.employee_id.user_id else self.env.uid),
                'res_model': 'crm.lead' if rec.lead_id else False,
                'res_id': rec.lead_id.id if rec.lead_id else False,
                'description': _('Vehicle: %s\nAssigned Employee: %s\nLocation: %s\nStart Odometer: %s km\nKM Limit: %s km') % (
                    rec.fleet_vehicle_id.display_name,
                    rec.employee_id.name,
                    rec.location or '-',
                    start_odo,
                    rec.km_limit,
                ),
            })
            rec.with_context(skip_state_lock=True).write({
                'start_odometer': start_odo,
                'calendar_event_id': event.id,
                'state': 'scheduled',
            })
            notified = []
            if customer_template:
                if rec.partner_id.email:
                    customer_template.sudo().send_mail(rec.id, force_send=False)
                    notified.append(_('Customer (%s)', rec.partner_id.email))
                elif rec.lead_id and rec.lead_id.email_from:
                    customer_template.sudo().send_mail(
                        rec.id,
                        email_values={'email_to': rec.lead_id.email_from, 'recipient_ids': []},
                        force_send=False,
                    )
                    notified.append(_('Customer (%s)', rec.lead_id.email_from))
            staff_email = rec._get_assigned_staff_email()
            if staff_template and staff_email:
                staff_template.sudo().send_mail(
                    rec.id,
                    email_values={'email_to': staff_email},
                    force_send=False,
                )
                notified.append(_('Assigned Staff (%s)', staff_email))
            if notified:
                rec.message_post(
                    body=_(
                        'Test Drive %s scheduled. Notification emails sent to: %s.',
                        rec.name,
                        ', '.join(notified),
                    )
                )
        return True

    def _get_sales_manager_emails(self):
        """Return sales manager emails."""
        self.ensure_one()
        mgr_group = self.env.ref('automobile_sales.group_automobile_sales_manager', raise_if_not_found=False)
        emails = []
        if mgr_group:
            managers = self.env['res.users'].sudo().search([
                ('active', '=', True),
                ('share', '=', False),
                ('group_ids', 'in', [mgr_group.id]),
            ])
            matched = managers.filtered(
                lambda u: u.email and (not self.company_id or self.company_id in u.company_ids)
            )
            if not matched:
                matched = managers.filtered(lambda u: bool(u.email))
            emails = [e.strip() for e in matched.mapped('email') if e and e.strip()]
        if not emails and self.company_id and self.company_id.email:
            emails = [self.company_id.email.strip()]
        return ','.join(dict.fromkeys(emails))

    def action_complete_test_drive(self):
        """Execute workflow action: complete test drive."""
        Odometer = self.env['fleet.vehicle.odometer'].sudo()
        km_template = self.env.ref('automobile_sales.mail_template_test_drive_km_exceeded', raise_if_not_found=False)
        for rec in self:
            if rec.state != 'scheduled':
                raise UserError(_('Only Scheduled test drives can be completed.'))
            if rec.end_odometer < rec.start_odometer:
                raise UserError(_(
                    'Ending Odometer (%s km) cannot be lower than Start Odometer (%s km).',
                    rec.end_odometer,
                    rec.start_odometer,
                ))
            if rec.end_odometer > 0 and rec.fleet_vehicle_id:
                Odometer.create({
                    'vehicle_id': rec.fleet_vehicle_id.id,
                    'value': rec.end_odometer,
                    'date': fields.Date.context_today(rec),
                    'driver_id': rec.partner_id.id,
                })
                rec.fleet_vehicle_id.invalidate_recordset(['odometer'])
            done_vals = {'state': 'done'}
            if rec.km_limit_exceeded and rec.extra_charge_amount > 0:
                done_vals['extra_charge_payment_mode'] = 'pending'
                if not rec.extra_charge_journal_id:
                    company = rec.company_id or self.env.company
                    default_journal = self.env['account.journal'].sudo().with_company(company).search([
                        ('company_id', '=', company.id),
                        ('type', 'in', ('cash', 'bank')),
                    ], order='type desc, id asc', limit=1)
                    if default_journal:
                        done_vals['extra_charge_journal_id'] = default_journal.id
            rec.with_context(skip_state_lock=True).write(done_vals)
            if rec.km_limit_exceeded:
                manager_emails = rec._get_sales_manager_emails()
                if km_template and manager_emails:
                    rec.company_id._send_automobile_mail(
                        km_template,
                        rec.id,
                        email_to=manager_emails,
                        sender_user=self.env.user,
                        force_send=True,
                    )
                    rec.with_context(skip_state_lock=True).write({'km_limit_email_sent': True})
                extra_charge_note = (
                    _(
                        ' Extra Distance: %s km | Extra Charge: %s.',
                        rec.extra_km,
                        format_amount(self.env, rec.extra_charge_amount, rec.currency_id),
                    )
                    if rec.extra_charge_amount > 0
                    else ''
                )
                alert_msg = _(
                    'WARNING: Test Drive %s exceeded the allowed KM limit (%s km driven vs %s km limit) on vehicle %s (Employee: %s).%s Alert email sent to Sales Manager(s): %s.',
                    rec.name,
                    rec.driven_km,
                    rec.km_limit,
                    rec.fleet_vehicle_id.display_name,
                    rec.employee_id.name,
                    extra_charge_note,
                    manager_emails or _('No Sales Manager email configured'),
                )
                rec.message_post(body=alert_msg)
                if rec.lead_id:
                    rec.lead_id.message_post(body=alert_msg)
            rec._send_followup_email()
        return True

    def _get_followup_vehicle_name(self):
        """Return followup vehicle name."""
        self.ensure_one()
        vehicle = self.fleet_vehicle_id
        if vehicle.model_id:
            return vehicle.model_id.display_name or vehicle.model_id.name or '-'
        return vehicle.display_name or '-'

    def _get_followup_portal_url(self, action):
        """Return followup portal url."""
        self.ensure_one()
        base_url = (
            self.get_base_url()
            or self.env['ir.config_parameter'].sudo().get_str('web.base.url')
            or ''
        ).rstrip('/')
        return f'{base_url}/automobile/test_drive/{self.id}/{action}/{self.followup_access_token or ""}'

    def _send_followup_email(self):
        """Send notification: send followup email."""
        template = self.env.ref('automobile_sales.mail_template_test_drive_followup_customer', raise_if_not_found=False)
        for rec in self:
            if rec.followup_email_sent:
                continue
            if not rec.followup_access_token:
                rec.with_context(skip_state_lock=True).sudo().write({
                    'followup_access_token': uuid.uuid4().hex,
                })
            target_email = (
                (rec.partner_id.email or '').strip()
                or (rec.lead_id.email_from.strip() if rec.lead_id and rec.lead_id.email_from else '')
            )
            if template and target_email:
                sender = rec.employee_id.user_id if rec.employee_id and rec.employee_id.user_id else self.env.user
                if rec.partner_id.email:
                    rec.company_id._send_automobile_mail(
                        template,
                        rec.id,
                        recipient_partner=rec.partner_id,
                        sender_user=sender,
                        force_send=False,
                    )
                else:
                    rec.company_id._send_automobile_mail(
                        template,
                        rec.id,
                        email_to=target_email,
                        sender_user=sender,
                        force_send=False,
                    )
                rec.with_context(skip_state_lock=True).sudo().write({'followup_email_sent': True})
                rec.message_post(
                    body=_('Customer follow-up feedback email sent to %s.', target_email)
                )

    def _prepare_crm_lead_vals(self, rating=False, feedback=''):
        """Prepare dictionary values for crm lead vals."""
        self.ensure_one()
        vehicle = self.fleet_vehicle_id
        parent_model = vehicle.parent_model_id or (vehicle.model_id.parent_model if vehicle.model_id else False)
        rating_labels = dict(self._fields['customer_experience_rating']._description_selection(self.env))
        rating_label = rating_labels.get(rating, rating) if rating else '-'
        desc_parts = [
            f'<p><strong>Lead created from Test Drive Follow-Up</strong></p>',
            f'<p><strong>Vehicle Tested:</strong> {html_escape(self._get_followup_vehicle_name())}</p>',
            f'<p><strong>Test Drive Experience:</strong> {html_escape(rating_label)}</p>',
        ]
        if feedback:
            desc_parts.append(f'<p><strong>Customer Feedback:</strong> {html_escape(feedback)}</p>')
        sales_user = (self.employee_id.user_id if self.employee_id and self.employee_id.user_id else self.env.user)
        return {
            'name': _('%s - %s', self.partner_id.display_name or _('Customer'), self._get_followup_vehicle_name()),
            'type': 'opportunity',
            'company_id': (self.company_id or self.env.company).id,
            'partner_id': self.partner_id.id,
            'email_from': self.partner_id.email or False,
            'phone': self.partner_id.phone or False,
            'user_id': sales_user.id,
            'parent_fleet_model_id': parent_model.id if parent_model else False,
            'fleet_model_id': vehicle.model_id.id if vehicle.model_id else False,
            'vehicle_product_id': vehicle.product_id.id if vehicle.product_id else False,
            'description': ''.join(desc_parts),
        }

    def action_customer_interested(self, rating=False, feedback=''):
        """Execute workflow action: customer interested."""
        clean_feedback = (feedback or '').strip()
        for rec in self:
            if rec.state != 'done':
                raise UserError(_('Customer response can only be recorded after the test drive is completed.'))
            if rec.conversion_status != 'pending':
                raise UserError(_('A customer follow-up decision has already been recorded for this test drive.'))
            updates = {
                'customer_experience_rating': rating or rec.customer_experience_rating or False,
                'customer_feedback': clean_feedback or rec.customer_feedback or False,
                'customer_response_date': fields.Datetime.now(),
                'conversion_status': 'converted',
            }
            if not rec.lead_id:
                lead = self.env['crm.lead'].sudo().with_company(rec.company_id).create(
                    rec._prepare_crm_lead_vals(rating=rating, feedback=clean_feedback)
                )
                updates['lead_id'] = lead.id
                rec.with_context(skip_state_lock=True).sudo().write(updates)
                rec.message_post(
                    body=_('Customer expressed interest after walk-in test drive. CRM Lead %s created.', lead.name)
                )
            else:
                lead = rec.lead_id.sudo()
                vehicle = rec.fleet_vehicle_id
                parent_model = vehicle.parent_model_id or (vehicle.model_id.parent_model if vehicle.model_id else False)
                lead_sync = {}
                if parent_model and not lead.parent_fleet_model_id:
                    lead_sync['parent_fleet_model_id'] = parent_model.id
                if vehicle.model_id and not lead.fleet_model_id:
                    lead_sync['fleet_model_id'] = vehicle.model_id.id
                if vehicle.product_id and not lead.vehicle_product_id:
                    lead_sync['vehicle_product_id'] = vehicle.product_id.id
                if not lead.partner_id and rec.partner_id:
                    lead_sync['partner_id'] = rec.partner_id.id
                if lead_sync:
                    lead.with_context(skip_won_lock=True).write(lead_sync)
                if lead.won_status != 'won':
                    lead.with_context(skip_won_lock=True).action_set_won()
                job_card = lead.job_card_id or lead._create_job_card_if_needed()
                updates['job_card_id'] = job_card.id
                rec.with_context(skip_state_lock=True).sudo().write(updates)
                lead.message_post(
                    body=_(
                        'Customer expressed interest in %s after test drive %s. Lead marked Won and Job Card %s created. Feedback: %s',
                        rec._get_followup_vehicle_name(),
                        rec.name,
                        job_card.name,
                        clean_feedback or '-',
                    )
                )
                rec.message_post(
                    body=_(
                        'Customer expressed interest after test drive. CRM Lead %s marked Won and Job Card %s created.',
                        lead.name,
                        job_card.name,
                    )
                )
        return True

    def action_customer_not_interested(self, rating=False, feedback=''):
        """Execute workflow action: customer not interested."""
        clean_feedback = (feedback or '').strip()
        LostReason = self.env['crm.lost.reason'].sudo()
        reason = LostReason.search([('name', '=ilike', 'Not Interested')], limit=1)
        if not reason:
            reason = LostReason.create({'name': 'Not Interested'})
        for rec in self:
            if rec.state != 'done':
                raise UserError(_('Customer response can only be recorded after the test drive is completed.'))
            if rec.conversion_status != 'pending':
                raise UserError(_('A customer follow-up decision has already been recorded for this test drive.'))
            updates = {
                'customer_experience_rating': rating or rec.customer_experience_rating or False,
                'customer_feedback': clean_feedback or rec.customer_feedback or False,
                'customer_response_date': fields.Datetime.now(),
                'state': 'not_interested',
                'conversion_status': 'not_interested',
            }
            if rec.extra_charge_payment_mode == 'quotation' and not rec.extra_charge_sale_order_id:
                updates['extra_charge_payment_mode'] = 'pending'
            rec.with_context(skip_state_lock=True).sudo().write(updates)
            if rec.lead_id:
                lead = rec.lead_id.sudo()
                if lead.active:
                    lead.with_context(skip_won_lock=True).action_set_lost(lost_reason_id=reason.id)
                lead.message_post(
                    body=_(
                        'Test drive %s marked Not Interested. Lead marked Not Interested. Feedback: %s',
                        rec.name,
                        clean_feedback or '-',
                    )
                )
                rec.message_post(
                    body=_(
                        'Test drive and linked CRM Lead %s marked Not Interested. Feedback: %s',
                        lead.name,
                        clean_feedback or '-',
                    )
                )
            else:
                rec.message_post(
                    body=_(
                        'Walk-in test drive marked Not Interested (no CRM Lead created). Feedback: %s',
                        clean_feedback or '-',
                    )
                )
        return True

    def _create_extra_charge_account_payment(self):
        """Create and post an inbound customer account.payment directly (no invoice) for the extra KM charge."""
        self.ensure_one()
        if self.extra_charge_payment_id and self.extra_charge_payment_id.state not in ('draft', 'canceled', 'rejected'):
            return self.extra_charge_payment_id
        company = self.company_id or self.env.company
        journal = self.extra_charge_journal_id.sudo() if self.extra_charge_journal_id else self.env['account.journal']
        if not journal:
            journal = self.env['account.journal'].sudo().with_company(company).search([
                ('company_id', '=', company.id),
                ('type', 'in', ('cash', 'bank')),
            ], order='type desc, id asc', limit=1)
        if not journal:
            raise UserError(_(
                'No Cash or Bank journal is configured for company %s to record the extra KM payment.',
                company.name,
            ))
        method_line = (
            journal.inbound_payment_method_line_ids.filtered(lambda l: l.code == 'manual')[:1]
            or journal.inbound_payment_method_line_ids[:1]
        )
        memo_parts = [f'{self.name} - Test Drive Extra KM Charge ({self.extra_km:g} km)']
        if self.extra_charge_payment_ref:
            memo_parts.append(self.extra_charge_payment_ref.strip())
        pay_vals = {
            'company_id': company.id,
            'payment_type': 'inbound',
            'partner_type': 'customer',
            'partner_id': self.partner_id.id,
            'amount': self.extra_charge_amount,
            'currency_id': self.currency_id.id or company.currency_id.id,
            'date': fields.Date.context_today(self),
            'journal_id': journal.id,
            'memo': ' | '.join(memo_parts),
        }
        if method_line:
            pay_vals['payment_method_line_id'] = method_line.id
        payment = self.env['account.payment'].sudo().with_company(company).create(pay_vals)
        payment.action_post()
        return payment

    def action_pay_extra_charge(self):
        """Record direct customer payment for test drive extra KM charge directly from the test drive form."""
        now = fields.Datetime.now()
        for rec in self:
            if rec.state not in ('done', 'not_interested'):
                raise UserError(_('Extra KM payment can only be recorded after the test drive is completed.'))
            if not rec.km_limit_exceeded or rec.extra_charge_amount <= 0:
                raise UserError(_('There is no extra KM charge due for test drive %s.', rec.name))
            if rec.extra_charge_payment_id and rec.extra_charge_payment_id.state not in ('draft', 'canceled', 'rejected'):
                raise UserError(_('Extra KM charge for test drive %s has already been paid.', rec.name))
            if (
                rec.extra_charge_payment_mode == 'quotation'
                and rec.extra_charge_sale_order_id
                and rec.extra_charge_sale_order_id.state != 'cancel'
            ):
                raise UserError(_(
                    'Extra KM charge for test drive %s is already added to Quotation %s.',
                    rec.name,
                    rec.extra_charge_sale_order_id.name,
                ))
            was_queued_for_quotation = rec.extra_charge_payment_mode == 'quotation'
            payment = rec._create_extra_charge_account_payment()
            rec.with_context(skip_state_lock=True).sudo().write({
                'extra_charge_payment_mode': 'direct_payment',
                'extra_charge_payment_id': payment.id,
                'extra_charge_journal_id': payment.journal_id.id,
                'extra_charge_payment_ref': rec.extra_charge_payment_ref or payment.name,
                'extra_charge_paid_date': now,
                'extra_charge_sale_order_id': False,
                'extra_charge_sale_line_id': False,
            })
            formatted_amt = format_amount(self.env, rec.extra_charge_amount, rec.currency_id)
            if was_queued_for_quotation:
                msg = _(
                    'Direct payment %s of %s received from %s via %s for Test Drive %s (%s extra km). Removed from Quotation queue.',
                    payment.name,
                    formatted_amt,
                    rec.partner_id.display_name,
                    payment.journal_id.display_name,
                    rec.name,
                    f'{rec.extra_km:g}',
                )
            else:
                msg = _(
                    'Direct payment %s of %s received from %s via %s for Test Drive %s (%s extra km).',
                    payment.name,
                    formatted_amt,
                    rec.partner_id.display_name,
                    payment.journal_id.display_name,
                    rec.name,
                    f'{rec.extra_km:g}',
                )
            rec.message_post(body=msg)
            if rec.lead_id:
                rec.lead_id.message_post(body=msg)
        return True

    def _find_target_quotation_for_extra_charge(self):
        """Return an editable (draft/sent) Quotation linked to this test drive's Job Card or Lead, if any."""
        self.ensure_one()
        SaleOrder = self.env['sale.order'].sudo()
        if self.job_card_id:
            jc = self.job_card_id.sudo()
            if jc.active_sale_order_id and jc.active_sale_order_id.state in ('draft', 'sent'):
                return jc.active_sale_order_id
            draft_jc_order = jc.sale_order_ids.filtered(lambda o: o.state in ('draft', 'sent')).sorted('id', reverse=True)[:1]
            if draft_jc_order:
                return draft_jc_order
        if self.lead_id:
            if self.lead_id.job_card_id:
                jc = self.lead_id.job_card_id.sudo()
                if jc.active_sale_order_id and jc.active_sale_order_id.state in ('draft', 'sent'):
                    return jc.active_sale_order_id
                draft_jc_order = jc.sale_order_ids.filtered(lambda o: o.state in ('draft', 'sent')).sorted('id', reverse=True)[:1]
                if draft_jc_order:
                    return draft_jc_order
            return SaleOrder.search([
                ('opportunity_id', '=', self.lead_id.id),
                ('state', 'in', ('draft', 'sent')),
            ], order='id desc', limit=1)
        return SaleOrder

    def action_add_extra_charge_to_quotation(self):
        """Attach the extra KM charge to an interested customer's Quotation (immediately or when created from Job Card)."""
        opened_order = False
        for rec in self:
            if rec.state != 'done' or rec.conversion_status != 'converted':
                raise UserError(_('Extra KM charge can only be added to a Quotation when the customer is Interested.'))
            if not rec.km_limit_exceeded or rec.extra_charge_amount <= 0:
                raise UserError(_('There is no extra KM charge due for test drive %s.', rec.name))
            if rec.extra_charge_payment_id and rec.extra_charge_payment_id.state not in ('draft', 'canceled', 'rejected'):
                raise UserError(_('Extra KM charge for test drive %s has already been paid directly.', rec.name))
            rec.with_context(skip_state_lock=True).sudo().write({
                'extra_charge_payment_mode': 'quotation',
            })
            order = rec._find_target_quotation_for_extra_charge()
            formatted_amt = format_amount(self.env, rec.extra_charge_amount, rec.currency_id)
            if order:
                order._sync_test_drive_extra_charge_lines()
                order._sync_automobile_line_sections()
                msg = _(
                    'Test Drive %s extra KM charge (%s for %s extra km) added to Quotation %s.',
                    rec.name,
                    formatted_amt,
                    f'{rec.extra_km:g}',
                    order.name,
                )
                rec.message_post(body=msg)
                order.message_post(body=msg)
                opened_order = order
            else:
                rec.message_post(body=_(
                    'Test Drive %s extra KM charge (%s for %s extra km) marked for Quotation — it will be added automatically when the Quotation is created from the Job Card.',
                    rec.name,
                    formatted_amt,
                    f'{rec.extra_km:g}',
                ))
        if len(self) == 1 and opened_order:
            return {
                'name': _('Quotation'),
                'type': 'ir.actions.act_window',
                'res_model': 'sale.order',
                'res_id': opened_order.id,
                'view_mode': 'form',
            }
        return True

    def action_view_extra_charge_payment(self):
        """Open window action for the direct extra KM payment."""
        self.ensure_one()
        if not self.extra_charge_payment_id:
            raise UserError(_('No direct payment is linked to test drive %s.', self.name))
        return {
            'name': _('Extra KM Charge Payment'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.payment',
            'res_id': self.extra_charge_payment_id.id,
            'view_mode': 'form',
        }

    def action_view_extra_charge_quotation(self):
        """Open window action for the Quotation containing the extra KM charge."""
        self.ensure_one()
        if not self.extra_charge_sale_order_id:
            raise UserError(_('No Quotation is linked to test drive %s extra KM charge.', self.name))
        return {
            'name': _('Quotation'),
            'type': 'ir.actions.act_window',
            'res_model': 'sale.order',
            'res_id': self.extra_charge_sale_order_id.id,
            'view_mode': 'form',
        }

    def action_view_job_card(self):
        """Open window action for job card."""
        self.ensure_one()
        if not self.job_card_id:
            raise UserError(_('No Job Card is linked to test drive %s.', self.name))
        return {
            'name': _('Vehicle Job Card'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.job.card',
            'res_id': self.job_card_id.id,
            'view_mode': 'form',
        }

    def action_mark_interested_create_lead(self):
        """Execute workflow action: mark interested create lead."""
        return self.action_customer_interested(
            rating=self.customer_experience_rating,
            feedback=self.customer_feedback,
        )

    def action_mark_conversion_failed(self):
        """Execute workflow action: mark conversion failed."""
        return self.action_customer_not_interested(
            rating=self.customer_experience_rating,
            feedback=self.customer_feedback,
        )

    def action_cancel(self):
        """Execute workflow action: cancel."""
        for rec in self:
            rec.with_context(skip_state_lock=True).write({'state': 'cancelled'})
        return True

    def action_view_lead(self):
        """Open window action for lead."""
        self.ensure_one()
        return {
            'name': _('Opportunity'),
            'type': 'ir.actions.act_window',
            'res_model': 'crm.lead',
            'res_id': self.lead_id.id,
            'view_mode': 'form',
        }

    def action_view_calendar_event(self):
        """Open window action for calendar event."""
        self.ensure_one()
        return {
            'name': _('Appointment'),
            'type': 'ir.actions.act_window',
            'res_model': 'calendar.event',
            'res_id': self.calendar_event_id.id,
            'view_mode': 'form',
        }
