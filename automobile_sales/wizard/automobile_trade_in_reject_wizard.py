# -*- coding: utf-8 -*-

from odoo import fields, models, _
from odoo.exceptions import UserError


class AutomobileTradeInRejectWizard(models.TransientModel):
    _name = 'automobile.trade.in.reject.wizard'
    _description = 'Record Customer Trade-In Rejection Wizard'

    trade_in_id = fields.Many2one(
        'automobile.trade.in',
        string='Trade-In Evaluation',
        required=True,
        readonly=True,
        ondelete='cascade',
    )
    rejection_reason = fields.Text(
        string='Customer Rejection Reason',
        required=True,
        help='Explain why the customer rejected the Trade-In valuation offer.',
    )
    followup_action = fields.Selection(
        selection=[
            ('none', 'No Follow-Up'),
            ('re_examine', 'Re-Examine Same Vehicle'),
            ('extra_trade_in', 'Trade In Another Vehicle (Create New Trade-In & Schedule Call)'),
        ],
        string='Customer Follow-Up Request',
        default='none',
        required=True,
        help='Choose "Re-Examine Same Vehicle" to open a new inspection attempt for the same vehicle, or "Trade In Another Vehicle" to create a new Draft Trade-In linked to the Customer & Job Card and schedule a consultation call.',
    )
    preferred_call_datetime = fields.Datetime(
        string='Preferred Call Date & Time',
        help='Optional preferred date and time for the consultation call about the new trade-in vehicle.',
    )

    def action_confirm_reject(self):
        self.ensure_one()
        self.trade_in_id._check_customer_decision_recorder_permission()
        reason = (self.rejection_reason or '').strip()
        if not reason:
            raise UserError(_('Please enter a reason for recording the customer rejection.'))
        self.trade_in_id.action_customer_reject(
            reason=reason,
            followup_action=self.followup_action or 'none',
            preferred_call_datetime=self.preferred_call_datetime or None,
        )
        if self.followup_action in ('re_examine', 'extra_trade_in'):
            new_ti = self.trade_in_id.sudo().reexamination_ids.sorted('id', reverse=True)[:1]
            if new_ti and self.env['automobile.trade.in'].search_count([('id', '=', new_ti.id)]):
                return {
                    'name': _('New Trade-In Evaluation'),
                    'type': 'ir.actions.act_window',
                    'res_model': 'automobile.trade.in',
                    'res_id': new_ti.id,
                    'view_mode': 'form',
                    'target': 'current',
                }
        return {'type': 'ir.actions.act_window_close'}
