# -*- coding: utf-8 -*-

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class AutomobileServiceAppointmentReschedule(models.TransientModel):
    """Wizard to reschedule a Service Appointment with a mandatory reason."""

    _name = 'automobile.service.appointment.reschedule'
    _description = 'Reschedule Service Appointment'

    appointment_id = fields.Many2one(
        'automobile.service.appointment',
        string='Service Appointment',
        required=True,
        readonly=True,
    )
    current_scheduled_start = fields.Datetime(
        related='appointment_id.scheduled_start',
        string='Current Start',
        readonly=True,
    )
    current_scheduled_end = fields.Datetime(
        related='appointment_id.scheduled_end',
        string='Current End',
        readonly=True,
    )
    new_scheduled_start = fields.Datetime(
        string='New Appointment Start',
        required=True,
    )
    new_scheduled_end = fields.Datetime(
        string='New Appointment End',
        compute='_compute_new_scheduled_end',
    )
    reason = fields.Text(
        string='Reason for Change',
        required=True,
        help='Explain why the appointment date or time is being changed; logged in the chatter.',
    )

    @api.depends('appointment_id', 'new_scheduled_start')
    def _compute_new_scheduled_end(self):
        for rec in self:
            if rec.appointment_id and rec.new_scheduled_start:
                rec.new_scheduled_end = rec.appointment_id._compute_end_datetime(rec.new_scheduled_start)
            else:
                rec.new_scheduled_end = False

    def action_confirm_reschedule(self):
        self.ensure_one()
        return self.appointment_id._apply_reschedule(
            self.new_scheduled_start,
            None,
            self.reason,
            source='backend',
        )
