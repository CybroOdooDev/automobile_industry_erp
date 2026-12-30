# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import UserError


class SaleAdvancePaymentInv(models.TransientModel):
    """Automobile dealership extensions for sale.advance.payment.inv."""

    _inherit = 'sale.advance.payment.inv'

    automobile_clearance_pending = fields.Boolean(
        string='Automobile Operational Clearance Pending',
        compute='_compute_automobile_clearance_pending',
        help='True when PDI, Insurance, RTO, or HSRP clearance is still pending; restricts invoicing to advance/down-payment methods until operational clearance is complete.',
    )

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        if 'advance_payment_method' in fields_list and vals.get('advance_payment_method', 'delivered') == 'delivered':
            order_ids = self.env.context.get('active_ids') or []
            if order_ids:
                orders = self.env['sale.order'].browse(order_ids).filtered('is_automobile_order')
                if any(o._get_automobile_pre_payment_blockers() for o in orders):
                    vals['advance_payment_method'] = 'percentage'
        return vals

    @api.depends(
        'sale_order_ids',
        'sale_order_ids.is_automobile_order',
        'sale_order_ids.insurance_policy_id',
        'sale_order_ids.insurance_policy_id.state',
    )
    def _compute_automobile_clearance_pending(self):
        for wiz in self:
            auto_orders = wiz.sale_order_ids.filtered('is_automobile_order')
            wiz.automobile_clearance_pending = any(
                o._get_automobile_pre_payment_blockers() for o in auto_orders
            )

    def _check_automobile_invoice_rules(self):
        self.ensure_one()
        auto_orders = self.sale_order_ids.filtered('is_automobile_order')
        if not auto_orders:
            return
        auto_orders._check_automobile_approval_before_invoice()
        if self.advance_payment_method == 'delivered':
            auto_orders._check_automobile_completion_before_final_invoice()
            return
        for order in auto_orders:
            blockers = order._get_automobile_pre_payment_blockers()
            if not blockers:
                continue
            if self.advance_payment_method == 'percentage':
                prospective = (order.amount_total or 0.0) * ((self.amount or 0.0) / 100.0)
            else:
                prospective = self.fixed_amount or 0.0
            order_sudo = order.sudo()
            active_out = order_sudo.invoice_ids.filtered(
                lambda m: m.move_type == 'out_invoice' and m.state != 'cancel'
            )
            active_ref = order_sudo.invoice_ids.filtered(
                lambda m: m.move_type == 'out_refund' and m.state != 'cancel'
            )
            already_invoiced = sum(active_out.mapped('amount_total')) - sum(active_ref.mapped('amount_total'))
            if already_invoiced + prospective >= max(order.amount_total or 0.0, 0.0) - 0.01:
                raise UserError(_(
                    'Sales Order %s cannot be 100%% invoiced via down payment until the Vehicle Insurance Policy is issued:\n- %s\n\nPlease invoice only a partial Down Payment amount until Insurance is issued.',
                    order.name,
                    '\n- '.join(blockers),
                ))

    def create_invoices(self):
        """Handle create invoices."""
        self._check_automobile_invoice_rules()
        return super().create_invoices()
