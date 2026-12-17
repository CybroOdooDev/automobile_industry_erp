# -*- coding: utf-8 -*-

from odoo import http, _
from odoo.http import request
from odoo.tools import consteq


class AutomobileQuotationController(http.Controller):

    def _resolve_order(self, order_id, token):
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
        order = self._resolve_order(order_id, token)
        if not order:
            return request.render('automobile_sales.quotation_portal_response', {
                'valid': False,
                'accepted': False,
                'order': None,
                'title': _('Invalid or Expired Link'),
                'message': _('We could not verify this quotation link. Please contact the dealership.'),
            })
        if order.state in ('draft', 'sent') and order.manager_approval_state == 'approved' and order.customer_approval_state == 'pending':
            order.action_customer_accept_quotation()
            title = _('Quotation Accepted')
            message = _(
                'Thank you! You have accepted Quotation %s for a total of %s %s. Our dealership team will now proceed to confirm your order.',
                order.name,
                f'{order.amount_total:,.2f}',
                order.currency_id.name or '',
            )
        elif order.customer_approval_state == 'accepted' or order.state == 'sale':
            title = _('Already Accepted')
            message = _('Quotation %s has already been accepted.', order.name)
        else:
            title = _('Decision Already Recorded')
            message = _('Quotation %s is no longer awaiting customer response.', order.name)
        return request.render('automobile_sales.quotation_portal_response', {
            'valid': True,
            'accepted': order.customer_approval_state == 'accepted' or order.state == 'sale',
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
        order = self._resolve_order(order_id, token)
        if not order:
            return request.render('automobile_sales.quotation_portal_response', {
                'valid': False,
                'accepted': False,
                'order': None,
                'title': _('Invalid or Expired Link'),
                'message': _('We could not verify this quotation link. Please contact the dealership.'),
            })

        awaiting = (
            order.state in ('draft', 'sent')
            and order.manager_approval_state == 'approved'
            and order.customer_approval_state == 'pending'
        )
        if request.httprequest.method == 'POST':
            if not awaiting:
                return request.render('automobile_sales.quotation_portal_response', {
                    'valid': True,
                    'accepted': order.customer_approval_state == 'accepted' or order.state == 'sale',
                    'order': order,
                    'title': _('Decision Already Recorded'),
                    'message': _('Quotation %s is no longer awaiting customer response.', order.name),
                    'rejection_reason': order.customer_rejection_reason,
                })
            reason = (kwargs.get('reason') or '').strip()
            if not reason:
                return request.render('automobile_sales.quotation_portal_reject_form', {
                    'order': order,
                    'token': token,
                    'error': _('Please enter a reason for rejecting this quotation.'),
                })
            order.action_customer_reject_quotation(reason=reason)
            return request.render('automobile_sales.quotation_portal_response', {
                'valid': True,
                'accepted': False,
                'order': order,
                'title': _('Quotation Rejected'),
                'message': _(
                    'Your rejection for Quotation %s has been recorded. Our sales advisor will review your feedback and follow up with a revised quotation.',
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
            message = _('Your rejection for Quotation %s has already been recorded.', order.name)
        else:
            title = _('Decision Already Recorded')
            message = _('Quotation %s is no longer awaiting customer response.', order.name)
        return request.render('automobile_sales.quotation_portal_response', {
            'valid': True,
            'accepted': order.customer_approval_state == 'accepted' or order.state == 'sale',
            'order': order,
            'title': title,
            'message': message,
            'rejection_reason': order.customer_rejection_reason,
        })
