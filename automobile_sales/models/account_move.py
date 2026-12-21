# -*- coding: utf-8 -*-

from odoo import models


class AccountMove(models.Model):
    """Automobile dealership extensions for account.move."""

    _inherit = 'account.move'

    def _compute_payment_state(self):
        """Compute payment state."""
        res = super()._compute_payment_state()
        if self.env.context.get('skip_automobile_rto_hook'):
            return res
        paid_customer_moves = self.filtered(
            lambda m: m.id
            and m.move_type == 'out_invoice'
            and m.state == 'posted'
            and m.payment_state in ('in_payment', 'paid')
        )
        if paid_customer_moves:
            paid_customer_moves.sudo().with_context(
                skip_automobile_rto_hook=True,
            )._trigger_automobile_rto_after_payment()
        return res

    def _trigger_automobile_rto_after_payment(self):
        """Internal helper to trigger automobile rto after payment."""
        candidate_orders = self.mapped('invoice_line_ids.sale_line_ids.order_id')
        candidate_orders.invalidate_recordset(['is_customer_invoice_paid'])
        orders = candidate_orders.filtered(
            lambda o: o.is_automobile_order
            and o.state == 'sale'
            and o.pdi_id
            and o.pdi_id.state == 'passed'
            and o.insurance_policy_id
            and o.insurance_policy_id.state == 'issued'
            and o.is_customer_invoice_paid
            and (not o.rto_id or o.rto_id.state == 'cancelled')
        )
        if orders:
            orders.sudo()._ensure_rto_record_after_payment()
