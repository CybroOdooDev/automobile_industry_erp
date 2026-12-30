# -*- coding: utf-8 -*-

from odoo import fields, models, _
from odoo.exceptions import ValidationError


class AutomobileInsuranceRejectWizard(models.TransientModel):
    _name = 'automobile.insurance.reject.wizard'
    _description = 'Record Insurance Agent Rejection Wizard'

    policy_id = fields.Many2one(
        'automobile.insurance.policy',
        string='Insurance Policy',
        required=True,
        readonly=True,
        ondelete='cascade',
        help='Insurance Policy request being marked as rejected by the insurer/agent.',
    )
    rejection_reason = fields.Text(
        string='Agent Rejection Reason',
        required=True,
        help='Explain why the insurance agent rejected this insurance request.',
    )

    def action_confirm_reject(self):
        self.ensure_one()
        self.policy_id._check_agent_decision_recorder_permission()
        reason = (self.rejection_reason or '').strip()
        if not reason:
            raise ValidationError(_('Please enter a rejection reason before rejecting this insurance request.'))
        self.policy_id.action_agent_reject(reason=reason)
        return {'type': 'ir.actions.act_window_close'}
