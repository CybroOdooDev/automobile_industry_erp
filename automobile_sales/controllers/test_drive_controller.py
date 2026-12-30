# -*- coding: utf-8 -*-

from odoo import http, _
from odoo.http import request
from odoo.tools import consteq


class AutomobileTestDriveController(http.Controller):

    """Automobiletestdrivecontroller component."""

    def _resolve_test_drive(self, test_drive_id, token):
        """Internal helper to resolve test drive."""
        td = request.env['automobile.test.drive'].sudo().browse(test_drive_id)
        if not td.exists() or not token or not td.followup_access_token:
            return None
        if not consteq(td.followup_access_token, token):
            return None
        return td

    def _render_invalid_link(self):
        """Internal helper to render invalid link."""
        return request.render('automobile_sales.test_drive_portal_response', {
            'valid': False,
            'test_drive': False,
            'interested': False,
            'title': _('Invalid or Expired Link'),
            'message': _('We could not verify this Test Drive feedback link. Please contact the dealership.'),
        })

    def _render_feedback_form(self, td, token, choice, error_message=False):
        """Internal helper to render feedback form."""
        return request.render('automobile_sales.test_drive_portal_feedback_form', {
            'test_drive': td,
            'token': token,
            'choice': choice,
            'rating': 'excellent' if choice == 'interested' else 'good',
            'feedback': '',
            'error_message': error_message,
        })

    @http.route([
        '/automobile/test_drive/<int:test_drive_id>/interested',
        '/automobile/test_drive/<int:test_drive_id>/interested/<string:token>',
    ], type='http', auth='public', website=True, sitemap=False, methods=['GET'])
    def test_drive_interested(self, test_drive_id, token=None, **kwargs):
        """Handle test drive interested."""
        token = token or kwargs.get('token')
        td = self._resolve_test_drive(test_drive_id, token)
        if not td:
            return self._render_invalid_link()
        if td.state == 'done' and td.conversion_status == 'pending':
            return self._render_feedback_form(td, token, 'interested')
        return request.render('automobile_sales.test_drive_portal_response', {
            'valid': True,
            'test_drive': td,
            'interested': td.conversion_status == 'converted',
            'title': _('Feedback Already Recorded'),
            'message': _('Thank you! Your response for this test drive has already been recorded.'),
        })

    @http.route([
        '/automobile/test_drive/<int:test_drive_id>/not_interested',
        '/automobile/test_drive/<int:test_drive_id>/not_interested/<string:token>',
    ], type='http', auth='public', website=True, sitemap=False, methods=['GET'])
    def test_drive_not_interested(self, test_drive_id, token=None, **kwargs):
        """Handle test drive not interested."""
        token = token or kwargs.get('token')
        td = self._resolve_test_drive(test_drive_id, token)
        if not td:
            return self._render_invalid_link()
        if td.state == 'done' and td.conversion_status == 'pending':
            return self._render_feedback_form(td, token, 'not_interested')
        return request.render('automobile_sales.test_drive_portal_response', {
            'valid': True,
            'test_drive': td,
            'interested': td.conversion_status == 'converted',
            'title': _('Feedback Already Recorded'),
            'message': _('Thank you! Your response for this test drive has already been recorded.'),
        })

    @http.route([
        '/automobile/test_drive/<int:test_drive_id>/submit',
    ], type='http', auth='public', website=True, sitemap=False, methods=['POST'], csrf=True)
    def test_drive_feedback_submit(self, test_drive_id, token=None, **kwargs):
        """Handle test drive feedback submit."""
        token = token or kwargs.get('token')
        td = self._resolve_test_drive(test_drive_id, token)
        if not td:
            return self._render_invalid_link()
        if td.state != 'done' or td.conversion_status != 'pending':
            return request.render('automobile_sales.test_drive_portal_response', {
                'valid': True,
                'test_drive': td,
                'interested': td.conversion_status == 'converted',
                'title': _('Feedback Already Recorded'),
                'message': _('Your feedback for this test drive has already been submitted.'),
            })
        choice = (kwargs.get('interest_choice') or 'interested').strip()
        rating = (kwargs.get('rating') or False)
        feedback = (kwargs.get('feedback') or '').strip()
        if choice == 'interested':
            td.action_customer_interested(rating=rating, feedback=feedback)
            title = _('Thank You for Your Interest!')
            message = _(
                'We appreciate your feedback on the %s. Our sales advisor will contact you shortly with further details.',
                td._get_followup_vehicle_name(),
            )
            is_interested = True
        else:
            td.action_customer_not_interested(rating=rating, feedback=feedback)
            title = _('Thank You for Your Feedback')
            message = _(
                'Thank you for sharing your test drive experience for the %s. Feel free to reach out anytime if you would like to explore other models.',
                td._get_followup_vehicle_name(),
            )
            is_interested = False
        return request.render('automobile_sales.test_drive_portal_response', {
            'valid': True,
            'test_drive': td,
            'interested': is_interested,
            'title': title,
            'message': message,
        })
