# -*- coding: utf-8 -*-

from datetime import timedelta
import uuid

from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


_APPOINTMENT_SYSTEM_FIELDS = frozenset({
    'message_main_attachment_id',
    'message_follower_ids',
    'message_ids',
    'activity_ids',
})


class AutomobileServiceAppointmentComplaint(models.Model):
    """Customer complaint line captured on a Repair Service Request."""

    _name = 'automobile.service.appointment.complaint'
    _description = 'Service Appointment Customer Complaint'
    _order = 'sequence, id'

    appointment_id = fields.Many2one(
        'automobile.service.appointment',
        string='Service Appointment',
        required=True,
        ondelete='cascade',
        index=True,
        help='Service request to which this customer complaint belongs.',
    )
    sequence = fields.Integer(
        default=10,
        help='Display order of this complaint line.',
    )
    name = fields.Char(
        string='Complaint Description',
        required=True,
        help='Issue or symptom reported by the customer (e.g. Brake noise, Engine vibration).',
    )
    severity = fields.Selection(
        selection=[
            ('normal', 'Normal'),
            ('urgent', 'Urgent / Safety'),
        ],
        string='Priority',
        default='normal',
        required=True,
        help='Indicates whether the reported issue requires urgent safety attention.',
    )
    notes = fields.Char(
        string='Notes',
        help='Additional observations or customer context for this complaint.',
    )


class AutomobileServiceAppointment(models.Model):
    """Scheduled workshop service request or appointment for a customer vehicle."""

    _name = 'automobile.service.appointment'
    _description = 'Automobile Service Appointment'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'automobile.kanban.fold.mixin']
    _order = 'scheduled_start desc, id desc'

    # 2. Default methods
    def _default_advisor_id(self):
        return self.env.user

    # 3. Field declarations
    name = fields.Char(
        string='Appointment Reference',
        required=True,
        copy=False,
        default=lambda self: self.env._('New'),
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
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('submitted', 'Submitted to Manager'),
            ('confirmed', 'Confirmed'),
            ('arrived', 'Job Card Created'),
            ('no_show', 'No Show'),
            ('cancelled', 'Cancelled'),
        ],
        string='Status',
        default='draft',
        required=True,
        copy=False,
        tracking=True,
        group_expand='_expand_states',
        help='Workflow stage from Draft through Submitted to Manager and Confirmed to Job Card Created.',
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        required=True,
        tracking=True,
        help='Customer bringing the vehicle in for service.',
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
        string='Vehicle',
        required=True,
        domain="[('vehicle_role', 'in', ('customer_sold', 'customer_external', 'demo_test_drive', 'internal_fleet')), ('customer_id', '=?', partner_id)]",
        tracking=True,
        help='Physical fleet vehicle scheduled for service, filtered to the selected customer when specified.',
    )
    vin_sn = fields.Char(
        related='fleet_vehicle_id.vin_sn',
        string='VIN / Chassis No.',
        readonly=True,
    )
    license_plate = fields.Char(
        related='fleet_vehicle_id.license_plate',
        string='License Plate',
        readonly=True,
    )
    request_mode = fields.Selection(
        selection=[
            ('service', 'Service (Service Plan)'),
            ('repair', 'Repair (Complaints)'),
        ],
        string='Request Category',
        default='service',
        required=True,
        tracking=True,
        help='Choose Service to select a predefined Service Plan, or Repair to log customer complaint lines for estimation.',
    )
    service_type = fields.Selection(
        selection=[
            ('periodic', 'Periodic Maintenance'),
            ('running_repair', 'Running Repair'),
            ('warranty', 'Warranty Service'),
            ('free_service', 'Free Service'),
            ('body_accident', 'Body & Accident'),
        ],
        string='Service Type',
        default='periodic',
        required=True,
        tracking=True,
        help='Category of service requested; carried over to the resulting Service Job Card.',
    )
    service_plan_id = fields.Many2one(
        'automobile.service.plan',
        string='Service Plan',
        tracking=True,
        help='Configurable service package (e.g. Normal Service, Premium Service) selected when Request Category is Service.',
    )
    free_service_line_id = fields.Many2one(
        'automobile.vehicle.free.service',
        string='Free Service Milestone',
        copy=False,
        help='Vehicle free service schedule line fulfilled by this appointment.',
    )
    scheduled_start = fields.Datetime(
        string='Appointment Start',
        required=True,
        default=fields.Datetime.now,
        tracking=True,
        help='Planned drop-off date and time; automatically synced to the linked Calendar Event.',
    )
    scheduled_end = fields.Datetime(
        string='Appointment End',
        required=True,
        default=lambda self: fields.Datetime.add(fields.Datetime.now(), hours=1),
        tracking=True,
        help='Planned end time of the reception slot; must be later than Appointment Start.',
    )
    advisor_id = fields.Many2one(
        'res.users',
        string='Service Advisor',
        default=_default_advisor_id,
        required=True,
        tracking=True,
        help='Service advisor responsible for capturing the customer request.',
    )
    technician_id = fields.Many2one(
        'res.users',
        string='Assigned Technician',
        tracking=True,
        help='Technician assigned by the Service Manager when creating the Service Job Card.',
    )
    calendar_event_id = fields.Many2one(
        'calendar.event',
        string='Calendar Event',
        readonly=True,
        copy=False,
        help='Calendar appointment automatically created when confirming this booking.',
    )
    complaint_summary = fields.Text(
        string='Customer Complaints / Notes',
        tracking=True,
        help='Summary of customer requests or symptoms.',
    )
    complaint_line_ids = fields.One2many(
        'automobile.service.appointment.complaint',
        'appointment_id',
        string='Customer Complaint Lines',
        help='Structured list of customer complaints captured when Request Category is Repair.',
    )
    portal_access_token = fields.Char(
        string='Portal Access Token',
        copy=False,
    )
    job_card_id = fields.Many2one(
        'automobile.service.job.card',
        string='Service Job Card',
        readonly=True,
        copy=False,
        tracking=True,
        help='Service Job Card generated when the Service Manager creates the job card.',
    )
    is_service_manager = fields.Boolean(
        compute='_compute_is_service_manager',
        help='Technical flag indicating whether the current user belongs to Service Manager.',
    )

    # 5. Compute methods
    def _compute_is_service_manager(self):
        is_mgr = self.env.user.has_group('automobile_service.automobile_service_group_manager')
        for appointment in self:
            appointment.is_service_manager = is_mgr

    # 6. Selection methods
    @api.model
    def _expand_states(self, values, domain):
        return [key for key, _label in self._fields['state'].selection]

    # 7. Constraints & onchanges
    @api.constrains('scheduled_start', 'scheduled_end')
    def _check_schedule_window(self):
        for appointment in self:
            if appointment.scheduled_start and appointment.scheduled_end and appointment.scheduled_end <= appointment.scheduled_start:
                raise ValidationError(self.env._('Appointment End must be later than Appointment Start.'))

    @api.constrains('fleet_vehicle_id', 'company_id')
    def _check_external_vehicle_allowed(self):
        for appointment in self:
            vehicle = appointment.fleet_vehicle_id
            if (
                vehicle
                and vehicle.vehicle_role == 'customer_external'
                and not appointment.company_id.service_allow_external_vehicles
            ):
                raise ValidationError(self.env._(
                    'Servicing external vehicles is disabled in Dealership Settings for company %s.',
                    appointment.company_id.name,
                ))

    @api.constrains('partner_id', 'fleet_vehicle_id')
    def _check_vehicle_belongs_to_customer(self):
        for appointment in self:
            vehicle = appointment.fleet_vehicle_id
            if vehicle and vehicle.customer_id and appointment.partner_id and vehicle.customer_id != appointment.partner_id:
                raise ValidationError(self.env._(
                    'Selected vehicle %s belongs to %s, not %s.',
                    vehicle.display_name,
                    vehicle.customer_id.name,
                    appointment.partner_id.name,
                ))

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        FleetVehicle = self.env['fleet.vehicle']
        for appointment in self:
            if not appointment.partner_id:
                continue
            if appointment.fleet_vehicle_id and appointment.fleet_vehicle_id.customer_id and appointment.fleet_vehicle_id.customer_id != appointment.partner_id:
                appointment.fleet_vehicle_id = False
            if not appointment.fleet_vehicle_id:
                matches = FleetVehicle.search([
                    ('vehicle_role', 'in', ('customer_sold', 'customer_external', 'demo_test_drive', 'internal_fleet')),
                    ('customer_id', '=', appointment.partner_id.id),
                ], limit=2)
                if len(matches) == 1:
                    appointment.fleet_vehicle_id = matches

    @api.onchange('fleet_vehicle_id')
    def _onchange_fleet_vehicle_id(self):
        for appointment in self:
            if appointment.fleet_vehicle_id and appointment.fleet_vehicle_id.customer_id and not appointment.partner_id:
                appointment.partner_id = appointment.fleet_vehicle_id.customer_id

    @api.onchange('request_mode', 'service_plan_id', 'scheduled_start')
    def _onchange_plan_duration(self):
        for appointment in self:
            if appointment.request_mode == 'service' and appointment.scheduled_start and appointment.service_plan_id:
                hours = appointment.service_plan_id.estimated_duration
                if hours and hours > 0:
                    appointment.scheduled_end = appointment.scheduled_start + timedelta(hours=hours)
            elif appointment.request_mode == 'repair' and appointment.scheduled_start and not appointment.scheduled_end:
                appointment.scheduled_end = appointment.scheduled_start + timedelta(hours=1)

    @api.onchange('request_mode')
    def _onchange_request_mode(self):
        for appointment in self:
            if appointment.request_mode == 'repair':
                appointment.service_plan_id = False
                if appointment.service_type == 'periodic':
                    appointment.service_type = 'running_repair'
            else:
                if appointment.service_type == 'running_repair':
                    appointment.service_type = 'periodic'

    # 8. CRUD overrides
    @api.model_create_multi
    def create(self, vals_list):
        Sequence = self.env['ir.sequence']
        ServicePlan = self.env['automobile.service.plan']
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == self.env._('New'):
                vals['name'] = Sequence.next_by_code('automobile.service.appointment') or self.env._('New')
            if not vals.get('portal_access_token'):
                vals['portal_access_token'] = str(uuid.uuid4())
            if (
                vals.get('request_mode', 'service') == 'service'
                and vals.get('service_plan_id')
                and vals.get('scheduled_start')
                and not vals.get('scheduled_end')
            ):
                plan = ServicePlan.browse(vals['service_plan_id'])
                hours = plan.estimated_duration or 1.0
                start_dt = fields.Datetime.to_datetime(vals['scheduled_start'])
                vals['scheduled_end'] = start_dt + timedelta(hours=hours)
        appointments = super().create(vals_list)
        appointments.filtered(lambda a: a.state == 'submitted')._notify_manager_submitted()
        return appointments

    def write(self, vals):
        if (
            not self.env.context.get('automobile_service_skip_lock')
            and set(vals) - _APPOINTMENT_SYSTEM_FIELDS
            and not (
                self.env.user.has_group('automobile_service.automobile_service_group_manager')
                or self.env.user.has_group('base.group_system')
            )
        ):
            locked = self.filtered(lambda a: a.state != 'draft')
            if locked:
                raise AccessError(self.env._(
                    'Appointment %s is already %s and cannot be modified by a Service Advisor. Contact a Service Manager.',
                    ', '.join(locked.mapped('name')),
                    dict(self._fields['state'].selection).get(locked[0].state, locked[0].state),
                ))
        res = super().write(vals)
        if any(k in vals for k in ('scheduled_start', 'scheduled_end', 'advisor_id', 'partner_id', 'fleet_vehicle_id')):
            self.filtered('calendar_event_id')._sync_calendar_event()
        return res

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_or_cancelled_only(self):
        if any(rec.state not in ('draft', 'cancelled') for rec in self):
            raise UserError(self.env._('Only Draft or Cancelled service appointments can be deleted.'))

    # 9. Action methods
    def action_submit_to_manager(self):
        """Submit the customer service request to the Service Manager for review."""
        for appointment in self:
            if appointment.state != 'draft':
                continue
            appointment._validate_request_details()
            appointment._sync_calendar_event()
            appointment.with_context(automobile_service_skip_lock=True).write({'state': 'submitted'})
            appointment.message_post(body=self.env._('Service request submitted to Service Manager for review.'))
            appointment._notify_manager_submitted()
        return True

    def action_confirm(self):
        """Confirm submitted appointment, create/update calendar event, and notify customer."""
        for appointment in self:
            if appointment.state != 'submitted':
                continue
            appointment._validate_request_details()
            appointment._sync_calendar_event()
            appointment.with_context(automobile_service_skip_lock=True).write({'state': 'confirmed'})
            appointment._send_confirmation_email()
        return True

    def action_manager_create_job_card(self):
        """Service Manager reviews submitted/confirmed request, creates Job Card with Technician, and auto-creates Check-In."""
        self.ensure_one()
        if not self.env.user.has_group('automobile_service.automobile_service_group_manager'):
            raise AccessError(self.env._('Only a Service Manager can create the Service Job Card from a submitted request.'))
        if self.state not in ('submitted', 'confirmed'):
            raise UserError(self.env._('Submit the Service Appointment to the Service Manager before creating a Service Job Card.'))
        return self._create_job_card_and_checkin()

    def action_mark_arrived_and_create_job_card(self):
        """Mark customer arrived and open a new Service Job Card with Check-In Inspection."""
        self.ensure_one()
        if self.state not in ('draft', 'submitted', 'confirmed'):
            raise UserError(self.env._('Only open appointments can be received into the workshop.'))
        return self._create_job_card_and_checkin()

    def action_mark_no_show(self):
        """Mark confirmed appointment as No Show."""
        self.ensure_one()
        if self.state not in ('submitted', 'confirmed'):
            raise UserError(self.env._('Only Submitted or Confirmed appointments can be marked No Show.'))
        self.state = 'no_show'
        return True

    def action_cancel(self):
        """Cancel appointment if not yet arrived with a job card."""
        for appointment in self:
            if appointment.job_card_id and appointment.job_card_id.state != 'cancelled':
                raise UserError(self.env._('Cancel the linked Service Job Card before cancelling this appointment.'))
            appointment.state = 'cancelled'
        return True

    def action_view_job_card(self):
        """Open the Service Job Card created from this appointment."""
        self.ensure_one()
        return {
            'name': self.env._('Service Job Card'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.service.job.card',
            'res_id': self.job_card_id.id,
            'view_mode': 'form',
        }

    # 10. Other business methods
    def _validate_request_details(self):
        self.ensure_one()
        if self.request_mode == 'service' and not self.service_plan_id:
            raise UserError(self.env._('Please select a Service Plan before submitting a Service request.'))
        if self.request_mode == 'repair' and not (self.complaint_line_ids or self.complaint_summary):
            raise UserError(self.env._('Please enter at least one Customer Complaint before submitting a Repair request.'))

    def _create_job_card_and_checkin(self):
        self.ensure_one()
        if self.job_card_id:
            return self.action_view_job_card()
        self._validate_request_details()
        if not self.calendar_event_id:
            self._sync_calendar_event()
        job_card = self.env['automobile.service.job.card'].sudo().create(self._prepare_job_card_vals())
        self.write({
            'state': 'arrived',
            'job_card_id': job_card.id,
        })
        job_card.sudo().action_create_checkin_inspection()
        return self.action_view_job_card()

    def _prepare_job_card_vals(self):
        self.ensure_one()
        line_commands = []
        if self.request_mode == 'service' and self.service_plan_id:
            for pline in self.service_plan_id.line_ids.sorted(key=lambda l: (l.sequence, l.id)):
                line_commands.append(Command.create({
                    'sequence': pline.sequence,
                    'line_type': pline.line_type,
                    'product_id': pline.product_id.id if pline.product_id else False,
                    'name': pline.name,
                    'instructions': pline.instructions or '',
                    'product_uom_qty': pline.quantity or 1.0,
                    'uom_id': pline.product_id.uom_id.id if pline.product_id else False,
                    'price_unit': 0.0 if self.service_type == 'free_service' else (pline.unit_price or 0.0),
                    'charge_type': 'free_service' if self.service_type == 'free_service' else 'customer',
                    'planned_hours': pline.planned_hours,
                    'customer_approval_state': 'approved',
                }))
        else:
            for cline in self.complaint_line_ids.sorted(key=lambda l: (l.sequence, l.id)):
                desc = f'{cline.name} ({cline.notes})' if cline.notes else cline.name
                line_commands.append(Command.create({
                    'sequence': cline.sequence,
                    'line_type': 'complaint',
                    'name': desc,
                    'customer_approval_state': 'approved',
                }))
            if not line_commands and self.complaint_summary:
                line_commands.append(Command.create({
                    'line_type': 'complaint',
                    'name': self.complaint_summary,
                    'customer_approval_state': 'approved',
                }))

        vals = {
            'company_id': self.company_id.id,
            'appointment_id': self.id,
            'partner_id': self.partner_id.id,
            'fleet_vehicle_id': self.fleet_vehicle_id.id,
            'request_mode': self.request_mode,
            'service_type': self.service_type,
            'service_plan_id': self.service_plan_id.id if self.service_plan_id else False,
            'free_service_line_id': self.free_service_line_id.id if self.free_service_line_id else False,
            'advisor_id': self.advisor_id.id,
            'technician_id': self.technician_id.id if self.technician_id else False,
            'odometer_in': self.fleet_vehicle_id.odometer or 0.0,
        }
        if line_commands:
            vals['line_ids'] = line_commands
        return vals

    def _sync_calendar_event(self):
        CalendarEvent = self.env['calendar.event'].sudo()
        for appointment in self:
            partner_ids = []
            if appointment.partner_id:
                partner_ids.append(appointment.partner_id.id)
            if appointment.advisor_id and appointment.advisor_id.partner_id:
                partner_ids.append(appointment.advisor_id.partner_id.id)
            event_vals = {
                'name': self.env._('Service: %s (%s)', appointment.name, appointment.fleet_vehicle_id.display_name),
                'start': appointment.scheduled_start,
                'stop': appointment.scheduled_end,
                'user_id': appointment.advisor_id.id,
                'partner_ids': [Command.set(list(set(partner_ids)))],
                'description': appointment.complaint_summary or '',
            }
            if appointment.calendar_event_id:
                appointment.calendar_event_id.write(event_vals)
            else:
                appointment.calendar_event_id = CalendarEvent.create(event_vals)

    def _send_confirmation_email(self):
        self.ensure_one()
        template = self.env.ref('automobile_service.mail_template_service_appointment_confirm', raise_if_not_found=False)
        if template and self.partner_id.email:
            template.sudo().send_mail(self.id, force_send=False)

    def _notify_manager_submitted(self):
        """Send email and schedule To-Do activity for Service Manager(s) when an appointment is submitted."""
        template = self.env.ref(
            'automobile_service.mail_template_service_appointment_submitted_manager',
            raise_if_not_found=False,
        )
        manager_group = self.env.ref('automobile_service.automobile_service_group_manager', raise_if_not_found=False)
        for appointment in self:
            managers = manager_group.user_ids.filtered(
                lambda u: u.active and not u.share and appointment.company_id in u.company_ids
            ) if manager_group else self.env['res.users']
            for manager in managers:
                target_email = manager.email or manager.partner_id.email
                if template and target_email:
                    appointment.company_id._send_automobile_mail(
                        template,
                        appointment.id,
                        recipient_partner=manager.partner_id if manager.partner_id.email else None,
                        email_to=None if manager.partner_id.email else target_email,
                        sender_user=appointment.advisor_id or self.env.user,
                        force_send=False,
                    )
                appointment.sudo().activity_schedule(
                    act_type_xmlid='mail.mail_activity_data_todo',
                    date_deadline=fields.Date.context_today(appointment),
                    summary=self.env._('Review Submitted Service Appointment %s', appointment.name),
                    note=self.env._(
                        'Appointment %s for %s (%s) was submitted by %s. Assign a Technician and click Create Job Card & Check-In.',
                        appointment.name,
                        appointment.partner_id.display_name or '-',
                        appointment.fleet_vehicle_id.display_name or '-',
                        appointment.advisor_id.name or self.env.user.name,
                    ),
                    user_id=manager.id,
                )
