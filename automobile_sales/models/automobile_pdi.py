# -*- coding: utf-8 -*-

from odoo import Command, api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError


class AutomobilePdi(models.Model):
    """Vehicle Pre-Delivery Inspection (PDI) model."""

    _name = 'automobile.pdi'
    _description = 'Vehicle Pre-Delivery Inspection (PDI)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(
        string='PDI Reference',
        required=True,
        copy=False,
        default=lambda self: _('New'),
        tracking=True,
        help='PDI Reference for this record.',
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        default=lambda self: self.env.company,
        index=True,
        tracking=True,
        help='Company linked to this record.',
    )
    sale_order_id = fields.Many2one(
        'sale.order',
        string='Sales Order',
        required=True,
        ondelete='cascade',
        tracking=True,
        help='Sales Order linked to this record.',
    )
    picking_id = fields.Many2one(
        'stock.picking',
        string='Delivery Order',
        copy=False,
        tracking=True,
        help='Delivery Order linked to this record.',
    )
    partner_id = fields.Many2one(
        'res.partner',
        related='sale_order_id.partner_id',
        string='Customer',
        store=True,
        help='Customer referenced from sale_order_id.partner_id.',
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Fleet Vehicle (VIN)',
        tracking=True,
        help='Fleet Vehicle (VIN) linked to this record.',
    )
    vehicle_product_id = fields.Many2one(
        'product.product',
        related='sale_order_id.vehicle_product_id',
        string='Vehicle Variant',
        store=True,
        help='Vehicle Variant referenced from sale_order_id.vehicle_product_id.',
    )
    quality_user_id = fields.Many2one(
        'res.users',
        string='Assigned Inspection Employee',
        domain=lambda self: self._get_quality_team_domain(),
        tracking=True,
        help='Assigned Inspection Employee linked to this record.',
    )
    inspector_id = fields.Many2one(
        'res.users',
        string='Quality Inspector',
        default=lambda self: self._resolve_default_inspector(),
        domain=lambda self: self._get_quality_inspector_domain(),
        tracking=True,
        help='Quality Inspector linked to this record.',
    )
    inspector_role = fields.Char(
        string='Inspector Role',
        compute='_compute_inspector_role',
        help='Inspector Role for this record.',
    )
    inspection_date = fields.Datetime(
        string='Inspection Date',
        default=fields.Datetime.now,
        tracking=True,
        help='Inspection Date for this record.',
    )
    inspection_deadline = fields.Datetime(
        string='Inspection Deadline',
        copy=False,
        tracking=True,
        help='Inspection Deadline for this record.',
    )
    employee_notified = fields.Boolean(
        string='Inspection Employee Notified',
        copy=False,
        readonly=True,
        tracking=True,
        help='Indicates whether inspection employee notified is enabled or active.',
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('in_progress', 'In Progress'),
            ('submitted', 'Submitted to Quality Inspector'),
            ('passed', 'PDI Passed'),
            ('failed', 'PDI Failed'),
        ],
        string='PDI Status',
        default='draft',
        required=True,
        tracking=True,
        help='Current selection for pdi status.',
    )
    line_ids = fields.One2many(
        'automobile.pdi.line',
        'pdi_id',
        string='Checklist Items',
        help='Related checklist items associated with this record.',
    )
    notes = fields.Text(string='Inspection Notes', tracking=True, help='Inspection Notes for this record.')
    override_reason = fields.Text(
        string='Failed Check Override Reason',
        readonly=True,
        copy=False,
        tracking=True,
        help='Failed Check Override Reason for this record.',
    )
    overridden_by_id = fields.Many2one(
        'res.users',
        string='Overridden By',
        readonly=True,
        copy=False,
        tracking=True,
        help='Overridden By linked to this record.',
    )
    override_date = fields.Datetime(
        string='Override Date & Time',
        readonly=True,
        copy=False,
        tracking=True,
        help='Override Date & Time for this record.',
    )
    attempt_number = fields.Integer(
        string='Attempt #',
        default=1,
        readonly=True,
        copy=False,
        tracking=True,
        help='Attempt # value recorded for this record.',
    )
    previous_pdi_ids = fields.Many2many(
        'automobile.pdi',
        'automobile_pdi_previous_rel',
        'pdi_id',
        'previous_pdi_id',
        string='Previous Failed PDIs',
        readonly=True,
        copy=False,
        tracking=True,
        groups='automobile_sales.group_quality_inspector,automobile_sales.group_automobile_admin,base.group_system',
        help='Related previous failed pdis associated with this record.',
    )
    followup_pdi_ids = fields.Many2many(
        'automobile.pdi',
        'automobile_pdi_previous_rel',
        'previous_pdi_id',
        'pdi_id',
        string='Re-PDI Attempts',
        readonly=True,
        copy=False,
        groups='automobile_sales.group_quality_inspector,automobile_sales.group_automobile_admin,base.group_system',
        help='Related re-pdi attempts associated with this record.',
    )
    failure_disposition = fields.Selection(
        selection=[
            ('repair', 'Repair Vehicle'),
            ('vendor_return', 'Return Vehicle to Purchase Vendor'),
            ('re_pdi', 'Re-PDI Inspection'),
        ],
        string='Failure Disposition',
        readonly=True,
        copy=False,
        tracking=True,
        help='Current selection for failure disposition.',
    )
    failure_reason = fields.Text(
        string='Failure / Return Reason',
        readonly=True,
        copy=False,
        tracking=True,
        help='Failure / Return Reason for this record.',
    )
    repair_order_id = fields.Many2one(
        'repair.order',
        string='Repair Order',
        readonly=True,
        copy=False,
        tracking=True,
        help='Repair order created to fix issues found during this PDI.',
    )
    return_picking_id = fields.Many2one(
        'stock.picking',
        string='Vendor Return Picking',
        readonly=True,
        copy=False,
        tracking=True,
        help='Vendor Return Picking linked to this record.',
    )
    replacement_po_id = fields.Many2one(
        'purchase.order',
        string='Replacement Purchase Order',
        readonly=True,
        copy=False,
        tracking=True,
        help='Replacement Purchase Order linked to this record.',
    )
    pdi_result_email_sent = fields.Boolean(
        string='PDI Result Email Sent',
        copy=False,
        tracking=True,
        help='Indicates whether pdi result email sent is enabled or active.',
    )
    is_editable = fields.Boolean(compute='_compute_is_editable', help='Indicates whether is editable is enabled or active.')
    is_inspector_user = fields.Boolean(compute='_compute_is_editable', help='Indicates whether is inspector user is enabled or active.')
    is_delivery_vehicle_in_stock = fields.Boolean(
        related='sale_order_id.is_delivery_vehicle_in_stock',
        string='Delivery Vehicles On Hand',
        help='Delivery Vehicles On Hand referenced from sale_order_id.is_delivery_vehicle_in_stock.',
    )

    @api.model
    def _get_quality_inspector_domain(self):
        """Return quality inspector domain."""
        group = self.env.ref('automobile_sales.group_quality_inspector', raise_if_not_found=False)
        if group:
            return [('share', '=', False), ('all_group_ids', 'in', [group.id])]
        return [('share', '=', False)]

    @api.model
    def _get_quality_team_domain(self):
        """Return quality team domain."""
        group = self.env.ref('automobile_sales.group_quality_team', raise_if_not_found=False)
        if group:
            return [('share', '=', False), ('all_group_ids', 'in', [group.id])]
        return [('share', '=', False)]

    @api.model
    def _resolve_default_inspector(self):
        """Internal helper to resolve default inspector."""
        group = self.env.ref('automobile_sales.group_quality_inspector', raise_if_not_found=False)
        if group:
            direct_users = group.sudo().user_ids.filtered(lambda u: not u.share and u.active)
            if direct_users:
                return direct_users[:1]
            implied_users = self.env['res.users'].sudo().search([
                ('share', '=', False),
                ('active', '=', True),
                ('all_group_ids', 'in', [group.id]),
            ], limit=1)
            if implied_users:
                return implied_users
        raise UserError(_(
            'Please configure at least one active user with the Quality Inspector (PDI Manager) role before creating a PDI Checklist.'
        ))

    def init(self):
        """Handle init."""
        group = self.env.ref('automobile_sales.group_quality_inspector', raise_if_not_found=False)
        if group:
            fallback = (
                group.sudo().user_ids.filtered(lambda u: not u.share and u.active)[:1]
                or self.env['res.users'].sudo().search([
                    ('share', '=', False),
                    ('active', '=', True),
                    ('all_group_ids', 'in', [group.id]),
                ], limit=1)
            )
            if fallback:
                missing = self.sudo().search([('inspector_id', '=', False)])
                if missing:
                    missing.with_context(skip_state_lock=True).write({'inspector_id': fallback.id})

    @api.depends('inspector_id', 'inspector_id.all_group_ids')
    def _compute_inspector_role(self):
        """Compute inspector role."""
        group = self.env.ref('automobile_sales.group_quality_inspector', raise_if_not_found=False)
        role_label = group.name if group else _('Quality Inspector (PDI Manager)')
        for rec in self:
            if rec.inspector_id and (not group or group in rec.inspector_id.sudo().all_group_ids):
                rec.inspector_role = role_label
            else:
                rec.inspector_role = False

    @api.constrains('inspector_id')
    def _check_inspector_role(self):
        """Validate constraints on inspector role."""
        group = self.env.ref('automobile_sales.group_quality_inspector', raise_if_not_found=False)
        for rec in self:
            if not rec.inspector_id:
                raise ValidationError(_('A Quality Inspector must be assigned on PDI %s.', rec.name))
            if group and not rec.inspector_id.sudo().has_group('automobile_sales.group_quality_inspector'):
                raise ValidationError(_(
                    'User %s must have the Quality Inspector (PDI Manager) role to be assigned as PDI Inspector.',
                    rec.inspector_id.display_name,
                ))

    def _compute_is_editable(self):
        """Compute is editable."""
        is_inspector = self.env.user.has_group('automobile_sales.group_quality_inspector')
        for rec in self:
            rec.is_inspector_user = is_inspector
            if rec.state in ('passed', 'failed'):
                rec.is_editable = False
            else:
                rec.is_editable = is_inspector or rec.state in ('draft', 'in_progress')

    def _notify_inspector_new_pdi(self):
        """Notify Quality Inspector via email + To-Do activity to assign an inspection employee."""
        template = self.env.ref('automobile_sales.mail_template_pdi_inspector_new', raise_if_not_found=False)
        for rec in self:
            inspector = rec.inspector_id
            if not inspector:
                continue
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
            prev_names = ', '.join(rec.sudo().previous_pdi_ids.mapped('name'))
            recreated_txt = (
                _('Recreated PDI Checklist %s (Attempt #%s following failed %s)', rec.name, rec.attempt_number, prev_names)
                if prev_names
                else _('New PDI Checklist %s', rec.name)
            )
            rec.sudo().activity_schedule(
                act_type_xmlid='mail.mail_activity_data_todo',
                date_deadline=fields.Date.context_today(rec),
                summary=_('Assign Inspection Employee for PDI %s', rec.name),
                note=_(
                    '%s (%s) created for Sales Order %s. Please assign an inspection employee and deadline, then click Assign & Notify Employee.',
                    recreated_txt,
                    rec.vehicle_product_id.display_name or '-',
                    rec.sale_order_id.name or '-',
                ),
                user_id=inspector.id,
            )
            rec.sudo().message_post(body=_(
                '%s created. Quality Inspector %s (%s) notified to assign an inspection employee.',
                recreated_txt,
                inspector.name,
                rec.inspector_role or _('Quality Inspector (PDI Manager)'),
            ))

    def _notify_assigned_quality_employee(self):
        """Notify assigned Quality Employee via email and To-Do activity with deadline."""
        template = self.env.ref('automobile_sales.mail_template_pdi_employee_assigned', raise_if_not_found=False)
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
                    sender_user=rec.inspector_id or self.env.user,
                    force_send=False,
                )
            deadline_date = rec.inspection_deadline.date() if rec.inspection_deadline else fields.Date.context_today(rec)
            rec.sudo().activity_schedule(
                act_type_xmlid='mail.mail_activity_data_todo',
                date_deadline=deadline_date,
                summary=_('Perform PDI Inspection for %s before %s', rec.name, deadline_date),
                note=_(
                    'Quality Inspector %s assigned you PDI Checklist %s (%s) for Sales Order %s. Please inspect and submit before %s.',
                    rec.inspector_id.name or '-',
                    rec.name,
                    rec.vehicle_product_id.display_name or '-',
                    rec.sale_order_id.name or '-',
                    rec.inspection_deadline or deadline_date,
                ),
                user_id=employee.id,
            )
            rec.sudo().message_post(body=_(
                'Quality Inspector %s assigned PDI %s to %s (Deadline: %s) and sent email notification.',
                rec.inspector_id.name or self.env.user.name,
                rec.name,
                employee.name,
                rec.inspection_deadline or '-',
            ))

    @api.model_create_multi
    def create(self, vals_list):
        """Create records with automobile dealership defaults and validations."""
        Templates = self.env['automobile.pdi.template'].sudo().search([('active', '=', True)])
        default_inspector_id = False
        for vals in vals_list:
            if not vals.get('name') or vals.get('name') == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('automobile.pdi') or _('New')
            if not vals.get('inspector_id'):
                if not default_inspector_id:
                    default_inspector_id = self._resolve_default_inspector().id
                vals['inspector_id'] = default_inspector_id
            if not vals.get('line_ids') and Templates:
                vals['line_ids'] = [
                    Command.create({'sequence': t.sequence, 'name': t.name, 'status': 'pending'})
                    for t in Templates
                ]
        records = super().create(vals_list)
        if not self.env.context.get('skip_inspector_new_notify'):
            records.filtered(lambda r: r.state == 'draft')._notify_inspector_new_pdi()
        return records

    def write(self, vals):
        """Update records while enforcing dealership workflow locks and syncs."""
        if not self.env.context.get('skip_state_lock') and not self.env.su:
            if self.filtered(lambda p: p.state in ('passed', 'failed')):
                raise AccessError(_(
                    'Completed or Failed PDI inspection records are preserved for audit and cannot be modified.'
                ))
            if not self.env.user.has_group('automobile_sales.group_quality_inspector'):
                if 'quality_user_id' in vals or 'inspection_deadline' in vals:
                    raise AccessError(_(
                        'Only a Quality Inspector can assign the Inspection Employee or deadline on PDI %s.',
                        ', '.join(self.mapped('name')),
                    ))
                locked = self.filtered(lambda p: p.state == 'submitted')
                if locked:
                    raise AccessError(_(
                        'PDI %s is locked after submission. Only a Quality Inspector can edit it (all edits are tracked).',
                        ', '.join(locked.mapped('name')),
                    ))
            if 'quality_user_id' in vals or 'inspection_deadline' in vals:
                notified_locked = self.filtered('employee_notified')
                if notified_locked:
                    raise UserError(_(
                        'Inspection Employee and Deadline are locked on %s once assigned and notified. '
                        'Create a Re-PDI attempt if reassignment is required.',
                        ', '.join(notified_locked.mapped('name')),
                    ))
        old_employees = {rec.id: rec.quality_user_id for rec in self} if 'quality_user_id' in vals else {}
        res = super().write(vals)
        if 'quality_user_id' in vals and not self.env.context.get('skip_state_lock'):
            changed = self.filtered(lambda r: r.quality_user_id != old_employees.get(r.id))
            if changed:
                changed.with_context(skip_state_lock=True).write({'employee_notified': False})
        return res

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        """Enforce deletion rule: draft only."""
        if any(rec.state != 'draft' for rec in self):
            raise UserError(_('PDI records cannot be deleted when not in Draft state.'))

    def _check_delivery_vehicles_in_stock(self):
        """Validate constraints on delivery vehicles in stock."""
        for rec in self:
            if not rec.is_delivery_vehicle_in_stock:
                raise UserError(_(
                    'All vehicles in the Delivery Order for %s must have on-hand stock before starting or submitting PDI %s.',
                    rec.sale_order_id.name,
                    rec.name,
                ))

    def action_assign_quality_employee(self):
        """Execute workflow action: assign quality employee."""
        if not self.env.user.has_group('automobile_sales.group_quality_inspector'):
            raise AccessError(_('Only a Quality Inspector can assign and notify an Inspection Employee.'))
        for rec in self:
            if rec.state not in ('draft', 'in_progress'):
                raise UserError(_('Inspection Employee can only be assigned when PDI %s is Draft or In Progress.', rec.name))
            if not rec.quality_user_id:
                raise UserError(_('Please select an Assigned Inspection Employee on PDI %s before notifying.', rec.name))
            if not rec.inspection_deadline:
                raise UserError(_('Please set an Inspection Deadline before assigning & notifying the employee on PDI %s.', rec.name))
            rec.sudo().activity_feedback(['mail.mail_activity_data_todo'])
            rec.with_context(skip_state_lock=True).write({'employee_notified': True})
            rec._notify_assigned_quality_employee()
        return True

    def action_start_inspection(self):
        """Execute workflow action: start inspection."""
        if not self.env.user.has_group('automobile_sales.group_quality_team'):
            raise AccessError(_('Only Quality Team members can start PDI inspection.'))
        self._check_delivery_vehicles_in_stock()
        for rec in self:
            if not rec.quality_user_id:
                raise UserError(_(
                    'Quality Inspector (%s) must assign an Inspection Employee before starting PDI %s.',
                    rec.inspector_id.name or '-',
                    rec.name,
                ))
            if not rec.employee_notified:
                raise UserError(_(
                    'Quality Inspector (%s) must click "Assign & Notify Employee" before starting PDI %s.',
                    rec.inspector_id.name or '-',
                    rec.name,
                ))
            if rec.quality_user_id != self.env.user and not self.env.user.has_group('automobile_sales.group_quality_inspector'):
                raise AccessError(_(
                    'Only the assigned Inspection Employee (%s) or a Quality Inspector can start PDI %s.',
                    rec.quality_user_id.display_name,
                    rec.name,
                ))
            rec.with_context(skip_state_lock=True).write({'state': 'in_progress'})
            rec.sudo().activity_feedback(['mail.mail_activity_data_todo'])
        return True

    def action_submit_pdi(self):
        """Execute workflow action: submit pdi."""
        if not self.env.user.has_group('automobile_sales.group_quality_team'):
            raise AccessError(_('Only Quality Team members can submit PDI checklists.'))
        self._check_delivery_vehicles_in_stock()
        for rec in self:
            if rec.state not in ('draft', 'in_progress'):
                raise UserError(_('Only Draft or In Progress PDI checks can be submitted.'))
            if not rec.quality_user_id:
                raise UserError(_(
                    'Quality Inspector (%s) must assign an Inspection Employee before submitting PDI %s.',
                    rec.inspector_id.name or '-',
                    rec.name,
                ))
            if not rec.employee_notified:
                raise UserError(_(
                    'Quality Inspector (%s) must click "Assign & Notify Employee" before submitting PDI %s.',
                    rec.inspector_id.name or '-',
                    rec.name,
                ))
            if rec.quality_user_id != self.env.user and not self.env.user.has_group('automobile_sales.group_quality_inspector'):
                raise AccessError(_(
                    'Only the assigned Inspection Employee (%s) or a Quality Inspector can submit PDI %s.',
                    rec.quality_user_id.display_name,
                    rec.name,
                ))
            if not rec.line_ids:
                raise UserError(_('Cannot submit PDI %s without checklist items.', rec.name))
            incomplete_lines = rec.line_ids.filtered(lambda l: l.status not in ('passed', 'failed'))
            if incomplete_lines:
                raise UserError(_(
                    'Every checklist item must be marked Passed or Failed before submitting %s. Pending: %s',
                    rec.name,
                    ', '.join(incomplete_lines.mapped('name')),
                ))
            lines_with_photo = rec.line_ids.filtered('photo')
            if len(lines_with_photo) < len(rec.line_ids):
                missing_photos = rec.line_ids - lines_with_photo
                raise UserError(_(
                    'Every checklist item requires a photo attachment before submitting %s. Missing photo on: %s',
                    rec.name,
                    ', '.join(missing_photos.mapped('name')),
                ))
            rec.with_context(skip_state_lock=True).write({
                'state': 'submitted',
            })
            rec.message_post(body=_('PDI submitted by Quality Team (%s) for Quality Inspector review.', self.env.user.name))
        return True

    def _send_customer_pdi_result_email(self):
        """Send notification: send customer pdi result email."""
        template = self.env.ref('automobile_sales.mail_template_pdi_result_customer', raise_if_not_found=False)
        for rec in self:
            if template and rec.partner_id.email:
                rec.company_id._send_automobile_mail(
                    template,
                    rec.id,
                    recipient_partner=rec.partner_id,
                    sender_user=rec.inspector_id or rec.quality_user_id or self.env.user,
                    force_send=False,
                )
                rec.with_context(skip_state_lock=True).write({'pdi_result_email_sent': True})
                rec.message_post(body=_(
                    'PDI inspection result email sent to %s (%s).',
                    rec.partner_id.display_name,
                    rec.partner_id.email,
                ))

    def _ensure_rto_record(self):
        """Ensure rto record exists and is synchronized."""
        Rto = self.env['automobile.rto.registration'].sudo()
        for rec in self:
            order = rec.sale_order_id
            if not order:
                continue
            if order.rto_id:
                if not order.rto_id.rto_ready_email_sent and rec.is_delivery_vehicle_in_stock:
                    order.rto_id.sudo()._send_customer_rto_ready_email()
                continue
            vehicle = order.sudo()._assign_or_create_fleet_unit()
            rto = Rto.create(order.sudo()._prepare_rto_vals(vehicle=vehicle))
            order.sudo().write({'rto_id': rto.id})
            order.sudo().message_post(body=_(
                'PDI Checklist (%s) passed.  RTO Registration (%s) created.',
                rec.name,
                rto.name,
            ))
            if rec.picking_id:
                rec.picking_id.sudo().message_post(body=_(
                    'PDI Checklist (%s) passed. RTO Registration (%s) created.',
                    rec.name,
                    rto.name,
                ))

    def _finalize_pass_pdi(self, override_reason=False):
        """Internal helper to finalize pass pdi."""
        now = fields.Datetime.now()
        for rec in self:
            pending_lines = rec.line_ids.filtered(lambda l: l.status == 'pending')
            if pending_lines:
                pending_lines.with_context(skip_state_lock=True).write({
                    'status': 'passed',
                })
            vals = {
                'state': 'passed',
                'inspector_id': self.env.user.id,
                'inspection_date': now,
            }
            if override_reason:
                vals.update({
                    'override_reason': override_reason,
                    'overridden_by_id': self.env.user.id,
                    'override_date': now,
                })
            rec.with_context(skip_state_lock=True).write(vals)
            if override_reason:
                rec.message_post(body=_(
                    'PDI marked PASSED (with override by Quality Inspector %s). Override Reason: %s',
                    self.env.user.name,
                    override_reason,
                ))
            else:
                rec.message_post(body=_('PDI marked PASSED by Quality Inspector %s.', self.env.user.name))
            rec._send_customer_pdi_result_email()
            if rec.sale_order_id:
                rec.sale_order_id.sudo()._ensure_insurance_policy_request()
                rec.sale_order_id.sudo().message_post(body=_(
                    'PDI Checklist (%s) marked PASSED. Insurance policy request has been initiated; customer invoice creation will be enabled once Insurance is Issued.',
                    rec.name,
                ))

    def action_pass_pdi(self):
        """Execute workflow action: pass pdi."""
        if not self.env.user.has_group('automobile_sales.group_quality_inspector'):
            raise AccessError(_('Only a Quality Inspector can mark PDI as Passed.'))
        if any(r.state not in ('in_progress', 'submitted') for r in self):
            raise UserError(_('Only In Progress or Submitted PDI inspections can be marked Passed.'))
        failed_pdis = self.filtered(lambda r: r.line_ids.filtered(lambda l: l.status == 'failed'))
        if failed_pdis:
            if len(self) > 1:
                raise UserError(_(
                    'PDI %s has failed checklist item(s). Please open it individually to provide an override reason.',
                    ', '.join(failed_pdis.mapped('name')),
                ))
            return {
                'name': _('Override Failed PDI Checks'),
                'type': 'ir.actions.act_window',
                'res_model': 'automobile.pdi.override.wizard',
                'view_mode': 'form',
                'views': [(False, 'form')],
                'target': 'new',
                'context': {'default_pdi_id': self.id},
            }
        self._finalize_pass_pdi()
        return True

    def action_fail_pdi(self):
        """Execute workflow action: fail pdi."""
        if not self.env.user.has_group('automobile_sales.group_quality_inspector'):
            raise AccessError(_('Only a Quality Inspector can mark PDI as Failed.'))
        self.ensure_one()
        if self.state not in ('in_progress', 'submitted'):
            raise UserError(_('Only In Progress or Submitted PDI inspections can be marked Failed.'))
        return {
            'name': _('Failed PDI Disposition'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.pdi.fail.wizard',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {'default_pdi_id': self.id},
        }

    def _create_followup_pdi(
        self,
        reason='repair_completed',
        source_label='',
        re_pdi_user=False,
        re_pdi_deadline=False,
        auto_assign=False,
    ):
        """Internal helper to create followup pdi."""
        self.ensure_one()
        order = self.sale_order_id
        vehicle = order.sudo()._assign_or_create_fleet_unit()
        prev_chain_ids = (self.sudo().previous_pdi_ids | self).ids
        create_ctx = {'skip_inspector_new_notify': True} if auto_assign else {}
        new_pdi = self.env['automobile.pdi'].sudo().with_context(**create_ctx).create({
            'sale_order_id': order.id,
            'picking_id': self.picking_id.id if self.picking_id else False,
            'company_id': order.company_id.id,
            'fleet_vehicle_id': vehicle.id if vehicle else False,
            'previous_pdi_ids': [Command.set(prev_chain_ids)],
            'attempt_number': (self.attempt_number or 1) + 1,
            'inspector_id': (
                self.inspector_id.id
                if self.inspector_id and self.inspector_id.sudo().has_group('automobile_sales.group_quality_inspector')
                else self._resolve_default_inspector().id
            ),
            'quality_user_id': re_pdi_user.id if re_pdi_user else False,
            'inspection_deadline': re_pdi_deadline or False,
            'employee_notified': False,
        })
        order.sudo().write({'pdi_id': new_pdi.id})
        msg = _(
            'New PDI Inspection (%s — Attempt #%s) created (%s) following failed %s.',
            new_pdi.name,
            new_pdi.attempt_number,
            source_label or reason,
            self.name,
        )
        new_pdi.message_post(body=msg)
        order.sudo().message_post(body=msg)
        if self.picking_id:
            self.picking_id.sudo().message_post(body=msg)
        if auto_assign and new_pdi.quality_user_id and new_pdi.inspection_deadline:
            new_pdi.with_user(self.env.user).action_assign_quality_employee()
        return new_pdi

    def _find_vendor_source_for_product(self):
        """Internal helper to find vendor source for product."""
        self.ensure_one()
        if self.vehicle_product_id:
            in_move = self.env['stock.move'].sudo().search([
                ('product_id', '=', self.vehicle_product_id.id),
                ('state', '=', 'done'),
                ('picking_id.picking_type_code', '=', 'incoming'),
                ('picking_id.location_id.usage', '=', 'supplier'),
            ], order='date desc, id desc', limit=1)
            if in_move and in_move.picking_id:
                picking = in_move.picking_id
                vendor = picking.partner_id or (picking.purchase_id.partner_id if picking.purchase_id else False)
                return picking, vendor
        return self.env['stock.picking'], self.env['res.partner']

    def _initiate_vendor_return_picking(self, source_picking, vendor, reason):
        """Internal helper to initiate vendor return picking."""
        self.ensure_one()
        so_picking = self.picking_id or self.sale_order_id.picking_ids.filtered(
            lambda pk: pk.picking_type_code == 'outgoing' and pk.state not in ('done', 'cancel')
        )[:1]
        product = self.vehicle_product_id or (so_picking.move_ids[:1].product_id if so_picking else False)
        if so_picking and so_picking.state in ('confirmed', 'waiting', 'partially_available', 'assigned'):
            so_picking.sudo().do_unreserve()
        if self.sale_order_id.fleet_vehicle_id:
            self.sale_order_id.sudo().write({'fleet_vehicle_id': False})

        return_picking = False
        if source_picking and source_picking.exists():
            return_picking = source_picking.sudo()._create_return()
            veh_moves = return_picking.move_ids.filtered(lambda m: m.product_id == product)
            other_moves = return_picking.move_ids - veh_moves
            if other_moves:
                other_moves.unlink()
            ret_move = veh_moves[:1]
            if ret_move:
                ret_move.write({'product_uom_qty': 1.0})
                return_picking.write({
                    'partner_id': vendor.id if vendor else return_picking.partner_id.id,
                    'origin': f'{source_picking.name} / {self.name}',
                    'note': reason,
                })
                return_picking.action_confirm()
                return_picking.action_assign()
        else:
            warehouse = (
                so_picking.picking_type_id.warehouse_id
                if so_picking and so_picking.picking_type_id.warehouse_id
                else self.env['stock.warehouse'].sudo().search([('company_id', '=', self.company_id.id)], limit=1)
            )
            supplier_loc = self.env['stock.location'].sudo().search([('usage', '=', 'supplier')], limit=1)
            out_type = warehouse.out_type_id if warehouse else self.env['stock.picking.type'].sudo().search([
                ('company_id', '=', self.company_id.id),
                ('code', '=', 'outgoing'),
            ], limit=1)
            if warehouse and supplier_loc and out_type and product:
                return_picking = self.env['stock.picking'].sudo().create({
                    'picking_type_id': out_type.id,
                    'location_id': warehouse.lot_stock_id.id,
                    'location_dest_id': supplier_loc.id,
                    'partner_id': vendor.id if vendor else False,
                    'origin': f'{self.name} (Vendor Return)',
                    'note': reason,
                    'company_id': self.company_id.id,
                })
                self.env['stock.move'].sudo().create({
                    'product_id': product.id,
                    'product_uom_qty': 1.0,
                    'uom_id': product.uom_id.id,
                    'picking_id': return_picking.id,
                    'location_id': warehouse.lot_stock_id.id,
                    'location_dest_id': supplier_loc.id,
                    'company_id': self.company_id.id,
                })
                return_picking.action_confirm()
                return_picking.action_assign()
        return return_picking, so_picking

    def _has_other_stock_for_replacement(self, so_picking):
        """Internal helper to has other stock for replacement."""
        self.ensure_one()
        product = self.vehicle_product_id
        if not product:
            return False
        warehouse = (
            so_picking.picking_type_id.warehouse_id
            if so_picking and so_picking.picking_type_id.warehouse_id
            else self.env['stock.warehouse'].sudo().search([('company_id', '=', self.company_id.id)], limit=1)
        )
        stock_loc = warehouse.lot_stock_id if warehouse else False
        if not stock_loc:
            return False
        free_qty = self.env['stock.quant'].sudo()._get_available_quantity(product, stock_loc)
        return free_qty >= 1.0

    def _apply_failure_disposition(
        self,
        disposition,
        reason,
        repair_user=False,
        repair_notes='',
        source_picking=False,
        vendor=False,
        re_pdi_user=False,
        re_pdi_deadline=False,
    ):
        """Internal helper to apply failure disposition."""
        self.ensure_one()
        if self.state not in ('in_progress', 'submitted'):
            raise UserError(_('Only In Progress or Submitted PDI inspections can be marked Failed.'))
        now = fields.Datetime.now()
        vals = {
            'state': 'failed',
            'inspector_id': self.env.user.id,
            'inspection_date': now,
            'failure_disposition': disposition,
            'failure_reason': reason,
        }
        if disposition == 'repair':
            RepairOrder = self.env['repair.order'].sudo()
            lot = RepairOrder._resolve_repair_lot(
                self.vehicle_product_id,
                fleet_vehicle=self.fleet_vehicle_id,
                picking=self.picking_id,
                company=self.company_id,
            )
            repair = RepairOrder.with_company(self.company_id).create({
                'product_id': self.vehicle_product_id.id,
                'lot_id': lot.id if lot else False,
                'picking_id': self.picking_id.id if self.picking_id else False,
                'partner_id': self.partner_id.id if self.partner_id else False,
                'user_id': repair_user.id if repair_user else self.env.user.id,
                'internal_notes': f'{reason}\n{repair_notes}'.strip(),
                'automobile_pdi_id': self.id,
                'automobile_sale_order_id': self.sale_order_id.id,
            })
            repair.action_validate()
            vals['repair_order_id'] = repair.id
            self.with_context(skip_state_lock=True).write(vals)
            self.message_post(body=_(
                'PDI marked FAILED by %s. Disposition: Repair Vehicle (%s assigned to %s). Reason: %s',
                self.env.user.name,
                repair.name,
                (repair_user or self.env.user).name,
                reason,
            ))
        elif disposition == 'vendor_return':
            if not source_picking or not vendor:
                auto_picking, auto_vendor = self._find_vendor_source_for_product()
                source_picking = source_picking or auto_picking
                vendor = vendor or auto_vendor
            return_picking, so_picking = self._initiate_vendor_return_picking(source_picking, vendor, reason)
            if return_picking:
                vals['return_picking_id'] = return_picking.id

            has_stock = self._has_other_stock_for_replacement(so_picking)
            if has_stock and so_picking:
                self.with_context(skip_state_lock=True).write(vals)
                so_picking.sudo().action_assign()
                new_pdi = self._create_followup_pdi(
                    reason='stock_replacement_reserved',
                    source_label=_('In-Stock Replacement Reserved'),
                )
                self.message_post(body=_(
                    'PDI marked FAILED by %s. Disposition: Return to Vendor (%s). Replacement already in stock: reserved available vehicle and created fresh PDI %s.',
                    self.env.user.name,
                    return_picking.name if return_picking else '-',
                    new_pdi.name,
                ))
            else:
                if not vendor:
                    raise UserError(_('Please select the Purchase Vendor so a Replacement Purchase Order can be created.'))
                po = self.env['purchase.order'].sudo().with_company(self.company_id).create({
                    'partner_id': vendor.id,
                    'origin': f'{self.name} / {self.sale_order_id.name}',
                    'automobile_source_pdi_id': self.id,
                    'automobile_sale_order_id': self.sale_order_id.id,
                    'order_line': [
                        Command.create({
                            'product_id': self.vehicle_product_id.id,
                            'product_qty': 1.0,
                            'name': _('%s (PDI Replacement for %s)', self.vehicle_product_id.display_name, self.name),
                        })
                    ],
                })
                vals['replacement_po_id'] = po.id
                self.with_context(skip_state_lock=True).write(vals)
                self.message_post(body=_(
                    'PDI marked FAILED by %s. Disposition: Return to Vendor (%s). Replacement Purchase Order %s created because no good stock is available.',
                    self.env.user.name,
                    return_picking.name if return_picking else '-',
                    po.name,
                ))
        elif disposition == 're_pdi':
            self.with_context(skip_state_lock=True).write(vals)
            new_pdi = self._create_followup_pdi(
                reason='re_pdi',
                source_label=_('Re-PDI Requested (%s)', reason),
                re_pdi_user=re_pdi_user,
                re_pdi_deadline=re_pdi_deadline,
                auto_assign=bool(re_pdi_user and re_pdi_deadline),
            )
            self.message_post(body=_(
                'PDI marked FAILED by %s. Disposition: Re-PDI Inspection (%s created%s). Reason: %s',
                self.env.user.name,
                new_pdi.name,
                _(', assigned & notified employee: %s', re_pdi_user.name) if re_pdi_user else '',
                reason,
            ))
        else:
            raise UserError(_('Invalid PDI failure disposition "%s".', disposition))
        return True

    def action_view_sale_order(self):
        """Open window action for sale order."""
        self.ensure_one()
        return {
            'name': _('Sales Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'sale.order',
            'res_id': self.sale_order_id.id,
            'view_mode': 'form',
        }

    def action_view_picking(self):
        """Open window action for picking."""
        self.ensure_one()
        return {
            'name': _('Delivery Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'stock.picking',
            'res_id': self.picking_id.id,
            'view_mode': 'form',
        }

    def action_view_fleet_vehicle(self):
        """Open window action for fleet vehicle."""
        self.ensure_one()
        return {
            'name': _('Fleet Vehicle'),
            'type': 'ir.actions.act_window',
            'res_model': 'fleet.vehicle',
            'res_id': self.fleet_vehicle_id.id,
            'view_mode': 'form',
        }

    def action_view_repair_order(self):
        """Open the repair order linked to this failed PDI."""
        self.ensure_one()
        return {
            'name': _('Repair Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'repair.order',
            'res_id': self.repair_order_id.id,
            'view_mode': 'form',
        }

    def action_view_return_picking(self):
        """Open window action for return picking."""
        self.ensure_one()
        return {
            'name': _('Vendor Return Transfer'),
            'type': 'ir.actions.act_window',
            'res_model': 'stock.picking',
            'res_id': self.return_picking_id.id,
            'view_mode': 'form',
        }

    def action_view_replacement_po(self):
        """Open window action for replacement po."""
        self.ensure_one()
        return {
            'name': _('Replacement Purchase Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'purchase.order',
            'res_id': self.replacement_po_id.id,
            'view_mode': 'form',
        }

    def action_open_latest_followup_pdi(self):
        """Open window action for latest followup pdi."""
        self.ensure_one()
        target = self.followup_pdi_ids.sorted('id', reverse=True)[:1]
        return {
            'name': _('Re-PDI Attempt'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.pdi',
            'res_id': target.id,
            'view_mode': 'form',
        }


class AutomobilePdiLine(models.Model):
    """Vehicle PDI Checklist Line model."""

    _name = 'automobile.pdi.line'
    _description = 'Vehicle PDI Checklist Line'
    _order = 'sequence, id'

    pdi_id = fields.Many2one(
        'automobile.pdi',
        string='PDI Record',
        required=True,
        ondelete='cascade',
        help='PDI Record linked to this record.',
    )
    company_id = fields.Many2one(related='pdi_id.company_id', store=True, help='Company referenced from pdi_id.company_id.')
    sequence = fields.Integer(default=10, help='Sequence value recorded for this record.')
    name = fields.Char(string='Check Item', required=True, help='Check Item for this record.')
    status = fields.Selection(
        selection=[
            ('pending', 'Pending'),
            ('passed', 'Passed'),
            ('failed', 'Failed'),
        ],
        default='pending',
        required=True,
        help='Current selection for status.',
    )
    verified_by_id = fields.Many2one('res.users', string='Verified By', readonly=True, help='Verified By linked to this record.')
    checked_date = fields.Datetime(string='Checked Date & Time', readonly=True, help='Checked Date & Time for this record.')
    photo = fields.Binary(string='Photo', attachment=True, help='Photo for this record.')
    photo_filename = fields.Char(string='Photo File Name', help='Photo File Name for this record.')
    remarks = fields.Char(string='Remarks', help='Remarks for this record.')

    def _check_parent_lock(self, records=None):
        """Validate constraints on parent lock."""
        if self.env.context.get('skip_state_lock'):
            return
        recs = records if records is not None else self
        if any(l.pdi_id.state in ('passed', 'failed') for l in recs):
            raise AccessError(_('Completed or Failed PDI checklist items are preserved for audit and cannot be edited.'))
        if not self.env.user.has_group('automobile_sales.group_quality_inspector'):
            if any(l.pdi_id.state == 'submitted' for l in recs):
                raise AccessError(_('PDI checklist items cannot be edited after submission. Only a Quality Inspector can modify them.'))

    def write(self, vals):
        """Update records while enforcing dealership workflow locks and syncs."""
        self._check_parent_lock()
        vals = dict(vals)
        if 'status' in vals:
            if vals['status'] in ('passed', 'failed'):
                vals['verified_by_id'] = self.env.user.id
                vals['checked_date'] = fields.Datetime.now()
            else:
                vals['verified_by_id'] = False
                vals['checked_date'] = False
        res = super().write(vals)
        for line in self:
            if 'status' in vals or 'remarks' in vals:
                line.pdi_id.message_post(body=_(
                    'Checklist item "%s" updated: Status=%s, Checked By=%s, Date/Time=%s, Remarks=%s.',
                    line.name,
                    line.status,
                    line.verified_by_id.name or '-',
                    line.checked_date or '-',
                    line.remarks or '-',
                ))
        return res

    @api.model_create_multi
    def create(self, vals_list):
        """Create records with automobile dealership defaults and validations."""
        now = fields.Datetime.now()
        prepared = []
        for vals in vals_list:
            item = dict(vals)
            if item.get('status') in ('passed', 'failed'):
                item.setdefault('verified_by_id', self.env.user.id)
                item.setdefault('checked_date', now)
            prepared.append(item)
        lines = super().create(prepared)
        if not self.env.context.get('skip_state_lock') and not self.env.user.has_group('automobile_sales.group_quality_inspector'):
            if any(l.pdi_id.state in ('submitted', 'passed', 'failed') for l in lines):
                raise AccessError(_('Cannot add checklist lines after PDI submission.'))
        return lines

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        """Enforce deletion rule: draft only."""
        if any(l.pdi_id.state != 'draft' for l in self):
            raise UserError(_('Checklist lines cannot be deleted when PDI is not in Draft state.'))
