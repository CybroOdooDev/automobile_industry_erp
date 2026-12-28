# -*- coding: utf-8 -*-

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
        'automobile.service.job.card',
        string='Service Job Card',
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
            ('in_progress', 'In Progress'),
            ('submitted', 'Submitted'),
            ('received', 'Received'),
            ('complete', 'Complete'),
            ('passed', 'Passed'),
            ('failed', 'Failed'),
        ],
        string='Status',
        default='draft',
        required=True,
        copy=False,
        tracking=True,
        help='Check-In uses Draft -> Assigned -> In Progress -> Submitted -> Received; Final QC uses Draft -> In Progress -> Submitted -> Passed/Failed.',
    )
    quality_user_id = fields.Many2one(
        'res.users',
        string='Assigned Quality Employee',
        domain=lambda self: self._get_quality_team_domain(),
        tracking=True,
        help='Quality Team employee assigned by the Quality Inspector to execute the inspection.',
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
        help='Must be confirmed by the customer before completing Check-In and moving the vehicle to Under Maintenance.',
    )
    customer_signature = fields.Binary(
        string='Customer Signature',
        attachment=True,
        help='Optional customer signature confirming the vehicle check-in condition.',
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
        help='Earlier failed Final QC attempt replaced by this re-inspection.',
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

    @api.depends('line_ids.status')
    def _compute_line_stats(self):
        for inspection in self:
            lines = inspection.line_ids
            inspection.all_lines_checked = bool(lines) and all(l.status != 'pending' for l in lines)
            inspection.has_failed_lines = any(l.status == 'failed' for l in lines)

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
                if any(rec.state in ('received', 'complete', 'passed', 'failed') for rec in self):
                    raise AccessError(self.env._('Received, Completed, or Failed inspections are locked for audit history.'))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        if any(rec.state != 'draft' for rec in self):
            raise UserError(self.env._('Only Draft service inspections can be deleted.'))

    # 9. Action methods
    def _is_quality_or_service_manager(self):
        return (
            self.env.user.has_group('automobile_sales.group_quality_inspector')
            or self.env.user.has_group('automobile_service.automobile_service_group_manager')
        )

    def _is_quality_team_or_service_manager(self):
        return (
            self.env.user.has_group('automobile_sales.group_quality_team')
            or self.env.user.has_group('automobile_service.automobile_service_group_manager')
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
        """Move inspection to In Progress (strictly Assigned -> In Progress by assigned employee for Check-In)."""
        self.ensure_one()
        if self.inspection_type == 'check_in':
            if self.state != 'assigned':
                raise UserError(self.env._('Check-In inspection must be Assigned by a Quality Inspector before starting.'))
            if not self.quality_user_id or self.quality_user_id != self.env.user:
                raise AccessError(self.env._('Only the assigned Quality Employee (%s) can start this Check-In inspection.', self.quality_user_id.name or '-'))
        else:
            if not self._is_quality_team_or_service_manager():
                raise AccessError(self.env._('Only Quality Team employees, Quality Inspectors, or Service Managers can start Final QC.'))
            if self.state not in ('draft', 'assigned'):
                raise UserError(self.env._('Only Draft or Assigned inspections can be started.'))
            if (
                self.state == 'assigned'
                and self.quality_user_id
                and self.quality_user_id != self.env.user
                and not self._is_quality_or_service_manager()
            ):
                raise AccessError(self.env._('This inspection is assigned to %s.', self.quality_user_id.name))
        self.write({
            'state': 'in_progress',
            'technician_id': self.env.user.id,
            'inspection_date': fields.Datetime.now(),
        })
        return True

    def action_submit_checkin(self):
        """Assigned Quality Employee submits completed Check-In inspection to Quality Inspector."""
        self.ensure_one()
        if self.inspection_type != 'check_in':
            raise UserError(self.env._('Only Check-In inspections can use this action.'))
        if self.state != 'in_progress':
            raise UserError(self.env._('Start the Check-In inspection before submitting to the Quality Inspector.'))
        if not self.quality_user_id or self.quality_user_id != self.env.user:
            raise AccessError(self.env._('Only the assigned Quality Employee (%s) can submit this Check-In inspection.', self.quality_user_id.name or '-'))
        if self.line_ids and not self.all_lines_checked:
            raise UserError(self.env._('Please complete all Check-In checklist items before submitting.'))
        if not self.customer_acknowledged:
            raise UserError(self.env._('Customer acknowledgement is required before submitting Check-In.'))
        self.write({
            'state': 'submitted',
            'technician_id': self.env.user.id,
            'inspection_date': fields.Datetime.now(),
        })
        self._notify_inspector_checkin_submitted()
        return True

    def action_mark_received(self):
        """Quality Inspector marks submitted Check-In as Received and moves Fleet Vehicle to Under Maintenance."""
        self.ensure_one()
        if not self._is_quality_or_service_manager():
            raise AccessError(self.env._('Only a Quality Inspector or Service Manager can mark Check-In as Received.'))
        if self.inspection_type != 'check_in':
            raise UserError(self.env._('Only Check-In inspections can be marked as Received.'))
        if self.state != 'submitted':
            raise UserError(self.env._('Check-In inspection must be Submitted by the assigned Quality Employee before marking Received.'))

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
        self.write({
            'state': 'submitted',
            'inspection_date': fields.Datetime.now(),
        })
        return True

    def action_pass_qc(self):
        """Pass Final Service QC and mark Service Job Card Ready for Delivery."""
        self.ensure_one()
        if not self._is_quality_or_service_manager():
            raise AccessError(self.env._('Only a Quality Inspector or Service Manager can pass Final QC.'))
        if self.inspection_type != 'final_qc':
            raise UserError(self.env._('Only Final QC inspections can be marked Passed.'))
        if self.state != 'submitted':
            raise UserError(self.env._('Only Submitted Final QC inspections can be approved.'))
        if self.has_failed_lines:
            raise UserError(self.env._('Cannot pass Final QC while checklist items are Failed. Use Fail / Rework or Manager Override.'))
        self.with_context(automobile_service_skip_lock=True).write({
            'state': 'passed',
            'inspector_id': self.env.user.id,
            'inspection_date': fields.Datetime.now(),
        })
        self.job_card_id.sudo()._on_final_qc_passed(self)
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
        """Notify Service Manager(s) on the Appointment that Check-In is Received and ready for Job Card creation."""
        manager_group = self.env.ref('automobile_service.automobile_service_group_manager', raise_if_not_found=False)
        for rec in self:
            if not rec.appointment_id:
                continue
            managers = manager_group.user_ids.filtered(
                lambda u: u.active and not u.share and rec.company_id in u.company_ids
            ) if manager_group else self.env['res.users']
            for manager in managers:
                rec.appointment_id.sudo().activity_schedule(
                    act_type_xmlid='mail.mail_activity_data_todo',
                    date_deadline=fields.Date.context_today(rec),
                    summary=self.env._('Create Job Card for %s', rec.appointment_id.name),
                    note=self.env._(
                        'Check-In %s is Received for %s (%s). Assign a Technician and click Create Job Card.',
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
                'state': 'passed',
                'inspector_id': self.env.user.id,
                'failure_disposition': 'override',
                'failure_reason': reason,
                'inspection_date': fields.Datetime.now(),
            })
            self.job_card_id.sudo()._on_final_qc_passed(self)
            return self

        self.with_context(automobile_service_skip_lock=True).write({
            'state': 'failed',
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
    status = fields.Selection(
        selection=[
            ('pending', 'Pending'),
            ('passed', 'Passed'),
            ('failed', 'Failed'),
            ('na', 'N/A'),
        ],
        string='Result',
        default='pending',
        required=True,
        help='Mark each check item as Passed, Failed, or N/A before completing Check-In or submitting Final QC.',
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
            if item.get('status') in ('passed', 'failed', 'na'):
                item.setdefault('verified_by_id', self.env.user.id)
                item.setdefault('checked_date', now)
            prepared.append(item)
        return super().create(prepared)

    def write(self, vals):
        if not self.env.context.get('automobile_service_skip_lock'):
            if any(line.inspection_id.state in ('received', 'complete', 'passed', 'failed') for line in self):
                raise AccessError(self.env._('Received, Completed, or Failed inspection lines cannot be modified.'))
            for line in self:
                insp = line.inspection_id
                if (
                    insp.inspection_type == 'check_in'
                    and insp.state == 'in_progress'
                    and insp.quality_user_id
                    and insp.quality_user_id != self.env.user
                    and not self.env.user.has_group('automobile_service.automobile_service_group_manager')
                ):
                    raise AccessError(self.env._('Only the assigned Quality Employee (%s) can update Check-In checklist items.', insp.quality_user_id.name))
        updated = dict(vals)
        if 'status' in updated:
            if updated['status'] in ('passed', 'failed', 'na'):
                updated['verified_by_id'] = self.env.user.id
                updated['checked_date'] = fields.Datetime.now()
            else:
                updated['verified_by_id'] = False
                updated['checked_date'] = False
        return super().write(updated)
