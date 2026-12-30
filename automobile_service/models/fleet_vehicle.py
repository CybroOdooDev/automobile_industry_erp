# -*- coding: utf-8 -*-

from datetime import timedelta
import uuid

from odoo import Command, api, fields, models
from odoo.exceptions import UserError, ValidationError


class AutomobileVehicleFreeService(models.Model):
    """Free service schedule line on an individual customer Fleet Vehicle."""

    _name = 'automobile.vehicle.free.service'
    _description = 'Vehicle Free Service Schedule Line'
    _order = 'sequence, id'

    # 3. Field declarations
    vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Vehicle',
        required=True,
        ondelete='cascade',
        index=True,
        help='Customer Fleet Vehicle entitled to this free service.',
    )
    company_id = fields.Many2one(
        'res.company',
        related='vehicle_id.company_id',
        store=True,
    )
    partner_id = fields.Many2one(
        'res.partner',
        related='vehicle_id.customer_id',
        string='Customer',
        readonly=True,
    )
    sequence = fields.Integer(
        default=10,
        help='Sequential milestone order for this free service.',
    )
    service_plan_id = fields.Many2one(
        'automobile.service.plan',
        string='Service Plan',
        required=True,
        help='Service Plan included in this free service milestone.',
    )
    planned_date = fields.Date(
        string='Planned Date',
        help='Due date computed from vehicle delivery date (for the first line) or previous Done Date + configured Service Days.',
    )
    done_date = fields.Date(
        string='Done Date',
        help='Actual completion date of this free service; triggers calculation of the next line Planned Date.',
    )
    is_done = fields.Boolean(
        string='Is Done',
        default=False,
        help='Checked when this free service has been completed and handed over.',
    )
    reminder_sent = fields.Boolean(
        string='Reminder Sent',
        default=False,
        copy=False,
        help='Indicates the pre-due customer reminder and self-scheduling email has been sent.',
    )
    portal_access_token = fields.Char(
        string='Portal Schedule Token',
        copy=False,
    )
    scheduled_date = fields.Date(
        string='Customer Scheduled Date',
        help='Preferred date chosen by the customer (must be on or after Planned Date) to auto-create a Service Appointment.',
    )
    appointment_id = fields.Many2one(
        'automobile.service.appointment',
        string='Service Appointment',
        readonly=True,
        copy=False,
        help='Service Appointment automatically created when the customer schedules this free service.',
    )
    job_card_id = fields.Many2one(
        'service.card',
        string='Service Job Card',
        readonly=True,
        copy=False,
        help='Service Job Card that fulfilled this free service milestone.',
    )

    # 7. Constraints
    @api.constrains('scheduled_date', 'planned_date')
    def _check_scheduled_date_not_before_planned(self):
        for line in self:
            if line.scheduled_date and line.planned_date and line.scheduled_date < line.planned_date:
                raise ValidationError(self.env._(
                    'Scheduled Date (%s) cannot be earlier than Planned Date (%s).',
                    line.scheduled_date,
                    line.planned_date,
                ))

    # 8. CRUD overrides
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('portal_access_token'):
                vals['portal_access_token'] = str(uuid.uuid4())
        return super().create(vals_list)

    def write(self, vals):
        res = super().write(vals)
        if not self.env.context.get('automobile_service_skip_free_roll'):
            if vals.get('is_done') or ('done_date' in vals and vals.get('done_date')):
                for line in self.filtered(lambda l: l.is_done):
                    line._roll_next_planned_date()
        return res

    # 9. Action methods
    def action_schedule_appointment(self, chosen_date=None):
        """Create a Service Appointment on or after Planned Date for this free service line."""
        self.ensure_one()
        if self.is_done:
            raise UserError(self.env._('This free service milestone is already marked Done.'))
        if self.appointment_id and self.appointment_id.state != 'cancelled':
            return self.action_view_appointment()
        target_date = fields.Date.to_date(chosen_date) if chosen_date else (self.scheduled_date or self.planned_date)
        if not target_date:
            raise UserError(self.env._('Select a Planned Date or Customer Scheduled Date before creating an appointment.'))
        if self.planned_date and target_date < self.planned_date:
            raise ValidationError(self.env._(
                'Chosen service date (%s) must be on or after Planned Date (%s).',
                target_date,
                self.planned_date,
            ))
        customer = self.vehicle_id.customer_id
        if not customer:
            raise UserError(self.env._('Set a Customer on Fleet Vehicle %s before scheduling an appointment.', self.vehicle_id.display_name))

        start_dt = fields.Datetime.to_datetime(f'{target_date} 09:00:00')
        end_dt = fields.Datetime.to_datetime(f'{target_date} 10:00:00')
        appointment = self.env['automobile.service.appointment'].sudo().create({
            'company_id': (self.company_id or self.env.company).id,
            'partner_id': customer.id,
            'fleet_vehicle_id': self.vehicle_id.id,
            'request_mode': 'service',
            'service_type': 'free_service',
            'service_plan_id': self.service_plan_id.id,
            'free_service_line_id': self.id,
            'scheduled_start': start_dt,
            'scheduled_end': end_dt,
            'complaint_summary': self.env._('Scheduled Free Service: %s', self.service_plan_id.name),
            'state': 'booked',
        })
        self.with_context(automobile_service_skip_free_roll=True).write({
            'scheduled_date': target_date,
            'appointment_id': appointment.id,
        })
        return appointment

    def action_view_appointment(self):
        """Open the Service Appointment linked to this free service line."""
        self.ensure_one()
        return {
            'name': self.env._('Free Service Appointment'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.service.appointment',
            'res_id': self.appointment_id.id,
            'view_mode': 'form',
        }

    # 10. Other business methods
    def _get_portal_schedule_url(self):
        self.ensure_one()
        if not self.portal_access_token:
            self.portal_access_token = str(uuid.uuid4())
        base_url = self.get_base_url()
        return f'{base_url}/automobile/service/free-schedule/{self.id}/{self.portal_access_token}'

    def _mark_free_service_done(self, done_date=None, job_card=False):
        self.ensure_one()
        actual_done = fields.Date.to_date(done_date) if done_date else fields.Date.context_today(self)
        vals = {
            'is_done': True,
            'done_date': actual_done,
        }
        if job_card:
            vals['job_card_id'] = job_card.id
        self.with_context(automobile_service_skip_free_roll=True).write(vals)
        self._roll_next_planned_date()

    def _roll_next_planned_date(self):
        self.ensure_one()
        actual_done = self.done_date or fields.Date.context_today(self)
        if not self.done_date:
            self.with_context(automobile_service_skip_free_roll=True).write({'done_date': actual_done})
        company = self.company_id or self.env.company
        interval = max(company.service_free_interval_days or 90, 1)
        next_line = self.vehicle_id.free_service_line_ids.filtered(
            lambda l: not l.is_done and l.id != self.id
        ).sorted(key=lambda l: (l.sequence, l.id))[:1]
        if next_line and not next_line.planned_date:
            next_line.with_context(automobile_service_skip_free_roll=True).write({
                'planned_date': actual_done + timedelta(days=interval),
            })

    @api.model
    def _cron_send_free_service_reminders(self):
        """Daily cron sending reminder emails N days before a free service Planned Date."""
        today = fields.Date.context_today(self)
        template = self.env.ref('automobile_service.mail_template_free_service_reminder', raise_if_not_found=False)
        if not template:
            return
        candidates = self.search([
            ('is_done', '=', False),
            ('planned_date', '!=', False),
            ('reminder_sent', '=', False),
            ('appointment_id', '=', False),
        ])
        for line in candidates:
            if not line.vehicle_id.customer_id or not line.vehicle_id.customer_id.email:
                continue
            company = line.company_id or self.env.company
            days_before = max(company.service_reminder_days_before or 0, 0)
            trigger_date = line.planned_date - timedelta(days=days_before)
            if today >= trigger_date:
                template.sudo().send_mail(line.id, force_send=True)
                line.with_context(automobile_service_skip_free_roll=True).write({'reminder_sent': True})
                line.vehicle_id.sudo().message_post(body=self.env._(
                    'Free service reminder email sent to %s for %s.',
                    line.vehicle_id.customer_id.name,
                    line.name or '-',
                ))


class FleetVehicle(models.Model):
    """Extend Fleet Vehicle with after-sales service history, free service schedule, and maintenance stage."""

    _inherit = 'fleet.vehicle'

    vehicle_role = fields.Selection(
        selection_add=[('customer_external', 'External Service Customer')],
        ondelete={'customer_external': 'set default'},
    )
    service_job_card_ids = fields.One2many(
        'service.card',
        'fleet_vehicle_id',
        string='Service Job Cards',
        help='After-sales workshop Service Job Cards recorded for this vehicle.',
    )
    service_job_card_count = fields.Integer(
        string='Service Visits',
        compute='_compute_service_job_card_count',
        help='Total number of workshop Service Job Cards recorded for this vehicle.',
    )
    free_service_line_ids = fields.One2many(
        'automobile.vehicle.free.service',
        'vehicle_id',
        string='Free Service Schedule',
        help='Free service entitlements copied from the Child Vehicle Model upon delivery; Planned Date rolls forward as each service completes.',
    )
    last_service_date = fields.Date(
        string='Last Service Date',
        tracking=True,
        help='Date of the most recent delivered workshop service.',
    )
    last_service_odometer = fields.Float(
        string='Last Service Odometer (km)',
        tracking=True,
        help='Odometer reading recorded when the last workshop service was handed over.',
    )
    next_service_date = fields.Date(
        string='Next Service Due Date',
        tracking=True,
        help='Suggested next periodic service due date calculated upon handover.',
    )
    next_service_odometer = fields.Float(
        string='Next Service Due (km)',
        tracking=True,
        help='Suggested next periodic service odometer target calculated upon handover.',
    )

    @api.depends('service_job_card_ids')
    def _compute_service_job_card_count(self):
        for vehicle in self:
            vehicle.service_job_card_count = len(vehicle.service_job_card_ids)

    @api.model_create_multi
    def create(self, vals_list):
        vehicles = super().create(vals_list)
        delivered_state = self.env.ref('automobile_sales.fleet_vehicle_state_delivered', raise_if_not_found=False)
        for vehicle in vehicles:
            if (
                vehicle.vehicle_role == 'customer_sold'
                and vehicle.model_id.free_service_line_ids
                and (not delivered_state or vehicle.state_id == delivered_state)
            ):
                vehicle._initialize_free_service_schedule(vehicle.acquisition_date)
        return vehicles

    def write(self, vals):
        res = super().write(vals)
        if 'state_id' in vals or 'vehicle_role' in vals or 'acquisition_date' in vals:
            delivered_state = self.env.ref('automobile_sales.fleet_vehicle_state_delivered', raise_if_not_found=False)
            for vehicle in self:
                if (
                    vehicle.vehicle_role == 'customer_sold'
                    and not vehicle.free_service_line_ids
                    and vehicle.model_id.free_service_line_ids
                    and (not delivered_state or vehicle.state_id == delivered_state)
                ):
                    vehicle._initialize_free_service_schedule(vehicle.acquisition_date)
        return res

    def action_view_service_job_cards(self):
        """Open Service Job Cards linked to this vehicle."""
        self.ensure_one()
        return {
            'name': self.env._('Service History'),
            'type': 'ir.actions.act_window',
            'res_model': 'service.card',
            'view_mode': 'list,kanban,form',
            'domain': [('fleet_vehicle_id', '=', self.id)],
            'context': {
                'default_fleet_vehicle_id': self.id,
                'default_partner_id': self.customer_id.id,
            },
        }

    def _initialize_free_service_schedule(self, delivery_date=None):
        """Populate free service lines from Child Model and set Planned Date on top line only."""
        for vehicle in self:
            if vehicle.free_service_line_ids or not vehicle.model_id.free_service_line_ids:
                continue
            base_date = fields.Date.to_date(delivery_date) if delivery_date else (
                vehicle.acquisition_date or fields.Date.context_today(vehicle)
            )
            company = vehicle.company_id or self.env.company
            interval = max(company.service_free_interval_days or 90, 1)
            model_lines = vehicle.model_id.free_service_line_ids.sorted(key=lambda l: (l.sequence, l.id))
            vals_list = []
            for idx, mline in enumerate(model_lines):
                vals_list.append(Command.create({
                    'sequence': mline.sequence,
                    'service_plan_id': mline.service_plan_id.id,
                    'planned_date': (base_date + timedelta(days=interval)) if idx == 0 else False,
                }))
            vehicle.sudo().with_context(skip_fleet_product_sync=True).write({
                'free_service_line_ids': vals_list,
            })

    @api.model
    def _get_role_state_xmlids(self, role):
        """Include Under Maintenance stage across serviceable vehicle roles."""
        under_maint = 'automobile_service.fleet_vehicle_state_under_maintenance'
        if role == 'customer_external':
            return (
                'fleet.fleet_vehicle_state_registered',
                (
                    'fleet.fleet_vehicle_state_registered',
                    under_maint,
                    'automobile_sales.fleet_vehicle_state_delivered',
                ),
            )
        default_xmlid, allowed = super()._get_role_state_xmlids(role)
        if role in ('customer_sold', 'demo_test_drive', 'internal_fleet') and under_maint not in allowed:
            allowed = tuple(list(allowed) + [under_maint])
        return default_xmlid, allowed
