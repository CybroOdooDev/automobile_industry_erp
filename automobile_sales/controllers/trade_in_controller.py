# -*- coding: utf-8 -*-

from odoo import http, _
from odoo.http import request
from odoo.tools import consteq


class AutomobileTradeInController(http.Controller):

    def _resolve_trade_in(self, trade_in_id, token):
        trade_in = request.env['automobile.trade.in'].sudo().browse(trade_in_id)
        if not trade_in.exists() or not token or not trade_in.access_token:
            return None
        if not consteq(trade_in.access_token, token):
            return None
        return trade_in

    @http.route([
        '/automobile/trade_in/<int:trade_in_id>/accept',
        '/automobile/trade_in/<int:trade_in_id>/accept/<string:token>',
    ], type='http', auth='public', website=False)
    def trade_in_accept(self, trade_in_id, token=None, **kwargs):
        trade_in = self._resolve_trade_in(trade_in_id, token)
        if not trade_in:
            return request.render('automobile_sales.trade_in_portal_response', {
                'valid': False,
                'title': _('Invalid or Expired Link'),
                'message': _('We could not verify this Trade-In offer link. Please contact the dealership.'),
            })
        if trade_in.state == 'passed':
            trade_in.action_customer_accept()
            title = _('Trade-In Offer Accepted')
            message = _(
                'Thank you! You have accepted the Trade-In valuation of %s for %s (%s). Our sales team will proceed with your quotation.',
                trade_in.assessed_value,
                trade_in.vehicle_display,
                trade_in.name,
            )
        elif trade_in.state in ('customer_accepted', 'applied'):
            title = _('Already Accepted')
            message = _('This Trade-In offer (%s) has already been accepted.', trade_in.name)
        else:
            title = _('Decision Already Recorded')
            message = _('This Trade-In (%s) is no longer awaiting customer response (current status: %s).', trade_in.name, trade_in.state)
        return request.render('automobile_sales.trade_in_portal_response', {
            'valid': True,
            'accepted': trade_in.state in ('customer_accepted', 'applied'),
            'trade_in': trade_in,
            'title': title,
            'message': message,
        })

    @http.route([
        '/automobile/trade_in/<int:trade_in_id>/reject',
        '/automobile/trade_in/<int:trade_in_id>/reject/<string:token>',
    ], type='http', auth='public', website=False)
    def trade_in_reject(self, trade_in_id, token=None, **kwargs):
        trade_in = self._resolve_trade_in(trade_in_id, token)
        if not trade_in:
            return request.render('automobile_sales.trade_in_portal_response', {
                'valid': False,
                'title': _('Invalid or Expired Link'),
                'message': _('We could not verify this Trade-In offer link. Please contact the dealership.'),
            })
        if trade_in.state == 'passed':
            trade_in.action_customer_reject()
            title = _('Trade-In Offer Rejected')
            message = _(
                'Your rejection for Trade-In %s (%s) has been recorded. Our sales advisor will follow up with you shortly.',
                trade_in.name,
                trade_in.vehicle_display,
            )
        elif trade_in.state == 'customer_rejected':
            title = _('Already Rejected')
            message = _('Your rejection for Trade-In %s has already been recorded.', trade_in.name)
        else:
            title = _('Decision Already Recorded')
            message = _('This Trade-In (%s) is no longer awaiting customer response (current status: %s).', trade_in.name, trade_in.state)
        return request.render('automobile_sales.trade_in_portal_response', {
            'valid': True,
            'accepted': False,
            'trade_in': trade_in,
            'title': title,
            'message': message,
        })
