# -*- coding: utf-8 -*-

from odoo import fields, http, _
from odoo.http import request
from odoo.tools import consteq

MAX_POLICY_PDF_BYTES = 10 * 1024 * 1024


class AutomobileInsuranceController(http.Controller):

    """Automobileinsurancecontroller component."""

    def _resolve_policy(self, policy_id, token):
        """Internal helper to resolve policy."""
        policy = request.env['automobile.insurance.policy'].sudo().browse(policy_id)
        if not policy.exists() or not token or not policy.access_token:
            return None
        if not consteq(policy.access_token, token):
            return None
        return policy

    def _render_invalid_link(self):
        """Internal helper to render invalid link."""
        return request.render('automobile_sales.insurance_portal_response', {
            'valid': False,
            'policy': False,
            'accepted': False,
            'title': _('Invalid or Expired Link'),
            'message': _('We could not verify this Insurance Request link. Please contact the dealership.'),
        })

    def _default_accept_dates(self, policy):
        """Return default value for accept dates."""
        start_date = fields.Date.context_today(policy)
        years = int(policy.duration_years or 1)
        expiry_date = fields.Date.add(start_date, years=years)
        return fields.Date.to_string(start_date), fields.Date.to_string(expiry_date)

    @http.route([
        '/automobile/insurance/<int:policy_id>/accept',
        '/automobile/insurance/<int:policy_id>/accept/<string:token>',
    ], type='http', auth='public', website=True, sitemap=False, methods=['GET'])
    def insurance_accept(self, policy_id, token=None, **kwargs):
        """Handle insurance accept."""
        token = token or kwargs.get('token')
        policy = self._resolve_policy(policy_id, token)
        if not policy:
            return self._render_invalid_link()
        if policy.state == 'requested':
            default_start, default_expiry = self._default_accept_dates(policy)
            return request.render('automobile_sales.insurance_portal_accept_form', {
                'policy': policy,
                'token': token,
                'policy_number': '',
                'start_date': default_start,
                'expiry_date': default_expiry,
                'error_message': False,
            })
        if policy.state in ('accepted', 'issued'):
            title = _('Policy Already Issued') if policy.state == 'issued' else _('Already Accepted')
            message = _('Insurance Request %s has already been processed.', policy.name)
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
        '/automobile/insurance/<int:policy_id>/accept/submit',
        '/automobile/insurance/<int:policy_id>/accept',
        '/automobile/insurance/<int:policy_id>/accept/<string:token>',
    ], type='http', auth='public', website=True, sitemap=False, methods=['POST'], csrf=True)
    def insurance_accept_submit(self, policy_id, token=None, **kwargs):
        """Handle insurance accept submit."""
        token = token or kwargs.get('token')
        policy = self._resolve_policy(policy_id, token)
        if not policy:
            return self._render_invalid_link()
        if policy.state != 'requested':
            title = _('Policy Already Issued') if policy.state == 'issued' else _('Decision Already Recorded')
            message = _(
                'Your decision for Insurance Request %s has already been recorded (current status: %s).',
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

        default_start, default_expiry = self._default_accept_dates(policy)
        policy_number = (kwargs.get('policy_number') or '').strip()
        start_date_str = (kwargs.get('start_date') or default_start).strip()
        expiry_date_str = (kwargs.get('expiry_date') or default_expiry).strip()
        uploaded_file = request.httprequest.files.get('policy_file') if request.httprequest else None

        def _render_error(msg):
            return request.render('automobile_sales.insurance_portal_accept_form', {
                'policy': policy,
                'token': token,
                'policy_number': policy_number,
                'start_date': start_date_str,
                'expiry_date': expiry_date_str,
                'error_message': msg,
            })

        if not policy_number:
            return _render_error(_('Please enter the Insurance Policy Number.'))
        try:
            start_dt = fields.Date.to_date(start_date_str)
            expiry_dt = fields.Date.to_date(expiry_date_str)
        except Exception:
            return _render_error(_('Please enter valid Policy Start and Expiry Dates.'))
        if not start_dt or not expiry_dt or expiry_dt < start_dt:
            return _render_error(_('Policy Expiry Date must be on or after the Start Date.'))
        if not uploaded_file or not uploaded_file.filename:
            return _render_error(_('Please upload the Insurance Policy PDF file.'))

        raw_bytes = uploaded_file.read()
        if not raw_bytes:
            return _render_error(_('The uploaded Policy PDF file is empty.'))
        if len(raw_bytes) > MAX_POLICY_PDF_BYTES:
            return _render_error(_('The Policy PDF exceeds the 10 MB size limit.'))
        filename = uploaded_file.filename.rsplit('/', 1)[-1].rsplit('\\', 1)[-1]
        if not filename.lower().endswith('.pdf') or not raw_bytes.startswith(b'%PDF-'):
            return _render_error(_('Please upload a valid PDF policy document (.pdf).'))

        att = request.env['ir.attachment'].sudo().create({
            'name': filename,
            'raw': raw_bytes,
            'res_model': 'automobile.insurance.policy',
            'res_id': policy.id,
        })
        policy.action_agent_accept_and_issue(
            policy_number=policy_number,
            start_date=start_dt,
            expiry_date=expiry_dt,
            attachment_ids=[att.id],
        )
        return request.render('automobile_sales.insurance_portal_response', {
            'valid': True,
            'accepted': True,
            'policy': policy,
            'title': _('Insurance Policy Accepted & Issued'),
            'message': _(
                'Thank you! Policy %s (No.: %s) for %s (%s) has been recorded and is ready for customer handover.',
                policy.name,
                policy.policy_number,
                policy._get_vehicle_summary_label(),
                policy.partner_id.display_name or '-',
            ),
        })

    @http.route([
        '/automobile/insurance/<int:policy_id>/reject',
        '/automobile/insurance/<int:policy_id>/reject/<string:token>',
    ], type='http', auth='public', website=True, sitemap=False, methods=['GET'])
    def insurance_reject(self, policy_id, token=None, **kwargs):
        """Handle insurance reject."""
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
        """Handle insurance reject submit."""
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
