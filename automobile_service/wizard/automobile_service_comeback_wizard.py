# -*- coding: utf-8 -*-

from odoo import Command, fields, models
from odoo.exceptions import UserError


class AutomobileServiceComebackWizard(models.TransientModel):
    """Wizard to log a post-service Comeback / Repeat Repair from a completed Service Card."""

    _name = 'automobile.service.comeback.wizard'
    _description = 'Report Comeback / Repeat Repair'

    origin_job_card_id = fields.Many2one(
        'service.card',
        string='Original Service Card',
        required=True,
        readonly=True,
    )
    technician_id = fields.Many2one(
        'res.users',
        string='Assigned Service Employee',
        help='Defaults to the original service employee; reassignable by Service Manager.',
    )
    is_goodwill_warranty = fields.Boolean(
        string='Warranty / Goodwill Coverage ($0 Customer Charge)',
        default=True,
    )
    reason = fields.Text(
        string='Comeback / Quality Issue Description',
        required=True,
    )

    def action_create_repeat_repair(self):
        self.ensure_one()
        orig = self.origin_job_card_id
        if orig.state != 'complete':
            raise UserError(self.env._('Comebacks can only be created from a Completed Service Card.'))
        repeat_card = self.env['service.card'].sudo().create({
            'company_id': orig.company_id.id,
            'partner_id': orig.partner_id.id,
            'fleet_vehicle_id': orig.fleet_vehicle_id.id,
            'request_mode': 'repair',
            'service_type': 'warranty' if self.is_goodwill_warranty else 'running_repair',
            'advisor_id': orig.advisor_id.id,
            'technician_id': self.technician_id.id if self.technician_id else orig.technician_id.id,
            'odometer_in': orig.fleet_vehicle_id.odometer or orig.odometer_out or orig.odometer_in,
            'fuel_level': orig.fuel_level,
            'is_repeat_repair': True,
            'origin_job_card_id': orig.id,
            'comeback_reason': self.reason,
            'state': 'assigned' if (self.technician_id or orig.technician_id) else 'draft',
            'notes': self.env._('Comeback / Repeat Repair from %s: %s', orig.name, self.reason),
            'line_ids': [
                Command.create({
                    'sequence': 10,
                    'display_type': 'line_section',
                    'line_type': 'labour',
                    'name': self.env._('Comeback Issue: %s', self.reason),
                }),
            ],
        })
        orig.message_post(body=self.env._(
            'Comeback / Repeat Repair Service Card %s created: %s',
            repeat_card.name,
            self.reason,
        ))
        return {
            'name': self.env._('Repeat Repair Service Card'),
            'type': 'ir.actions.act_window',
            'res_model': 'service.card',
            'res_id': repeat_card.id,
            'view_mode': 'form',
        }
