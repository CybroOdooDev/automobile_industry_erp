# -*- coding: utf-8 -*-

from odoo import Command, api, fields, models, _
from odoo.exceptions import UserError


class AutomobileTradeIn(models.Model):
    _name = 'automobile.trade.in'
    _description = 'Vehicle Trade-In Evaluation'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(
        string='Reference',
        required=True,
        copy=False,
        default=lambda self: _('New Trade-In'),
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        default=lambda self: self.env.company,
        index=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='company_id.currency_id',
        store=True,
    )
    lead_id = fields.Many2one('crm.lead', string='CRM Opportunity', ondelete='set null')
    sale_order_id = fields.Many2one('sale.order', string='Sales Order', ondelete='cascade',compute='_compute_order_id')
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        readonly=False,
    )
    vehicle_make_model = fields.Char(string='Trade-In Make & Model', required=True, tracking=True)
    vehicle_year = fields.Integer(string='Manufacturing Year', tracking=True)
    registration_number = fields.Char(string='Registration Number', tracking=True)
    vin_number = fields.Char(string='VIN / Chassis Number', tracking=True)
    odometer_km = fields.Integer(string='Odometer (km)', tracking=True)
    expected_value = fields.Monetary(string='Customer Expected Value', currency_field='currency_id')
    assessed_value = fields.Monetary(string='Assessed Trade-In Value', currency_field='currency_id', tracking=True)
    status = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('pending_inspection', 'Pending Inspection'),
            ('inspected', 'Inspected & Files Submitted'),
            ('applied', 'Applied to Quotation'),
            ('cancelled', 'Cancelled'),
        ],
        string='Status',
        default='draft',
        required=True,
        tracking=True,
    )
    inspector_id = fields.Many2one(
        'res.users',
        string='Trade-In Inspector',
        default=lambda self: self._default_inspector_id(),
        domain="[('share', '=', False)]",
        tracking=True,
    )
    task_id = fields.Many2one('project.task', string='Inspector To-Do', readonly=True, copy=False)
    attachment_ids = fields.Many2many(
        'ir.attachment',
        'automobile_trade_in_attachment_rel',
        'trade_in_id',
        'attachment_id',
        string='Inspection Documents & Photos',
    )
    notes = fields.Text(string='Inspection Notes')

    @api.model
    def _default_inspector_id(self):
        """this function to fetch trade inspector from current company"""
        company_inspector = self.env.company.automobile_trade_in_inspector_id
        if company_inspector:
            return company_inspector.id
        group = self.env.ref('automobile_sales.group_trade_in_inspector', raise_if_not_found=False)
        if group and group.user_ids:
            return group.user_ids.filtered(lambda u: not u.share)[:1].id
        return self.env.user.id



    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals.get('name') == _('New Trade-In'):
                vehicle = vals.get('vehicle_make_model') or _('Vehicle')
                vals['name'] = _('Trade-In: %s', vehicle)
        return super().create(vals_list)



    @api.depends('lead_id.order_ids')
    def _compute_order_id(self):
        for rec in self:
            rec.sale_order_id = rec.lead_id.order_ids[:1]


    def action_create_inspector_todo(self):
        """Generate a To-Do task in project_todo for the Trade-In Inspector."""
        Task = self.env['project.task'].sudo()
        for rec in self:
            if rec.task_id:
                continue
            inspector = rec.inspector_id or self.env['res.users'].browse(rec._default_inspector_id())
            if not rec.inspector_id and inspector:
                rec.inspector_id = inspector
            description_parts = [
                f"<p><strong>Trade-In Vehicle:</strong> {rec.vehicle_make_model}</p>",
                f"<p><strong>Customer:</strong> {rec.partner_id.display_name or '-'}</p>",
                f"<p><strong>Registration / VIN:</strong> {rec.registration_number or '-'} / {rec.vin_number or '-'}</p>",
                f"<p><strong>Odometer:</strong> {rec.odometer_km} km | <strong>Expected Value:</strong> {rec.expected_value}</p>",
                "<p>Please inspect the vehicle, upload inspection photos/documents, set the assessed value, and submit.</p>",
            ]
            task = Task.create({
                'name': _('Inspect Trade-In of %s: %s', rec.partner_id.name ,rec.vehicle_make_model),
                'project_id': False,
                'user_ids': [Command.set(inspector.ids)] if inspector else [],
                'partner_id': rec.partner_id.id,
                'company_id': rec.company_id.id,
                'description': ''.join(description_parts),
                'trade_in_id': rec.id,
            })
            rec.write({
                'task_id': task.id,
                'status': 'pending_inspection',
            })
            rec.message_post(body=_('To-Do task %s created for inspector %s.', task.name, inspector.display_name))
        return True

    def action_submit_inspection(self):
        """Mark trade-in vehicle inspection as completed with submitted files."""
        for rec in self:
            if not rec.attachment_ids and not rec.message_attachment_count:
                raise UserError(_('Please attach at least one trade-in inspection file or photo before submitting.'))
            if rec.assessed_value <= 0:
                raise UserError(_('Assessed Trade-In Value must be greater than zero.'))
            rec.status = 'inspected'
            if rec.task_id and rec.task_id.state != '1_done':
                rec.task_id.sudo().write({'state': '1_done'})
            rec.message_post(body=_('Trade-in inspection submitted. Assessed value: %s', rec.assessed_value))
        return True

    def action_apply_to_sale_order(self):
        """Apply assessed trade-in value as a deduction line on the linked Sales Order."""
        for rec in self:
            if not rec.sale_order_id:
                raise UserError(_('No Sales Order is linked to this trade-in evaluation.'))
            if rec.sale_order_id.state in ('sale', 'cancel'):
                raise UserError(_('Cannot modify a confirmed or cancelled Sales Order.'))
            if rec.assessed_value <= 0:
                raise UserError(_('Please enter a positive Assessed Trade-In Value first.'))
            product = rec.company_id.automobile_trade_in_product_id
            if not product:
                raise UserError(_('Configure a Default Trade-In Credit Product in Sales Settings first.'))

            existing_line = rec.sale_order_id.order_line.filtered(lambda l: l.automobile_line_type == 'trade_in')[:1]
            line_vals = {
                'product_id': product.id,
                'name': _('Trade-In Deduction: %s (%s)', rec.vehicle_make_model, rec.registration_number or rec.vin_number or _('Assessed')),
                'product_uom_qty': 1.0,
                'price_unit': -abs(rec.assessed_value),
                'automobile_line_type': 'trade_in',
            }
            if existing_line:
                existing_line.write(line_vals)
            else:
                line_vals['order_id'] = rec.sale_order_id.id
                line_vals['sequence'] = 900
                self.env['sale.order.line'].create(line_vals)
            rec.status = 'applied'
        return True

    def action_cancel(self):
        """this methods will cancel the trade in evaluation"""
        for rec in self:
            rec.status = 'cancelled'
            rec.task_id.message_post(body=_('The vehicle (%s) inspection is cancelled.', rec.name,))
            rec.task_id.action_archive()

    def action_open_task(self):
        """Open the linked inspector To-Do task."""
        self.ensure_one()
        return {
            'name': _('Inspector To-Do'),
            'type': 'ir.actions.act_window',
            'res_model': 'project.task',
            'res_id': self.task_id.id,
            'view_mode': 'form',
        }

    def action_open_lead(self):
        """Open the linked CRM opportunity."""
        self.ensure_one()
        return {
            'name': _('CRM Opportunity'),
            'type': 'ir.actions.act_window',
            'res_model': 'crm.lead',
            'res_id': self.lead_id.id,
            'view_mode': 'form',
        }

    def action_open_sale_order(self):
        """Open the linked sales order."""
        self.ensure_one()
        return {
            'name': _('Sales Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'sale.order',
            'res_id': self.sale_order_id.id,
            'view_mode': 'form',
        }

