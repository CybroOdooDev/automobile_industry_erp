# -*- coding: utf-8 -*-

from odoo import http, _
from odoo.http import request
from odoo.tools import consteq


class AutomobileQuotationController(http.Controller):

    """Automobilequotationcontroller component."""

    def _resolve_order(self, order_id, token):
        """Internal helper to resolve order."""
        order = request.env['sale.order'].sudo().browse(order_id)
        if not order.exists() or not token or not order.quotation_decision_token:
            return None
        if not consteq(order.quotation_decision_token, token):
            return None
        return order

    @http.route([
        '/automobile/quotation/<int:order_id>/accept',
        '/automobile/quotation/<int:order_id>/accept/<string:token>',
    ], type='http', auth='public', website=False)
    def quotation_accept(self, order_id, token=None, **kwargs):
        """Handle quotation accept."""
        order = self._resolve_order(order_id, token)
        if not order:
            return request.render('automobile_sales.quotation_portal_response', {
                'valid': False,
                'accepted': False,
                'order': None,
                'title': _('Invalid or Expired Link'),
                'message': _('We could not verify this quotation link. Please contact the dealership.'),
            })
        if order._is_quotation_expired():
            order._handle_expired_customer_approval_attempt()
            salesperson = order._get_automobile_salesperson()
            sp_name = salesperson.name if salesperson else _('your salesperson')
            sp_contact = ' / '.join(
                part for part in (
                    salesperson.phone if salesperson else False,
                    salesperson.email if salesperson else False,
                ) if part
            )
            sp_label = f'{sp_name} ({sp_contact})' if sp_contact else sp_name
            exp_str = str(order.validity_date) if order.validity_date else ''
            return request.render('automobile_sales.quotation_portal_response', {
                'valid': True,
                'accepted': False,
                'expired': True,
                'salesperson': salesperson,
                'order': order,
                'title': _('Quotation Expired'),
                'message': _(
                    'Quotation %s expired%s and can no longer be approved or confirmed. '
                    'Please contact your salesperson %s to create a new quotation.',
                    order.name,
                    f' on {exp_str}' if exp_str else '',
                    sp_label,
                ),
                'rejection_reason': False,
            })
        if order.state in ('draft', 'sent', 'sale') and order.manager_approval_state == 'approved' and order.customer_approval_state == 'pending':
            is_revision = order.state == 'sale'
            order.with_context(from_customer_portal=True).action_customer_accept_quotation()
            if is_revision:
                title = _('Revised Sales Order Accepted')
                message = _(
                    'Thank you! You have accepted the revised Sales Order %s for a total of %s %s. Our dealership team will now proceed with invoicing.',
                    order.name,
                    f'{order.amount_total:,.2f}',
                    order.currency_id.name or '',
                )
            else:
                title = _('Quotation Accepted')
                message = _(
                    'Thank you! You have accepted Quotation %s for a total of %s %s. Our dealership team will now proceed to confirm your order.',
                    order.name,
                    f'{order.amount_total:,.2f}',
                    order.currency_id.name or '',
                )
        elif order.customer_approval_state == 'accepted':
            title = _('Already Accepted')
            doc_label = _('Sales Order') if order.state == 'sale' else _('Quotation')
            message = _('%s %s has already been accepted.', doc_label, order.name)
        else:
            title = _('Decision Already Recorded')
            doc_label = _('Sales Order') if order.state == 'sale' else _('Quotation')
            message = _('%s %s is no longer awaiting customer response.', doc_label, order.name)
        return request.render('automobile_sales.quotation_portal_response', {
            'valid': True,
            'accepted': order.customer_approval_state == 'accepted',
            'order': order,
            'title': title,
            'message': message,
            'rejection_reason': order.customer_rejection_reason,
        })

    @http.route([
        '/automobile/quotation/<int:order_id>/reject',
        '/automobile/quotation/<int:order_id>/reject/<string:token>',
    ], type='http', auth='public', website=False, methods=['GET', 'POST'])
    def quotation_reject(self, order_id, token=None, **kwargs):
        """Handle quotation reject."""
        order = self._resolve_order(order_id, token)
        if not order:
            return request.render('automobile_sales.quotation_portal_response', {
                'valid': False,
                'accepted': False,
                'order': None,
                'title': _('Invalid or Expired Link'),
                'message': _('We could not verify this quotation link. Please contact the dealership.'),
            })

        if order._is_quotation_expired():
            if order.state in ('draft', 'sent'):
                order._auto_cancel_expired_quotation()
            salesperson = order._get_automobile_salesperson()
            sp_name = salesperson.name if salesperson else _('your salesperson')
            return request.render('automobile_sales.quotation_portal_response', {
                'valid': True,
                'accepted': False,
                'expired': True,
                'salesperson': salesperson,
                'order': order,
                'title': _('Quotation Expired'),
                'message': _(
                    'Quotation %s has expired and has been cancelled. Please contact your salesperson %s to create a new quotation.',
                    order.name,
                    sp_name,
                ),
                'rejection_reason': order.customer_rejection_reason,
            })

        awaiting = (
            order.state in ('draft', 'sent', 'sale')
            and order.manager_approval_state == 'approved'
            and order.customer_approval_state == 'pending'
        )
        doc_label = _('Revised Sales Order') if order.state == 'sale' else _('Quotation')
        if request.httprequest.method == 'POST':
            if not awaiting:
                return request.render('automobile_sales.quotation_portal_response', {
                    'valid': True,
                    'accepted': order.customer_approval_state == 'accepted',
                    'order': order,
                    'title': _('Decision Already Recorded'),
                    'message': _('%s %s is no longer awaiting customer response.', doc_label, order.name),
                    'rejection_reason': order.customer_rejection_reason,
                })
            reason = (kwargs.get('reason') or '').strip()
            if not reason:
                return request.render('automobile_sales.quotation_portal_reject_form', {
                    'order': order,
                    'token': token,
                    'error': _('Please enter a reason for rejecting this order.'),
                })
            order.with_context(from_customer_portal=True).action_customer_reject_quotation(reason=reason)
            return request.render('automobile_sales.quotation_portal_response', {
                'valid': True,
                'accepted': False,
                'order': order,
                'title': _('Revised Sales Order Rejected') if order.state == 'sale' else _('Quotation Rejected'),
                'message': _(
                    'Your rejection for %s %s has been recorded. Our sales advisor will review your feedback and follow up with you.',
                    doc_label,
                    order.name,
                ),
                'rejection_reason': reason,
            })

        if awaiting:
            return request.render('automobile_sales.quotation_portal_reject_form', {
                'order': order,
                'token': token,
                'error': False,
            })

        if order.customer_approval_state == 'rejected':
            title = _('Already Rejected')
            message = _('Your rejection for %s %s has already been recorded.', doc_label, order.name)
        else:
            title = _('Decision Already Recorded')
            message = _('%s %s is no longer awaiting customer response.', doc_label, order.name)
        return request.render('automobile_sales.quotation_portal_response', {
            'valid': True,
            'accepted': order.customer_approval_state == 'accepted',
            'order': order,
            'title': title,
            'message': message,
            'rejection_reason': order.customer_rejection_reason,
        })
