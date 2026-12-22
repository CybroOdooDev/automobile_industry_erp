# -*- coding: utf-8 -*-

from odoo import fields, models, _
from odoo.exceptions import UserError


class AutomobileSaleCancelWizard(models.TransientModel):
    """Sales Order Cancellation Reason Wizard model."""

    _name = 'automobile.sale.cancel.wizard'
    _description = 'Sales Order Cancellation Reason Wizard'

    sale_order_ids = fields.Many2many(
        'sale.order',
        string='Sales Orders',
        required=True,
        readonly=True,
        help='Related sales orders associated with this record.',
    )
    cancel_reason = fields.Text(
        string='Cancellation Reason',
        required=True,
        help='Explain why the order(s) are being cancelled.',
    )

    def action_confirm_cancel(self):
        """Execute workflow action: confirm cancel."""
        self.ensure_one()
        reason = (self.cancel_reason or '').strip()
        if not reason:
            raise UserError(_('Please provide a reason before cancelling the order.'))
        self.sale_order_ids.with_context(sale_cancel_reason=reason).action_cancel()
        return {'type': 'ir.actions.act_window_close'}
