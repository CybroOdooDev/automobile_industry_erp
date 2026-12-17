# -*- coding: utf-8 -*-

from odoo import http, _
from odoo.http import request
from odoo.tools import consteq


class AutomobileInsuranceController(http.Controller):

    def _resolve_policy(self, policy_id, token):
        policy = request.env['automobile.insurance.policy'].sudo().browse(policy_id)
        if not policy.exists() or not token or not policy.access_token:
            return None
        if not consteq(policy.access_token, token):
            return None
        return policy

    def _render_invalid_link(self):
        return request.render('automobile_sales.insurance_portal_response', {
            'valid': False,
            'policy': False,
            'accepted': False,
            'title': _('Invalid or Expired Link'),
            'message': _('We could not verify this Insurance Request link. Please contact the dealership.'),
        })

    @http.route([
        '/automobile/insurance/<int:policy_id>/accept',
        '/automobile/insurance/<int:policy_id>/accept/<string:token>',
    ], type='http', auth='public', website=True, sitemap=False, methods=['GET'])
    def insurance_accept(self, policy_id, token=None, **kwargs):
        token = token or kwargs.get('token')
        policy = self._resolve_policy(policy_id, token)
        if not policy:
            return self._render_invalid_link()
        if policy.state == 'requested':
            policy.action_agent_accept()
            title = _('Insurance Inquiry Accepted')
            message = _(
                'Thank you! You have confirmed acceptance of Insurance Request %s for %s (%s). The dealership will proceed with payment and policy issuance.',
                policy.name,
                policy._get_vehicle_summary_label(),
                policy.partner_id.display_name or '-',
            )
        elif policy.state in ('accepted', 'issued'):
            title = _('Already Accepted')
            message = _('Insurance Request %s has already been accepted.', policy.name)
        else:
            title = _('Decision Already Recorded')
            message = _(
                'Insurance Request %s is no longer awaiting agent decision (current status: %s).',
                policy.name,
                policy.state,
            )
        return request.render('automobile_sales.insurance_portal_response', {
            'valid': True,
            'accepted': policy.state in ('accepted', 'issued'),
            'policy': policy,
            'title': title,
            'message': message,
        })

    @http.route([
        '/automobile/insurance/<int:policy_id>/reject',
        '/automobile/insurance/<int:policy_id>/reject/<string:token>',
    ], type='http', auth='public', website=True, sitemap=False, methods=['GET'])
    def insurance_reject(self, policy_id, token=None, **kwargs):
        token = token or kwargs.get('token')
        policy = self._resolve_policy(policy_id, token)
        if not policy:
            return self._render_invalid_link()
        if policy.state == 'requested':
            return request.render('automobile_sales.insurance_portal_reject_form', {
                'policy': policy,
                'token': token,
                'rejection_reason': '',
                'error_message': False,
            })
        if policy.state == 'rejected':
            title = _('Already Rejected')
            message = _('Your rejection for Insurance Request %s has already been recorded.', policy.name)
        else:
            title = _('Decision Already Recorded')
            message = _(
                'Insurance Request %s is no longer awaiting agent decision (current status: %s).',
                policy.name,
                policy.state,
            )
        return request.render('automobile_sales.insurance_portal_response', {
            'valid': True,
            'accepted': False,
            'policy': policy,
            'title': title,
            'message': message,
        })

    @http.route([
        '/automobile/insurance/<int:policy_id>/reject/submit',
        '/automobile/insurance/<int:policy_id>/reject',
        '/automobile/insurance/<int:policy_id>/reject/<string:token>',
    ], type='http', auth='public', website=True, sitemap=False, methods=['POST'], csrf=True)
    def insurance_reject_submit(self, policy_id, token=None, **kwargs):
        token = token or kwargs.get('token')
        policy = self._resolve_policy(policy_id, token)
        if not policy:
            return self._render_invalid_link()
        if policy.state != 'requested':
            title = _('Already Rejected') if policy.state == 'rejected' else _('Decision Already Recorded')
            message = _(
                'Your decision for Insurance Request %s has already been recorded (current status: %s).',
                policy.name,
                policy.state,
            )
            return request.render('automobile_sales.insurance_portal_response', {
                'valid': True,
                'accepted': False,
                'policy': policy,
                'title': title,
                'message': message,
            })
        reason = (kwargs.get('rejection_reason') or '').strip()
        if not reason:
            return request.render('automobile_sales.insurance_portal_reject_form', {
                'policy': policy,
                'token': token,
                'rejection_reason': '',
                'error_message': _('Please provide a reason for rejecting this insurance inquiry.'),
            })
        policy.action_agent_reject(reason)
        return request.render('automobile_sales.insurance_portal_response', {
            'valid': True,
            'accepted': False,
            'policy': policy,
            'title': _('Insurance Inquiry Rejected'),
            'message': _(
                'Your rejection reason for Insurance Request %s has been recorded. The dealership Salesperson has been scheduled to contact the customer.',
                policy.name,
            ),
        })
