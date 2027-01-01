# -*- coding: utf-8 -*-

from datetime import timedelta
import uuid

from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


_JOB_CARD_SYSTEM_FIELDS = frozenset({
    'message_main_attachment_id',
    'message_follower_ids',
    'message_ids',
    'activity_ids',
})


class AutomobileServiceJobCard(models.Model):
    """Central workshop Service Card coordinating check-in, estimates, repairs, QC, billing and handover."""

    _name = 'service.card'
    _description = 'Service Card'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'automobile.kanban.fold.mixin']
    _order = 'id desc'

    # 3. Field declarations
    name = fields.Char(
        string='Service Card Reference',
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
        tracking=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='company_id.currency_id',
        store=True,
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('assigned', 'Assigned'),
            ('submitted', 'Submitted to Manager'),
            ('sent', 'Sent'),
            ('accepted', 'Accepted'),
            ('rejected', 'Rejected'),
            ('in_service', 'In Service'),
            ('complete', 'Complete'),
            ('cancelled', 'Cancel'),
        ],
        string='Status',
        default='draft',
        required=True,
        copy=False,
        tracking=True,
        group_expand='_expand_states',
        help='Lifecycle status of the Service Card from intake through estimation, repair, QC, and completion.',
    )
    appointment_id = fields.Many2one(
        'automobile.service.appointment',
        string='Service Appointment',
        copy=False,
        tracking=True,
        help='Originating scheduled Service Appointment, if booked prior to arrival.',
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        required=True,
        tracking=True,
        help='Vehicle owner or billing customer for this Service Job Card.',
    )
    customer_email = fields.Char(related='partner_id.email', string='Customer Email', readonly=True)
    customer_phone = fields.Char(related='partner_id.phone', string='Customer Phone', readonly=True)
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Vehicle',
        required=True,
        domain="[('vehicle_role', 'in', ('customer_sold', 'customer_external', 'demo_test_drive', 'internal_fleet')), ('customer_id', '=?', partner_id)]",
        tracking=True,
        help='Specific Fleet Vehicle (VIN / Plate) undergoing service, filtered to the selected customer.',
    )
    vin_sn = fields.Char(related='fleet_vehicle_id.vin_sn', string='VIN / Chassis No.', store=True, readonly=True)
    license_plate = fields.Char(related='fleet_vehicle_id.license_plate', string='License Plate', readonly=True)
    model_id = fields.Many2one(related='fleet_vehicle_id.model_id', string='Vehicle Model', readonly=True)
    sale_order_id = fields.Many2one(
        related='fleet_vehicle_id.sale_order_id',
        string='Origin Sales Order',
        readonly=True,
        help='Original dealership vehicle Sales Order, when the vehicle was sold by this dealership.',
    )
    previous_fleet_state_id = fields.Many2one(
        'fleet.vehicle.state',
        string='Previous Vehicle Stage',
        copy=False,
        help='Fleet stage stored when Check-In moves the vehicle to Under Maintenance so it can be restored on handover.',
    )
    request_mode = fields.Selection(
        selection=[
            ('service', 'Service (Service Plan)'),
            ('repair', 'Repair (Complaints)'),
        ],
        string='Request Category',
        default='service',
        required=True,
        tracking=True,
        help='Service executes a configured Service Plan directly after Check-In; Repair inspects complaints and obtains customer estimate approval first.',
    )
    service_type = fields.Selection(
        selection=[
            ('periodic', 'Periodic Maintenance'),
            ('running_repair', 'Running Repair'),
            ('warranty', 'Warranty Service'),
            ('free_service', 'Free Service'),
            ('body_accident', 'Body & Accident'),
        ],
        string='Service Type',
        default='periodic',
        required=True,
        tracking=True,
        help='Primary service classification for workshop planning and history tracking.',
    )
    service_plan_id = fields.Many2one(
        'automobile.service.plan',
        string='Service Plan',
        tracking=True,
        help='Configured Service Plan whose job instructions are executed on the Repair Order.',
    )
    free_service_line_id = fields.Many2one(
        'automobile.vehicle.free.service',
        string='Free Service Milestone',
        copy=False,
        help='Vehicle free service milestone fulfilled when this Service Job Card is delivered.',
    )
    advisor_id = fields.Many2one(
        'res.users',
        string='Service Advisor',
        default=lambda self: self.env.user,
        required=True,
        tracking=True,
        help='Service advisor managing customer estimates, approvals, invoicing, and handover.',
    )
    technician_id = fields.Many2one(
        'res.users',
        string='Assigned Technician',
        tracking=True,
        help='Lead technician assigned by the Service Manager to inspect complaints, prepare estimates, and execute repairs.',
    )
    supervisor_id = fields.Many2one(
        'res.users',
        string='Workshop Supervisor',
        tracking=True,
        help='Workshop supervisor overseeing technician allocation and execution.',
    )
    odometer_in = fields.Float(
        string='Odometer In (km)',
        tracking=True,
        help='Vehicle odometer reading in kilometres recorded at reception.',
    )
    odometer_out = fields.Float(
        string='Odometer Out (km)',
        tracking=True,
        help='Final odometer reading at delivery; updates the Fleet Vehicle service history on handover.',
    )
    fuel_level = fields.Selection(
        selection=[
            ('empty', 'Empty'),
            ('quarter', '1/4 Tank'),
            ('half', '1/2 Tank'),
            ('three_quarter', '3/4 Tank'),
            ('full', 'Full Tank'),
        ],
        string='Fuel Level In',
        default='half',
        tracking=True,
        help='Fuel level noted when the vehicle was received into the workshop.',
    )
    received_date = fields.Datetime(string='Received On', readonly=True, copy=False, tracking=True)
    promised_delivery_date = fields.Datetime(
        string='Promised Delivery',
        tracking=True,
        help='Target delivery date and time promised to the customer.',
    )
    actual_delivery_date = fields.Datetime(string='Delivered On', readonly=True, copy=False, tracking=True)

    # Operational Flags (kept separate from state)
    is_waiting_parts = fields.Boolean(
        string='Waiting for Parts',
        compute='_compute_operational_flags',
        help='Automatically enabled while any confirmed workshop Repair Order lacks available spare part stock.',
    )
    is_rework = fields.Boolean(
        string='Rework Required',
        default=False,
        copy=False,
        tracking=True,
        help='Indicates Final Quality Check failed and the vehicle returned to the workshop for rework.',
    )
    estimate_submitted = fields.Boolean(
        string='Estimate Report Submitted',
        default=False,
        copy=False,
        tracking=True,
        help='Indicates the assigned Technician has submitted the complaint inspection estimate to the Service Manager.',
    )
    payment_status = fields.Selection(
        selection=[
            ('not_invoiced', 'Not Invoiced'),
            ('invoiced_unpaid', 'Awaiting Payment'),
            ('partial', 'Partially Paid'),
            ('paid', 'Paid'),
            ('credit_authorized', 'Credit Authorized'),
        ],
        string='Payment Status',
        compute='_compute_payment_status',
        compute_sudo=True,
        help='Payment clearance state from linked Repair Order invoices; Paid or Credit Authorized is required for handover.',
    )

    # Approval tracking
    needs_internal_approval = fields.Boolean(
        string='Requires Manager Approval',
        compute='_compute_approval_requirements',
        help='True when line discount, estimated total, or Technician Repair Estimate requires Service Manager review.',
    )
    internal_approval_state = fields.Selection(
        selection=[
            ('not_required', 'Not Required'),
            ('pending', 'Pending Manager Approval'),
            ('approved', 'Approved'),
            ('rejected', 'Rejected'),
        ],
        string='Internal Approval',
        default='not_required',
        copy=False,
        tracking=True,
        help='Status of Service Manager review before sending the estimate to the customer.',
    )
    customer_approval_state = fields.Selection(
        selection=[
            ('pending', 'Pending Customer'),
            ('approved', 'Approved'),
            ('partially_approved', 'Partially Approved'),
            ('rejected', 'Rejected'),
        ],
        string='Customer Approval',
        default='pending',
        copy=False,
        tracking=True,
        help='Overall outcome of the customer estimate decision (via portal link or backend recording).',
    )
    revision_number = fields.Integer(
        string='Estimate Revision',
        default=1,
        copy=False,
        help='Estimate revision counter incremented whenever a rejected estimate is resubmitted.',
    )
    portal_access_token = fields.Char(string='Portal Access Token', copy=False)

    # Credit release
    credit_release_approved = fields.Boolean(
        string='Credit Release Approved',
        copy=False,
        tracking=True,
        help='Set when a Service Manager authorizes vehicle handover prior to full invoice settlement.',
    )
    credit_approved_by_id = fields.Many2one('res.users', string='Credit Approved By', readonly=True, copy=False)
    credit_release_reason = fields.Text(string='Credit Release Reason', readonly=True, copy=False)

    # Related child records
    is_service_manager = fields.Boolean(
        compute='_compute_is_service_manager',
        help='Technical flag indicating whether the current user belongs to Service Manager.',
    )
    checkin_received = fields.Boolean(
        string='Check-In Received',
        compute='_compute_checkin_received',
        help='True when a linked Check-In Inspection has reached Received state.',
    )
    line_ids = fields.One2many(
        'service.card.line',
        'job_card_id',
        string='All Lines',
    )
    service_line_ids = fields.One2many(
        'service.card.line',
        'job_card_id',
        string='Service Lines',
    )
    complaint_summary = fields.Text(
        string='Customer Complaint Summary',
        tracking=True,
        help='Overall summary of customer complaints or symptoms.',
    )
    complaint_line_ids = fields.One2many(
        'service.card.complaint',
        'card_id',
        string='Customer Complaint Lines',
        help='Structured list of customer complaints captured when Request Category is Repair.',
    )
    inspection_ids = fields.One2many(
        'automobile.service.inspection',
        'job_card_id',
        string='Inspections',
    )
    repair_order_ids = fields.One2many(
        'repair.order',
        'automobile_service_job_card_id',
        string='Repair Orders',
    )
    service_fee_repair_service_line_id = fields.Many2one(
        'repair.service.line',
        string='Service Fee Repair Line',
        readonly=True,
        copy=False,
    )
    invoice_ids = fields.Many2many(
        'account.move',
        string='Invoices',
        compute='_compute_invoices',
        compute_sudo=True,
    )

    # Monetary totals & counts
    estimated_labour_total = fields.Monetary(
        string='Estimated Labour',
        currency_field='currency_id',
        compute='_compute_totals',
        store=True,
    )
    estimated_parts_total = fields.Monetary(
        string='Estimated Parts',
        currency_field='currency_id',
        compute='_compute_totals',
        store=True,
    )
    estimated_total = fields.Monetary(
        string='Estimated Total',
        currency_field='currency_id',
        compute='_compute_totals',
        store=True,
    )
    approved_total = fields.Monetary(
        string='Approved Customer Total',
        currency_field='currency_id',
        compute='_compute_totals',
        store=True,
    )
    invoiced_amount = fields.Monetary(
        string='Invoiced Amount',
        currency_field='currency_id',
        compute='_compute_invoices',
        compute_sudo=True,
    )
    amount_residual = fields.Monetary(
        string='Amount Due',
        currency_field='currency_id',
        compute='_compute_invoices',
        compute_sudo=True,
    )
    inspection_count = fields.Integer(compute='_compute_counts')
    repair_order_count = fields.Integer(compute='_compute_counts')
    invoice_count = fields.Integer(compute='_compute_invoice_count', compute_sudo=True)
    notes = fields.Text(string='Workshop & Estimate Notes')

    # 5. Compute methods
    @api.depends(
        'request_mode',
        'service_type',
        'service_plan_id.plan_price',
        'line_ids.line_type',
        'line_ids.charge_type',
        'line_ids.price_subtotal',
        'line_ids.customer_approval_state',
    )
    def _compute_totals(self):
        for job in self:
            work_lines = job.line_ids.filtered(lambda l: not l.display_type and l.line_type in ('labour', 'part'))
            billable = work_lines.filtered(lambda l: l.charge_type == 'customer')
            plan_product = job.service_plan_id.service_product_id if job.service_plan_id else False
            has_plan_line = bool(
                plan_product
                and any(l.product_id == plan_product for l in billable.filtered(lambda l: l.line_type == 'labour'))
            )
            plan_fee = (
                job.service_plan_id.plan_price or 0.0
                if (
                    job.request_mode == 'service'
                    and job.service_type != 'free_service'
                    and job.service_plan_id
                    and not has_plan_line
                )
                else 0.0
            )
            job.estimated_labour_total = plan_fee + sum(billable.filtered(lambda l: l.line_type == 'labour').mapped('price_subtotal'))
            job.estimated_parts_total = sum(billable.filtered(lambda l: l.line_type == 'part').mapped('price_subtotal'))
            job.estimated_total = job.estimated_labour_total + job.estimated_parts_total
            job.approved_total = plan_fee + sum(
                billable.filtered(lambda l: l.customer_approval_state == 'approved').mapped('price_subtotal')
            )

    def _compute_approval_requirements(self):
        for job in self:
            job.needs_internal_approval = False

    @api.depends('repair_order_ids.state', 'repair_order_ids.is_parts_available', 'repair_order_ids.move_ids')
    def _compute_operational_flags(self):
        for job in self:
            open_repairs = job.repair_order_ids.filtered(lambda r: r.state == 'confirmed' and r.move_ids)
            job.is_waiting_parts = any(not r.is_parts_available for r in open_repairs)

    @api.depends('repair_order_ids.invoice_ids.state', 'repair_order_ids.invoice_ids.payment_state', 'repair_order_ids.invoice_ids.amount_total', 'repair_order_ids.invoice_ids.amount_residual')
    def _compute_invoices(self):
        for job in self.sudo():
            invoices = job.repair_order_ids.mapped('invoice_ids').filtered(lambda m: m.move_type == 'out_invoice' and m.state != 'cancel')
            job.invoice_ids = invoices
            job.invoiced_amount = sum(invoices.mapped('amount_total'))
            job.amount_residual = sum(invoices.filtered(lambda m: m.state == 'posted').mapped('amount_residual'))

    @api.depends('repair_order_ids.invoice_ids.state', 'repair_order_ids.invoice_ids.payment_state', 'credit_release_approved')
    def _compute_payment_status(self):
        for job in self:
            if job.credit_release_approved:
                job.payment_status = 'credit_authorized'
                continue
            invoices = job.invoice_ids
            if not invoices:
                job.payment_status = 'not_invoiced'
                continue
            posted = invoices.filtered(lambda m: m.state == 'posted')
            if not posted:
                job.payment_status = 'invoiced_unpaid'
            elif all(m.payment_state in ('paid', 'in_payment') for m in posted):
                job.payment_status = 'paid'
            elif any(m.amount_residual < m.amount_total for m in posted):
                job.payment_status = 'partial'
            else:
                job.payment_status = 'invoiced_unpaid'

    def _compute_is_service_manager(self):
        is_mgr = self.env.user.has_group('automobile_sales.group_service_manager')
        for job in self:
            job.is_service_manager = is_mgr

    @api.depends('inspection_ids.state', 'inspection_ids.inspection_type', 'appointment_id.checkin_inspection_id.state')
    def _compute_checkin_received(self):
        for job in self:
            has_received = any(
                i.inspection_type == 'check_in' and i.state == 'received'
                for i in job.inspection_ids
            )
            if not has_received and job.appointment_id and job.appointment_id.checkin_inspection_id:
                has_received = job.appointment_id.checkin_inspection_id.state == 'received'
            job.checkin_received = has_received

    @api.depends('inspection_ids', 'repair_order_ids')
    def _compute_counts(self):
        for job in self:
            job.inspection_count = len(job.inspection_ids)
            job.repair_order_count = len(job.repair_order_ids)

    @api.depends('repair_order_ids.invoice_ids')
    def _compute_invoice_count(self):
        for job in self:
            job.invoice_count = len(job.invoice_ids)

    # 6. Selection methods
    @api.model
    def _expand_states(self, values, domain):
        return [key for key, _label in self._fields['state'].selection]

    # 7. Constraints & onchanges
    @api.constrains('fleet_vehicle_id', 'company_id')
    def _check_external_vehicle_allowed(self):
        for job in self:
            vehicle = job.fleet_vehicle_id
            if (
                vehicle
                and vehicle.vehicle_role == 'customer_external'
                and not job.company_id.service_allow_external_vehicles
            ):
                raise ValidationError(self.env._(
                    'Servicing external vehicles is disabled in Dealership Settings for company %s.',
                    job.company_id.name,
                ))

    @api.constrains('odometer_in', 'odometer_out')
    def _check_odometer_readings(self):
        for job in self:
            if job.odometer_in < 0 or job.odometer_out < 0:
                raise ValidationError(self.env._('Odometer readings cannot be negative.'))
            if job.odometer_out and job.odometer_out < job.odometer_in:
                raise ValidationError(self.env._('Odometer Out cannot be lower than Odometer In.'))

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        FleetVehicle = self.env['fleet.vehicle']
        for job in self:
            if not job.partner_id:
                continue
            if job.fleet_vehicle_id and job.fleet_vehicle_id.customer_id and job.fleet_vehicle_id.customer_id != job.partner_id:
                job.fleet_vehicle_id = False
            if not job.fleet_vehicle_id:
                matches = FleetVehicle.search([
                    ('vehicle_role', 'in', ('customer_sold', 'customer_external', 'demo_test_drive', 'internal_fleet')),
                    ('customer_id', '=', job.partner_id.id),
                ], limit=2)
                if len(matches) == 1:
                    job.fleet_vehicle_id = matches

    @api.onchange('fleet_vehicle_id')
    def _onchange_fleet_vehicle_id(self):
        for job in self:
            if job.fleet_vehicle_id:
                if job.fleet_vehicle_id.customer_id and not job.partner_id:
                    job.partner_id = job.fleet_vehicle_id.customer_id
                if not job.odometer_in and job.fleet_vehicle_id.odometer:
                    job.odometer_in = job.fleet_vehicle_id.odometer

    @api.onchange('service_plan_id', 'service_type')
    def _onchange_service_plan_id(self):
        for job in self:
            if job.request_mode == 'service' and job.service_plan_id and not job.line_ids and job.state == 'draft':
                plan = job.service_plan_id
                if plan.service_product_id:
                    job.line_ids = [
                        Command.create({
                            'sequence': 5,
                            'line_type': 'labour',
                            'product_id': plan.service_product_id.id,
                            'name': plan.service_product_id.display_name or plan.name,
                            'instructions': self.env._('Service Plan Package: %s', plan.name),
                            'product_uom_qty': 1.0,
                            'uom_id': plan.service_product_id.uom_id.id,
                            'price_unit': 0.0 if job.service_type == 'free_service' else (plan.plan_price or 0.0),
                            'charge_type': 'free_service' if job.service_type == 'free_service' else 'customer',
                            'planned_hours': plan.estimated_duration or 0.0,
                            'customer_approval_state': 'approved',
                        })
                    ]

    # 8. CRUD overrides
    def _auto_init(self):
        res = super()._auto_init()
        self.env.cr.execute(
            "UPDATE ir_sequence SET code = %s, prefix = %s WHERE code IN (%s, %s) AND prefix = %s",
            ('service.card', 'SC/%(year)s/', 'service.card', 'automobile.service.job.card', 'SJC/%(year)s/'),
        )
        return res

    @api.model_create_multi
    def create(self, vals_list):
        Sequence = self.env['ir.sequence']
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == self.env._('New'):
                vals['name'] = Sequence.next_by_code('service.card') or self.env._('New')
            if not vals.get('portal_access_token'):
                vals['portal_access_token'] = str(uuid.uuid4())
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.context.get('automobile_service_skip_lock'):
            if set(vals) - _JOB_CARD_SYSTEM_FIELDS:
                if any(job.state in ('complete', 'cancelled') for job in self):
                    if not self.env.user.has_group('automobile_sales.group_service_manager'):
                        raise AccessError(self.env._('Completed or Cancelled Service Cards cannot be modified.'))
        reassigned = self.env['service.card']
        if 'technician_id' in vals and vals['technician_id']:
            reassigned = self.filtered(lambda j: j.state != 'draft' and j.technician_id.id != vals['technician_id'])
        res = super().write(vals)
        if reassigned:
            reassigned._notify_technician_assigned()
        return res

    def _notify_technician_assigned(self):
        """Notify assigned Technician via email and To-Do activity with Service Card reference."""
        template = self.env.ref('automobile_service.mail_template_service_job_card_technician_assigned', raise_if_not_found=False)
        for job in self:
            tech = job.technician_id
            if not tech:
                continue
            target_email = tech.email or tech.partner_id.email
            if template and target_email:
                job.company_id._send_automobile_mail(
                    template,
                    job.id,
                    recipient_partner=tech.partner_id if tech.partner_id.email else None,
                    email_to=None if tech.partner_id.email else target_email,
                    sender_user=self.env.user,
                    force_send=False,
                )
            job.sudo().activity_schedule(
                act_type_xmlid='mail.mail_activity_data_todo',
                date_deadline=fields.Date.context_today(job),
                summary=self.env._('Submit Estimate for Job Card %s', job.name),
                note=self.env._(
                    'You have been assigned Service Job Card %s for %s. Please complete and submit the estimate ASAP.',
                    job.name,
                    job.fleet_vehicle_id.display_name or '-',
                ),
                user_id=tech.id,
            )

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        if any(job.state != 'draft' for job in self):
            raise UserError(self.env._('Only Draft Service Job Cards can be deleted.'))

    # 9. Action methods
    def action_create_checkin_inspection(self):
        """Create or open the Check-In reception inspection for this Service Job Card."""
        self.ensure_one()
        checkin = self.inspection_ids.filtered(lambda i: i.inspection_type == 'check_in')[:1]
        if not checkin and self.appointment_id and self.appointment_id.checkin_inspection_id:
            checkin = self.appointment_id.checkin_inspection_id
            checkin.with_context(automobile_service_skip_lock=True).sudo().write({'job_card_id': self.id})
        if not checkin:
            checkin = self.env['automobile.service.inspection'].create({
                'company_id': self.company_id.id,
                'job_card_id': self.id,
                'appointment_id': self.appointment_id.id if self.appointment_id else False,
                'inspection_type': 'check_in',
                'odometer_reading': self.odometer_in,
                'fuel_level': self.fuel_level,
            })
        return {
            'name': self.env._('Check-In Inspection'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.service.inspection',
            'res_id': checkin.id,
            'view_mode': 'form',
        }

    def action_assign_technician(self):
        """Assign technician after Check-In is Received, move Service Card to Assigned, and notify technician."""
        self.ensure_one()
        if self.state != 'draft':
            raise UserError(self.env._('Only Draft Service Cards can be assigned to a technician.'))
        checkin = self.inspection_ids.filtered(
            lambda i: i.inspection_type == 'check_in' and i.state == 'received'
        )
        if not checkin and self.appointment_id and self.appointment_id.checkin_inspection_id.state == 'received':
            checkin = self.appointment_id.checkin_inspection_id
        if not checkin:
            raise UserError(self.env._('Check-In Inspection must be Marked as Received by the Quality Inspector first.'))
        if not self.technician_id:
            raise UserError(self.env._('Please select an Assigned Technician first.'))
        self.with_context(automobile_service_skip_lock=True).write({
            'state': 'assigned',
            'received_date': self.received_date or fields.Datetime.now(),
        })
        self._notify_technician_assigned()
        return True

    def action_mark_received(self):
        """Backward-compatible alias for assigning technician after Check-In is Received."""
        return self.action_assign_technician()

    def action_submit_estimate(self):
        """Assigned Technician submits inspection report (parts & services) to Service Manager."""
        self.ensure_one()
        if (
            self.technician_id
            and self.technician_id != self.env.user
            and not self.env.user.has_group('automobile_sales.group_service_manager')
        ):
            raise AccessError(self.env._('Only the assigned Technician (%s) or a Service Manager can submit this report.', self.technician_id.name))
        if self.state not in ('assigned', 'rejected', 'draft'):
            raise UserError(self.env._('Service Card must be Assigned or Rejected before submitting the technician report.'))
        if self.state == 'draft':
            checkin = self.inspection_ids.filtered(
                lambda i: i.inspection_type == 'check_in' and i.state == 'received'
            )
            if not checkin and self.appointment_id and self.appointment_id.checkin_inspection_id.state == 'received':
                checkin = self.appointment_id.checkin_inspection_id
            if not checkin:
                raise UserError(self.env._('Vehicle Check-In must be Received before submitting the technician report.'))
        work_lines = self.line_ids.filtered(lambda l: l.line_type in ('labour', 'part'))
        if not work_lines:
            raise UserError(self.env._('Add at least one Labour or Part line before submitting the technician report.'))
        if self.internal_approval_state == 'rejected' or self.customer_approval_state == 'rejected':
            self.revision_number += 1
            work_lines.filtered(lambda l: not l.repair_order_id).write({
                'customer_approval_state': 'pending',
                'revision_number': self.revision_number,
            })
        self.write({
            'estimate_submitted': True,
            'state': 'submitted',
            'internal_approval_state': 'pending',
            'customer_approval_state': 'pending',
        })
        self.message_post(body=self.env._('Technician report submitted to Service Manager.'))
        self._notify_manager_report_submitted()
        return True

    def action_submit_additional_work(self):
        """Technician submits extra faults found during repair for Manager and Customer approval."""
        self.ensure_one()
        if (
            self.technician_id
            and self.technician_id != self.env.user
            and not self.env.user.has_group('automobile_sales.group_service_manager')
        ):
            raise AccessError(self.env._('Only the assigned Technician (%s) or a Service Manager can submit extra faults.', self.technician_id.name))
        if self.state != 'in_service':
            raise UserError(self.env._('Extra faults can only be submitted while the Service Card is In Service.'))
        extra_lines = self.line_ids.filtered(
            lambda l: l.line_type in ('labour', 'part') and l.work_scope == 'additional' and not l.repair_order_id
        )
        if not extra_lines:
            raise UserError(self.env._('Add Additional Work (Labour or Part) lines before submitting extra faults for approval.'))
        self.revision_number += 1
        extra_lines.write({
            'customer_approval_state': 'pending',
            'revision_number': self.revision_number,
        })
        self.write({
            'internal_approval_state': 'pending',
            'customer_approval_state': 'pending',
        })
        self.message_post(body=self.env._('Extra faults submitted to Service Manager for approval.'))
        self._notify_manager_report_submitted()
        return True

    def action_request_approval(self):
        """Submit report for mandatory Service Manager approval, or re-send customer estimate if already approved."""
        self.ensure_one()
        if self.internal_approval_state != 'approved':
            return self.action_submit_estimate()
        if self.state not in ('submitted', 'sent', 'accepted', 'in_service'):
            raise UserError(self.env._('Service Card must be submitted, sent, accepted, or in service to send estimate.'))
        self._send_customer_estimate()
        return True

    def action_internal_approve(self):
        """Service Manager approves technician report / extra faults and sends estimate to customer."""
        self.ensure_one()
        if not self.env.user.has_group('automobile_sales.group_service_manager'):
            raise AccessError(self.env._('Only a Service Manager can approve reports and send them to the customer.'))
        if self.internal_approval_state != 'pending':
            raise UserError(self.env._('This Service Job Card is not awaiting Service Manager approval.'))
        self.internal_approval_state = 'approved'
        self._send_customer_estimate()
        return True

    def action_internal_reject(self):
        """Open rejection reason dialog for internal or customer rejection."""
        self.ensure_one()
        return {
            'name': self.env._('Reject Service Estimate'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.service.job.card.reject',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_job_card_id': self.id,
                'default_rejection_scope': 'internal' if self.internal_approval_state == 'pending' else 'customer',
            },
        }

    def action_approve_all_lines_backend(self):
        """Convenience action for advisor to record full customer approval manually."""
        self.ensure_one()
        if self.internal_approval_state == 'pending':
            raise UserError(self.env._('Service Manager internal approval must be completed first.'))
        work_lines = self.line_ids.filtered(lambda l: l.line_type in ('labour', 'part'))
        if not work_lines:
            raise UserError(self.env._('No work lines found to approve.'))
        decisions = {line.id: 'approved' for line in work_lines}
        self._apply_customer_decisions(decisions, source='backend', note=self.env._('Approved by customer via Service Advisor.'))
        return True

    def action_assign_repair_employee_and_start(self):
        """Backward-compatible alias for starting service."""
        return self.action_start_repair()

    def action_start_service(self):
        """Start Service after customer approval and generate Repair Order(s)."""
        return self.action_start_repair()

    def action_start_repair(self):
        """Generate or update Repair Orders for Manager- and Customer-approved lines only and move to In Service."""
        self.ensure_one()
        if self.state not in ('accepted', 'in_service'):
            raise UserError(self.env._('Customer estimate must be Accepted before starting service.'))
        if self.internal_approval_state != 'approved':
            raise UserError(self.env._('Service Manager approval is required before starting service.'))
        if self.customer_approval_state not in ('approved', 'partially_approved'):
            raise UserError(self.env._('Customer approval is required before starting service.'))

        approved_lines = self.line_ids.filtered(
            lambda l: l.line_type in ('labour', 'part')
            and l.customer_approval_state == 'approved'
            and not l.repair_order_id
        )
        if not approved_lines and not self.repair_order_ids:
            raise UserError(self.env._('At least one approved Labour or Part line is required to start service.'))
        if approved_lines:
            self._create_repair_orders_for_lines(approved_lines)

        self.write({
            'state': 'in_service',
            'is_rework': False,
        })
        return True

    def action_send_to_qc(self):
        """Finish repairs if needed and ensure a Final Service QC inspection exists."""
        self.ensure_one()
        if self.state != 'in_service':
            raise UserError(self.env._('Only In Service cards can enter Final Quality Check.'))
        open_repairs = self.repair_order_ids.filtered(lambda r: r.state not in ('done', 'cancel'))
        if open_repairs:
            raise UserError(self.env._('Complete or cancel all open Repair Orders before starting Final Quality Check.'))
        qc = self._ensure_final_qc_inspection()
        return {
            'name': self.env._('Final Quality Check'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.service.inspection',
            'res_id': qc.id,
            'view_mode': 'form',
        }

    def action_create_invoice(self):
        """Create customer invoices directly from completed Repair Orders once Final QC is Delivered."""
        self.ensure_one()
        if not (
            self.env.user.has_group('automobile_service.automobile_service_group_advisor')
            or self.env.user.has_group('automobile_sales.group_service_manager')
            or self.env.user.has_group('account.group_account_invoice')
        ):
            raise AccessError(self.env._('Only Service Advisors, Service Managers, or Accounting users can create service invoices.'))
        if self.state != 'in_service':
            raise UserError(self.env._('Invoices can only be created while the Service Card is In Service.'))
        passed_qc = self.inspection_ids.filtered(lambda i: i.inspection_type == 'final_qc' and i.state == 'delivered')
        if not passed_qc:
            raise UserError(self.env._('Invoices can only be created after Final QC is Marked as Delivered.'))
        if self.invoice_ids:
            raise UserError(self.env._('An invoice already exists for this Service Card.'))
        done_repairs = self.repair_order_ids.filtered(lambda r: r.state == 'done')
        if not done_repairs:
            raise UserError(self.env._('No completed Repair Orders found to invoice.'))
        created = False
        for repair in done_repairs:
            if repair.can_create_sale_or_invoice or repair.can_create_extra_invoice:
                repair.sudo().action_create_invoice()
                self.sudo()._sync_invoice_discounts_from_service_lines(repair)
                created = True
        if not created and not self.invoice_ids:
            raise UserError(self.env._('No unbilled lines remain on the Repair Orders.'))
        return self.action_view_invoices()

    def action_authorize_credit_release(self):
        """Open manager authorization dialog to release a vehicle on credit."""
        self.ensure_one()
        if not self.company_id.service_allow_credit_release:
            raise UserError(self.env._('Credit release is disabled in Dealership Settings.'))
        if not self.env.user.has_group('automobile_sales.group_service_manager'):
            raise AccessError(self.env._('Only a Service Manager can authorize credit release.'))
        return {
            'name': self.env._('Authorize Credit Release'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.service.job.card.credit.release',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_job_card_id': self.id},
        }

    def action_complete(self):
        """Mark Service Card Complete after Final QC and payment/credit gate."""
        return self.action_deliver_vehicle()

    def action_deliver_vehicle(self):
        """Verify QC pass & payment/credit gate, hand over vehicle, restore fleet stage, and update free/service history."""
        self.ensure_one()
        if self.state != 'in_service':
            raise UserError(self.env._('Service Card must be In Service with a Delivered Final Quality Check before completion.'))
        passed_qc = self.inspection_ids.filtered(lambda i: i.inspection_type == 'final_qc' and i.state == 'delivered')
        if not passed_qc:
            raise UserError(self.env._('A Delivered Final Quality Check inspection is required before handover.'))
        blockers = self._get_delivery_blockers()
        if blockers:
            raise UserError(self.env._('Handover blocked:\n- %s', '\n- '.join(blockers)))

        now = fields.Datetime.now()
        latest_qc = passed_qc[:1]
        out_odo = self.odometer_out or latest_qc.road_test_odometer or self.odometer_in
        self.with_context(automobile_service_skip_lock=True).write({
            'state': 'complete',
            'actual_delivery_date': now,
            'odometer_out': out_odo,
        })
        self._update_vehicle_service_history(out_odo)
        if self.free_service_line_id:
            self.free_service_line_id.sudo()._mark_free_service_done(
                done_date=fields.Date.context_today(self),
                job_card=self,
            )
        return True

    def action_cancel(self):
        """Cancel Service Card and any non-done repair orders."""
        for job in self:
            if job.state == 'complete':
                raise UserError(self.env._('Completed Service Cards cannot be cancelled.'))
            if any(r.state == 'done' for r in job.repair_order_ids):
                raise UserError(self.env._('Cannot cancel a Service Card that already has completed Repair Orders.'))
            job.repair_order_ids.filtered(lambda r: r.state != 'cancel').action_repair_cancel()
            job.with_context(automobile_service_skip_lock=True).write({'state': 'cancelled'})
        return True

    def action_view_inspections(self):
        """Open inspections linked to this Service Job Card."""
        self.ensure_one()
        return {
            'name': self.env._('Service Inspections'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.service.inspection',
            'view_mode': 'list,form',
            'domain': [('job_card_id', '=', self.id)],
            'context': {'default_job_card_id': self.id},
        }

    def action_view_repair_orders(self):
        """Open Repair Orders linked to this Service Job Card."""
        self.ensure_one()
        action = {
            'name': self.env._('Workshop Repair Orders'),
            'type': 'ir.actions.act_window',
            'res_model': 'repair.order',
            'domain': [('automobile_service_job_card_id', '=', self.id)],
            'context': {'create': False},
        }
        if len(self.repair_order_ids) == 1:
            action.update({'view_mode': 'form', 'res_id': self.repair_order_ids.id})
        else:
            action['view_mode'] = 'list,form'
        return action

    def action_view_invoices(self):
        """Open Customer Invoices linked to this Service Job Card's repairs."""
        self.ensure_one()
        action = {
            'name': self.env._('Service Invoices'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'domain': [('id', 'in', self.invoice_ids.ids)],
            'context': {'create': False},
        }
        if len(self.invoice_ids) == 1:
            action.update({'view_mode': 'form', 'res_id': self.invoice_ids.id})
        else:
            action['view_mode'] = 'list,form'
        return action

    # 10. Other business methods (extendable hooks)
    def _get_approval_thresholds(self):
        """Return configurable internal approval limits (extendable hook)."""
        self.ensure_one()
        return {
            'discount_limit': 0.0,
            'amount_limit': 0.0,
        }

    def _get_delivery_blockers(self):
        """Return list of blocking reasons preventing vehicle handover."""
        self.ensure_one()
        blockers = []
        if self.approved_total > 0.01 and self.payment_status not in ('paid', 'credit_authorized'):
            blockers.append(self.env._('Invoice must be fully Paid or authorized for Credit Release before handover.'))
        return blockers

    def _get_portal_estimate_url(self):
        self.ensure_one()
        base_url = self.get_base_url()
        return f'{base_url}/automobile/service/estimate/{self.id}/{self.portal_access_token}'

    def _get_sectioned_estimate_rows(self):
        """Return ordered Service Lines with aggregated section subtotals for PDF and Portal."""
        self.ensure_one()
        ordered = self.service_line_ids.sorted(key=lambda l: (l.sequence, l.id))
        rows = []
        current_section = None
        for line in ordered:
            if line.display_type == 'line_section':
                current_section = {
                    'line': line,
                    'display_type': 'line_section',
                    'name': line.name,
                    'section_subtotal': 0.0,
                }
                rows.append(current_section)
            elif line.display_type == 'line_note':
                rows.append({
                    'line': line,
                    'display_type': 'line_note',
                    'name': line.name,
                })
            else:
                if current_section is not None:
                    current_section['section_subtotal'] += line.price_subtotal
                rows.append({
                    'line': line,
                    'display_type': False,
                    'line_type_label': dict(line._fields['line_type'].selection).get(line.line_type, ''),
                    'product_name': line.product_id.display_name if line.product_id else '',
                    'name': line.name or '',
                    'qty': line.product_uom_qty,
                    'price_unit': line.price_unit,
                    'discount': line.discount,
                    'price_subtotal': line.price_subtotal,
                })
        return rows

    def _send_customer_estimate(self):
        self.ensure_one()
        if not self.portal_access_token:
            self.portal_access_token = str(uuid.uuid4())
        vals = {'customer_approval_state': 'pending'}
        if self.state != 'in_service':
            vals['state'] = 'sent'
        self.write(vals)
        template = self.env.ref('automobile_service.mail_template_service_estimate_approval', raise_if_not_found=False)
        if template and self.partner_id.email:
            template.sudo().send_mail(self.id, force_send=False)
        self.message_post(body=self.env._('Service estimate sent to customer (%s).', self._get_portal_estimate_url()))

    def _apply_internal_rejection(self, reason):
        self.ensure_one()
        vals = {'internal_approval_state': 'rejected'}
        if self.state == 'submitted':
            vals['state'] = 'rejected'
        self.write(vals)
        self.message_post(body=self.env._('Manager rejected the technician report: %s', reason))
        self._notify_technician_report_rejected(reason)

    def _apply_customer_decisions(self, line_decisions, source='portal', note=''):
        """Record per-line customer approval/rejection decisions and log history."""
        self.ensure_one()
        work_lines = self.line_ids.filtered(lambda l: l.line_type in ('labour', 'part') and not l.repair_order_id)
        for line in work_lines:
            decision = line_decisions.get(line.id) or line_decisions.get(str(line.id))
            if decision in ('approved', 'rejected'):
                line.write({'customer_approval_state': decision})

        approved = work_lines.filtered(lambda l: l.customer_approval_state == 'approved')
        rejected = work_lines.filtered(lambda l: l.customer_approval_state == 'rejected')
        if approved and not rejected:
            overall = 'approved'
        elif approved and rejected:
            overall = 'partially_approved'
        else:
            overall = 'rejected'

        vals = {'customer_approval_state': overall}
        if overall in ('approved', 'partially_approved') and self.state == 'sent':
            vals['state'] = 'accepted'
        self.write(vals)
        self.message_post(body=self.env._(
            'Customer estimate decision (%s): %s (%d approved, %d rejected). %s',
            source,
            overall,
            len(approved),
            len(rejected),
            note or '',
        ))
        if overall == 'rejected':
            if self.state == 'sent':
                self.with_context(automobile_service_skip_lock=True).write({
                    'state': 'rejected',
                    'estimate_submitted': False,
                    'internal_approval_state': 'not_required',
                    'is_rework': True,
                    'revision_number': (self.revision_number or 1) + 1,
                })
            self._notify_manager_customer_rejected_all(note)
            self._notify_technician_report_rejected(
                note or self.env._('Customer rejected the estimate. Please rework and re-submit to Service Manager.')
            )

    def _notify_manager_report_submitted(self):
        """Notify Service Manager(s) with a To-Do activity when a technician report is submitted."""
        manager_group = self.env.ref('automobile_sales.group_service_manager', raise_if_not_found=False)
        managers = manager_group.user_ids.filtered(
            lambda u: u.active and not u.share and self.company_id in u.company_ids
        ) if manager_group else self.env['res.users']
        for manager in managers:
            self.sudo().activity_schedule(
                act_type_xmlid='mail.mail_activity_data_todo',
                date_deadline=fields.Date.context_today(self),
                summary=self.env._('Review Technician Report for %s', self.name),
                note=self.env._(
                    'Technician %s submitted a report for %s (%s). Approve & Send to Customer or Reject.',
                    self.technician_id.name or self.env.user.name,
                    self.name,
                    self.fleet_vehicle_id.display_name or '-',
                ),
                user_id=manager.id,
            )

    def _notify_technician_report_rejected(self, reason):
        """Notify assigned Technician via email and To-Do activity when Manager rejects the report."""
        tech = self.technician_id
        if not tech:
            return
        template = self.env.ref('automobile_service.mail_template_service_report_rejected', raise_if_not_found=False)
        target_email = tech.email or tech.partner_id.email
        if template and target_email:
            self.company_id._send_automobile_mail(
                template,
                self.id,
                recipient_partner=tech.partner_id if tech.partner_id.email else None,
                email_to=None if tech.partner_id.email else target_email,
                sender_user=self.env.user,
                force_send=False,
            )
        self.sudo().activity_schedule(
            act_type_xmlid='mail.mail_activity_data_todo',
            date_deadline=fields.Date.context_today(self),
            summary=self.env._('Revise Rejected Report for %s', self.name),
            note=self.env._('Service Manager rejected the report for %s. Reason: %s', self.name, reason),
            user_id=tech.id,
        )

    def _notify_manager_customer_rejected_all(self, note=''):
        """Notify Service Manager(s) when customer rejects all lines to revise or close the job."""
        template = self.env.ref('automobile_service.mail_template_service_customer_rejected_all', raise_if_not_found=False)
        manager_group = self.env.ref('automobile_sales.group_service_manager', raise_if_not_found=False)
        managers = manager_group.user_ids.filtered(
            lambda u: u.active and not u.share and self.company_id in u.company_ids
        ) if manager_group else self.env['res.users']
        for manager in managers:
            target_email = manager.email or manager.partner_id.email
            if template and target_email:
                self.company_id._send_automobile_mail(
                    template,
                    self.id,
                    recipient_partner=manager.partner_id if manager.partner_id.email else None,
                    email_to=None if manager.partner_id.email else target_email,
                    sender_user=self.env.user,
                    force_send=False,
                )
            self.sudo().activity_schedule(
                act_type_xmlid='mail.mail_activity_data_todo',
                date_deadline=fields.Date.context_today(self),
                summary=self.env._('Customer Rejected All Lines on %s', self.name),
                note=self.env._(
                    'Customer rejected all estimate lines on %s (%s). Revise the estimate or cancel the job. %s',
                    self.name,
                    self.fleet_vehicle_id.display_name or '-',
                    note or '',
                ),
                user_id=manager.id,
            )

    def _get_technician_employee(self):
        """Return the hr.employee linked to the assigned Service Employee (technician_id)."""
        self.ensure_one()
        if not self.technician_id:
            return self.env['hr.employee']
        emp = getattr(self.technician_id, 'employee_id', False)
        if emp:
            return emp
        return self.env['hr.employee'].sudo().search([('user_id', '=', self.technician_id.id)], limit=1)

    def _prepare_repair_order_vals(self, lines, under_warranty=False):
        """Prepare values for creating a service repair.order (extendable hook)."""
        self.ensure_one()
        RepairOrder = self.env['repair.order'].sudo()
        vehicle = self.fleet_vehicle_id
        product = vehicle.product_id
        lot = RepairOrder._resolve_repair_lot(
            product,
            fleet_vehicle=vehicle,
            company=self.company_id,
        ) if product else self.env['stock.lot']
        repair_emp = self._get_technician_employee() or lines.mapped('technician_id')[:1]
        return {
            'company_id': self.company_id.id,
            'partner_id': self.partner_id.id,
            'product_id': product.id if product else False,
            'lot_id': lot.id if lot else False,
            'user_id': repair_emp.user_id.id if repair_emp and repair_emp.user_id else (self.technician_id.id or self.advisor_id.id),
            'repair_employee_id': repair_emp.id if repair_emp else False,
            'under_warranty': under_warranty,
            'automobile_service_job_card_id': self.id,
            'service_work_scope': 'additional' if all(l.work_scope == 'additional' for l in lines) else 'initial',
            'internal_notes': self.notes or '',
        }

    def _get_service_fee_product(self):
        """Return configured Service Plan fee product or fallback Workshop Service Fee product."""
        self.ensure_one()
        product = self.service_plan_id.service_product_id if self.service_plan_id else self.env['product.product']
        if not product:
            product = self.env.ref('automobile_service.product_service_fee_default', raise_if_not_found=False)
        if not product:
            product = self.env['product.product'].sudo().search([
                ('type', '=', 'service'),
                ('default_code', '=', 'SVC-FEE'),
            ], limit=1)
        if not product:
            product = self.env['product.product'].sudo().create({
                'name': 'Automobile Service Fee',
                'default_code': 'SVC-FEE',
                'type': 'service',
                'list_price': 1500.0,
            })
        return product

    def _create_repair_orders_for_lines(self, lines):
        """Create separate repair orders for customer-paid vs warranty/free-service lines, plus Service Plan jobs & fees."""
        self.ensure_one()
        lines = lines.filtered(lambda l: not l.display_type)
        RepairOrder = self.env['repair.order'].sudo()
        customer_lines = lines.filtered(lambda l: l.charge_type == 'customer')
        zero_charge_lines = lines - customer_lines
        added_plan_fee = bool(self.service_fee_repair_service_line_id)

        for bucket_lines, is_warranty in ((customer_lines, False), (zero_charge_lines, True)):
            if not bucket_lines:
                continue
            repair_vals = self._prepare_repair_order_vals(bucket_lines, under_warranty=is_warranty)
            repair = RepairOrder.with_company(self.company_id).create(repair_vals)
            if self.request_mode == 'service' and self.service_plan_id and not self.repair_order_ids.filtered(lambda r: r.id != repair.id):
                plan_emp_id = self._get_technician_employee().id or False
                for pline in self.service_plan_id.line_ids.sorted(key=lambda l: (l.sequence, l.id)):
                    self.env['automobile.service.repair.job'].sudo().create({
                        'repair_id': repair.id,
                        'sequence': pline.sequence,
                        'name': pline.name,
                        'instructions': pline.instructions or '',
                        'assigned_employee_id': plan_emp_id,
                    })
                    if pline.product_id and pline.product_id.type != 'service':
                        self.env['stock.move'].sudo().create({
                            'repair_id': repair.id,
                            'repair_line_type': 'add',
                            'product_id': pline.product_id.id,
                            'product_uom_qty': pline.quantity or 1.0,
                            'uom_id': pline.product_id.uom_id.id,
                            'location_id': repair.location_id.id,
                            'location_dest_id': repair.location_dest_id.id,
                            'company_id': self.company_id.id,
                            'partner_id': self.partner_id.id,
                        })
            for line in bucket_lines:
                emp_id = line.technician_id.id or self._get_technician_employee().id or False
                if self.request_mode == 'service' and not (self.service_plan_id and line.product_id == self.service_plan_id.service_product_id):
                    self.env['automobile.service.repair.job'].sudo().create({
                        'repair_id': repair.id,
                        'service_line_id': line.id,
                        'sequence': line.sequence,
                        'name': line.name,
                        'instructions': line.instructions or '',
                        'assigned_employee_id': emp_id,
                    })
                if line.line_type == 'part':
                    if not line.product_id:
                        if self.request_mode == 'service':
                            line.with_context(automobile_service_skip_lock=True).write({
                                'repair_order_id': repair.id,
                            })
                            continue
                        raise UserError(self.env._('Part line "%s" must have a product selected.', line.name))
                    move = self.env['stock.move'].sudo().create({
                        'repair_id': repair.id,
                        'repair_line_type': 'add',
                        'product_id': line.product_id.id,
                        'product_uom_qty': line.product_uom_qty,
                        'uom_id': line.uom_id.id or line.product_id.uom_id.id,
                        'location_id': repair.location_id.id,
                        'location_dest_id': repair.location_dest_id.id,
                        'company_id': self.company_id.id,
                        'partner_id': self.partner_id.id,
                    })
                    line.with_context(automobile_service_skip_lock=True).write({
                        'repair_order_id': repair.id,
                        'repair_move_id': move.id,
                    })
                elif line.line_type == 'labour':
                    target_product = line.product_id
                    if not target_product:
                        if line.charge_type == 'customer' and (line.price_unit or 0.0) > 0:
                            target_product = self._get_service_fee_product()
                        elif self.request_mode == 'service':
                            line.with_context(automobile_service_skip_lock=True).write({
                                'repair_order_id': repair.id,
                            })
                            continue
                        else:
                            raise UserError(self.env._('Labour line "%s" must have a service product selected.', line.name))
                    svc_line = self.env['repair.service.line'].sudo().create({
                        'repair_id': repair.id,
                        'product_id': target_product.id,
                        'uom_id': line.uom_id.id or target_product.uom_id.id,
                        'quantity': line.product_uom_qty,
                        'description': line.name,
                    })
                    line.with_context(automobile_service_skip_lock=True).write({
                        'repair_order_id': repair.id,
                        'repair_service_line_id': svc_line.id,
                    })
                    if self.service_plan_id and target_product == self.service_plan_id.service_product_id:
                        self.with_context(automobile_service_skip_lock=True).write({
                            'service_fee_repair_service_line_id': svc_line.id,
                        })
                        added_plan_fee = True

            # Include picked Service Plan package fee as a billable repair service line
            if (
                not is_warranty
                and not added_plan_fee
                and self.request_mode == 'service'
                and self.service_type != 'free_service'
                and self.service_plan_id
                and (self.service_plan_id.plan_price or 0.0) > 0
            ):
                fee_product = self._get_service_fee_product()
                fee_svc_line = self.env['repair.service.line'].sudo().create({
                    'repair_id': repair.id,
                    'product_id': fee_product.id,
                    'uom_id': fee_product.uom_id.id,
                    'quantity': 1.0,
                    'price_unit': self.service_plan_id.plan_price or 0.0,
                    'description': self.env._('%s — Service Fee', self.service_plan_id.name),
                })
                self.with_context(automobile_service_skip_lock=True).write({
                    'service_fee_repair_service_line_id': fee_svc_line.id,
                })
                added_plan_fee = True

            repair.action_validate()

    def _sync_invoice_discounts_from_service_lines(self, repair):
        """Copy service line discounts, unit prices, and picked service plan fees onto draft repair invoice lines."""
        self.ensure_one()
        draft_invoices = repair.sudo().invoice_ids.filtered(lambda m: m.state == 'draft')
        if not draft_invoices or repair.under_warranty:
            return
        lines_by_move = {l.repair_move_id.id: l for l in self.line_ids if l.repair_move_id}
        lines_by_svc = {l.repair_service_line_id.id: l for l in self.line_ids if l.repair_service_line_id}
        fee_svc_id = self.service_fee_repair_service_line_id.id if self.service_fee_repair_service_line_id else False
        for inv_line in draft_invoices.mapped('invoice_line_ids'):
            if fee_svc_id and inv_line.repair_service_line_id.id == fee_svc_id:
                inv_line.sudo().write({
                    'price_unit': self.service_plan_id.plan_price or 0.0,
                    'discount': 0.0,
                })
                continue
            svc_line = (
                lines_by_move.get(inv_line.stock_move_id.id)
                or lines_by_svc.get(inv_line.repair_service_line_id.id)
            )
            if svc_line:
                inv_line.sudo().write({
                    'price_unit': svc_line.price_unit,
                    'discount': svc_line.discount,
                })

    def _ensure_final_qc_inspection(self):
        self.ensure_one()
        open_qc = self.inspection_ids.filtered(
            lambda i: i.inspection_type == 'final_qc' and i.state not in ('delivered', 'cancelled')
        )[:1]
        if open_qc:
            return open_qc
        prev_qc = self.inspection_ids.filtered(lambda i: i.inspection_type == 'final_qc')
        attempt = max(prev_qc.mapped('attempt_number'), default=0) + 1
        return self.env['automobile.service.inspection'].create({
            'company_id': self.company_id.id,
            'job_card_id': self.id,
            'inspection_type': 'final_qc',
            'attempt_number': attempt,
            'previous_inspection_id': prev_qc[:1].id if prev_qc else False,
            'odometer_reading': self.odometer_in,
            'fuel_level': self.fuel_level,
        })

    def _on_checkin_completed(self, checkin):
        self.ensure_one()
        vals = {
            'odometer_in': checkin.odometer_reading or self.odometer_in,
            'fuel_level': checkin.fuel_level or self.fuel_level,
        }
        if checkin.previous_fleet_state_id:
            vals['previous_fleet_state_id'] = checkin.previous_fleet_state_id.id
        else:
            vehicle = self.fleet_vehicle_id
            under_maint = self.env.ref('automobile_service.fleet_vehicle_state_under_maintenance', raise_if_not_found=False)
            if vehicle and under_maint and vehicle.state_id != under_maint:
                vals['previous_fleet_state_id'] = vehicle.state_id.id
                vehicle.sudo().with_context(skip_fleet_product_sync=True, allow_fleet_stage_transition=True).write({'state_id': under_maint.id})
        if self.state == 'draft':
            vals['received_date'] = fields.Datetime.now()
            if self.technician_id:
                vals['state'] = 'assigned'
        self.write(vals)

    def _on_repair_order_done(self):
        self.ensure_one()
        if self.state == 'in_service' and all(r.state in ('done', 'cancel') for r in self.repair_order_ids):
            self._ensure_final_qc_inspection()
            self.message_post(body=self.env._('All workshop repairs completed. Final Quality Check created.'))

    def _on_final_qc_passed(self, qc):
        self.ensure_one()
        vals = {
            'is_rework': False,
        }
        if qc.road_test_odometer and qc.road_test_odometer >= self.odometer_in:
            vals['odometer_out'] = qc.road_test_odometer
        self.write(vals)
        template = self.env.ref('automobile_service.mail_template_service_ready_delivery', raise_if_not_found=False)
        if template and self.partner_id.email:
            template.sudo().send_mail(self.id, force_send=False)

    def _on_final_qc_failed(self, qc, reason):
        self.ensure_one()
        self.write({
            'state': 'in_service',
            'is_rework': True,
        })
        self.message_post(body=self.env._('Final QC %s failed; returned to workshop for rework. Reason: %s', qc.name, reason))

    def _update_vehicle_service_history(self, odometer_out):
        self.ensure_one()
        vehicle = self.fleet_vehicle_id
        if not vehicle:
            return
        today = fields.Date.context_today(self)
        days = self.company_id.service_default_reminder_days or 180
        km = self.company_id.service_default_reminder_km or 10000.0
        vals = {
            'last_service_date': today,
            'last_service_odometer': odometer_out,
            'next_service_date': today + timedelta(days=days),
            'next_service_odometer': odometer_out + km,
        }
        under_maint = self.env.ref('automobile_service.fleet_vehicle_state_under_maintenance', raise_if_not_found=False)
        if under_maint and vehicle.state_id == under_maint:
            if self.previous_fleet_state_id and self.previous_fleet_state_id != under_maint:
                vals['state_id'] = self.previous_fleet_state_id.id
            else:
                delivered_state = self.env.ref('automobile_sales.fleet_vehicle_state_delivered', raise_if_not_found=False)
                if delivered_state and vehicle.vehicle_role == 'customer_sold':
                    vals['state_id'] = delivered_state.id
        if odometer_out > (vehicle.odometer or 0.0):
            vals['odometer'] = odometer_out
        vehicle.sudo().with_context(skip_fleet_product_sync=True, allow_fleet_stage_transition=True).write(vals)


class AutomobileServiceLine(models.Model):
    """Service Plan Job, Labour Task, or Spare Part line on a Service Card."""

    _name = 'service.card.line'
    _description = 'Service Card Line'
    _order = 'sequence, id'

    # 3. Field declarations
    job_card_id = fields.Many2one(
        'service.card',
        string='Service Card',
        required=True,
        ondelete='cascade',
        index=True,
    )
    company_id = fields.Many2one(related='job_card_id.company_id', store=True)
    currency_id = fields.Many2one(related='job_card_id.currency_id', store=True)
    sequence = fields.Integer(default=10)
    display_type = fields.Selection(
        selection=[
            ('line_section', 'Section'),
            ('line_note', 'Note'),
        ],
        default=False,
        help='Technical field for UX purposes (section headers and notes).',
    )
    line_type = fields.Selection(
        selection=[
            ('labour', 'Labour / Service'),
            ('part', 'Spare Part'),
        ],
        string='Line Type',
        required=True,
        default='labour',
        help='Choose Labour / Service for workshop tasks, or Spare Part for stock components.',
    )
    work_scope = fields.Selection(
        selection=[
            ('initial', 'Initial Estimate'),
            ('additional', 'Additional Work'),
        ],
        string='Scope',
        default='initial',
        required=True,
        help='Distinguishes items from the original estimate versus mid-repair Additional Work.',
    )
    charge_type = fields.Selection(
        selection=[
            ('customer', 'Customer Paid'),
            ('warranty', 'Warranty'),
            ('free_service', 'Free Service'),
            ('internal', 'Internal / Goodwill'),
        ],
        string='Billing Type',
        default='customer',
        required=True,
        help='Customer Paid lines are billed on the customer invoice; Warranty, Free Service, and Internal lines are routed at zero customer charge.',
    )
    product_id = fields.Many2one(
        'product.product',
        string='Product / Service',
        check_company=True,
        help='Service product for Labour lines or consumable/storable part for Spare Part lines.',
    )
    name = fields.Char(
        string='Description',
        required=True,
        help='Detailed description of the complaint, workshop task, or spare part.',
    )
    instructions = fields.Text(
        string='Instructions',
        help='Workshop instructions copied from a Service Plan line.',
    )
    product_uom_qty = fields.Float(
        string='Quantity',
        default=1.0,
        digits='Product Unit',
        help='Estimated quantity or labour units to execute and bill.',
    )
    uom_id = fields.Many2one('uom.uom', string='Unit')
    price_unit = fields.Float(string='Unit Price', digits='Product Price', help='Unit selling price before line discount.')
    discount = fields.Float(
        string='Discount (%)',
        digits='Discount',
        default=0.0,
        help='Discount percentage applied to this line; exceeding the company limit triggers Service Manager approval.',
    )
    price_subtotal = fields.Monetary(
        string='Subtotal',
        currency_field='currency_id',
        compute='_compute_price_subtotal',
        store=True,
        help='Net customer-payable line subtotal (0.00 for Complaint, Warranty, Free Service, or Internal lines).',
    )
    technician_id = fields.Many2one(
        'hr.employee',
        string='Technician',
        help='Workshop technician or repair employee assigned to perform this task or fitment.',
    )
    planned_hours = fields.Float(string='Planned Hours', help='Estimated technician hours for this job line.')
    customer_approval_state = fields.Selection(
        selection=[
            ('pending', 'Pending'),
            ('approved', 'Approved'),
            ('rejected', 'Rejected'),
        ],
        string='Customer Decision',
        default='pending',
        required=True,
        help='Only Approved Labour and Part lines are converted into workshop Repair Orders.',
    )
    customer_note = fields.Char(string='Customer Note', help='Optional note captured from the customer regarding this line.')
    revision_number = fields.Integer(string='Revision #', default=1)
    repair_order_id = fields.Many2one('repair.order', string='Repair Order', readonly=True, copy=False, help='Repair Order generated to execute this approved line.')
    repair_move_id = fields.Many2one('stock.move', string='Repair Part Move', readonly=True, copy=False)
    repair_service_line_id = fields.Many2one('repair.service.line', string='Repair Service Line', readonly=True, copy=False)

    # 5. Compute methods
    @api.depends('display_type', 'line_type', 'charge_type', 'product_uom_qty', 'price_unit', 'discount')
    def _compute_price_subtotal(self):
        for line in self:
            if line.display_type or line.charge_type != 'customer':
                line.price_subtotal = 0.0
                continue
            gross = line.product_uom_qty * line.price_unit
            line.price_subtotal = gross * (1.0 - (line.discount or 0.0) / 100.0)

    # 7. Constraints & onchanges
    @api.constrains('discount', 'product_uom_qty')
    def _check_positive_values(self):
        for line in self:
            if line.discount < 0 or line.discount > 100:
                raise ValidationError(self.env._('Discount must be between 0% and 100%.'))
            if line.product_uom_qty < 0:
                raise ValidationError(self.env._('Quantity cannot be negative.'))

    @api.onchange('product_id')
    def _onchange_product_id(self):
        for line in self:
            if line.product_id:
                line.name = line.product_id.display_name
                line.uom_id = line.product_id.uom_id
                line.price_unit = line.product_id.lst_price

    # 8. CRUD overrides
    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and not (
            self.env.user.has_group('automobile_sales.group_service_manager')
            or self.env.user.has_group('base.group_system')
        ):
            for vals in vals_list:
                if vals.get('discount'):
                    raise AccessError(self.env._('Only a Service Manager can set a discount on Service Card lines.'))
        return super().create(vals_list)

    def write(self, vals):
        if 'discount' in vals and not self.env.su and not self.env.context.get('automobile_service_skip_lock'):
            if not (
                self.env.user.has_group('automobile_sales.group_service_manager')
                or self.env.user.has_group('base.group_system')
            ):
                if any((line.discount or 0.0) != (vals['discount'] or 0.0) for line in self):
                    raise AccessError(self.env._('Only a Service Manager can modify the discount on Service Card lines.'))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_unprocessed_only(self):
        if any(line.repair_order_id or line.job_card_id.state in ('complete', 'cancelled') for line in self):
            raise UserError(self.env._('Lines linked to a Repair Order or a Completed / Cancelled Service Card cannot be deleted.'))


class ServiceCardComplaint(models.Model):
    """Customer complaint line captured on a Repair Service Card."""

    _name = 'service.card.complaint'
    _description = 'Service Card Customer Complaint'
    _order = 'sequence, id'

    card_id = fields.Many2one(
        'service.card',
        string='Service Card',
        required=True,
        ondelete='cascade',
        index=True,
    )
    sequence = fields.Integer(default=10)
    name = fields.Char(string='Complaint Description', required=True)
    severity = fields.Selection(
        selection=[
            ('normal', 'Normal'),
            ('urgent', 'Urgent / Safety'),
        ],
        string='Priority',
        default='normal',
        required=True,
    )
    notes = fields.Char(string='Notes')
