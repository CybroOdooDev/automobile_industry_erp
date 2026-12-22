# -*- coding: utf-8 -*-

from odoo import models, _
from odoo.exceptions import UserError


class AccountMove(models.Model):
    """Automobile dealership extensions for account.move."""

    _inherit = 'account.move'

    def _check_automobile_full_payment_gate(self):
        """Block full payment of an automobile Sales Order while PDI, Insurance, or RTO are incomplete."""
        out_invoices = self.filtered(
            lambda m: m.id and m.move_type == 'out_invoice' and m.state == 'posted'
        )
        if not out_invoices:
            return
        candidate_orders = out_invoices.sudo().mapped('invoice_line_ids.sale_line_ids.order_id').filtered(
            lambda o: o.is_automobile_order and o.state == 'sale'
        )
        if not candidate_orders:
            return
        candidate_orders.invalidate_recordset(['is_customer_invoice_paid'])
        for order in candidate_orders:
            net_paid = order.sudo()._get_net_customer_paid_amount()
            if net_paid >= max(order.amount_total or 0.0, 0.0) - 0.01:
                blockers = order.sudo()._get_automobile_pre_payment_blockers()
                if blockers:
                    raise UserError(_(
                        'Sales Order %s cannot be fully paid until PDI, Insurance, and RTO are completed:\n- %s\n\nOnly partial Down Payment is permitted before these records are completed.',
                        order.name,
                        '\n- '.join(blockers),
                    ))
                if order.needs_order_change_approval:
                    raise UserError(_(
                        'Sales Order %s has pending Sales Manager / Customer revision approval and cannot be fully settled until approved.',
                        order.name,
                    ))

    def _compute_payment_state(self):
        """Compute payment state."""
        res = super()._compute_payment_state()
        if self.env.context.get('skip_automobile_payment_hook') or self.env.context.get('skip_automobile_rto_hook'):
            return res
        paid_customer_moves = self.filtered(
            lambda m: m.id
            and m.move_type == 'out_invoice'
            and m.state == 'posted'
            and m.payment_state in ('in_payment', 'paid')
        )
        if paid_customer_moves:
            paid_customer_moves.sudo().with_context(
                skip_automobile_payment_hook=True,
                skip_automobile_rto_hook=True,
            )._trigger_automobile_delivery_ready_after_payment()
        return res

    def _trigger_automobile_delivery_ready_after_payment(self):
        """Sync automobile delivery readiness once customer invoice payment is completed."""
        candidate_orders = self.mapped('invoice_line_ids.sale_line_ids.order_id')
        candidate_orders.invalidate_recordset(['is_customer_invoice_paid'])
        orders = candidate_orders.filtered(
            lambda o: o.is_automobile_order
            and o.state == 'sale'
            and o.is_customer_invoice_paid
            and not o.needs_order_change_approval
            and not o._get_automobile_pre_payment_blockers()
        )
        if orders:
            orders.sudo()._sync_automobile_delivery_readiness()

    def _trigger_automobile_rto_after_payment(self):
        """Backward-compatible alias for _trigger_automobile_delivery_ready_after_payment."""
        return self._trigger_automobile_delivery_ready_after_payment()


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    def reconcile(self):
        res = super().reconcile()
        if not self.env.context.get('skip_automobile_full_payment_gate'):
            self.mapped('move_id').sudo()._check_automobile_full_payment_gate()
        return res


class AccountPaymentRegister(models.TransientModel):
    _inherit = 'account.payment.register'

    def _create_payments(self):
        payments = super()._create_payments()
        if not self.env.context.get('skip_automobile_full_payment_gate'):
            self.line_ids.mapped('move_id').sudo()._check_automobile_full_payment_gate()
        return payments
