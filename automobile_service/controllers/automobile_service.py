# -*- coding: utf-8 -*-

from odoo import fields, http
from odoo.exceptions import UserError, ValidationError
from odoo.http import request
from odoo.tools import consteq


class AutomobileServiceController(http.Controller):
    """Public token-verified portal routes for estimate approval and free-service self-scheduling."""

    def _resolve_job_card(self, job_card_id, token):
        job_card = request.env['automobile.service.job.card'].sudo().browse(job_card_id)
        if not job_card.exists() or not token or not job_card.portal_access_token:
            return None
        if not consteq(job_card.portal_access_token, token):
            return None
        return job_card

    def _resolve_free_service_line(self, line_id, token):
        line = request.env['automobile.vehicle.free.service'].sudo().browse(line_id)
        if not line.exists() or not token or not line.portal_access_token:
            return None
        if not consteq(line.portal_access_token, token):
            return None
        return line

    @http.route([
        '/automobile/service/estimate/<int:job_card_id>/<string:token>',
    ], type='http', auth='public', website=True, sitemap=False, methods=['GET'])
    def service_estimate_view(self, job_card_id, token, **kwargs):
        """Display Service Job Card estimate lines for per-line customer approval."""
        job_card = self._resolve_job_card(job_card_id, token)
        if not job_card:
            return request.render('automobile_service.automobile_service_job_card_portal_response', {
                'valid': False,
                'job_card': None,
                'title': request.env._('Invalid or Expired Link'),
                'message': request.env._('We could not verify this service estimate link. Please contact the service advisor.'),
            })
        work_lines = job_card.line_ids.filtered(lambda l: l.line_type in ('labour', 'part') and not l.repair_order_id)
        can_decide = (
            job_card.state in ('waiting_approval', 'in_progress')
            and job_card.internal_approval_state == 'approved'
        )
        return request.render('automobile_service.automobile_service_job_card_portal_estimate', {
            'job_card': job_card,
            'work_lines': work_lines,
            'token': token,
            'can_decide': can_decide,
        })

    @http.route([
        '/automobile/service/estimate/<int:job_card_id>/<string:token>/submit',
    ], type='http', auth='public', website=True, sitemap=False, methods=['POST'], csrf=True)
    def service_estimate_submit(self, job_card_id, token, **kwargs):
        """Record per-line approve/reject customer selections on the Service Job Card."""
        job_card = self._resolve_job_card(job_card_id, token)
        if not job_card:
            return request.render('automobile_service.automobile_service_job_card_portal_response', {
                'valid': False,
                'job_card': None,
                'title': request.env._('Invalid or Expired Link'),
                'message': request.env._('We could not verify this service estimate link. Please contact the service advisor.'),
            })
        if job_card.state not in ('waiting_approval', 'in_progress') or job_card.internal_approval_state != 'approved':
            return request.render('automobile_service.automobile_service_job_card_portal_response', {
                'valid': True,
                'job_card': job_card,
                'title': request.env._('Estimate No Longer Awaiting Approval'),
                'message': request.env._('Service Job Card %s is already in %s stage.', job_card.name, job_card.state),
            })

        work_lines = job_card.line_ids.filtered(lambda l: l.line_type in ('labour', 'part') and not l.repair_order_id)
        decisions = {}
        for line in work_lines:
            val = kwargs.get(f'line_{line.id}')
            decisions[line.id] = 'approved' if val == 'approved' else 'rejected'

        note = (kwargs.get('customer_note') or '').strip()
        job_card.with_context(automobile_service_from_portal=True)._apply_customer_decisions(
            decisions,
            source='portal',
            note=note,
        )
        return request.render('automobile_service.automobile_service_job_card_portal_response', {
            'valid': True,
            'job_card': job_card,
            'title': request.env._('Estimate Response Recorded'),
            'message': request.env._(
                'Thank you! Your decision for Service Job Card %s has been recorded (%s).',
                job_card.name,
                job_card.customer_approval_state,
            ),
        })

    @http.route([
        '/automobile/service/free-schedule/<int:line_id>/<string:token>',
    ], type='http', auth='public', website=True, sitemap=False, methods=['GET', 'POST'], csrf=True)
    def service_free_schedule(self, line_id, token, **kwargs):
        """Allow customer to choose a date >= planned_date and auto-create a Free Service appointment."""
        line = self._resolve_free_service_line(line_id, token)
        if not line:
            return request.render('automobile_service.automobile_service_free_schedule_response', {
                'valid': False,
                'line': None,
                'appointment': None,
                'title': request.env._('Invalid or Expired Link'),
                'message': request.env._('We could not verify this free service scheduling link.'),
            })

        if line.appointment_id and line.appointment_id.state != 'cancelled':
            return request.render('automobile_service.automobile_service_free_schedule_response', {
                'valid': True,
                'line': line,
                'appointment': line.appointment_id,
                'title': request.env._('Appointment Already Scheduled'),
                'message': request.env._(
                    'Appointment %s is already booked for %s.',
                    line.appointment_id.name,
                    line.scheduled_date or line.planned_date,
                ),
            })

        error = False
        if request.httprequest.method == 'POST':
            raw_date = (kwargs.get('scheduled_date') or '').strip()
            try:
                chosen_date = fields.Date.to_date(raw_date)
                if not chosen_date:
                    raise ValidationError(request.env._('Please select a valid service date.'))
                appointment = line.action_schedule_appointment(chosen_date=chosen_date)
                return request.render('automobile_service.automobile_service_free_schedule_response', {
                    'valid': True,
                    'line': line,
                    'appointment': appointment,
                    'title': request.env._('Free Service Appointment Scheduled'),
                    'message': request.env._(
                        'Your %s appointment %s has been scheduled for %s.',
                        line.service_plan_id.name,
                        appointment.name,
                        chosen_date,
                    ),
                })
            except (ValidationError, UserError) as exc:
                error = str(exc)

        return request.render('automobile_service.automobile_service_free_schedule_form', {
            'line': line,
            'token': token,
            'error': error,
        })
