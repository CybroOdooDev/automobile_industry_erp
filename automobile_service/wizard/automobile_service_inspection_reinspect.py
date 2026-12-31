# -*- coding: utf-8 -*-

from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError


class AutomobileServiceInspectionReinspect(models.TransientModel):
    """Wizard for Quality Inspector to create a Check-In Re-Inspection and notify the Quality Employee."""

    _name = 'automobile.service.inspection.reinspect'
    _description = 'Create Check-In Re-Inspection'

    inspection_id = fields.Many2one(
        'automobile.service.inspection',
        string='Submitted Inspection',
        required=True,
        readonly=True,
    )
    allowed_quality_user_ids = fields.Many2many(
        'res.users',
        compute='_compute_allowed_quality_user_ids',
    )
    quality_user_id = fields.Many2one(
        'res.users',
        string='Assign Quality Employee',
        required=True,
        help='Assign the same or another Quality Team employee to perform the re-inspection.',
    )
    reason = fields.Text(
        string='Re-Inspection Reason / Notes',
        required=True,
        help='Describe what needs to be re-checked or corrected during the re-inspection.',
    )

    @api.depends('inspection_id')
    def _compute_allowed_quality_user_ids(self):
        group = self.env.ref('automobile_sales.group_quality_team', raise_if_not_found=False)
        users = group.sudo().user_ids.filtered(lambda u: u.active and not u.share) if group else self.env['res.users']
        for rec in self:
            rec.allowed_quality_user_ids = users

    def action_confirm_reinspect(self):
        self.ensure_one()
        insp = self.inspection_id
        if not insp._is_quality_or_service_manager():
            raise AccessError(self.env._('Only a Quality Inspector or Service Manager can create a Re-Inspection.'))
        if insp.state not in ('submitted', 'customer_verified', 'issue_raised'):
            raise UserError(self.env._('Only Submitted, Verified, or Raise Issue inspections can be re-inspected.'))

        insp.with_context(automobile_service_skip_lock=True).write({
            'state': 'cancelled',
            'inspector_id': self.env.user.id,
            'failure_disposition': 'rework',
            'failure_reason': self.reason,
            'inspection_date': fields.Datetime.now(),
        })
        insp.sudo().message_post(body=self.env._(
            'Re-Inspection requested by %s and assigned to %s.\nReason: %s',
            self.env.user.name,
            self.quality_user_id.name,
            self.reason,
        ))

        new_vals = {
            'company_id': insp.company_id.id,
            'appointment_id': insp.appointment_id.id,
            'job_card_id': insp.job_card_id.id,
            'inspection_type': insp.inspection_type,
            'previous_inspection_id': insp.id,
            'attempt_number': (insp.attempt_number or 1) + 1,
            'quality_user_id': self.quality_user_id.id,
            'inspector_id': self.env.user.id,
            'state': 'assigned',
            'odometer_reading': insp.odometer_reading,
            'fuel_level': insp.fuel_level,
            'valuables_notes': insp.valuables_notes,
            'damage_diagram_notes': insp.damage_diagram_notes,
        }
        if insp.line_ids:
            new_vals['line_ids'] = [
                Command.create({
                    'sequence': line.sequence,
                    'name': line.name,
                    'state': 'pending',
                })
                for line in insp.line_ids.sorted(key=lambda l: (l.sequence, l.id))
            ]
        new_insp = self.env['automobile.service.inspection'].sudo().create(new_vals)
        if insp.inspection_type == 'check_in' and insp.appointment_id:
            insp.appointment_id.sudo().with_context(automobile_service_skip_lock=True).write({
                'checkin_inspection_id': new_insp.id,
            })
        new_insp._notify_employee_checkin_assigned()
        return {
            'name': self.env._('Check-In Re-Inspection'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.service.inspection',
            'res_id': new_insp.id,
            'view_mode': 'form',
        }
