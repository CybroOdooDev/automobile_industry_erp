# -*- coding: utf-8 -*-

from odoo import api, fields, models


class AutomobileServiceInspectionFail(models.TransientModel):
    """Transient confirmation dialog for Final Service QC failure or override."""

    _name = 'automobile.service.inspection.fail'
    _description = 'Service Quality Check Failure Disposition'

    inspection_id = fields.Many2one(
        'automobile.service.inspection',
        string='Inspection',
        required=True,
        readonly=True,
        help='Submitted Final Service Quality Check inspection being failed or overridden.',
    )
    disposition = fields.Selection(
        selection=[
            ('rework', 'Send Back to Workshop for Rework'),
            ('override', 'Manager Override Pass'),
        ],
        string='Disposition',
        default='rework',
        required=True,
        help='Send Back for Rework returns the Job Card to In Progress; Manager Override Pass clears QC for delivery.',
    )
    reason = fields.Text(
        string='Reason',
        required=True,
        help='Audit explanation of the defects found or justification for overriding failed checks.',
    )
    can_override = fields.Boolean(compute='_compute_can_override')

    @api.depends('inspection_id')
    def _compute_can_override(self):
        can_override = (
            self.env.user.has_group('automobile_sales.group_quality_inspector')
            or self.env.user.has_group('automobile_service.automobile_service_group_manager')
        )
        for rec in self:
            rec.can_override = can_override

    def action_confirm(self):
        """Apply rework or manager override disposition on the Final QC inspection."""
        self.ensure_one()
        self.inspection_id._apply_qc_failure(self.disposition, self.reason)
        return {'type': 'ir.actions.act_window_close'}
