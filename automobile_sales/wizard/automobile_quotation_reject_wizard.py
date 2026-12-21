# -*- coding: utf-8 -*-

from odoo import fields, models, _
from odoo.exceptions import AccessError, UserError


class AutomobileQuotationRejectWizard(models.TransientModel):
    """Sales Manager Quotation Rejection Wizard model."""

    _name = 'automobile.quotation.reject.wizard'
    _description = 'Sales Manager Quotation Rejection Wizard'

    sale_order_id = fields.Many2one(
        'sale.order',
        string='Quotation',
        required=True,
        readonly=True,
        ondelete='cascade',
        help='Quotation linked to this record.',
    )
    rejection_reason = fields.Text(
        string='Rejection Reason',
        required=True,
        help='Explain why this quotation is rejected so the salesperson can rework and resubmit it.',
    )

    def action_confirm_reject(self):
        """Execute workflow action: confirm reject."""
        self.ensure_one()
        if not (
            self.env.su
            or self.env.user.has_group('automobile_sales.group_automobile_sales_manager')
        ):
            raise AccessError(_('Only a Sales Manager can reject a quotation approval request.'))
        reason = (self.rejection_reason or '').strip()
        if not reason:
            raise UserError(_('Please enter a rejection reason before rejecting the quotation.'))
        self.sale_order_id._finalize_manager_reject(reason)
        return {'type': 'ir.actions.act_window_close'}
