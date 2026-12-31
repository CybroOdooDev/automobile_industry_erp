# -*- coding: utf-8 -*-

import base64
import uuid

from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

_INSPECTION_SYSTEM_FIELDS = frozenset({
    'message_main_attachment_id',
    'message_follower_ids',
    'message_ids',
    'activity_ids',
})


class AutomobileServiceInspectionTemplate(models.Model):
    """Reusable checklist items for Vehicle Check-In and Final Service QC."""

    _name = 'automobile.service.inspection.template'
    _description = 'Service Inspection Checklist Template'
    _order = 'inspection_type, sequence, id'

    name = fields.Char(
        string='Check Item',
        required=True,
        translate=True,
        help='Standard inspection item copied into new service inspections.',
    )
    sequence = fields.Integer(
        default=10,
        help='Display order of this check item inside the checklist.',
    )
    inspection_type = fields.Selection(
        selection=[
            ('check_in', 'Check-In Reception'),
            ('final_qc', 'Final Quality Check'),
        ],
        string='Inspection Type',
        required=True,
        default='check_in',
        help='Determines whether this template item is loaded for Check-In Reception or Final Service Quality Check.',
    )
    active = fields.Boolean(
        default=True,
        help='Uncheck to archive this checklist item without removing historical inspections.',
    )


class AutomobileServiceInspection(models.Model):
    """Vehicle Check-In Reception and Final Service Quality Check (QC)."""

    _name = 'automobile.service.inspection'
    _description = 'Vehicle Service Inspection'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    # 3. Field declarations
    name = fields.Char(
        string='Inspection Reference',
        required=True,
        copy=False,
        default=lambda self: self.env._('New'),
        tracking=True,
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        default=lambda self: self.env.company,
        index=True,
    )
    job_card_id = fields.Many2one(
        'service.card',
        string='Service Card',
        required=False,
        ondelete='cascade',
        index=True,
        tracking=True,
        help='Service Job Card associated with this Check-In or Final Quality Check inspection.',
    )
    appointment_id = fields.Many2one(
        'automobile.service.appointment',
        string='Service Appointment',
        ondelete='cascade',
        index=True,
        tracking=True,
        help='Service Appointment associated with this Check-In inspection before a Job Card is created.',
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        compute='_compute_partner_vehicle',
        store=True,
        readonly=True,
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Vehicle',
        compute='_compute_partner_vehicle',
        store=True,
        readonly=True,
    )
    previous_fleet_state_id = fields.Many2one(
        'fleet.vehicle.state',
        string='Previous Vehicle Stage',
        copy=False,
        help='Fleet stage stored when Mark as Received moves the vehicle to Under Maintenance.',
    )
    vin_sn = fields.Char(
        related='fleet_vehicle_id.vin_sn',
        string='VIN / Chassis No.',
        readonly=True,
    )
    inspection_type = fields.Selection(
        selection=[
            ('check_in', 'Check-In Reception'),
            ('final_qc', 'Final Quality Check'),
        ],
        string='Inspection Type',
        required=True,
        default='check_in',
        tracking=True,
        help='Check-In Reception records vehicle intake condition; Final Quality Check validates completed repairs before delivery.',
    )
    attempt_number = fields.Integer(
        string='Attempt #',
        default=1,
        readonly=True,
        copy=False,
        help='Sequential Final QC attempt number for this Service Job Card (increments after rework).',
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('assigned', 'Assigned'),
            ('in_progress', 'In-Process'),
            ('submitted', 'Submitted'),
            ('issue_raised', 'Raise Issue'),
            ('customer_verified', 'Verified'),
            ('received', 'Received'),
            ('delivered', 'Delivered'),
            ('cancelled', 'Cancel'),
        ],
        string='Status',
        default='draft',
        required=True,
        copy=False,
        tracking=True,
        help='Check-In uses Draft -> Assigned -> In-Process -> Submitted -> Raise Issue/Verified -> Received; Final QC uses Draft -> Assigned -> In-Process -> Submitted -> Raise Issue/Verified -> Delivered.',
    )
    quality_user_id = fields.Many2one(
        'res.users',
        string='Assigned Quality Employee',
        tracking=True,
        help='Quality Team employee assigned by the Quality Inspector to execute the inspection.',
    )
    allowed_quality_user_ids = fields.Many2many(
        'res.users',
        compute='_compute_allowed_quality_user_ids',
        help='Technical field listing active Quality Team users without exposing res.groups in client domains.',
    )
    technician_id = fields.Many2one(
        'res.users',
        string='Checked By',
        default=lambda self: self.env.user,
        tracking=True,
        help='Advisor or Quality Team employee performing the checklist checks.',
    )
    inspector_id = fields.Many2one(
        'res.users',
        string='Quality Inspector',
        domain=lambda self: self._get_quality_inspector_domain(),
        tracking=True,
        help='Quality Inspector who assigns the employee for Check-In and approves or fails Final QC.',
    )
    inspection_date = fields.Datetime(
        string='Inspection Date',
        default=fields.Datetime.now,
        tracking=True,
        help='Date and time when the inspection was last started, submitted, or finalized.',
    )
    odometer_reading = fields.Float(
        string='Odometer Reading (km)',
        tracking=True,
        help='Vehicle odometer reading in kilometres recorded at check-in or pre-QC.',
    )
    fuel_level = fields.Selection(
        selection=[
            ('empty', 'Empty'),
            ('quarter', '1/4 Tank'),
            ('half', '1/2 Tank'),
            ('three_quarter', '3/4 Tank'),
            ('full', 'Full Tank'),
        ],
        string='Fuel Level',
        default='half',
        tracking=True,
        help='Fuel gauge level noted during vehicle reception or quality check.',
    )
    valuables_notes = fields.Text(
        string='Valuables & Belongings',
        help='List any customer belongings, accessories, or documents left inside the vehicle at check-in.',
    )
    damage_diagram_notes = fields.Text(
        string='Existing Scratches / Damage Notes',
        help='Record pre-existing dents, scratches, or body blemishes observed during vehicle reception.',
    )
    customer_acknowledged = fields.Boolean(
        string='Customer Acknowledged',
        tracking=True,
        help='Confirmed by the customer (on form view or portal) to verify the vehicle check-in condition.',
    )
    customer_signature = fields.Binary(
        string='Customer Signature',
        attachment=True,
        help='Customer signature confirming the vehicle check-in condition.',
    )
    portal_access_token = fields.Char(
        string='Portal Access Token',
        copy=False,
    )
    customer_verification_state = fields.Selection(
        selection=[
            ('pending', 'Pending Customer'),
            ('verified', 'Verified by Customer'),
            ('issue_raised', 'Issue Raised by Customer'),
        ],
        string='Customer Verification',
        default='pending',
        copy=False,
        tracking=True,
    )
    customer_issue_summary = fields.Text(
        string='Customer Issue Summary',
        copy=False,
        tracking=True,
        help='Issue summary submitted by the customer if they raise an issue on Check-In.',
    )
    road_test_done = fields.Boolean(
        string='Road Test Completed',
        tracking=True,
        help='Enable if a post-repair road test was conducted as part of Final Quality Check.',
    )
    road_test_odometer = fields.Float(
        string='Post-Service Odometer (km)',
        tracking=True,
        help='Odometer reading recorded after the post-service road test; carried to Job Card Odometer Out on pass.',
    )
    failure_disposition = fields.Selection(
        selection=[
            ('rework', 'Send Back for Rework'),
            ('override', 'Manager Override Pass'),
        ],
        string='Failure Disposition',
        readonly=True,
        copy=False,
        help='Decision recorded by the Quality Inspector when failing or overriding a Final QC inspection.',
    )
    failure_reason = fields.Text(
        string='Failure / Override Reason',
        readonly=True,
        copy=False,
        tracking=True,
        help='Detailed explanation recorded for rework or Quality Inspector override.',
    )
    previous_inspection_id = fields.Many2one(
        'automobile.service.inspection',
        string='Previous Inspection',
        readonly=True,
        copy=False,
        help='Earlier inspection attempt replaced by this re-inspection.',
    )
    reinspection_ids = fields.One2many(
        'automobile.service.inspection',
        'previous_inspection_id',
        string='Re-Inspections',
    )
    reinspection_count = fields.Integer(
        string='Re-Inspections',
        compute='_compute_reinspection_count',
    )
    line_ids = fields.One2many(
        'automobile.service.inspection.line',
        'inspection_id',
        string='Checklist Items',
        help='Individual checklist rows evaluated as Passed, Failed, or N/A.',
    )
    all_lines_checked = fields.Boolean(
        string='All Items Checked',
        compute='_compute_line_stats',
    )
    has_failed_lines = fields.Boolean(
        string='Has Failed Items',
        compute='_compute_line_stats',
    )

    # 5. Compute methods
    @api.depends(
        'job_card_id.partner_id',
        'job_card_id.fleet_vehicle_id',
        'appointment_id.partner_id',
        'appointment_id.fleet_vehicle_id',
    )
    def _compute_partner_vehicle(self):
        for rec in self:
            rec.partner_id = rec.job_card_id.partner_id or rec.appointment_id.partner_id
            rec.fleet_vehicle_id = rec.job_card_id.fleet_vehicle_id or rec.appointment_id.fleet_vehicle_id

    def _compute_allowed_quality_user_ids(self):
        group_xmlids = (
            'automobile_sales.group_quality_team',
            'automobile_sales.group_quality_inspector',
            'automobile_sales.group_automobile_admin',
            'base.group_system',
        )
        users = self.env['res.users']
        for xmlid in group_xmlids:
            group = self.env.ref(xmlid, raise_if_not_found=False)
            if group:
                users |= group.sudo().user_ids.filtered(lambda u: u.active and not u.share)
        for rec in self:
            rec.allowed_quality_user_ids = users

    @api.depends('reinspection_ids', 'appointment_id.checkin_inspection_id')
    def _compute_reinspection_count(self):
        for rec in self:
            if rec.appointment_id:
                rec.reinspection_count = self.sudo().search_count([
                    ('appointment_id', '=', rec.appointment_id.id),
                    ('inspection_type', '=', 'check_in'),
                    ('id', '!=', rec.id),
                ])
            else:
                rec.reinspection_count = len(rec.reinspection_ids)

    @api.depends('line_ids.state')
    def _compute_line_stats(self):
        for inspection in self:
            lines = inspection.line_ids
            inspection.all_lines_checked = bool(lines) and all(l.state != 'pending' for l in lines)
            inspection.has_failed_lines = any(l.state == 'damaged' for l in lines)

    # 7. Constraints
    @api.constrains('job_card_id', 'appointment_id')
    def _check_job_card_or_appointment(self):
        for inspection in self:
            if not inspection.job_card_id and not inspection.appointment_id:
                raise ValidationError(self.env._('An inspection must be linked to either a Service Appointment or a Service Job Card.'))

    @api.constrains('odometer_reading', 'road_test_odometer')
    def _check_odometer_non_negative(self):
        for inspection in self:
            if inspection.odometer_reading < 0 or inspection.road_test_odometer < 0:
                raise ValidationError(self.env._('Odometer readings cannot be negative.'))

    # 8. CRUD overrides
    @api.model_create_multi
    def create(self, vals_list):
        Sequence = self.env['ir.sequence']
        Template = self.env['automobile.service.inspection.template']
        inspector_group = self.env.ref('automobile_sales.group_quality_inspector', raise_if_not_found=False)
        default_inspector_id = False
        if inspector_group:
            active_inspectors = inspector_group.user_ids.filtered(lambda u: u.active and not u.share)
            if active_inspectors:
                default_inspector_id = active_inspectors[0].id
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == self.env._('New'):
                vals['name'] = Sequence.next_by_code('automobile.service.inspection') or self.env._('New')
            if not vals.get('portal_access_token'):
                vals['portal_access_token'] = str(uuid.uuid4())
            if vals.get('inspection_type', 'check_in') == 'check_in' and not vals.get('inspector_id') and default_inspector_id:
                vals['inspector_id'] = default_inspector_id
            if not vals.get('line_ids'):
                itype = vals.get('inspection_type', 'check_in')
                templates = Template.search([('inspection_type', '=', itype), ('active', '=', True)])
                vals['line_ids'] = [
                    Command.create({
                        'sequence': tpl.sequence,
                        'name': tpl.name,
                    })
                    for tpl in templates
                ]
        inspections = super().create(vals_list)
        inspections.filtered(
            lambda r: r.inspection_type == 'check_in' and r.state == 'draft'
        )._notify_inspector_checkin_created()
        return inspections

    def write(self, vals):
        if not self.env.context.get('automobile_service_skip_lock'):
            if set(vals) - _INSPECTION_SYSTEM_FIELDS:
                if any(rec.state in ('received', 'delivered', 'cancelled') for rec in self):
                    raise AccessError(self.env._('Received, Delivered, or Cancelled inspections are locked for audit history.'))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        if any(rec.state != 'draft' for rec in self):
            raise UserError(self.env._('Only Draft service inspections can be deleted.'))

    # 9. Action methods
    def _is_quality_or_service_manager(self):
        return (
            self.env.user.has_group('automobile_sales.group_quality_inspector')
            or self.env.user.has_group('automobile_sales.group_service_manager')
        )

    def _is_quality_team_or_service_manager(self):
        return (
            self.env.user.has_group('automobile_sales.group_quality_team')
            or self.env.user.has_group('automobile_sales.group_service_manager')
        )

    def action_assign_quality_employee(self):
        """Quality Inspector or Service Manager assigns a Quality Team employee and moves Check-In to Assigned."""
        self.ensure_one()
        if not self._is_quality_or_service_manager():
            raise AccessError(self.env._('Only a Quality Inspector or Service Manager can assign a Quality Employee.'))
        if self.state != 'draft':
            raise UserError(self.env._('Only Draft inspections can be assigned.'))
        if not self.quality_user_id:
            raise UserError(self.env._('Select a Quality Employee before assigning this inspection.'))
        self.write({
            'state': 'assigned',
            'inspector_id': self.env.user.id,
        })
        self._notify_employee_checkin_assigned()
        return True

    def action_start_inspection(self):
        """Move inspection to In Progress."""
        self.ensure_one()
        if self.inspection_type == 'check_in':
            if not (
                self._is_quality_team_or_service_manager()
                or self.env.user.has_group('automobile_sales.group_automobile_admin')
                or self.env.user.has_group('base.group_system')
            ):
                raise AccessError(self.env._('Only Quality Team employees, Quality Inspectors, or Administrators can start Check-In inspections.'))
            if self.state != 'assigned':
                raise UserError(self.env._('Check-In inspection must be Assigned by a Quality Inspector before starting.'))
        else:
            if not self._is_quality_team_or_service_manager():
                raise AccessError(self.env._('Only Quality Team employees, Quality Inspectors, or Service Managers can start Final QC.'))
            if self.state not in ('draft', 'assigned'):
                raise UserError(self.env._('Only Draft or Assigned inspections can be started.'))
        self.write({
            'state': 'in_progress',
            'technician_id': self.env.user.id,
            'inspection_date': fields.Datetime.now(),
        })
        return True

    def action_submit_checkin(self):
        """Submit completed Check-In inspection to Customer & Quality Inspector."""
        self.ensure_one()
        if not (
            self._is_quality_team_or_service_manager()
            or self.env.user.has_group('automobile_sales.group_automobile_admin')
            or self.env.user.has_group('base.group_system')
        ):
            raise AccessError(self.env._('Only Quality Team employees, Quality Inspectors, or Administrators can submit Check-In inspections.'))
        if self.inspection_type != 'check_in':
            raise UserError(self.env._('Only Check-In inspections can use this action.'))
        if self.state != 'in_progress':
            raise UserError(self.env._('Start the Check-In inspection before submitting.'))
        if self.line_ids and not self.all_lines_checked:
            raise UserError(self.env._('Please complete all Check-In checklist items before submitting.'))
        self._check_checklist_photos()
        self.write({
            'state': 'submitted',
            'technician_id': self.env.user.id,
            'inspection_date': fields.Datetime.now(),
        })
        self._send_customer_checkin_email()
        self._notify_inspector_checkin_submitted()
        return True

    def _check_checklist_photos(self):
        """Ensure every inspection checklist item has an uploaded photo before submitting."""
        self.ensure_one()
        missing = self.line_ids.filtered(lambda l: not l.photo)
        if missing:
            raise UserError(self.env._(
                'Please upload a photo for all checklist items before submitting:\n- %s',
                '\n- '.join(missing.mapped('name')),
            ))

    def action_customer_verify(self):
        """Record customer verification & signature (from form or portal) and notify Quality Inspector."""
        self.ensure_one()
        if self.state not in ('submitted', 'issue_raised'):
            raise UserError(self.env._('Only Submitted inspections can be verified by the customer.'))
        self.with_context(automobile_service_skip_lock=True).write({
            'state': 'customer_verified',
            'customer_acknowledged': True,
            'customer_verification_state': 'verified',
        })
        self.sudo().message_post(body=self.env._(
            'Inspection %s verified and signed by customer (%s). Quality Inspector can now finalize it.',
            self.name,
            self.partner_id.name or '-',
        ))
        self._notify_inspector_customer_response('verified')
        return True

    def action_customer_raise_issue(self):
        """Record customer-raised issue on inspection and notify Quality Inspector for Re-Inspection."""
        self.ensure_one()
        if self.state != 'submitted':
            raise UserError(self.env._('Issues can only be raised on Submitted inspections.'))
        if not (self.customer_issue_summary or '').strip():
            raise ValidationError(self.env._('Please enter an issue summary before raising an issue.'))
        self.with_context(automobile_service_skip_lock=True).write({
            'state': 'issue_raised',
            'customer_verification_state': 'issue_raised',
        })
        self.sudo().message_post(body=self.env._(
            'Customer raised an issue on Inspection %s:\n%s',
            self.name,
            self.customer_issue_summary,
        ))
        self._notify_inspector_customer_response('issue_raised')
        return True

    def action_open_reinspect_wizard(self):
        """Quality Inspector opens Re-Inspection wizard for a Submitted/Issue-Raised inspection."""
        self.ensure_one()
        if not self._is_quality_or_service_manager():
            raise AccessError(self.env._('Only a Quality Inspector or Service Manager can create a Re-Inspection.'))
        if self.state not in ('submitted', 'customer_verified', 'issue_raised'):
            raise UserError(self.env._('Only Submitted, Verified, or Raise Issue inspections can be re-inspected.'))
        return {
            'name': self.env._('Create Check-In Re-Inspection'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.service.inspection.reinspect',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_inspection_id': self.id,
                'default_quality_user_id': self.quality_user_id.id,
            },
        }

    def action_view_reinspections(self):
        """Open related Check-In inspections & re-inspections in list and form views."""
        self.ensure_one()
        if self.appointment_id:
            domain = [
                ('appointment_id', '=', self.appointment_id.id),
                ('inspection_type', '=', 'check_in'),
            ]
        else:
            domain = ['|', ('id', '=', self.id), ('previous_inspection_id', '=', self.id)]
        return {
            'name': self.env._('Check-In Re-Inspections'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.service.inspection',
            'view_mode': 'list,form',
            'domain': domain,
        }

    def action_mark_received(self):
        """Quality Inspector marks submitted Check-In as Received and moves Fleet Vehicle to Under Maintenance."""
        self.ensure_one()
        if not self._is_quality_or_service_manager():
            raise AccessError(self.env._('Only a Quality Inspector or Service Manager can mark Check-In as Received.'))
        if self.inspection_type != 'check_in':
            raise UserError(self.env._('Only Check-In inspections can be marked as Received.'))
        if self.state not in ('submitted', 'customer_verified'):
            raise UserError(self.env._('Check-In inspection must be Submitted or Customer Verified before marking Received.'))

        vals = {
            'state': 'received',
            'inspector_id': self.env.user.id,
            'inspection_date': fields.Datetime.now(),
        }
        vehicle = self.fleet_vehicle_id
        under_maint = self.env.ref('automobile_service.fleet_vehicle_state_under_maintenance', raise_if_not_found=False)
        if vehicle and under_maint and vehicle.state_id != under_maint:
            vals['previous_fleet_state_id'] = vehicle.state_id.id
            vehicle.sudo().with_context(skip_fleet_product_sync=True, allow_fleet_stage_transition=True).write({'state_id': under_maint.id})
        self.with_context(automobile_service_skip_lock=True).write(vals)
        if self.job_card_id:
            self.job_card_id.sudo()._on_checkin_completed(self)
        elif self.appointment_id:
            self._notify_manager_checkin_received()
        return True

    def action_submit_qc(self):
        """Submit Final QC checklist to Quality Inspector."""
        self.ensure_one()
        if not self._is_quality_team_or_service_manager():
            raise AccessError(self.env._('Only Quality Team employees, Quality Inspectors, or Service Managers can submit Final QC.'))
        if self.inspection_type != 'final_qc':
            raise UserError(self.env._('Only Final QC inspections can be submitted for QC review.'))
        if self.state != 'in_progress':
            raise UserError(self.env._('Start the Final QC inspection before submitting.'))
        if not self.all_lines_checked:
            raise UserError(self.env._('All Final QC checklist items must be checked before submission.'))
        self._check_checklist_photos()
        self.write({
            'state': 'submitted',
            'inspection_date': fields.Datetime.now(),
        })
        return True

    def action_pass_qc(self):
        """Mark Final Service QC as Delivered and mark Service Job Card Ready for Delivery."""
        self.ensure_one()
        if not self._is_quality_or_service_manager():
            raise AccessError(self.env._('Only a Quality Inspector or Service Manager can mark Final QC as Delivered.'))
        if self.inspection_type != 'final_qc':
            raise UserError(self.env._('Only Final QC inspections can be marked Delivered.'))
        if self.state not in ('submitted', 'customer_verified'):
            raise UserError(self.env._('Only Submitted or Verified Final QC inspections can be marked Delivered.'))
        if self.has_failed_lines:
            raise UserError(self.env._('Cannot mark Final QC Delivered while checklist items are Damaged. Use Fail / Rework or Manager Override.'))
        self.with_context(automobile_service_skip_lock=True).write({
            'state': 'delivered',
            'inspector_id': self.env.user.id,
            'inspection_date': fields.Datetime.now(),
        })
        self.job_card_id.sudo()._on_final_qc_passed(self)
        return True

    def action_cancel(self):
        """Cancel an open Check-In or Final QC inspection."""
        if not (
            self._is_quality_or_service_manager()
            or self.env.user.has_group('automobile_sales.group_automobile_admin')
            or self.env.user.has_group('base.group_system')
        ):
            raise AccessError(self.env._('Only a Quality Inspector, Service Manager, or Administrator can cancel an inspection.'))
        for rec in self:
            if rec.state in ('received', 'delivered', 'cancelled'):
                raise UserError(self.env._('Received, Delivered, or Cancelled inspections cannot be cancelled.'))
            rec.with_context(automobile_service_skip_lock=True).write({'state': 'cancelled'})
        return True

    def action_fail_qc(self):
        """Open transient dialog to send vehicle to Rework or apply Manager Override."""
        self.ensure_one()
        if not self._is_quality_or_service_manager():
            raise AccessError(self.env._('Only a Quality Inspector or Service Manager can fail Final QC.'))
        if self.inspection_type != 'final_qc' or self.state != 'submitted':
            raise UserError(self.env._('Only Submitted Final QC inspections can be failed.'))
        return {
            'name': self.env._('Final QC Failure / Rework'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.service.inspection.fail',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_inspection_id': self.id},
        }

    # 10. Other business methods
    @api.model
    def _get_quality_team_domain(self):
        group = self.env.ref('automobile_sales.group_quality_team', raise_if_not_found=False)
        return [('group_ids', 'in', [group.id])] if group else [('share', '=', False)]

    @api.model
    def _get_quality_inspector_domain(self):
        group = self.env.ref('automobile_sales.group_quality_inspector', raise_if_not_found=False)
        return [('group_ids', 'in', [group.id])] if group else [('share', '=', False)]

    def _get_portal_inspection_url(self):
        self.ensure_one()
        if not self.portal_access_token:
            self.sudo().with_context(automobile_service_skip_lock=True).write({'portal_access_token': str(uuid.uuid4())})
        base_url = self.get_base_url()
        return f'{base_url}/automobile/service/inspection/{self.id}/{self.portal_access_token}'

    def _collect_checkin_attachments(self):
        """Return ir.attachment records for Check-In PDF report and checklist/inspection attachments."""
        self.ensure_one()
        Attachment = self.env['ir.attachment'].sudo()
        attachment_ids = []
        report = self.env.ref('automobile_service.action_report_automobile_service_inspection', raise_if_not_found=False)
        if report:
            pdf_bytes, _ = self.env['ir.actions.report'].sudo()._render_qweb_pdf(report.id, [self.id])
            pdf_att = Attachment.create({
                'name': f'CheckIn_{self.name}.pdf',
                'type': 'binary',
                'raw': pdf_bytes,
                'res_model': self._name,
                'res_id': self.id,
                'mimetype': 'application/pdf',
            })
            attachment_ids.append(pdf_att.id)
        existing = Attachment.search([
            ('res_model', '=', self._name),
            ('res_id', '=', self.id),
            ('name', '!=', f'CheckIn_{self.name}.pdf'),
        ])
        attachment_ids.extend(existing.ids)
        for line in self.line_ids.filtered('photo'):
            line_att = Attachment.create({
                'name': line.photo_filename or f'{line.name}.jpg',
                'type': 'binary',
                'raw': base64.b64decode(line.photo),
                'res_model': 'automobile.service.inspection.line',
                'res_id': line.id,
            })
            attachment_ids.append(line_att.id)
        return attachment_ids

    def _send_customer_checkin_email(self):
        """Send Check-In report PDF, attachments, and portal Verify/Raise Issue link to customer."""
        template = self.env.ref('automobile_service.mail_template_service_checkin_customer', raise_if_not_found=False)
        for rec in self:
            if not template or not rec.partner_id.email:
                continue
            attachment_ids = rec._collect_checkin_attachments()
            email_values = {'attachment_ids': [(6, 0, attachment_ids)]} if attachment_ids else {}
            template.sudo().send_mail(rec.id, force_send=False, email_values=email_values)
            rec.sudo().message_post(body=rec.env._(
                'Check-In Inspection report sent to customer %s (%s).',
                rec.partner_id.name,
                rec._get_portal_inspection_url(),
            ))

    def _notify_inspector_customer_response(self, outcome):
        """Notify Quality Inspector by email & activity when customer verifies Check-In or raises an issue."""
        inspector_group = self.env.ref('automobile_sales.group_quality_inspector', raise_if_not_found=False)
        template_xmlid = (
            'automobile_service.mail_template_service_checkin_customer_verified_qi'
            if outcome == 'verified'
            else 'automobile_service.mail_template_service_checkin_customer_issue_qi'
        )
        template = self.env.ref(template_xmlid, raise_if_not_found=False)
        for rec in self:
            recipients = rec.inspector_id
            if not recipients and inspector_group:
                recipients = inspector_group.user_ids.filtered(
                    lambda u: u.active and not u.share and rec.company_id in u.company_ids
                )
            for inspector in recipients:
                target_email = inspector.email or inspector.partner_id.email
                if template and target_email:
                    rec.company_id._send_automobile_mail(
                        template,
                        rec.id,
                        recipient_partner=inspector.partner_id if inspector.partner_id.email else None,
                        email_to=None if inspector.partner_id.email else target_email,
                        sender_user=self.env.user,
                        force_send=False,
                    )
                if outcome == 'verified':
                    summary = self.env._('Customer Verified Check-In %s — Review & Mark Received', rec.name)
                    note = self.env._(
                        'Customer %s verified and signed Check-In %s. Please review and mark it as Received.',
                        rec.partner_id.name or '-',
                        rec.name,
                    )
                else:
                    summary = self.env._('Customer Raised Issue on Check-In %s — Re-Inspection Needed', rec.name)
                    note = self.env._(
                        'Customer %s raised an issue on Check-In %s: %s. Open the inspection to create a Re-Inspection.',
                        rec.partner_id.name or '-',
                        rec.name,
                        rec.customer_issue_summary or '-',
                    )
                rec.sudo().activity_schedule(
                    act_type_xmlid='mail.mail_activity_data_todo',
                    date_deadline=fields.Date.context_today(rec),
                    summary=summary,
                    note=note,
                    user_id=inspector.id,
                )

    def _notify_inspector_checkin_created(self):
        """Notify Quality Inspector(s) via email and To-Do activity to assign a Quality Employee."""
        template = self.env.ref('automobile_service.mail_template_service_checkin_inspector', raise_if_not_found=False)
        inspector_group = self.env.ref('automobile_sales.group_quality_inspector', raise_if_not_found=False)
        for rec in self:
            recipients = self.env['res.users']
            if inspector_group:
                recipients = inspector_group.user_ids.filtered(
                    lambda u: u.active and not u.share and rec.company_id in u.company_ids
                )
            if not recipients and rec.inspector_id:
                recipients = rec.inspector_id
            for inspector in recipients:
                target_email = inspector.email or inspector.partner_id.email
                if template and target_email:
                    rec.company_id._send_automobile_mail(
                        template,
                        rec.id,
                        recipient_partner=inspector.partner_id if inspector.partner_id.email else None,
                        email_to=None if inspector.partner_id.email else target_email,
                        sender_user=self.env.user,
                        force_send=False,
                    )
                rec.sudo().activity_schedule(
                    act_type_xmlid='mail.mail_activity_data_todo',
                    date_deadline=fields.Date.context_today(rec),
                    summary=self.env._('Assign Quality Employee for Check-In %s', rec.name),
                    note=self.env._(
                        'Check-In Inspection %s created for %s (%s). Please assign a Quality Employee.',
                        rec.name,
                        rec.appointment_id.name or rec.job_card_id.name or '-',
                        rec.fleet_vehicle_id.display_name or '-',
                    ),
                    user_id=inspector.id,
                )
            if recipients:
                rec.sudo().message_post(body=self.env._(
                    'Check-In Inspection %s created; Quality Inspector (%s) notified to assign a Quality Employee.',
                    rec.name,
                    ', '.join(recipients.mapped('name')),
                ))

    def _notify_employee_checkin_assigned(self):
        """Notify the assigned Quality Employee via email and To-Do activity."""
        template = self.env.ref('automobile_service.mail_template_service_checkin_assigned', raise_if_not_found=False)
        for rec in self:
            employee = rec.quality_user_id
            if not employee:
                continue
            target_email = employee.email or employee.partner_id.email
            if template and target_email:
                rec.company_id._send_automobile_mail(
                    template,
                    rec.id,
                    recipient_partner=employee.partner_id if employee.partner_id.email else None,
                    email_to=None if employee.partner_id.email else target_email,
                    sender_user=self.env.user,
                    force_send=False,
                )
            rec.sudo().activity_schedule(
                act_type_xmlid='mail.mail_activity_data_todo',
                date_deadline=fields.Date.context_today(rec),
                summary=self.env._('Perform Check-In Inspection %s', rec.name),
                note=self.env._(
                    'You have been assigned Check-In Inspection %s for %s (%s).',
                    rec.name,
                    rec.appointment_id.name or rec.job_card_id.name or '-',
                    rec.fleet_vehicle_id.display_name or '-',
                ),
                user_id=employee.id,
            )

    def _notify_inspector_checkin_submitted(self):
        """Notify Quality Inspector that Check-In is submitted and ready to be Marked as Received."""
        inspector_group = self.env.ref('automobile_sales.group_quality_inspector', raise_if_not_found=False)
        for rec in self:
            recipients = self.env['res.users']
            if rec.inspector_id:
                recipients = rec.inspector_id
            elif inspector_group:
                recipients = inspector_group.user_ids.filtered(
                    lambda u: u.active and not u.share and rec.company_id in u.company_ids
                )
            for inspector in recipients:
                rec.sudo().activity_schedule(
                    act_type_xmlid='mail.mail_activity_data_todo',
                    date_deadline=fields.Date.context_today(rec),
                    summary=self.env._('Mark Check-In %s as Received', rec.name),
                    note=self.env._(
                        'Check-In Inspection %s for %s (%s) has been submitted by %s. Review and click Mark as Received.',
                        rec.name,
                        rec.appointment_id.name or rec.job_card_id.name or '-',
                        rec.fleet_vehicle_id.display_name or '-',
                        rec.quality_user_id.name or self.env.user.name,
                    ),
                    user_id=inspector.id,
                )

    def _notify_manager_checkin_received(self):
        """Notify Service Manager(s) via email and To-Do activity that Check-In is Received and ready for Job Card creation."""
        template = self.env.ref('automobile_service.mail_template_service_checkin_verified_manager', raise_if_not_found=False)
        manager_group = self.env.ref('automobile_sales.group_service_manager', raise_if_not_found=False)
        for rec in self:
            if not rec.appointment_id:
                continue
            managers = manager_group.user_ids.filtered(
                lambda u: u.active and not u.share and rec.company_id in u.company_ids
            ) if manager_group else self.env['res.users']
            for manager in managers:
                target_email = manager.email or manager.partner_id.email
                if template and target_email:
                    rec.company_id._send_automobile_mail(
                        template,
                        rec.id,
                        recipient_partner=manager.partner_id if manager.partner_id.email else None,
                        email_to=None if manager.partner_id.email else target_email,
                        sender_user=self.env.user,
                        force_send=False,
                    )
                rec.appointment_id.sudo().activity_schedule(
                    act_type_xmlid='mail.mail_activity_data_todo',
                    date_deadline=fields.Date.context_today(rec),
                    summary=self.env._('Assign Technician & Create Job Card for %s', rec.appointment_id.name),
                    note=self.env._(
                        'Check-In %s is Received/Verified for %s (%s). Assign a Technician and submit the estimation.',
                        rec.name,
                        rec.appointment_id.name,
                        rec.fleet_vehicle_id.display_name or '-',
                    ),
                    user_id=manager.id,
                )

    def _apply_qc_failure(self, disposition, reason):
        self.ensure_one()
        if not self._is_quality_or_service_manager():
            raise AccessError(self.env._('Only a Quality Inspector or Service Manager can apply Final QC failure dispositions.'))
        if disposition == 'override':
            self.with_context(automobile_service_skip_lock=True).write({
                'state': 'delivered',
                'inspector_id': self.env.user.id,
                'failure_disposition': 'override',
                'failure_reason': reason,
                'inspection_date': fields.Datetime.now(),
            })
            self.job_card_id.sudo()._on_final_qc_passed(self)
            return self

        self.with_context(automobile_service_skip_lock=True).write({
            'state': 'cancelled',
            'inspector_id': self.env.user.id,
            'failure_disposition': 'rework',
            'failure_reason': reason,
            'inspection_date': fields.Datetime.now(),
        })
        self.job_card_id.sudo()._on_final_qc_failed(self, reason)
        return self


class AutomobileServiceInspectionLine(models.Model):
    """Individual checklist row for a Service Inspection."""

    _name = 'automobile.service.inspection.line'
    _description = 'Service Inspection Checklist Line'
    _order = 'sequence, id'

    inspection_id = fields.Many2one(
        'automobile.service.inspection',
        string='Inspection',
        required=True,
        ondelete='cascade',
    )
    company_id = fields.Many2one(
        related='inspection_id.company_id',
        store=True,
    )
    sequence = fields.Integer(default=10)
    name = fields.Char(string='Check Item', required=True)
    state = fields.Selection(
        selection=[
            ('pending', 'Pending'),
            ('verified', 'Verified'),
            ('damaged', 'Damaged'),
            ('complete', 'Complete'),
        ],
        string='State',
        default='pending',
        required=True,
        help='Mark each check item as Verified, Damaged, or Complete before submitting the inspection.',
    )
    photo = fields.Binary(
        string='Photo',
        attachment=True,
        help='Upload photo evidence of vehicle condition or defects found during inspection.',
    )
    photo_filename = fields.Char(string='Photo File Name')
    remarks = fields.Char(
        string='Remarks',
        help='Record observations, measurements, or defect details for this check item.',
    )
    verified_by_id = fields.Many2one(
        'res.users',
        string='Verified By',
        readonly=True,
        help='User who last updated the check result on this row.',
    )
    checked_date = fields.Datetime(
        string='Checked On',
        readonly=True,
        help='Timestamp when the check result was recorded.',
    )

    @api.model_create_multi
    def create(self, vals_list):
        now = fields.Datetime.now()
        prepared = []
        for vals in vals_list:
            item = dict(vals)
            if item.get('state') in ('verified', 'damaged', 'complete'):
                item.setdefault('verified_by_id', self.env.user.id)
                item.setdefault('checked_date', now)
            prepared.append(item)
        return super().create(prepared)

    def write(self, vals):
        if not self.env.context.get('automobile_service_skip_lock'):
            if any(line.inspection_id.state in ('received', 'delivered', 'cancelled') for line in self):
                raise AccessError(self.env._('Received, Delivered, or Cancelled inspection lines cannot be modified.'))
        updated = dict(vals)
        if 'state' in updated:
            if updated['state'] in ('verified', 'damaged', 'complete'):
                updated['verified_by_id'] = self.env.user.id
                updated['checked_date'] = fields.Datetime.now()
            else:
                updated['verified_by_id'] = False
                updated['checked_date'] = False
        return super().write(updated)
