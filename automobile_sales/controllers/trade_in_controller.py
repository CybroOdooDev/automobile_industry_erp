# -*- coding: utf-8 -*-

from odoo import http, _
from odoo.http import request
from odoo.tools import consteq


class AutomobileTradeInController(http.Controller):

    """Automobiletradeincontroller component."""

    def _resolve_trade_in(self, trade_in_id, token):
        """Internal helper to resolve trade in."""
        trade_in = request.env['automobile.trade.in'].sudo().browse(trade_in_id)
        if not trade_in.exists() or not token or not trade_in.access_token:
            return None
        if not consteq(trade_in.access_token, token):
            return None
        return trade_in

    def _render_invalid_link(self):
        """Internal helper to render invalid link."""
        return request.render('automobile_sales.trade_in_portal_response', {
            'valid': False,
            'title': _('Invalid or Expired Link'),
            'message': _('We could not verify this Trade-In offer link. Please contact the dealership.'),
        })

    def _is_awaiting_customer_response(self, trade_in):
        """Internal helper to is awaiting customer response."""
        return trade_in.state in ('passed', 'rejected') and not trade_in.customer_response_date

    @http.route([
        '/automobile/trade_in/<int:trade_in_id>/accept',
        '/automobile/trade_in/<int:trade_in_id>/accept/<string:token>',
    ], type='http', auth='public', website=True, sitemap=False, methods=['GET'])
    def trade_in_accept(self, trade_in_id, token=None, **kwargs):
        """Handle trade in accept."""
        token = token or kwargs.get('token')
        trade_in = self._resolve_trade_in(trade_in_id, token)
        if not trade_in:
            return self._render_invalid_link()
        if self._is_awaiting_customer_response(trade_in):
            was_rejected = trade_in.state == 'rejected'
            trade_in.with_context(from_customer_portal=True).action_customer_accept()
            if was_rejected:
                title = _('Trade-In Rejection Acknowledged')
                message = _(
                    'Thank you. We have recorded that you accepted the rejection notice for Trade-In %s (%s).',
                    trade_in.name,
                    trade_in.vehicle_display,
                )
            else:
                title = _('Trade-In Offer Accepted')
                message = _(
                    'Thank you! You have accepted the Trade-In valuation of %s for %s (%s). Our sales team will proceed with your quotation.',
                    trade_in.assessed_value,
                    trade_in.vehicle_display,
                    trade_in.name,
                )
        elif trade_in.state in ('customer_accepted', 'applied') or (trade_in.state == 'rejected' and trade_in.customer_response_date):
            title = _('Already Accepted')
            message = _('Your response for Trade-In (%s) has already been recorded.', trade_in.name)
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
    ], type='http', auth='public', website=True, sitemap=False, methods=['GET'])
    def trade_in_reject(self, trade_in_id, token=None, **kwargs):
        """Handle trade in reject."""
        token = token or kwargs.get('token')
        trade_in = self._resolve_trade_in(trade_in_id, token)
        if not trade_in:
            return self._render_invalid_link()
        if self._is_awaiting_customer_response(trade_in):
            return request.render('automobile_sales.trade_in_portal_reject_form', {
                'trade_in': trade_in,
                'token': token,
                'rejection_reason': '',
                'followup_action': 'none',
                'preferred_call_datetime': '',
                'error_message': False,
            })
        if trade_in.state == 'customer_rejected':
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

    @http.route([
        '/automobile/trade_in/<int:trade_in_id>/reject/submit',
        '/automobile/trade_in/<int:trade_in_id>/reject',
        '/automobile/trade_in/<int:trade_in_id>/reject/<string:token>',
    ], type='http', auth='public', website=True, sitemap=False, methods=['POST'], csrf=True)
    def trade_in_reject_submit(self, trade_in_id, token=None, **kwargs):
        """Handle trade in reject submit."""
        token = token or kwargs.get('token')
        trade_in = self._resolve_trade_in(trade_in_id, token)
        if not trade_in:
            return self._render_invalid_link()
        if not self._is_awaiting_customer_response(trade_in):
            title = _('Already Rejected') if trade_in.state == 'customer_rejected' else _('Decision Already Recorded')
            message = _(
                'Your decision for Trade-In %s has already been recorded (current status: %s).',
                trade_in.name,
                trade_in.state,
            )
            return request.render('automobile_sales.trade_in_portal_response', {
                'valid': True,
                'accepted': False,
                'trade_in': trade_in,
                'title': title,
                'message': message,
            })

        rejection_reason = (kwargs.get('rejection_reason') or '').strip()
        followup_action = kwargs.get('followup_action') or 'none'
        if followup_action not in ('none', 're_examine', 'extra_trade_in'):
            followup_action = 'none'
        preferred_call_datetime = (kwargs.get('preferred_call_datetime') or '').strip()

        if not rejection_reason:
            return request.render('automobile_sales.trade_in_portal_reject_form', {
                'trade_in': trade_in,
                'token': token,
                'rejection_reason': rejection_reason,
                'followup_action': followup_action,
                'preferred_call_datetime': preferred_call_datetime,
                'error_message': _('Please provide a reason for rejecting this Trade-In offer.'),
            })

        trade_in.with_context(from_customer_portal=True).action_customer_reject(
            reason=rejection_reason,
            followup_action=followup_action,
            preferred_call_datetime=preferred_call_datetime or None,
        )

        if followup_action == 're_examine':
            new_ti = trade_in.reexamination_ids.sorted('id', reverse=True)[:1]
            title = _('Re-Examination Requested')
            message = _(
                'Your rejection reason for Trade-In %s has been recorded and a fresh re-examination (%s) for %s has been scheduled with our inspection team.',
                trade_in.name,
                new_ti.name if new_ti else _('New Attempt'),
                trade_in.vehicle_display,
            )
        elif followup_action == 'extra_trade_in':
            new_ti = trade_in.reexamination_ids.sorted('id', reverse=True)[:1]
            title = _('New Trade-In Created & Call Scheduled')
            message = _(
                'Your rejection reason for Trade-In %s has been recorded. A new Trade-In record (%s) has been created for your other vehicle and a consultation call has been scheduled with our Trade-In Inspector (%s).',
                trade_in.name,
                new_ti.name if new_ti else _('New Trade-In'),
                trade_in.inspector_id.name or _('Trade-In Inspector'),
            )
        else:
            title = _('Trade-In Offer Rejected')
            message = _(
                'Your rejection and reason for Trade-In %s (%s) have been recorded. Our sales advisor will follow up with you shortly.',
                trade_in.name,
                trade_in.vehicle_display,
            )

        return request.render('automobile_sales.trade_in_portal_response', {
            'valid': True,
            'accepted': False,
            'trade_in': trade_in,
            'title': title,
            'message': message,
        })