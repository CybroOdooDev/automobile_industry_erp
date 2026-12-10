# -*- coding: utf-8 -*-

from odoo import Command, api, fields, models, _
from odoo.exceptions import AccessError, UserError


class AutomobilePdiTemplate(models.Model):
    _name = 'automobile.pdi.template'
    _description = 'Standard PDI Checklist Item Template'
    _order = 'sequence, id'

    sequence = fields.Integer(default=10)
    name = fields.Char(string='Check Item', required=True)
    active = fields.Boolean(default=True)


class AutomobilePdi(models.Model):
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
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        default=lambda self: self.env.company,
        index=True,
        tracking=True,
    )
    sale_order_id = fields.Many2one(
        'sale.order',
        string='Sales Order',
        required=True,
        ondelete='cascade',
        tracking=True,
    )
    partner_id = fields.Many2one(
        'res.partner',
        related='sale_order_id.partner_id',
        string='Customer',
        store=True,
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Fleet Vehicle (VIN)',
        tracking=True,
    )
    vehicle_product_id = fields.Many2one(
        'product.product',
        related='sale_order_id.vehicle_product_id',
        string='Vehicle Variant',
        store=True,
    )
    lot_id = fields.Many2one(
        'stock.lot',
        string='VIN / Serial Lot',
        tracking=True,
    )
    quality_user_id = fields.Many2one(
        'res.users',
        string='Quality Team Member',
        default=lambda self: self.env.user,
        tracking=True,
    )
    inspector_id = fields.Many2one(
        'res.users',
        string='Quality Inspector',
        tracking=True,
    )
    inspection_date = fields.Datetime(
        string='Inspection Date',
        default=fields.Datetime.now,
        tracking=True,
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
    )
    line_ids = fields.One2many(
        'automobile.pdi.line',
        'pdi_id',
        string='Checklist Items',
    )
    notes = fields.Text(string='Inspection Notes', tracking=True)
    override_reason = fields.Text(
        string='Failed Check Override Reason',
        readonly=True,
        copy=False,
        tracking=True,
    )
    overridden_by_id = fields.Many2one(
        'res.users',
        string='Overridden By',
        readonly=True,
        copy=False,
        tracking=True,
    )
    override_date = fields.Datetime(
        string='Override Date & Time',
        readonly=True,
        copy=False,
        tracking=True,
    )
    pdi_result_email_sent = fields.Boolean(
        string='PDI Result Email Sent',
        copy=False,
        tracking=True,
    )
    is_editable = fields.Boolean(compute='_compute_is_editable')

    def _compute_is_editable(self):
        is_inspector = self.env.user.has_group('automobile_sales.group_quality_inspector')
        for rec in self:
            rec.is_editable = is_inspector or rec.state in ('draft', 'in_progress')

    @api.model_create_multi
    def create(self, vals_list):
        Templates = self.env['automobile.pdi.template'].sudo().search([('active', '=', True)])
        for vals in vals_list:
            if not vals.get('name') or vals.get('name') == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('automobile.pdi') or _('New')
            if not vals.get('line_ids') and Templates:
                vals['line_ids'] = [
                    Command.create({'sequence': t.sequence, 'name': t.name, 'status': 'pending'})
                    for t in Templates
                ]
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.context.get('skip_state_lock') and not self.env.user.has_group('automobile_sales.group_quality_inspector'):
            locked = self.filtered(lambda p: p.state in ('submitted', 'passed', 'failed'))
            if locked:
                raise AccessError(_(
                    'PDI %s is locked after submission. Only a Quality Inspector can edit it (all edits are tracked).',
                    ', '.join(locked.mapped('name')),
                ))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        if any(rec.state != 'draft' for rec in self):
            raise UserError(_('PDI records cannot be deleted when not in Draft state.'))

    def action_start_inspection(self):
        if not self.env.user.has_group('automobile_sales.group_quality_team'):
            raise AccessError(_('Only Quality Team members can start PDI inspection.'))
        for rec in self:
            rec.with_context(skip_state_lock=True).write({
                'state': 'in_progress',
                'quality_user_id': self.env.user.id,
            })
        return True

    def action_submit_pdi(self):
        if not self.env.user.has_group('automobile_sales.group_quality_team'):
            raise AccessError(_('Only Quality Team members can submit PDI checklists.'))
        for rec in self:
            if rec.state not in ('draft', 'in_progress'):
                raise UserError(_('Only Draft or In Progress PDI checks can be submitted.'))
            rec.with_context(skip_state_lock=True).write({
                'state': 'submitted',
                'quality_user_id': self.env.user.id,
            })
            rec.message_post(body=_('PDI submitted by Quality Team (%s) for Quality Inspector review.', self.env.user.name))
        return True

    def _send_customer_pdi_result_email(self):
        template = self.env.ref('automobile_sales.mail_template_pdi_result_customer', raise_if_not_found=False)
        for rec in self:
            if template and rec.partner_id.email:
                template.sudo().send_mail(rec.id, force_send=False)
                rec.with_context(skip_state_lock=True).write({'pdi_result_email_sent': True})
                rec.message_post(body=_(
                    'PDI inspection result email sent to %s (%s).',
                    rec.partner_id.display_name,
                    rec.partner_id.email,
                ))

    def _finalize_pass_pdi(self, override_reason=False):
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
            rec.sale_order_id.sudo()._check_and_send_delivery_ready_email()

    def action_pass_pdi(self):
        if not self.env.user.has_group('automobile_sales.group_quality_inspector'):
            raise AccessError(_('Only a Quality Inspector can mark PDI as Passed.'))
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
                'target': 'new',
                'context': {'default_pdi_id': self.id},
            }
        self._finalize_pass_pdi()
        return True

    def action_fail_pdi(self):
        if not self.env.user.has_group('automobile_sales.group_quality_inspector'):
            raise AccessError(_('Only a Quality Inspector can mark PDI as Failed.'))
        now = fields.Datetime.now()
        for rec in self:
            rec.with_context(skip_state_lock=True).write({
                'state': 'failed',
                'inspector_id': self.env.user.id,
                'inspection_date': now,
            })
            rec.message_post(body=_('PDI marked FAILED by Quality Inspector %s.', self.env.user.name))
            rec._send_customer_pdi_result_email()
        return True

    def action_view_sale_order(self):
        self.ensure_one()
        return {
            'name': _('Sales Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'sale.order',
            'res_id': self.sale_order_id.id,
            'view_mode': 'form',
        }

    def action_view_fleet_vehicle(self):
        self.ensure_one()
        return {
            'name': _('Fleet Vehicle'),
            'type': 'ir.actions.act_window',
            'res_model': 'fleet.vehicle',
            'res_id': self.fleet_vehicle_id.id,
            'view_mode': 'form',
        }


class AutomobilePdiLine(models.Model):
    _name = 'automobile.pdi.line'
    _description = 'Vehicle PDI Checklist Line'
    _order = 'sequence, id'

    pdi_id = fields.Many2one(
        'automobile.pdi',
        string='PDI Record',
        required=True,
        ondelete='cascade',
    )
    company_id = fields.Many2one(related='pdi_id.company_id', store=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(string='Check Item', required=True)
    status = fields.Selection(
        selection=[
            ('pending', 'Pending'),
            ('passed', 'Passed'),
            ('failed', 'Failed'),
        ],
        default='pending',
        required=True,
    )
    verified_by_id = fields.Many2one('res.users', string='Verified By', readonly=True)
    checked_date = fields.Datetime(string='Checked Date & Time', readonly=True)
    remarks = fields.Char(string='Remarks')

    def _check_parent_lock(self, records=None):
        if self.env.context.get('skip_state_lock') or self.env.user.has_group('automobile_sales.group_quality_inspector'):
            return
        recs = records if records is not None else self
        if any(l.pdi_id.state in ('submitted', 'passed', 'failed') for l in recs):
            raise AccessError(_('PDI checklist items cannot be edited after submission. Only a Quality Inspector can modify them.'))

    def write(self, vals):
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
        if any(l.pdi_id.state != 'draft' for l in self):
            raise UserError(_('Checklist lines cannot be deleted when PDI is not in Draft state.'))
