# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError


class AutomobilePdiOverrideWizard(models.TransientModel):
    """Quality Inspector Override Wizard for Failed PDI Checks model."""

    _name = 'automobile.pdi.override.wizard'
    _description = 'Quality Inspector Override Wizard for Failed PDI Checks'

    pdi_id = fields.Many2one(
        'automobile.pdi',
        string='PDI Record',
        required=True,
        readonly=True,
        ondelete='cascade',
        help='PDI Record linked to this record.',
    )
    failed_line_summary = fields.Text(
        string='Failed Checklist Items',
        compute='_compute_failed_line_summary',
        help='Failed Checklist Items for this record.',
    )
    override_reason = fields.Text(
        string='Reason for Override & Approval',
        required=True,
        help='Explain why this PDI checklist is approved despite having failed check item(s).',
    )

    @api.depends('pdi_id', 'pdi_id.line_ids.status', 'pdi_id.line_ids.remarks')
    def _compute_failed_line_summary(self):
        """Compute failed line summary."""
        for wiz in self:
            if not wiz.pdi_id:
                wiz.failed_line_summary = ''
                continue
            failed = wiz.pdi_id.line_ids.filtered(lambda l: l.status == 'failed')
            wiz.failed_line_summary = '\n'.join(
                f'- {line.name}' + (f' (Remarks: {line.remarks})' if line.remarks else '')
                for line in failed
            )

    def action_confirm_override(self):
        """Execute workflow action: confirm override."""
        self.ensure_one()
        if not self.env.user.has_group('automobile_sales.group_quality_inspector'):
            raise AccessError(_('Only a Quality Inspector can override failed PDI checks and approve the inspection.'))
        reason = (self.override_reason or '').strip()
        if not reason:
            raise UserError(_('Please provide a reason before overriding failed PDI checks.'))
        if self.pdi_id.state not in ('in_progress', 'submitted'):
            raise UserError(_('Only In Progress or Submitted PDI inspections can be overridden and passed.'))
        self.pdi_id._finalize_pass_pdi(override_reason=reason)
        return {'type': 'ir.actions.act_window_close'}
