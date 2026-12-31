# -*- coding: utf-8 -*-

from odoo import fields, http
from odoo.exceptions import UserError, ValidationError
from odoo.http import request
from odoo.tools import consteq


class AutomobileServiceController(http.Controller):
    """Public token-verified portal routes for estimate approval and free-service self-scheduling."""

    def _resolve_job_card(self, job_card_id, token):
        job_card = request.env['service.card'].sudo().browse(job_card_id)
        if not job_card.exists() or not token or not job_card.portal_access_token:
            return None
        if not consteq(job_card.portal_access_token, token):
            return None
        return job_card

    def _resolve_appointment(self, appointment_id, token):
        appointment = request.env['automobile.service.appointment'].sudo().browse(appointment_id)
        if not appointment.exists() or not token or not appointment.portal_access_token:
            return None
        if not consteq(appointment.portal_access_token, token):
            return None
        return appointment

    def _resolve_inspection(self, inspection_id, token):
        inspection = request.env['automobile.service.inspection'].sudo().browse(inspection_id)
        if not inspection.exists() or not token or not inspection.portal_access_token:
            return None
        if not consteq(inspection.portal_access_token, token):
            return None
        return inspection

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
        work_lines = job_card.line_ids.filtered(lambda l: not l.display_type and l.line_type in ('labour', 'part') and not l.repair_order_id)
        can_decide = (
            job_card.state in ('sent', 'accepted', 'in_service')
            and job_card.internal_approval_state == 'approved'
        )
        return request.render('automobile_service.automobile_service_job_card_portal_estimate', {
            'job_card': job_card,
            'work_lines': work_lines,
            'estimate_rows': job_card._get_sectioned_estimate_rows(),
            'token': token,
            'can_decide': can_decide,
            'error': False,
        })

    @http.route([
        '/automobile/service/estimate/<int:job_card_id>/<string:token>/submit',
    ], type='http', auth='public', website=True, sitemap=False, methods=['POST'], csrf=True)
    def service_estimate_submit(self, job_card_id, token, **kwargs):
        """Record Accept Service or Reject Service (with reason) on the Service Job Card."""
        job_card = self._resolve_job_card(job_card_id, token)
        if not job_card:
            return request.render('automobile_service.automobile_service_job_card_portal_response', {
                'valid': False,
                'job_card': None,
                'title': request.env._('Invalid or Expired Link'),
                'message': request.env._('We could not verify this service estimate link. Please contact the service advisor.'),
            })
        if job_card.state not in ('sent', 'accepted', 'in_service') or job_card.internal_approval_state != 'approved':
            return request.render('automobile_service.automobile_service_job_card_portal_response', {
                'valid': True,
                'job_card': job_card,
                'title': request.env._('Estimate No Longer Awaiting Approval'),
                'message': request.env._('Service Job Card %s is already in %s stage.', job_card.name, job_card.state),
            })

        work_lines = job_card.line_ids.filtered(lambda l: not l.display_type and l.line_type in ('labour', 'part') and not l.repair_order_id)
        decision = (kwargs.get('decision') or '').strip()
        note = (kwargs.get('customer_note') or '').strip()

        if decision == 'reject' and not note:
            return request.render('automobile_service.automobile_service_job_card_portal_estimate', {
                'job_card': job_card,
                'work_lines': work_lines,
                'estimate_rows': job_card._get_sectioned_estimate_rows(),
                'token': token,
                'can_decide': True,
                'error': request.env._('Please provide a reason before rejecting the service estimate.'),
            })

        decisions = {}
        if decision in ('accept', 'reject'):
            target_state = 'approved' if decision == 'accept' else 'rejected'
            for line in work_lines:
                decisions[line.id] = target_state
        else:
            for line in work_lines:
                val = kwargs.get(f'line_{line.id}')
                decisions[line.id] = 'approved' if val == 'approved' else 'rejected'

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

    @http.route([
        '/automobile/service/appointment/<int:appointment_id>/<string:token>/reschedule',
    ], type='http', auth='public', website=True, sitemap=False, methods=['GET', 'POST'], csrf=True)
    def service_appointment_reschedule(self, appointment_id, token, **kwargs):
        """Allow customer to change appointment date/time with a mandatory reason."""
        appointment = self._resolve_appointment(appointment_id, token)
        if not appointment:
            return request.render('automobile_service.automobile_service_job_card_portal_response', {
                'valid': False,
                'job_card': None,
                'title': request.env._('Invalid or Expired Link'),
                'message': request.env._('We could not verify this appointment reschedule link.'),
            })
        if appointment.state not in ('booked', 'failed_to_reach'):
            return request.render('automobile_service.automobile_service_job_card_portal_response', {
                'valid': True,
                'job_card': None,
                'title': request.env._('Appointment Cannot Be Rescheduled'),
                'message': request.env._('Appointment %s is currently in %s stage.', appointment.name, appointment.state),
            })

        error = False
        if request.httprequest.method == 'POST':
            raw_start = (kwargs.get('scheduled_start') or '').strip().replace('T', ' ')
            reason = (kwargs.get('reason') or '').strip()
            try:
                if len(raw_start) == 16:
                    raw_start += ':00'
                new_start = fields.Datetime.to_datetime(raw_start)
                if not new_start:
                    raise ValidationError(request.env._('Please provide a valid appointment date/time.'))
                appointment._apply_reschedule(new_start, None, reason, source='portal')
                return request.render('automobile_service.automobile_service_job_card_portal_response', {
                    'valid': True,
                    'job_card': None,
                    'title': request.env._('Appointment Rescheduled'),
                    'message': request.env._(
                        'Appointment %s has been rescheduled to %s. A confirmation email has been sent.',
                        appointment.name,
                        appointment.scheduled_start,
                    ),
                })
            except (ValidationError, UserError, ValueError) as exc:
                error = str(exc)

        return request.render('automobile_service.automobile_service_appointment_portal_reschedule', {
            'appointment': appointment,
            'token': token,
            'error': error,
        })

    @http.route([
        '/automobile/service/inspection/<int:inspection_id>/<string:token>',
    ], type='http', auth='public', website=True, sitemap=False, methods=['GET', 'POST'], csrf=True)
    def service_checkin_portal(self, inspection_id, token, **kwargs):
        """Allow customer to review Check-In inspection and either Verify (with signature) or Raise an Issue."""
        inspection = self._resolve_inspection(inspection_id, token)
        if not inspection or inspection.inspection_type != 'check_in':
            return request.render('automobile_service.automobile_service_job_card_portal_response', {
                'valid': False,
                'job_card': None,
                'title': request.env._('Invalid or Expired Link'),
                'message': request.env._('We could not verify this Check-In inspection link.'),
            })

        error = False
        if request.httprequest.method == 'POST' and inspection.state == 'submitted':
            action = (kwargs.get('action') or '').strip()
            try:
                if action == 'verify':
                    sig_data = (kwargs.get('signature_data') or '').strip()
                    if sig_data.startswith('data:image') and ',' in sig_data:
                        sig_data = sig_data.split(',', 1)[1]
                    if sig_data:
                        inspection.with_context(automobile_service_skip_lock=True).write({
                            'customer_signature': sig_data,
                        })
                    inspection.action_customer_verify()
                    return request.render('automobile_service.automobile_service_job_card_portal_response', {
                        'valid': True,
                        'job_card': None,
                        'title': request.env._('Check-In Verified'),
                        'message': request.env._(
                            'Thank you! Check-In Inspection %s has been verified and the Quality Inspector has been notified.',
                            inspection.name,
                        ),
                    })
                elif action == 'raise_issue':
                    summary = (kwargs.get('issue_summary') or '').strip()
                    if not summary:
                        raise ValidationError(request.env._('Please enter an issue summary before informing the Quality Inspector.'))
                    inspection.with_context(automobile_service_skip_lock=True).write({
                        'customer_issue_summary': summary,
                    })
                    inspection.action_customer_raise_issue()
                    return request.render('automobile_service.automobile_service_job_card_portal_response', {
                        'valid': True,
                        'job_card': None,
                        'title': request.env._('Issue Reported to Quality Inspector'),
                        'message': request.env._(
                            'Your issue on Check-In Inspection %s has been logged and the Quality Inspector has been notified.',
                            inspection.name,
                        ),
                    })
            except (ValidationError, UserError) as exc:
                error = str(exc)

        return request.render('automobile_service.automobile_service_checkin_portal_form', {
            'inspection': inspection,
            'token': token,
            'error': error,
        })
