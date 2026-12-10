# -*- coding: utf-8 -*-

import re
import uuid

from odoo import Command, api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError


class AutomobileTradeIn(models.Model):
    _name = 'automobile.trade.in'
    _description = 'Vehicle Trade-In Evaluation'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(
        string='Reference',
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
    currency_id = fields.Many2one(
        'res.currency',
        related='company_id.currency_id',
        store=True,
    )
    lead_id = fields.Many2one(
        'crm.lead',
        string='CRM Inquiry',
        ondelete='set null',
        tracking=True,
    )
    job_card_id = fields.Many2one(
        'automobile.job.card',
        string='Job Card',
        ondelete='set null',
        tracking=True,
    )
    sale_order_id = fields.Many2one(
        'sale.order',
        string='Sales Order',
        ondelete='set null',
        tracking=True,
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        required=True,
        tracking=True,
    )
    fleet_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Trade-In Fleet Model',
        tracking=True,
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Trade-In Fleet Unit',
        copy=False,
        tracking=True,
    )
    trade_in_brand = fields.Char(
        string='Trade-In Brand',
        tracking=True,
    )
    trade_in_model = fields.Char(
        string='Trade-In Model',
        tracking=True,
    )
    vehicle_display = fields.Char(
        string='Trade-In Vehicle',
        compute='_compute_vehicle_display',
    )
    vehicle_year = fields.Char(string='Manufacturing Year', size=4, tracking=True)
    registration_number = fields.Char(string='Registration Number', tracking=True)
    vin_number = fields.Char(string='VIN / Chassis Number', tracking=True)
    odometer_km = fields.Float(string='Odometer (km)', tracking=True)

    inspection_location = fields.Char(
        string='Inspection Location',
        tracking=True,
    )
    inspection_datetime = fields.Datetime(
        string='Inspection Date & Time',
        default=fields.Datetime.now,
        tracking=True,
    )
    trade_employee_id = fields.Many2one(
        'res.users',
        string='Assigned Trade Employee',
        domain="[('share', '=', False)]",
        tracking=True,
    )
    inspector_id = fields.Many2one(
        'res.users',
        string='Trade-In Inspector',
        domain="[('share', '=', False)]",
        default=lambda self: self._default_inspector_id(),
        tracking=True,
    )
    expected_value = fields.Monetary(
        string='Customer Expected Value',
        currency_field='currency_id',
        tracking=True,
    )
    assessed_value = fields.Monetary(
        string='Approved Trade-In Value',
        currency_field='currency_id',
        tracking=True,
    )
    attachment_ids = fields.Many2many(
        'ir.attachment',
        'automobile_trade_in_attachment_rel',
        'trade_in_id',
        'attachment_id',
        string='Inspection Photos & Documents',
        tracking=True,
    )
    employee_notes = fields.Text(string='Trade Employee Inspection Notes', tracking=True)
    inspector_remarks = fields.Text(string='Inspector Approval / Rejection Remarks', tracking=True)
    access_token = fields.Char(string='Customer Response Token', copy=False)
    customer_response_date = fields.Datetime(string='Customer Response Date', readonly=True, tracking=True)

    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('pending_inspection', 'Pending Employee Inspection'),
            ('submitted', 'Submitted for Inspector Review'),
            ('passed', 'Passed by Inspector (Awaiting Customer)'),
            ('rejected', 'Rejected by Inspector'),
            ('customer_accepted', 'Accepted by Customer'),
            ('customer_rejected', 'Rejected by Customer'),
            ('applied', 'Applied to Quotation'),
            ('cancelled', 'Cancelled'),
        ],
        string='Status',
        default='draft',
        required=True,
        tracking=True,
    )
    is_editable = fields.Boolean(compute='_compute_is_editable')

    def _compute_is_editable(self):
        user = self.env.user
        is_inspector = user.has_group('automobile_sales.group_trade_in_inspector')
        is_trade_emp = user.has_group('automobile_sales.group_trade_employee')
        for rec in self:
            if is_inspector:
                rec.is_editable = True
            elif is_trade_emp:
                rec.is_editable = rec.state in ('draft', 'pending_inspection')
            else:
                rec.is_editable = rec.state == 'draft'

    @api.model
    def _default_inspector_id(self):
        group = self.env.ref('automobile_sales.group_trade_in_inspector', raise_if_not_found=False)
        if group and group.user_ids:
            return group.user_ids.filtered(lambda u: not u.share)[:1].id
        return self.env.user.id

    @api.depends('trade_in_brand', 'trade_in_model', 'fleet_model_id', 'name')
    def _compute_vehicle_display(self):
        for rec in self:
            parts = [p.strip() for p in (rec.trade_in_brand, rec.trade_in_model) if p and p.strip()]
            rec.vehicle_display = ' '.join(parts) or rec.fleet_model_id.display_name or rec.name

    @api.constrains('vehicle_year')
    def _check_vehicle_year(self):
        max_year = fields.Date.context_today(self).year + 1
        for rec in self.filtered('vehicle_year'):
            year_str = (rec.vehicle_year or '').strip()
            if not re.fullmatch(r'\d{4}', year_str) or not (1900 <= int(year_str) <= max_year):
                raise ValidationError(_('Manufacturing Year must be a valid 4-digit year (e.g. 2020, between 1900 and %s).', max_year))

    @api.onchange('fleet_model_id')
    def _onchange_fleet_model_id(self):
        for rec in self:
            if rec.fleet_model_id:
                if rec.fleet_model_id.brand_id and not rec.trade_in_brand:
                    rec.trade_in_brand = rec.fleet_model_id.brand_id.name
                if not rec.trade_in_model:
                    rec.trade_in_model = rec.fleet_model_id.name

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals.get('name') == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('automobile.trade.in') or _('New')
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.context.get('skip_state_lock') and not self.env.user.has_group('automobile_sales.group_trade_in_inspector'):
            if self.env.user.has_group('automobile_sales.group_trade_employee'):
                locked = self.filtered(lambda r: r.state not in ('draft', 'pending_inspection'))
            else:
                locked = self.filtered(lambda r: r.state != 'draft')
            if locked:
                raise AccessError(_(
                    'Trade-In %s cannot be modified once submitted. Only a Trade-In Inspector can edit it (all edits are tracked).',
                    ', '.join(locked.mapped('name')),
                ))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        if any(rec.state != 'draft' for rec in self):
            raise UserError(_('Trade-In records cannot be deleted once moved out of Draft status.'))

    def _sanitize_trade_in_mail_template(self, template):
        if template and template.body_html and 'vehicle_make_model' in template.body_html:
            template.sudo().write({
                'body_html': template.body_html.replace('vehicle_make_model', 'vehicle_display'),
            })

    def action_send_for_inspection(self):
        template = self.env.ref('automobile_sales.mail_template_trade_in_employee_notify', raise_if_not_found=False)
        self._sanitize_trade_in_mail_template(template)
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('Only Draft trade-ins can be assigned for inspection.'))
            if not rec.trade_employee_id:
                raise UserError(_('Please assign a Trade Employee before sending %s for inspection.', rec.name))
            rec.with_context(skip_state_lock=True).write({'state': 'pending_inspection'})
            if template and (rec.trade_employee_id.email or rec.trade_employee_id.partner_id.email):
                template.sudo().send_mail(rec.id, force_send=False)
            rec.message_post(body=_(
                'Assigned to Trade Employee %s for inspection at %s on %s. Notification email queued.',
                rec.trade_employee_id.name,
                rec.inspection_location or '-',
                rec.inspection_datetime or '-',
            ))
        return True

    def action_submit_inspection(self):
        if not self.env.user.has_group('automobile_sales.group_trade_employee'):
            raise AccessError(_('Only Trade Employees or Trade-In Inspectors can submit inspection documents.'))
        for rec in self:
            if rec.state != 'pending_inspection':
                raise UserError(_('Trade-In %s must be in Pending Employee Inspection state to submit.', rec.name))
            if not rec.attachment_ids and not rec.message_attachment_count:
                raise UserError(_('Please upload at least one inspection document or photo before submitting %s.', rec.name))
            rec.with_context(skip_state_lock=True).write({'state': 'submitted'})
            rec.message_post(body=_('Trade-in documents submitted by %s for Inspector review. Record is now locked for employees.', self.env.user.name))
        return True

    def _ensure_trade_in_fleet_unit(self):
        self.ensure_one()
        if self.fleet_vehicle_id or not self.fleet_model_id:
            return self.fleet_vehicle_id
        tradein_state = self.env.ref('automobile_sales.fleet_vehicle_state_trade_in', raise_if_not_found=False)
        vehicle = self.env['fleet.vehicle'].sudo().with_context(skip_fleet_product_sync=True).create({
            'model_id': self.fleet_model_id.id,
            'company_id': self.company_id.id,
            'vehicle_role': 'trade_in',
            'trade_in_id': self.id,
            'customer_id': self.partner_id.id,
            'driver_id': self.partner_id.id,
            'vin_sn': self.vin_number or False,
            'license_plate': self.registration_number.strip() if self.registration_number else False,
            'odometer': self.odometer_km or 0.0,
            'net_car_value': self.assessed_value or 0.0,
            'state_id': tradein_state.id if tradein_state else False,
        })
        self.with_context(skip_state_lock=True).write({'fleet_vehicle_id': vehicle.id})
        return vehicle

    def _ensure_report_on_mail_template(self, template):
        self._sanitize_trade_in_mail_template(template)
        report = self.env.ref('automobile_sales.action_report_trade_in_evaluation', raise_if_not_found=False)
        if template and report and report not in template.report_template_ids:
            template.sudo().write({'report_template_ids': [Command.link(report.id)]})

    def action_pass_trade_in(self):
        if not self.env.user.has_group('automobile_sales.group_trade_in_inspector'):
            raise AccessError(_('Only a Trade-In Inspector can pass a Trade-In evaluation.'))
        template = self.env.ref('automobile_sales.mail_template_trade_in_customer_offer', raise_if_not_found=False)
        self._ensure_report_on_mail_template(template)
        for rec in self:
            if rec.state != 'submitted':
                raise UserError(_('Only Submitted trade-in evaluations can be passed.'))
            if rec.assessed_value <= 0:
                raise UserError(_('Approved Trade-In Value must be greater than zero before passing %s.', rec.name))
            token = rec.access_token or uuid.uuid4().hex
            rec.with_context(skip_state_lock=True).write({
                'state': 'passed',
                'inspector_id': self.env.user.id,
                'access_token': token,
            })
            rec._ensure_trade_in_fleet_unit()
            if template and rec.partner_id.email:
                template.sudo().send_mail(rec.id, force_send=False)
            rec.message_post(body=_(
                'Trade-In %s PASSED by Inspector %s at value %s. Offer email with Accept/Reject options sent to customer.',
                rec.name,
                self.env.user.name,
                rec.assessed_value,
            ))
        return True

    def action_reject_trade_in(self):
        if not self.env.user.has_group('automobile_sales.group_trade_in_inspector'):
            raise AccessError(_('Only a Trade-In Inspector can reject a Trade-In evaluation.'))
        template = self.env.ref('automobile_sales.mail_template_trade_in_customer_rejected', raise_if_not_found=False)
        self._ensure_report_on_mail_template(template)
        for rec in self:
            if rec.state != 'submitted':
                raise UserError(_('Only Submitted trade-in evaluations can be rejected.'))
            if not rec.inspector_remarks:
                raise UserError(_('Please enter Inspector Remarks explaining the rejection of %s.', rec.name))
            rec.with_context(skip_state_lock=True).write({
                'state': 'rejected',
                'inspector_id': self.env.user.id,
            })
            if template and rec.partner_id.email:
                template.sudo().send_mail(rec.id, force_send=False)
            rec.message_post(body=_(
                'Trade-In %s REJECTED by Inspector %s. Customer notification sent.',
                rec.name,
                self.env.user.name,
            ))
        return True

    def action_customer_accept(self):
        for rec in self:
            if rec.state != 'passed':
                raise UserError(_('Only Passed trade-in offers awaiting customer response can be accepted.'))
            rec.with_context(skip_state_lock=True).write({
                'state': 'customer_accepted',
                'customer_response_date': fields.Datetime.now(),
            })
            rec.message_post(body=_('Customer %s ACCEPTED the Trade-In valuation of %s.', rec.partner_id.display_name, rec.assessed_value))
        return True

    def action_customer_reject(self):
        for rec in self:
            if rec.state != 'passed':
                raise UserError(_('Only Passed trade-in offers awaiting customer response can be rejected.'))
            rec.with_context(skip_state_lock=True).write({
                'state': 'customer_rejected',
                'customer_response_date': fields.Datetime.now(),
            })
            rec.message_post(body=_('Customer %s REJECTED the Trade-In valuation offer.', rec.partner_id.display_name))
        return True

    def action_cancel(self):
        for rec in self:
            rec.with_context(skip_state_lock=True).write({'state': 'cancelled'})
        return True

    def action_apply_to_sale_order(self):
        for rec in self:
            if rec.state != 'customer_accepted':
                raise UserError(_('Trade-In %s must be accepted by the customer before applying to a Quotation.', rec.name))
            if not rec.sale_order_id or rec.sale_order_id.state in ('sale', 'cancel'):
                raise UserError(_('A valid Draft/Sent Quotation must be linked to apply trade-in credit.'))
            product = rec.company_id._get_automobile_service_product('trade_in')
            if not product:
                raise UserError(_('Configure a Trade-In Deduction Product in Dealership Settings first.'))
            existing_line = rec.sale_order_id.order_line.filtered(lambda l: l.automobile_line_type == 'trade_in')[:1]
            vals = {
                'product_id': product.id,
                'name': _('Trade-In Credit: %s (%s)', rec.vehicle_display, rec.registration_number or rec.vin_number or rec.name),
                'product_uom_qty': 1.0,
                'price_unit': -abs(rec.assessed_value),
                'automobile_line_type': 'trade_in',
            }
            if existing_line:
                existing_line.write(vals)
            else:
                vals.update({'order_id': rec.sale_order_id.id, 'sequence': 900})
                self.env['sale.order.line'].create(vals)
            rec.sudo().with_context(skip_state_lock=True).write({
                'sale_order_id': rec.sale_order_id.id,
                'state': 'applied',
            })
        return True

    def action_view_lead(self):
        self.ensure_one()
        return {
            'name': _('Opportunity'),
            'type': 'ir.actions.act_window',
            'res_model': 'crm.lead',
            'res_id': self.lead_id.id,
            'view_mode': 'form',
        }

    def action_view_job_card(self):
        self.ensure_one()
        return {
            'name': _('Job Card'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.job.card',
            'res_id': self.job_card_id.id,
            'view_mode': 'form',
        }

    def action_view_sale_order(self):
        self.ensure_one()
        return {
            'name': _('Sales Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'sale.order',
            'res_id': self.sale_order_id.id,
            'view_mode': 'form',
        }

    def get_customer_decision_urls(self):
        self.ensure_one()
        base_url = self.get_base_url()
        token = self.access_token or ''
        return {
            'accept_url': f'{base_url}/automobile/trade_in/{self.id}/accept?token={token}',
            'reject_url': f'{base_url}/automobile/trade_in/{self.id}/reject?token={token}',
        }
