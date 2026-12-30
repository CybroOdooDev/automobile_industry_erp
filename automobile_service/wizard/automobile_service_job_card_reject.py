# -*- coding: utf-8 -*-

from odoo import fields, models


class AutomobileServiceJobCardReject(models.TransientModel):
    """Transient dialog to capture internal or customer rejection reason on a Service Job Card."""

    _name = 'automobile.service.job.card.reject'
    _description = 'Reject Service Estimate'

    job_card_id = fields.Many2one(
        'automobile.service.job.card',
        string='Service Job Card',
        required=True,
        readonly=True,
        help='Service Job Card whose estimate is being rejected.',
    )
    rejection_scope = fields.Selection(
        selection=[
            ('internal', 'Internal Manager Rejection'),
            ('customer', 'Customer Estimate Rejection'),
        ],
        string='Rejection Type',
        default='internal',
        required=True,
        help='Internal Rejection returns the estimate to Received for revision; Customer Rejection logs customer decline.',
    )
    reason = fields.Text(
        string='Rejection Reason',
        required=True,
        help='Reason recorded in the Service Job Card approval history and chatter.',
    )

    def action_confirm(self):
        """Record rejection reason on the Service Job Card and approval history."""
        self.ensure_one()
        if self.rejection_scope == 'internal':
            self.job_card_id._apply_internal_rejection(self.reason)
        else:
            work_lines = self.job_card_id.line_ids.filtered(lambda l: l.line_type in ('labour', 'part'))
            decisions = {line.id: 'rejected' for line in work_lines}
            self.job_card_id._apply_customer_decisions(decisions, source='backend', note=self.reason)
        return {'type': 'ir.actions.act_window_close'}
