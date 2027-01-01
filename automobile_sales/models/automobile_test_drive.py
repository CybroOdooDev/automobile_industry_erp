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

_TEST_DRIVE_BLOCKING_STATES = ('scheduled',)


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
        string='Currency',
        readonly=True,
    )
    lead_id = fields.Many2one(
        'crm.lead',
        string='CRM Inquiry',
        ondelete='cascade',
        tracking=True,
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        required=True,
        tracking=True,
    )
    customer_email = fields.Char(
        related='partner_id.email',
        string='Customer Email',
        readonly=True,
    )
    customer_phone = fields.Char(
        related='partner_id.phone',
        string='Customer Phone',
        readonly=True,
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Demo Fleet Vehicle',
        required=True,
        domain="[('vehicle_role', '=', 'demo_test_drive')]",
        tracking=True,
        help='Select a fleet vehicle with Dealership Role set to "Demo / Test Drive Vehicle".',
    )
    employee_id = fields.Many2one(
        'res.users',
        string='Assigned Employee',
        required=True,
        domain="[('share', '=', False)]",
        tracking=True,
    )
    calendar_event_id = fields.Many2one(
        'calendar.event',
        string='Calendar Appointment',
        readonly=True,
        copy=False,
        tracking=True,
    )
    location = fields.Char(
        string='Location',
        tracking=True,
        required=True,
        help='Enter where the test drive takes place (e.g., Showroom or Customer Address); included on the calendar invite.',
    )
    scheduled_start = fields.Datetime(
        string='Appointment Start',
        required=True,
        default=fields.Datetime.now,
        tracking=True,
        help='Scheduled start date and time; automatically syncs with the linked Calendar Appointment.',
    )
    scheduled_end = fields.Datetime(
        string='Appointment End',
        required=True,
        default=lambda self: fields.Datetime.add(fields.Datetime.now(), hours=1),
        tracking=True,
        help='Scheduled end date and time; must be later than Appointment Start.',
    )
    start_odometer = fields.Float(
        string='Start Odometer (km)',
        tracking=True,
        copy=False,
        help="Record the vehicle's odometer reading in kilometres before starting the test drive.",
    )
    km_limit = fields.Float(
        string='KM Limit',
        default=lambda self: self.env.company.test_drive_km_limit or 15.0,
        tracking=True,
        help='Maximum distance in kilometres permitted without extra charge (defaults to company Test Drive KM Limit).',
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
        help="Record the vehicle's odometer reading in kilometres upon return; must be strictly greater than Start Odometer.",
    )
    driven_km = fields.Float(
        string='Distance Driven (km)',
        compute='_compute_driven_km',
        store=True,
        tracking=True,
        help='Total kilometres driven during this test drive (Ending Odometer − Start Odometer).',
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
        compute_sudo=True,
        help='Indicates whether the extra KM charge can still be paid directly from this test drive (including while queued for Quotation before a Quotation is created).',
    )
    km_limit_exceeded = fields.Boolean(
        string='KM Limit Exceeded',
        compute='_compute_driven_km',
        store=True,
        tracking=True,
        help='Automatically checked when Distance Driven exceeds the KM Limit, enabling extra KM settlement and alert emails.',
    )
    km_limit_email_sent = fields.Boolean(
        string='KM Limit Alert Email Sent',
        copy=False,
        tracking=True,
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
    )
    notes = fields.Text(string='Test Drive Notes', tracking=True)
    followup_access_token = fields.Char(string='Follow-Up Portal Token', copy=False, readonly=True)
    followup_email_sent = fields.Boolean(string='Follow-Up Email Sent', copy=False, readonly=True, tracking=True)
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
        help="Customer's rating of the test drive collected via portal feedback or post-drive follow-up.",
    )
    customer_feedback = fields.Text(string='Customer Experience Feedback', tracking=True, copy=False)
    customer_response_date = fields.Datetime(string='Customer Response On', readonly=True, tracking=True, copy=False)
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
        help='Tracks whether the customer intends to proceed to a Job Card/Quotation or is Not Interested after the test drive.',
    )
    job_card_id = fields.Many2one(
        'automobile.job.card',
        string='Job Card',
        readonly=True,
        copy=False,
        tracking=True,
    )
    has_schedule_conflict = fields.Boolean(
        string='Has Schedule Conflict',
        compute='_compute_schedule_conflict',
        compute_sudo=True,
    )
    schedule_conflict_message = fields.Text(
        string='Schedule Conflict Details',
        compute='_compute_schedule_conflict',
        compute_sudo=True,
    )
    vehicle_booked_slots_html = fields.Html(
        string='Booked Slots for Selected Vehicle',
        compute='_compute_vehicle_booked_slots_html',
        compute_sudo=True,
        sanitize=False,
    )

    def init(self):
        """Migrate legacy hr.employee references in employee_id to res.users on upgrade."""
        super().init()
        self.env.cr.execute("""
            SELECT c.conname
            FROM pg_constraint c
            JOIN pg_class t ON t.oid = c.conrelid
            JOIN pg_class rt ON rt.oid = c.confrelid
            JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = ANY(c.conkey)
            WHERE t.relname = %s
              AND a.attname = 'employee_id'
              AND rt.relname = 'hr_employee'
              AND c.contype = 'f'
        """, (self._table,))
        legacy_fks = [row[0] for row in self.env.cr.fetchall()]
        if legacy_fks:
            for fk_name in legacy_fks:
                self.env.cr.execute(
                    f'ALTER TABLE "{self._table}" DROP CONSTRAINT IF EXISTS "{fk_name}"'
                )
            self.env.cr.execute("""
                UPDATE automobile_test_drive td
                   SET employee_id = COALESCE(
                       (SELECT e.user_id FROM hr_employee e
                         WHERE e.id = td.employee_id AND e.user_id IS NOT NULL),
                       (SELECT u.id FROM res_users u WHERE u.id = td.create_uid),
                       (SELECT id FROM res_users ORDER BY id LIMIT 1)
                   )
            """)

    def _format_datetime_user_tz(self, dt):
        """Format a UTC datetime string/object in the current user's timezone."""
        if not dt:
            return ''
        local_dt = fields.Datetime.context_timestamp(self, dt)
        return local_dt.strftime('%d %b %Y, %I:%M %p')

    def _lock_table_rows(self, table_name, record_ids):
        """Lock rows in a table to prevent concurrent double-booking race conditions."""
        unique_ids = sorted({rid for rid in record_ids if rid})
        if not unique_ids:
            return
        self.env.cr.execute(
            f"SELECT id FROM {table_name} WHERE id IN %s ORDER BY id FOR UPDATE",
            [tuple(unique_ids)],
        )

    def _lock_fleet_vehicles_for_booking(self, vehicle_ids):
        """Lock fleet.vehicle rows to prevent concurrent double-booking race conditions."""
        self._lock_table_rows('fleet_vehicle', vehicle_ids)

    def _lock_booking_resources(self, vehicle_ids=(), employee_ids=(), partner_ids=()):
        """Lock demo vehicle, assigned employee, and customer rows for concurrent scheduling."""
        self._lock_table_rows('fleet_vehicle', vehicle_ids)
        self._lock_table_rows('res_users', employee_ids)
        self._lock_table_rows('res_partner', partner_ids)

    def _get_schedule_conflicts_for(self, field_name):
        """Return active Test Drive appointments overlapping this record on the given resource field."""
        self.ensure_one()
        resource = self[field_name]
        if not resource or not self.scheduled_start or not self.scheduled_end:
            return self.env['automobile.test.drive']
        if self.scheduled_end <= self.scheduled_start:
            return self.env['automobile.test.drive']
        domain = [
            (field_name, '=', resource.id),
            ('state', 'in', _TEST_DRIVE_BLOCKING_STATES),
            ('scheduled_start', '<', self.scheduled_end),
            ('scheduled_end', '>', self.scheduled_start),
        ]
        exclude_id = self._origin.id or (self.id if isinstance(self.id, int) else False)
        if exclude_id:
            domain.append(('id', '!=', exclude_id))
        return self.env['automobile.test.drive'].sudo().search(domain, order='scheduled_start asc, id asc')

    def _get_vehicle_schedule_conflicts(self):
        """Return active Test Drive appointments on the same demo vehicle that overlap with this record."""
        return self._get_schedule_conflicts_for('fleet_vehicle_id')

    def _get_employee_schedule_conflicts(self):
        """Return active Test Drive appointments for the same assigned employee that overlap with this record."""
        return self._get_schedule_conflicts_for('employee_id')

    def _get_customer_schedule_conflicts(self):
        """Return active Test Drive appointments for the same customer that overlap with this record."""
        return self._get_schedule_conflicts_for('partner_id')

    def _format_conflict_lines(self, conflicts):
        """Format conflicting test drive appointments into bullet lines."""
        state_labels = dict(self._fields['state'].selection)
        lines = []
        for conflict in conflicts:
            lines.append(
                _('• %(ref)s (%(status)s): %(start)s – %(end)s') % {
                    'ref': conflict.name or _('New'),
                    'status': state_labels.get(conflict.state, conflict.state),
                    'start': self._format_datetime_user_tz(conflict.scheduled_start),
                    'end': self._format_datetime_user_tz(conflict.scheduled_end),
                }
            )
        return '\n'.join(lines)

    def _format_schedule_conflict_message(self, conflicts):
        """Build a clear user-facing message listing conflicting appointments for the same demo vehicle."""
        self.ensure_one()
        vehicle_name = self.fleet_vehicle_id.sudo().display_name or _('Selected Vehicle')
        return _(
            'Demo vehicle "%(vehicle)s" is already booked during %(req_start)s – %(req_end)s.\n'
            'Conflicting appointment(s):\n%(details)s\n'
            'Please choose a different time slot or select another demo vehicle.'
        ) % {
            'vehicle': vehicle_name,
            'req_start': self._format_datetime_user_tz(self.scheduled_start),
            'req_end': self._format_datetime_user_tz(self.scheduled_end),
            'details': self._format_conflict_lines(conflicts),
        }

    def _get_all_schedule_conflict_messages(self):
        """Return combined overlap messages across demo vehicle, assigned employee, and customer."""
        self.ensure_one()
        messages = []
        vehicle_conflicts = self._get_vehicle_schedule_conflicts()
        if vehicle_conflicts:
            messages.append(self._format_schedule_conflict_message(vehicle_conflicts))
        employee_conflicts = self._get_employee_schedule_conflicts()
        if employee_conflicts:
            messages.append(_(
                'Assigned employee "%(emp)s" already has a scheduled test drive during %(req_start)s – %(req_end)s.\n'
                'Conflicting appointment(s):\n%(details)s\n'
                'Please choose a different time slot or assign another employee.'
            ) % {
                'emp': self.employee_id.sudo().display_name or _('Selected Employee'),
                'req_start': self._format_datetime_user_tz(self.scheduled_start),
                'req_end': self._format_datetime_user_tz(self.scheduled_end),
                'details': self._format_conflict_lines(employee_conflicts),
            })
        customer_conflicts = self._get_customer_schedule_conflicts()
        if customer_conflicts:
            messages.append(_(
                'Customer "%(cust)s" already has a scheduled test drive during %(req_start)s – %(req_end)s.\n'
                'Conflicting appointment(s):\n%(details)s\n'
                'Please choose a different time slot.'
            ) % {
                'cust': self.partner_id.sudo().display_name or _('Selected Customer'),
                'req_start': self._format_datetime_user_tz(self.scheduled_start),
                'req_end': self._format_datetime_user_tz(self.scheduled_end),
                'details': self._format_conflict_lines(customer_conflicts),
            })
        return '\n\n'.join(messages)

    @api.depends('fleet_vehicle_id', 'employee_id', 'partner_id', 'scheduled_start', 'scheduled_end', 'state')
    def _compute_schedule_conflict(self):
        """Live clash detection against Scheduled appointments for form banner feedback before scheduling."""
        for rec in self:
            if rec.state not in ('draft', 'scheduled') or not rec.scheduled_start or not rec.scheduled_end:
                rec.has_schedule_conflict = False
                rec.schedule_conflict_message = False
                continue
            if rec.scheduled_end <= rec.scheduled_start:
                rec.has_schedule_conflict = True
                rec.schedule_conflict_message = _('Appointment End must be strictly after Appointment Start.')
                continue
            msg = rec._get_all_schedule_conflict_messages()
            rec.has_schedule_conflict = bool(msg)
            rec.schedule_conflict_message = msg or False

    @api.depends('fleet_vehicle_id', 'scheduled_start', 'scheduled_end', 'state')
    def _compute_vehicle_booked_slots_html(self):
        """Render active booked time slots for the selected demo vehicle (sudo-safe across salespersons)."""
        state_labels = dict(self._fields['state'].selection)
        badge_classes = {
            'draft': 'text-bg-secondary',
            'scheduled': 'text-bg-info',
        }
        now = fields.Datetime.now()
        for rec in self:
            if not rec.fleet_vehicle_id:
                rec.vehicle_booked_slots_html = '<p class="text-muted mb-0">%s</p>' % html_escape(
                    _('Select a Demo Fleet Vehicle to view its active booked slots.')
                )
                continue
            domain = [
                ('fleet_vehicle_id', '=', rec.fleet_vehicle_id.id),
                ('state', 'in', _TEST_DRIVE_BLOCKING_STATES),
                ('scheduled_end', '>=', now),
            ]
            exclude_id = rec._origin.id or (rec.id if isinstance(rec.id, int) else False)
            if exclude_id:
                domain.append(('id', '!=', exclude_id))
            bookings = self.env['automobile.test.drive'].sudo().search(
                domain, order='scheduled_start asc, id asc', limit=25
            )
            if not bookings:
                rec.vehicle_booked_slots_html = '<p class="text-success mb-0">%s</p>' % html_escape(
                    _('No scheduled upcoming bookings for this demo vehicle. All upcoming slots are available.')
                )
                continue
            rows = []
            for booking in bookings:
                overlaps = bool(
                    rec.scheduled_start
                    and rec.scheduled_end
                    and rec.scheduled_end > rec.scheduled_start
                    and booking.scheduled_start
                    and booking.scheduled_end
                    and booking.scheduled_start < rec.scheduled_end
                    and booking.scheduled_end > rec.scheduled_start
                )
                row_class = ' class="table-danger"' if overlaps else ''
                clash_badge = (
                    ' <span class="badge text-bg-danger ms-1">%s</span>' % html_escape(_('Clash'))
                    if overlaps else ''
                )
                status_badge = '<span class="badge %s">%s</span>' % (
                    badge_classes.get(booking.state, 'text-bg-secondary'),
                    html_escape(state_labels.get(booking.state, booking.state)),
                )
                rows.append(
                    '<tr%s>'
                    '<td class="fw-semibold">%s%s</td>'
                    '<td>%s</td>'
                    '<td>%s</td>'
                    '<td>%s</td>'
                    '</tr>' % (
                        row_class,
                        html_escape(booking.name or ''),
                        clash_badge,
                        html_escape(rec._format_datetime_user_tz(booking.scheduled_start)),
                        html_escape(rec._format_datetime_user_tz(booking.scheduled_end)),
                        status_badge,
                    )
                )
            rec.vehicle_booked_slots_html = (
                '<div class="table-responsive">'
                '<table class="table table-sm table-bordered mb-0">'
                '<thead class="table-light">'
                '<tr>'
                '<th>%s</th><th>%s</th><th>%s</th><th>%s</th>'
                '</tr>'
                '</thead>'
                '<tbody>%s</tbody>'
                '</table>'
                '</div>' % (
                    html_escape(_('Reference')),
                    html_escape(_('Start')),
                    html_escape(_('End')),
                    html_escape(_('Status')),
                    ''.join(rows),
                )
            )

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
        """Validate that Appointment End is strictly after Appointment Start."""
        for rec in self:
            if rec.scheduled_start and rec.scheduled_end and rec.scheduled_end <= rec.scheduled_start:
                raise ValidationError(_('Appointment End must be strictly after Appointment Start.'))

    @api.constrains('fleet_vehicle_id', 'employee_id', 'partner_id', 'scheduled_start', 'scheduled_end', 'state')
    def _check_vehicle_schedule_overlap(self):
        """Prevent overlapping Scheduled test drive appointments for the same vehicle, employee, or customer."""
        for rec in self:
            if rec.state not in _TEST_DRIVE_BLOCKING_STATES:
                continue
            msg = rec._get_all_schedule_conflict_messages()
            if msg:
                raise ValidationError(msg)

    @api.constrains('start_odometer', 'end_odometer', 'state')
    def _check_end_odometer(self):
        """Validate that Ending Odometer is positive and strictly greater than Start Odometer when entered or completed."""
        for rec in self:
            if rec.end_odometer < 0:
                raise ValidationError(_('Ending Odometer cannot be negative.'))
            if rec.end_odometer and rec.end_odometer <= rec.start_odometer:
                raise ValidationError(_(
                    'Ending Odometer (%s km) must be greater than Start Odometer (%s km).',
                    rec.end_odometer,
                    rec.start_odometer,
                ))
            if rec.state == 'done' and (not rec.end_odometer or rec.end_odometer <= rec.start_odometer):
                raise ValidationError(_(
                    'Please update the Ending Odometer reading (must be greater than Start Odometer %s km) before completing Test Drive %s.',
                    rec.start_odometer,
                    rec.name,
                ))

    @api.onchange('fleet_vehicle_id')
    def _onchange_fleet_vehicle_id(self):
        """Update dependent fields when fleet vehicle changes."""
        for rec in self:
            if rec.fleet_vehicle_id and rec.state == 'draft':
                vehicle = rec.fleet_vehicle_id.sudo()
                rec.start_odometer = vehicle.odometer or 0.0
                rec.extra_charge_per_km = vehicle.test_drive_extra_charge_per_km or 0.0

    @api.model_create_multi
    def create(self, vals_list):
        """Create records with automobile dealership defaults and validations."""
        FleetVehicle = self.env['fleet.vehicle'].sudo()
        self._lock_booking_resources(
            vehicle_ids=[vals.get('fleet_vehicle_id') for vals in vals_list if vals.get('fleet_vehicle_id')],
            employee_ids=[vals.get('employee_id') for vals in vals_list if vals.get('employee_id')],
            partner_ids=[vals.get('partner_id') for vals in vals_list if vals.get('partner_id')],
        )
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
        if any(field in vals for field in ('fleet_vehicle_id', 'employee_id', 'partner_id', 'scheduled_start', 'scheduled_end', 'state')):
            vehicle_ids = list(self.mapped('fleet_vehicle_id').ids)
            employee_ids = list(self.mapped('employee_id').ids)
            partner_ids = list(self.mapped('partner_id').ids)
            if vals.get('fleet_vehicle_id'):
                vehicle_ids.append(vals['fleet_vehicle_id'])
            if vals.get('employee_id'):
                employee_ids.append(vals['employee_id'])
            if vals.get('partner_id'):
                partner_ids.append(vals['partner_id'])
            self._lock_booking_resources(
                vehicle_ids=vehicle_ids,
                employee_ids=employee_ids,
                partner_ids=partner_ids,
            )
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
        user = self.employee_id.sudo()
        if not user:
            return ''
        for candidate in (
            user.email,
            user.partner_id.email if user.partner_id else '',
        ):
            if candidate and candidate.strip():
                return candidate.strip()
        return ''

    def action_schedule(self):
        """Execute workflow action: schedule."""
        CalendarEvent = self.env['calendar.event'].sudo()
        customer_template = self.env.ref('automobile_sales.mail_template_test_drive_scheduled_customer', raise_if_not_found=False)
        staff_template = self.env.ref('automobile_sales.mail_template_test_drive_scheduled_staff', raise_if_not_found=False)
        self._lock_booking_resources(
            vehicle_ids=self.mapped('fleet_vehicle_id').ids,
            employee_ids=self.mapped('employee_id').ids,
            partner_ids=self.mapped('partner_id').ids,
        )
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('Only Draft test drives can be scheduled.'))
            if not rec.scheduled_start or not rec.scheduled_end or rec.scheduled_end <= rec.scheduled_start:
                raise ValidationError(_('Appointment End must be strictly after Appointment Start.'))
            msg = rec._get_all_schedule_conflict_messages()
            if msg:
                raise ValidationError(msg)
            vehicle = rec.fleet_vehicle_id.sudo()
            assigned_user = rec.employee_id.sudo()
            lead = rec.lead_id.sudo()
            start_odo = rec.start_odometer or vehicle.odometer or 0.0
            attendee_partner_ids = list(set(
                rec.partner_id.ids
                + (assigned_user.partner_id.ids if assigned_user and assigned_user.partner_id else [])
            ))
            event = CalendarEvent.create({
                'name': _('Test Drive %s: %s (%s)', rec.name, vehicle.display_name, rec.partner_id.display_name),
                'start': rec.scheduled_start,
                'stop': rec.scheduled_end,
                'location': rec.location or False,
                'partner_ids': [Command.set(attendee_partner_ids)] if attendee_partner_ids else [],
                'user_id': (assigned_user.id if assigned_user else self.env.uid),
                'res_model': 'crm.lead' if lead else False,
                'res_id': lead.id if lead else False,
                'description': _('Vehicle: %s\nAssigned Employee: %s\nLocation: %s\nStart Odometer: %s km\nKM Limit: %s km') % (
                    vehicle.display_name,
                    assigned_user.name,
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
                elif lead and lead.email_from:
                    customer_template.sudo().send_mail(
                        rec.id,
                        email_values={'email_to': lead.email_from, 'recipient_ids': []},
                        force_send=False,
                    )
                    notified.append(_('Customer (%s)', lead.email_from))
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
            if not rec.end_odometer or rec.end_odometer <= 0:
                raise ValidationError(_(
                    'Please update the Ending Odometer reading before completing Test Drive %s.',
                    rec.name,
                ))
            if rec.end_odometer <= rec.start_odometer:
                raise ValidationError(_(
                    'Ending Odometer (%s km) must be greater than Start Odometer (%s km) to complete Test Drive %s.',
                    rec.end_odometer,
                    rec.start_odometer,
                    rec.name,
                ))
            if rec.end_odometer > 0 and rec.fleet_vehicle_id:
                Odometer.create({
                    'vehicle_id': rec.fleet_vehicle_id.id,
                    'value': rec.end_odometer,
                    'date': fields.Date.context_today(rec),
                    'driver_id': rec.partner_id.id,
                })
                rec.fleet_vehicle_id.sudo().invalidate_recordset(['odometer'])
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
                    rec.fleet_vehicle_id.sudo().display_name,
                    rec.employee_id.sudo().name,
                    extra_charge_note,
                    manager_emails or _('No Sales Manager email configured'),
                )
                rec.message_post(body=alert_msg)
                if rec.lead_id:
                    rec.lead_id.sudo().message_post(body=alert_msg)
            rec._send_followup_email()
        return True

    def _get_followup_vehicle_name(self):
        """Return followup vehicle name."""
        self.ensure_one()
        vehicle = self.fleet_vehicle_id.sudo()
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
            lead = rec.lead_id.sudo()
            target_email = (
                (rec.partner_id.email or '').strip()
                or (lead.email_from.strip() if lead and lead.email_from else '')
            )
            if template and target_email:
                sender = rec.employee_id.sudo() if rec.employee_id else self.env.user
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
        vehicle = self.fleet_vehicle_id.sudo()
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
        sales_user = self.employee_id.sudo() if self.employee_id else self.env.user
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
                vehicle = rec.fleet_vehicle_id.sudo()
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
                rec.lead_id.sudo().message_post(body=msg)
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
        if len(self) == 1 and opened_order and self.env['sale.order'].has_access('read'):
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
