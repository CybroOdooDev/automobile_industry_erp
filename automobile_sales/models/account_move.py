# -*- coding: utf-8 -*-

from odoo import models


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _compute_payment_state(self):
        res = super()._compute_payment_state()
        if self.env.context.get('skip_automobile_insurance_hook'):
            return res
        paid_customer_moves = self.filtered(
            lambda m: m.id
            and m.move_type == 'out_invoice'
            and m.state == 'posted'
            and m.payment_state in ('in_payment', 'paid')
        )
        if paid_customer_moves:
            paid_customer_moves.sudo().with_context(
                skip_automobile_insurance_hook=True,
            )._trigger_automobile_insurance_after_payment()
        return res

    def _trigger_automobile_insurance_after_payment(self):
        orders = self.mapped('invoice_line_ids.sale_line_ids.order_id').filtered(
            lambda o: o.is_automobile_order
            and o.state == 'sale'
            and o.pdi_id
            and o.pdi_id.state == 'passed'
            and o.is_customer_invoice_paid
            and o.insurance_line_id
            and not o.insurance_policy_ids.filtered(lambda p: p.state != 'cancelled')
        )
        if orders:
            orders.sudo()._ensure_insurance_policy_request()
