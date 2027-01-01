# -*- coding: utf-8 -*-

from odoo import fields, models
from odoo.exceptions import AccessError


class AutomobileServiceJobCardCreditRelease(models.TransientModel):
    """Transient manager authorization dialog to allow vehicle handover on credit."""

    _name = 'automobile.service.job.card.credit.release'
    _description = 'Authorize Service Handover on Credit'

    job_card_id = fields.Many2one(
        'service.card',
        string='Service Card',
        required=True,
        readonly=True,
        help='Service Job Card being authorized for vehicle handover before full invoice payment.',
    )
    reason = fields.Text(
        string='Credit Authorization Note',
        required=True,
        help='Credit approval reference or customer payment commitment logged in the approval history.',
    )

    def action_confirm(self):
        """Authorize credit release on the Service Job Card and log approval history."""
        self.ensure_one()
        if not self.env.user.has_group('automobile_sales.group_service_manager'):
            raise AccessError(self.env._('Only a Service Manager can authorize credit release.'))
        job = self.job_card_id
        job.write({
            'credit_release_approved': True,
            'credit_approved_by_id': self.env.user.id,
            'credit_release_reason': self.reason,
        })
        job.message_post(body=self.env._('Credit release authorized by %s: %s', self.env.user.name, self.reason))
        return {'type': 'ir.actions.act_window_close'}
