# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError


class AutomobileRtoRegistration(models.Model):
    _name = 'automobile.rto.registration'
    _description = 'Vehicle RTO Registration'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(
        string='RTO Reference',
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
    currency_id = fields.Many2one(related='company_id.currency_id', store=True)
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
    rto_user_id = fields.Many2one(
        'res.users',
        string='Registration Officer',
        default=lambda self: self.env.user,
        tracking=True,
    )
    id_proof_type = fields.Char(string='Customer ID Proof Type', tracking=True)
    id_proof_number = fields.Char(string='Customer ID Proof Number', tracking=True)
    rto_office = fields.Char(string='RTO Office', tracking=True)
    application_no = fields.Char(string='RTO Application Number', tracking=True)
    temp_reg_no = fields.Char(string='Temporary Registration No.', tracking=True)
    perm_reg_no = fields.Char(string='Permanent Registration No.', tracking=True)
    rto_fee_paid = fields.Monetary(string='RTO Fee Paid', currency_field='currency_id', tracking=True)
    registration_date = fields.Date(string='Registration Date', tracking=True)
    attachment_ids = fields.Many2many(
        'ir.attachment',
        'automobile_rto_attachment_rel',
        'rto_id',
        'attachment_id',
        string='RTO Documents',
        tracking=True,
    )
    notes = fields.Text(string='RTO Notes', tracking=True)
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('submitted', 'Submitted'),
            ('registered', 'Registered'),
            ('cancelled', 'Cancelled'),
        ],
        string='Registration Status',
        default='draft',
        required=True,
        tracking=True,
    )
    rto_ready_email_sent = fields.Boolean(
        string='RTO Ready Email Sent',
        copy=False,
        tracking=True,
    )
    is_editable = fields.Boolean(compute='_compute_is_editable')
    is_delivery_vehicle_in_stock = fields.Boolean(
        related='sale_order_id.is_delivery_vehicle_in_stock',
        string='Delivery Vehicles On Hand',
    )

    def _compute_is_editable(self):
        is_mgr = self.env.user.has_group('automobile_sales.group_automobile_sales_manager')
        for rec in self:
            rec.is_editable = is_mgr or rec.state == 'draft'

    def _send_customer_rto_ready_email(self):
        template = self.env.ref('automobile_sales.mail_template_rto_ready_customer', raise_if_not_found=False)
        for rec in self:
            if rec.rto_ready_email_sent:
                continue
            if template and rec.partner_id.email:
                rec.company_id._send_automobile_mail(
                    template,
                    rec.id,
                    recipient_partner=rec.partner_id,
                    sender_user=rec.sale_order_id.user_id or self.env.user,
                    force_send=False,
                )
                rec.with_context(skip_state_lock=True).write({'rto_ready_email_sent': True})
                rec.message_post(body=_(
                    'RTO registration readiness email sent to %s (%s).',
                    rec.partner_id.display_name,
                    rec.partner_id.email,
                ))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals.get('name') == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('automobile.rto.registration') or _('New')
        records = super().create(vals_list)
        records.filtered('is_delivery_vehicle_in_stock')._send_customer_rto_ready_email()
        return records

    def write(self, vals):
        if not self.env.context.get('skip_state_lock') and not self.env.user.has_group('automobile_sales.group_automobile_sales_manager'):
            locked = self.filtered(lambda r: r.state in ('submitted', 'registered', 'cancelled'))
            if locked:
                raise AccessError(_(
                    'RTO Registration %s is locked after submission/registration. Only a Sales Manager can edit it (all edits are tracked).',
                    ', '.join(locked.mapped('name')),
                ))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        if any(rec.state != 'draft' for rec in self):
            raise UserError(_('RTO Registration records cannot be deleted when not in Draft state.'))

    def _check_delivery_vehicles_in_stock(self):
        for rec in self:
            if not rec.is_delivery_vehicle_in_stock:
                raise UserError(_(
                    'All vehicles in the Delivery Order for %s must have on-hand stock before submitting or registering RTO %s.',
                    rec.sale_order_id.name,
                    rec.name,
                ))

    def action_submit_rto(self):
        if not self.env.user.has_group('automobile_sales.group_rto_registration'):
            raise AccessError(_('Only Registration Group members can manage RTO registrations.'))
        self._check_delivery_vehicles_in_stock()
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('Only Draft RTO registrations can be submitted.'))
            rec.with_context(skip_state_lock=True).write({
                'state': 'submitted',
                'rto_user_id': self.env.user.id,
            })
            rec.message_post(body=_('RTO application submitted by %s. Record locked for non-managers.', self.env.user.name))
        return True

    def action_mark_registered(self):
        if not self.env.user.has_group('automobile_sales.group_rto_registration'):
            raise AccessError(_('Only Registration Group or Sales Manager can mark a vehicle as Registered.'))
        self._check_delivery_vehicles_in_stock()
        reg_state = self.env.ref('fleet.fleet_vehicle_state_registered', raise_if_not_found=False)
        for rec in self:
            if rec.state not in ('draft', 'submitted'):
                raise UserError(_('RTO Registration %s must be Draft or Submitted to mark as Registered.', rec.name))
            if not rec.perm_reg_no:
                raise UserError(_('Please enter the Permanent Registration No. before marking %s as Registered.', rec.name))
            plate = rec.perm_reg_no.strip()
            today = fields.Date.context_today(rec)
            rec.with_context(skip_state_lock=True).write({
                'state': 'registered',
                'registration_date': rec.registration_date or today,
                'rto_user_id': self.env.user.id,
            })
            if rec.fleet_vehicle_id:
                fleet_vals = {'license_plate': plate, 'acquisition_date': today}
                if reg_state:
                    fleet_vals['state_id'] = reg_state.id
                rec.fleet_vehicle_id.sudo().with_context(skip_fleet_product_sync=True).write(fleet_vals)
            if rec.rto_fee_paid > 0 and rec.sale_order_id.state in ('draft', 'sent'):
                rto_line = rec.sale_order_id.order_line.filtered(lambda l: l.automobile_line_type == 'rto_charge')[:1]
                if rto_line:
                    rto_line.sudo().with_context(skip_discount_lock=True).write({'price_unit': rec.rto_fee_paid})
            rec.message_post(body=_('RTO Registered with plate %s by %s.', plate, self.env.user.name))
            rec.sale_order_id.sudo()._check_and_send_delivery_ready_email()
        return True

    def action_cancel(self):
        if not self.env.user.has_group('automobile_sales.group_automobile_sales_manager'):
            raise AccessError(_('Only a Sales Manager can cancel an RTO registration record.'))
        for rec in self:
            rec.with_context(skip_state_lock=True).write({'state': 'cancelled'})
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
