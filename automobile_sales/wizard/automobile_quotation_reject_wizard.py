# -*- coding: utf-8 -*-

from odoo import fields, models, _
from odoo.exceptions import AccessError, UserError


class AutomobileQuotationRejectWizard(models.TransientModel):
    """Sales Manager Quotation Rejection Wizard model."""

    _name = 'automobile.quotation.reject.wizard'
    _description = 'Quotation / Order Rejection Wizard'

    sale_order_id = fields.Many2one(
        'sale.order',
        string='Quotation / Sales Order',
        required=True,
        readonly=True,
        ondelete='cascade',
    )
    rejection_type = fields.Selection(
        selection=[
            ('manager', 'Sales Manager Rejection'),
            ('customer', 'Customer Rejection'),
        ],
        string='Rejection Type',
        default='manager',
        required=True,
        readonly=True,
        help='Indicates whether this rejection is recorded by the Sales Manager during approval or on behalf of the Customer after sending the quotation.',
    )
    rejection_reason = fields.Text(
        string='Rejection Reason',
        required=True,
        help='Explain why this quotation/order is rejected so the salesperson can follow up and rework it.',
    )
    preferred_call_datetime = fields.Datetime(
        string='Preferred Follow-Up Call Date & Time',
        help='Optional date/time for scheduling the follow-up call with the customer.',
    )

    def action_confirm_reject(self):
        """Execute workflow action: confirm reject."""
        self.ensure_one()
        reason = (self.rejection_reason or '').strip()
        if not reason:
            raise UserError(_('Please enter a rejection reason before rejecting the order.'))
        if self.rejection_type == 'customer':
            self.sale_order_id._check_customer_decision_recorder_permission()
            self.sale_order_id.action_customer_reject_quotation(
                reason=reason,
                preferred_call_datetime=self.preferred_call_datetime,
            )
        else:
            if not (
                self.env.su
                or self.env.user.has_group('automobile_sales.group_automobile_sales_manager')
            ):
                raise AccessError(_('Only a Sales Manager can reject a quotation approval request.'))
            self.sale_order_id._finalize_manager_reject(reason)
        return {'type': 'ir.actions.act_window_close'}
