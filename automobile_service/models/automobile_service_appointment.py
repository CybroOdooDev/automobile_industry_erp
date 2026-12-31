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
    'calendar_event_id',
    'portal_access_token',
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
            ('booked', 'Schedule Appointment'),
            ('reached', 'Reached'),
            ('failed_to_reach', 'Failed to Reach'),
            ('cancelled', 'Cancelled'),
        ],
        string='Status',
        default='draft',
        required=True,
        copy=False,
        tracking=True,
        group_expand='_expand_states',
        help='Workflow stage from Draft through Schedule Appointment, Reached (Check-In) or Failed to Reach to Cancelled.',
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        required=False,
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
        help='Calendar appointment automatically created when booking this appointment.',
    )
    checkin_inspection_id = fields.Many2one(
        'automobile.service.inspection',
        string='Check-In Inspection',
        readonly=True,
        copy=False,
        tracking=True,
        help='Check-In Inspection created when the customer arrives (Reached).',
    )
    checkin_state = fields.Selection(
        related='checkin_inspection_id.state',
        string='Check-In Status',
        readonly=True,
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
        'service.card',
        string='Service Card',
        readonly=True,
        copy=False,
        tracking=True,
        help='Service Job Card generated when the Service Manager creates the job card.',
    )
    is_service_manager = fields.Boolean(
        compute='_compute_is_service_manager',
        help='Technical flag indicating whether the current user belongs to Service Manager.',
    )
    checkin_inspection_count = fields.Integer(
        string='Check-In / Re-Inspections',
        compute='_compute_checkin_inspection_count',
    )

    # 5. Compute methods
    def _compute_checkin_inspection_count(self):
        Inspection = self.env['automobile.service.inspection'].sudo()
        for appointment in self:
            if not appointment.ids:
                appointment.checkin_inspection_count = 0
                continue
            appointment.checkin_inspection_count = Inspection.search_count([
                ('appointment_id', 'in', appointment.ids),
                ('inspection_type', '=', 'check_in'),
            ])

    def _compute_is_service_manager(self):
        is_mgr = self.env.user.has_group('automobile_sales.group_service_manager')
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
        for appointment in appointments.filtered(lambda a: a.state == 'booked'):
            appointment._sync_calendar_event()
            appointment._send_confirmation_email()
        return appointments

    def write(self, vals):
        if not self.env.context.get('automobile_service_skip_lock') and set(vals) - _APPOINTMENT_SYSTEM_FIELDS:
            if any(k in vals for k in ('scheduled_start', 'scheduled_end')):
                locked_schedule = self.filtered(lambda a: a.state in ('booked', 'failed_to_reach', 'reached'))
                if locked_schedule:
                    raise UserError(self.env._(
                        'Please use the Reschedule / Change Date button to update the date or time of %s and provide a reason.',
                        ', '.join(locked_schedule.mapped('name')),
                    ))
            if not (
                self.env.user.has_group('automobile_sales.group_service_manager')
                or self.env.user.has_group('base.group_system')
            ):
                locked = self.filtered(lambda a: a.state in ('booked', 'reached', 'cancelled'))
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
    def _check_advisor_or_manager(self):
        if not (
            self.env.user.has_group('automobile_service.automobile_service_group_advisor')
            or self.env.user.has_group('automobile_sales.group_service_manager')
        ):
            raise AccessError(self.env._('Only a Service Advisor or Service Manager can perform this appointment action.'))

    def action_schedule_appointment(self):
        """Confirm a Draft appointment, sync calendar, and send confirmation email to the customer."""
        self.ensure_one()
        self._check_advisor_or_manager()
        if self.state != 'draft':
            raise UserError(self.env._('Only Draft appointments can be scheduled.'))
        self._validate_request_details()
        self._check_appointment_overlap()
        self.with_context(automobile_service_skip_lock=True).write({'state': 'booked'})
        self._sync_calendar_event()
        self._send_confirmation_email()
        self.message_post(body=self.env._('Appointment scheduled and confirmation email sent to customer.'))
        return True

    def action_open_reschedule_wizard(self):
        """Open wizard to change appointment date/time with a mandatory reason."""
        self.ensure_one()
        self._check_advisor_or_manager()
        if self.state not in ('booked', 'failed_to_reach'):
            raise UserError(self.env._('Only Scheduled or Failed to Reach appointments can be rescheduled.'))
        return {
            'name': self.env._('Change Appointment Date & Time'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.service.appointment.reschedule',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_appointment_id': self.id,
                'default_new_scheduled_start': self.scheduled_start,
                'default_new_scheduled_end': self.scheduled_end,
            },
        }

    def action_reached(self):
        """Mark customer as Reached, create Check-In Inspection linked to Appointment, and notify Quality Inspector."""
        self.ensure_one()
        self._check_advisor_or_manager()
        if self.state not in ('booked', 'failed_to_reach'):
            raise UserError(self.env._('Only Booked or Failed to Reach appointments can be marked Reached.'))
        self._validate_request_details()
        if self.checkin_inspection_id:
            return self.action_view_checkin_inspection()
        checkin = self.env['automobile.service.inspection'].create({
            'company_id': self.company_id.id,
            'appointment_id': self.id,
            'inspection_type': 'check_in',
            'odometer_reading': self.fleet_vehicle_id.odometer or 0.0,
        })
        self.with_context(automobile_service_skip_lock=True).write({
            'state': 'reached',
            'checkin_inspection_id': checkin.id,
        })
        return self.action_view_checkin_inspection()

    def action_failed_to_reach(self):
        """Mark appointment as Failed to Reach so the Service Advisor can reschedule."""
        self.ensure_one()
        self._check_advisor_or_manager()
        if self.state != 'booked':
            raise UserError(self.env._('Only Booked appointments can be marked Failed to Reach.'))
        self.with_context(automobile_service_skip_lock=True).write({'state': 'failed_to_reach'})
        self.message_post(body=self.env._('Customer failed to reach for the appointment. Reschedule when ready.'))
        return True

    def action_reschedule(self):
        """Re-book a Failed to Reach appointment after updating dates, sync calendar, and re-send confirmation."""
        self.ensure_one()
        self._check_advisor_or_manager()
        if self.state != 'failed_to_reach':
            raise UserError(self.env._('Only Failed to Reach appointments can be rescheduled.'))
        return self.action_open_reschedule_wizard()

    def _compute_end_datetime(self, start_dt):
        """Calculate appointment end datetime from service plan duration or service type."""
        self.ensure_one()
        if not start_dt:
            return False
        if self.request_mode == 'service' and self.service_plan_id and self.service_plan_id.estimated_duration > 0:
            return start_dt + timedelta(hours=self.service_plan_id.estimated_duration)
        if self.scheduled_start and self.scheduled_end and self.scheduled_end > self.scheduled_start:
            return start_dt + (self.scheduled_end - self.scheduled_start)
        default_hours = 2 if self.service_type in ('periodic', 'body_shop', 'warranty', 'free_service') else 1
        return start_dt + timedelta(hours=default_hours)

    def _apply_reschedule(self, new_start, new_end, reason, source='backend'):
        """Apply a date/time change with mandatory reason, log to chatter, sync calendar, and notify customer/advisor."""
        self.ensure_one()
        if self.state not in ('booked', 'failed_to_reach'):
            raise UserError(self.env._('Only Scheduled or Failed to Reach appointments can be rescheduled.'))
        reason_text = (reason or '').strip()
        if not reason_text:
            raise ValidationError(self.env._('Please provide a reason for changing the appointment date or time.'))
        if not new_start:
            raise ValidationError(self.env._('Please provide a valid Appointment Start date and time.'))
        if not new_end:
            new_end = self._compute_end_datetime(new_start)
        if not new_end or new_end <= new_start:
            raise ValidationError(self.env._('Appointment End must be later than Appointment Start.'))
        self._check_appointment_overlap(start_dt=new_start, end_dt=new_end)

        old_start = self.scheduled_start
        old_end = self.scheduled_end
        vals = {
            'scheduled_start': new_start,
            'scheduled_end': new_end,
        }
        if self.state == 'failed_to_reach':
            vals['state'] = 'booked'
        self.with_context(automobile_service_skip_lock=True).write(vals)
        self._sync_calendar_event()
        actor = self.env._('Customer (Portal)') if source == 'portal' else self.env.user.name
        self.sudo().message_post(body=self.env._(
            'Appointment rescheduled by %(actor)s.\n'
            'Previous: %(old_start)s to %(old_end)s\n'
            'New: %(new_start)s to %(new_end)s\n'
            'Reason: %(reason)s',
            actor=actor,
            old_start=old_start,
            old_end=old_end,
            new_start=new_start,
            new_end=new_end,
            reason=reason_text,
        ))
        self._send_confirmation_email()
        if source == 'portal':
            self._send_portal_reschedule_advisor_email(reason_text)
            if self.advisor_id:
                self.sudo().activity_schedule(
                    act_type_xmlid='mail.mail_activity_data_todo',
                    date_deadline=fields.Date.context_today(self),
                    summary=self.env._('Customer Rescheduled Appointment %s', self.name),
                    note=self.env._('Customer changed schedule to %s (%s).', new_start, reason_text),
                    user_id=self.advisor_id.id,
                )
        return True

    def _send_portal_reschedule_advisor_email(self, reason_text):
        """Notify the assigned Service Advisor (or Service Manager) when customer reschedules via portal."""
        template = self.env.ref(
            'automobile_service.mail_template_service_appointment_rescheduled_advisor',
            raise_if_not_found=False,
        )
        if not template:
            return
        for appointment in self:
            recipient = appointment.advisor_id.partner_id if appointment.advisor_id else False
            if not recipient:
                mgr_group = self.env.ref('automobile_sales.group_service_manager', raise_if_not_found=False)
                if mgr_group and mgr_group.user_ids:
                    recipient = mgr_group.user_ids[0].partner_id
            if recipient and recipient.email:
                template.sudo().with_context(reschedule_reason=reason_text).send_mail(
                    appointment.id,
                    force_send=False,
                    email_values={'email_to': recipient.email},
                )

    def action_manager_create_job_card(self):
        """Service Manager creates Job Card after Check-In is Received and a Technician is assigned."""
        self.ensure_one()
        if not self.env.user.has_group('automobile_sales.group_service_manager'):
            raise AccessError(self.env._('Only a Service Manager can create the Service Job Card.'))
        if self.job_card_id:
            return self.action_view_job_card()
        if self.state != 'reached':
            raise UserError(self.env._('Customer must be marked Reached before creating a Service Job Card.'))
        checkin = self.checkin_inspection_id
        if not checkin or checkin.state != 'received':
            raise UserError(self.env._('Check-In Inspection must be Marked as Received by the Quality Inspector before creating a Service Job Card.'))
        if not self.technician_id:
            raise UserError(self.env._('Please assign a Technician before creating a Service Job Card.'))
        return self._create_job_card_from_checkin()

    def action_cancel(self):
        """Cancel appointment if not yet arrived with an active check-in received or job card."""
        self._check_advisor_or_manager()
        for appointment in self:
            if appointment.job_card_id and appointment.job_card_id.state != 'cancelled':
                raise UserError(self.env._('Cancel the linked Service Job Card before cancelling this appointment.'))
            if appointment.checkin_inspection_id and appointment.checkin_inspection_id.state == 'received':
                raise UserError(self.env._('Cannot cancel an appointment whose Check-In Inspection is already Received.'))
            appointment.with_context(automobile_service_skip_lock=True).write({'state': 'cancelled'})
        return True

    def action_view_checkin_inspection(self):
        """Open the Check-In Inspection linked to this appointment."""
        self.ensure_one()
        return {
            'name': self.env._('Check-In Inspection'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.service.inspection',
            'res_id': self.checkin_inspection_id.id,
            'view_mode': 'form',
        }

    def action_view_checkin_reinspections(self):
        """Open all Check-In and Re-Inspection records for this appointment in list and form views."""
        self.ensure_one()
        return {
            'name': self.env._('Check-In & Re-Inspections'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.service.inspection',
            'view_mode': 'list,form',
            'domain': [
                ('appointment_id', 'in', self.ids),
                ('inspection_type', '=', 'check_in'),
            ],
        }

    def action_view_job_card(self):
        """Open the Service Job Card created from this appointment."""
        self.ensure_one()
        return {
            'name': self.env._('Service Card'),
            'type': 'ir.actions.act_window',
            'res_model': 'service.card',
            'res_id': self.job_card_id.id,
            'view_mode': 'form',
        }

    # 10. Other business methods
    def _check_appointment_overlap(self, start_dt=None, end_dt=None):
        """Prevent overlapping appointments for the same vehicle or beyond workshop concurrent car capacity."""
        self.ensure_one()
        start = start_dt or self.scheduled_start
        end = end_dt or self.scheduled_end
        if not start or not end:
            return
        overlapping = self.search([
            ('id', '!=', self.id),
            ('company_id', '=', self.company_id.id),
            ('state', 'in', ('booked', 'reached')),
            ('scheduled_start', '<', end),
            ('scheduled_end', '>', start),
        ])
        vehicle_overlap = overlapping.filtered(lambda a: a.fleet_vehicle_id == self.fleet_vehicle_id)
        if vehicle_overlap:
            raise ValidationError(self.env._(
                'Vehicle %(vehicle)s already has an overlapping scheduled appointment (%(existing)s) during this time slot.',
                vehicle=self.fleet_vehicle_id.display_name,
                existing=', '.join(vehicle_overlap.mapped('name')),
            ))
        max_cars = max(1, self.company_id.service_max_concurrent_cars or 1)
        if len(overlapping) >= max_cars:
            raise ValidationError(self.env._(
                'Workshop capacity reached: maximum %(max_cars)s concurrent car(s) allowed at a time (%(count)s overlapping appointment(s) already booked: %(existing)s).',
                max_cars=max_cars,
                count=len(overlapping),
                existing=', '.join(overlapping.mapped('name')),
            ))

    def _validate_request_details(self):
        self.ensure_one()
        if not self.partner_id:
            raise UserError(self.env._('Please select a Customer before scheduling or proceeding with the appointment.'))
        if self.request_mode == 'service' and not self.service_plan_id:
            raise UserError(self.env._('Please select a Service Plan before submitting a Service request.'))
        if self.request_mode == 'repair' and not (self.complaint_line_ids or self.complaint_summary):
            raise UserError(self.env._('Please enter at least one Customer Complaint before submitting a Repair request.'))

    def _create_job_card_from_checkin(self):
        self.ensure_one()
        if self.job_card_id:
            return self.action_view_job_card()
        self._validate_request_details()
        if not self.calendar_event_id:
            self._sync_calendar_event()
        job_card = self.env['service.card'].sudo().create(self._prepare_job_card_vals())
        if job_card.technician_id:
            job_card._notify_technician_assigned()
        self.checkin_inspection_id.with_context(automobile_service_skip_lock=True).sudo().write({
            'job_card_id': job_card.id,
        })
        self.with_context(automobile_service_skip_lock=True).write({
            'job_card_id': job_card.id,
        })
        return self.action_view_job_card()

    def _prepare_job_card_vals(self):
        self.ensure_one()
        line_commands = []
        if self.request_mode == 'service' and self.service_plan_id:
            plan = self.service_plan_id
            if plan.service_product_id:
                line_commands.append(Command.create({
                    'sequence': 5,
                    'line_type': 'labour',
                    'product_id': plan.service_product_id.id,
                    'name': plan.service_product_id.display_name or plan.name,
                    'instructions': self.env._('Service Plan Package: %s', plan.name),
                    'product_uom_qty': 1.0,
                    'uom_id': plan.service_product_id.uom_id.id,
                    'price_unit': 0.0 if self.service_type == 'free_service' else (plan.plan_price or 0.0),
                    'charge_type': 'free_service' if self.service_type == 'free_service' else 'customer',
                    'planned_hours': plan.estimated_duration or 0.0,
                    'customer_approval_state': 'approved',
                }))
        else:
            for cline in self.complaint_line_ids.sorted(key=lambda l: (l.sequence, l.id)):
                desc = f'{cline.name} ({cline.notes})' if cline.notes else cline.name
                line_commands.append(Command.create({
                    'sequence': cline.sequence,
                    'display_type': 'line_section',
                    'line_type': 'labour',
                    'name': desc,
                }))
            if not line_commands and self.complaint_summary:
                line_commands.append(Command.create({
                    'sequence': 10,
                    'display_type': 'line_section',
                    'line_type': 'labour',
                    'name': self.complaint_summary,
                }))

        checkin = self.checkin_inspection_id
        complaint_commands = [
            Command.create({
                'sequence': cline.sequence,
                'name': cline.name,
                'severity': cline.severity,
                'notes': cline.notes,
            })
            for cline in self.complaint_line_ids.sorted(key=lambda l: (l.sequence, l.id))
        ]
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
            'technician_id': self.technician_id.id,
            'odometer_in': checkin.odometer_reading if checkin and checkin.odometer_reading else (self.fleet_vehicle_id.odometer or 0.0),
            'fuel_level': checkin.fuel_level if checkin and checkin.fuel_level else 'half',
            'previous_fleet_state_id': checkin.previous_fleet_state_id.id if checkin and checkin.previous_fleet_state_id else False,
            'complaint_summary': self.complaint_summary,
            'state': 'assigned' if self.technician_id else 'draft',
            'received_date': fields.Datetime.now(),
        }
        if line_commands:
            vals['line_ids'] = line_commands
        if complaint_commands:
            vals['complaint_line_ids'] = complaint_commands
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
                appointment.with_context(automobile_service_skip_lock=True).write({
                    'calendar_event_id': CalendarEvent.create(event_vals).id,
                })

    def _get_portal_reschedule_url(self):
        self.ensure_one()
        if not self.portal_access_token:
            self.sudo().with_context(automobile_service_skip_lock=True).write({'portal_access_token': str(uuid.uuid4())})
        base_url = self.get_base_url()
        return f'{base_url}/automobile/service/appointment/{self.id}/{self.portal_access_token}/reschedule'

    def _send_confirmation_email(self):
        self.ensure_one()
        template = self.env.ref('automobile_service.mail_template_service_appointment_confirm', raise_if_not_found=False)
        if template and self.partner_id.email:
            template.sudo().send_mail(self.id, force_send=False)
