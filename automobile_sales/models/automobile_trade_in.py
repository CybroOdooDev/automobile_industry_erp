# -*- coding: utf-8 -*-

from datetime import datetime, timedelta
import re
import uuid

import pytz

from odoo import Command, api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import html_escape


class AutomobileTradeIn(models.Model):
    """Vehicle Trade-In Evaluation model."""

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
        help='Reference for this record.',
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
    currency_id = fields.Many2one(
        'res.currency',
        related='company_id.currency_id',
        store=True,
        help='Currency referenced from company_id.currency_id.',
    )
    job_card_id = fields.Many2one(
        'automobile.job.card',
        string='Job Card',
        ondelete='set null',
        tracking=True,
        copy=False,
        help='Job Card linked to this record.',
    )
    sale_order_id = fields.Many2one(
        'sale.order',
        string='Sales Order',
        ondelete='set null',
        tracking=True,
        copy=False,
        help='Sales Order linked to this record.',
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        required=True,
        tracking=True,
        help='Customer linked to this record.',
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Trade-In Fleet Unit',
        copy=False,
        tracking=True,
        help='Trade-In Fleet Unit linked to this record.',
    )
    trade_in_brand = fields.Char(
        string='Trade-In Brand',
        tracking=True,
        help='Trade-In Brand for this record.',
    )
    trade_in_model = fields.Char(
        string='Trade-In Model',
        tracking=True,
        help='Trade-In Model for this record.',
    )
    vehicle_display = fields.Char(
        string='Trade-In Vehicle',
        compute='_compute_vehicle_display',
        help='Trade-In Vehicle for this record.',
    )
    vehicle_year = fields.Char(string='Manufacturing Year', size=4, tracking=True, help='Manufacturing Year for this record.')
    registration_number = fields.Char(string='Registration Number', tracking=True,copy=False, help='Registration Number for this record.')
    vin_number = fields.Char(string='VIN / Chassis Number', tracking=True,copy=False, help='VIN / Chassis Number for this record.')
    odometer_km = fields.Float(string='Odometer (km)', tracking=True, help='Odometer (km) value recorded for this record.')

    inspection_location = fields.Char(
        string='Inspection Location',
        tracking=True,
        help='Inspection Location for this record.',
    )
    inspection_datetime = fields.Datetime(
        string='Inspection Date & Time',
        default=fields.Datetime.now,
        tracking=True,
        help='Inspection Date & Time for this record.',
    )
    trade_employee_id = fields.Many2one(
        'res.users',
        string='Assigned Trade Employee',
        domain="[('share', '=', False)]",
        tracking=True,
        help='Assigned Trade Employee linked to this record.',
    )
    inspector_id = fields.Many2one(
        'res.users',
        string='Trade-In Inspector',
        domain="[('share', '=', False)]",
        default=lambda self: self._default_inspector_id(),
        tracking=True,
        help='Trade-In Inspector linked to this record.',
    )
    expected_value = fields.Monetary(
        string='Customer Expected Value',
        currency_field='currency_id',
        tracking=True,
        copy=False,
        help='Customer Expected Value value recorded for this record.',
    )
    assessed_value = fields.Monetary(
        string='Approved Trade-In Value',
        currency_field='currency_id',
        tracking=True,
        help='Approved Trade-In Value value recorded for this record.',
    )
    attachment_ids = fields.Many2many(
        'ir.attachment',
        'automobile_trade_in_attachment_rel',
        'trade_in_id',
        'attachment_id',
        string='Inspection Photos & Documents',
        tracking=True,
        copy=False,
        help='Related inspection photos & documents associated with this record.',
    )
    employee_notes = fields.Text(string='Trade Employee Inspection Notes', tracking=True,copy=False, help='Trade Employee Inspection Notes for this record.')
    inspector_remarks = fields.Text(string='Inspector Approval / Rejection Remarks', tracking=True,copy=False, help='Inspector Approval / Rejection Remarks for this record.')
    access_token = fields.Char(string='Customer Response Token', copy=False, help='Customer Response Token for this record.')
    customer_response_date = fields.Datetime(string='Customer Response Date', readonly=True, tracking=True, help='Customer Response Date for this record.')
    customer_rejection_reason = fields.Text(
        string='Customer Rejection Reason',
        readonly=True,
        tracking=True,
        copy=False,
        help='Customer Rejection Reason for this record.',
    )
    customer_followup_action = fields.Selection(
        selection=[
            ('none', 'No Follow-Up'),
            ('re_examine', 'Re-Examine Same Vehicle'),
            ('extra_trade_in', 'Extra Trade-In Call Requested'),
        ],
        string='Customer Follow-Up Request',
        default='none',
        readonly=True,
        tracking=True,
        copy=False,
        help='Current selection for customer follow-up request.',
    )
    attempt_number = fields.Integer(
        string='Inspection Attempt #',
        default=1,
        readonly=True,
        copy=False,
        tracking=True,
        help='Inspection Attempt # value recorded for this record.',
    )
    previous_trade_in_id = fields.Many2one(
        'automobile.trade.in',
        string='Previous Trade-In Attempt',
        readonly=True,
        copy=False,
        tracking=True,
        help='Previous Trade-In Attempt linked to this record.',
    )
    previous_trade_in_ids = fields.Many2many(
        'automobile.trade.in',
        'automobile_trade_in_previous_rel',
        'trade_in_id',
        'previous_trade_in_id',
        string='Previous Trade-In Records',
        readonly=True,
        copy=False,
        help='Related previous trade-in records associated with this record.',
    )
    reexamination_ids = fields.One2many(
        'automobile.trade.in',
        'previous_trade_in_id',
        string='Re-Examination Attempts',
        help='Related re-examination attempts associated with this record.',
    )
    reexamination_count = fields.Integer(
        string='Re-Examinations',
        compute='_compute_reexamination_count',
        help='Re-Examinations value recorded for this record.',
    )
    extra_trade_in_call_event_id = fields.Many2one(
        'calendar.event',
        string='Extra Trade-In Call Event',
        readonly=True,
        copy=False,
        tracking=True,
        help='Extra Trade-In Call Event linked to this record.',
    )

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
        copy=False,
        help='Current selection for status.',
    )
    is_editable = fields.Boolean(compute='_compute_is_editable', help='Indicates whether is editable is enabled or active.')

    def _compute_is_editable(self):
        """Compute is editable."""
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

    def _compute_reexamination_count(self):
        """Compute reexamination count."""
        for rec in self:
            rec.reexamination_count = len(rec.reexamination_ids)

    @api.model
    def _default_inspector_id(self):
        """Return default value for inspector."""
        group = self.env.ref('automobile_sales.group_trade_in_inspector', raise_if_not_found=False)
        if group and group.user_ids:
            return group.user_ids.filtered(lambda u: not u.share)[:1].id
        return self.env.user.id

    @api.onchange('job_card_id')
    def _onchange_job_card_id(self):
        """Update dependent fields when job card changes."""
        for rec in self:
            if rec.job_card_id and rec.job_card_id.partner_id and not rec.partner_id:
                rec.partner_id = rec.job_card_id.partner_id

    @api.depends('trade_in_brand', 'trade_in_model', 'name')
    def _compute_vehicle_display(self):
        """Compute vehicle display."""
        for rec in self:
            parts = [p.strip() for p in (rec.trade_in_brand, rec.trade_in_model) if p and p.strip()]
            rec.vehicle_display = ' '.join(parts) or rec.name

    @api.constrains('vehicle_year')
    def _check_vehicle_year(self):
        """Validate constraints on vehicle year."""
        max_year = fields.Date.context_today(self).year + 1
        for rec in self.filtered('vehicle_year'):
            year_str = (rec.vehicle_year or '').strip()
            if not re.fullmatch(r'\d{4}', year_str) or not (1900 <= int(year_str) <= max_year):
                raise ValidationError(_('Manufacturing Year must be a valid 4-digit year (e.g. 2020, between 1900 and %s).', max_year))

    def _notify_inspector_new_trade_in(self):
        """Notify Trade-In Inspector when a new draft Trade-In is created from UI or Job Card."""
        template = self.env.ref('automobile_sales.mail_template_trade_in_inspector_new', raise_if_not_found=False)
        for rec in self:
            inspector = rec.inspector_id or self.env['res.users'].sudo().browse(rec._default_inspector_id())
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
            rec.sudo().activity_schedule(
                act_type_xmlid='mail.mail_activity_data_todo',
                date_deadline=fields.Date.context_today(rec),
                summary=_('Assign Trade Employee for %s', rec.name),
                note=_(
                    'New Trade-In record %s (%s) created for %s. Please assign a Trade Employee to complete the inspection.',
                    rec.name,
                    rec.vehicle_display or '-',
                    rec.partner_id.display_name or '-',
                ),
                user_id=inspector.id,
            )
            rec.sudo().message_post(body=_(
                'New Trade-In %s created. Inspector %s notified to assign a Trade Employee.',
                rec.name,
                inspector.name,
            ))

    @api.model_create_multi
    def create(self, vals_list):
        """Create records with automobile dealership defaults and validations."""
        for vals in vals_list:
            if not vals.get('name') or vals.get('name') == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('automobile.trade.in') or _('New')
        records = super().create(vals_list)
        for rec in records.filtered('job_card_id'):
            if rec not in rec.job_card_id.trade_in_ids:
                rec.job_card_id.sudo().with_context(
                    skip_trade_in_intake_lock=True,
                    skip_state_lock=True,
                    skip_so_sync=True,
                ).write({
                    'has_trade_in': True,
                    'trade_in_ids': [Command.link(rec.id)],
                })
        records.filtered(lambda r: r.state == 'draft')._notify_inspector_new_trade_in()
        return records

    def write(self, vals):
        """Update records while enforcing dealership workflow locks and syncs."""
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
        res = super().write(vals)
        if vals.get('job_card_id'):
            for rec in self.filtered('job_card_id'):
                if rec not in rec.job_card_id.trade_in_ids:
                    rec.job_card_id.sudo().with_context(
                        skip_trade_in_intake_lock=True,
                        skip_state_lock=True,
                        skip_so_sync=True,
                    ).write({
                        'has_trade_in': True,
                        'trade_in_ids': [Command.link(rec.id)],
                    })
        return res

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        """Enforce deletion rule: draft only."""
        if any(rec.state != 'draft' for rec in self):
            raise UserError(_('Trade-In records cannot be deleted once moved out of Draft status.'))

    def _sanitize_trade_in_mail_template(self, template):
        """Internal helper to sanitize trade in mail template."""
        if template and template.body_html and 'vehicle_make_model' in template.body_html:
            template.sudo().write({
                'body_html': template.body_html.replace('vehicle_make_model', 'vehicle_display'),
            })

    def _send_employee_inspection_email(self, template=None):
        """Send notification: send employee inspection email."""
        self.ensure_one()
        template = template or self.env.ref('automobile_sales.mail_template_trade_in_employee_notify', raise_if_not_found=False)
        self._sanitize_trade_in_mail_template(template)
        recipient_partner = self.trade_employee_id.partner_id
        target_email = self.trade_employee_id.email or recipient_partner.email
        if template and target_email:
            self.company_id._send_automobile_mail(
                template,
                self.id,
                recipient_partner=recipient_partner if recipient_partner.email else None,
                email_to=None if recipient_partner.email else target_email,
                sender_user=self.inspector_id or self.env.user,
                force_send=False,
            )

    def action_send_for_inspection(self):
        """Execute workflow action: send for inspection."""
        template = self.env.ref('automobile_sales.mail_template_trade_in_employee_notify', raise_if_not_found=False)
        self._sanitize_trade_in_mail_template(template)
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('Only Draft trade-ins can be assigned for inspection.'))
            if not rec.trade_employee_id:
                raise UserError(_('Please assign a Trade Employee before sending %s for inspection.', rec.name))
            rec.with_context(skip_state_lock=True).write({'state': 'pending_inspection'})
            rec.sudo().activity_feedback(['mail.mail_activity_data_todo'])
            rec._send_employee_inspection_email(template=template)
            rec.message_post(body=_(
                'Assigned to Trade Employee %s for inspection at %s on %s. Notification email queued.',
                rec.trade_employee_id.name,
                rec.inspection_location or '-',
                rec.inspection_datetime or '-',
            ))
        return True

    def action_submit_inspection(self):
        """Execute workflow action: submit inspection."""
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
        """Ensure trade in fleet unit exists and is synchronized."""
        self.ensure_one()
        if self.fleet_vehicle_id:
            return self.fleet_vehicle_id
        model_name = (self.trade_in_model or '').strip()
        if not model_name:
            return self.fleet_vehicle_id
        domain = [('name', '=ilike', model_name)]
        brand_name = (self.trade_in_brand or '').strip()
        if brand_name:
            domain.append(('brand_id.name', '=ilike', brand_name))
        fleet_model = self.env['fleet.vehicle.model'].sudo().search(domain, limit=1)
        if not fleet_model:
            return self.fleet_vehicle_id
        tradein_state = self.env.ref('automobile_sales.fleet_vehicle_state_trade_in', raise_if_not_found=False)
        vehicle = self.env['fleet.vehicle'].sudo().with_context(skip_fleet_product_sync=True).create({
            'model_id': fleet_model.id,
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
        """Ensure report on mail template exists and is synchronized."""
        self._sanitize_trade_in_mail_template(template)
        report = self.env.ref('automobile_sales.action_report_trade_in_evaluation', raise_if_not_found=False)
        if template and report and report not in template.report_template_ids:
            template.sudo().write({'report_template_ids': [Command.link(report.id)]})

    def action_pass_trade_in(self):
        """Execute workflow action: pass trade in."""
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
                'customer_response_date': False,
            })
            rec._ensure_trade_in_fleet_unit()
            if template and rec.partner_id.email:
                rec.company_id._send_automobile_mail(
                    template,
                    rec.id,
                    recipient_partner=rec.partner_id,
                    sender_user=self.env.user,
                    force_send=False,
                )
            rec.message_post(body=_(
                'Trade-In %s PASSED by Inspector %s at value %s. Offer email with Accept/Reject options sent to customer.',
                rec.name,
                self.env.user.name,
                rec.assessed_value,
            ))
        return True

    def action_reject_trade_in(self):
        """Execute workflow action: reject trade in."""
        if not self.env.user.has_group('automobile_sales.group_trade_in_inspector'):
            raise AccessError(_('Only a Trade-In Inspector can reject a Trade-In evaluation.'))
        template = self.env.ref('automobile_sales.mail_template_trade_in_customer_rejected', raise_if_not_found=False)
        self._ensure_report_on_mail_template(template)
        for rec in self:
            if rec.state != 'submitted':
                raise UserError(_('Only Submitted trade-in evaluations can be rejected.'))
            if not rec.inspector_remarks:
                raise UserError(_('Please enter Inspector Remarks explaining the rejection of %s.', rec.name))
            token = rec.access_token or uuid.uuid4().hex
            rec.with_context(skip_state_lock=True).write({
                'state': 'rejected',
                'inspector_id': self.env.user.id,
                'access_token': token,
                'customer_response_date': False,
            })
            if template and rec.partner_id.email:
                rec.company_id._send_automobile_mail(
                    template,
                    rec.id,
                    recipient_partner=rec.partner_id,
                    sender_user=self.env.user,
                    force_send=False,
                )
            rec.message_post(body=_(
                'Trade-In %s REJECTED by Inspector %s. Customer notification sent.',
                rec.name,
                self.env.user.name,
            ))
        return True

    def action_customer_accept(self):
        """Execute workflow action: customer accept."""
        for rec in self:
            if rec.state not in ('passed', 'rejected') or rec.customer_response_date:
                raise UserError(_('Only Trade-In evaluations awaiting customer response can be accepted.'))
            if rec.state == 'passed':
                rec.with_context(skip_state_lock=True).write({
                    'state': 'customer_accepted',
                    'customer_response_date': fields.Datetime.now(),
                })
                rec.message_post(body=_('Customer %s ACCEPTED the Trade-In valuation of %s.', rec.partner_id.display_name, rec.assessed_value))
            else:
                # Keep state='rejected' so rejected trade-ins never qualify for quotation credit.
                rec.with_context(skip_state_lock=True).write({
                    'customer_response_date': fields.Datetime.now(),
                    'customer_followup_action': 'none',
                })
                rec.message_post(body=_('Customer %s ACCEPTED the Trade-In rejection notice.', rec.partner_id.display_name))
        return True

    def _parse_call_datetime(self, raw_value):
        """Parse optional customer-preferred call datetime (naive UTC for Odoo storage)."""
        default_dt = (fields.Datetime.now() + timedelta(days=1)).replace(hour=4, minute=30, second=0, microsecond=0)
        if not raw_value:
            return default_dt
        if isinstance(raw_value, datetime):
            dt = raw_value
        else:
            cleaned = str(raw_value).strip().replace('T', ' ')
            if len(cleaned) == 16:
                cleaned = f'{cleaned}:00'
            try:
                dt = datetime.fromisoformat(cleaned)
            except ValueError:
                return default_dt
        if dt.tzinfo is not None:
            return dt.astimezone(pytz.UTC).replace(tzinfo=None)
        tz_name = (self.inspector_id.tz if self.inspector_id else False) or self.env.user.tz or 'UTC'
        try:
            local_tz = pytz.timezone(tz_name)
            return local_tz.localize(dt).astimezone(pytz.UTC).replace(tzinfo=None)
        except Exception:
            return dt

    def _create_reexamination_trade_in(self, reason):
        """Create a linked Attempt #N+1 Trade-In for the same vehicle while preserving rejection audit."""
        self.ensure_one()
        new_vals = {
            'company_id': self.company_id.id,
            'job_card_id': self.job_card_id.id if self.job_card_id else False,
            'sale_order_id': self.sale_order_id.id if self.sale_order_id else False,
            'partner_id': self.partner_id.id,
            'trade_in_brand': self.trade_in_brand,
            'trade_in_model': self.trade_in_model,
            'vehicle_year': self.vehicle_year,
            'registration_number': self.registration_number,
            'vin_number': self.vin_number,
            'odometer_km': self.odometer_km,
            'inspection_location': self.inspection_location,
            'inspection_datetime': self.inspection_datetime,
            'trade_employee_id': self.trade_employee_id.id if self.trade_employee_id else False,
            'inspector_id': self.inspector_id.id if self.inspector_id else self._default_inspector_id(),
            'expected_value': self.expected_value,
            'previous_trade_in_id': self.id,
            'previous_trade_in_ids': [Command.set((self.previous_trade_in_ids | self).ids)],
            'attempt_number': (self.attempt_number or 1) + 1,
            'state': 'pending_inspection' if self.trade_employee_id else 'draft',
        }
        new_trade_in = self.env['automobile.trade.in'].sudo().with_context(skip_state_lock=True).create(new_vals)
        if self.job_card_id:
            jc_vals = {'trade_in_ids': [Command.link(new_trade_in.id)]}
            if self.job_card_id.trade_in_id == self:
                jc_vals['trade_in_id'] = new_trade_in.id
            self.job_card_id.sudo().with_context(
                skip_trade_in_intake_lock=True,
                skip_state_lock=True,
                skip_so_sync=True,
            ).write(jc_vals)
        if new_trade_in.state == 'pending_inspection':
            new_trade_in._send_employee_inspection_email()
        new_trade_in.message_post(body=_(
            'Re-examination Attempt #%s created from rejected Trade-In %s. Customer reason: %s',
            new_trade_in.attempt_number,
            self.name,
            reason,
        ))
        self.message_post(body=_(
            'Customer requested re-examination of the same vehicle. Created new Trade-In %s (Attempt #%s).',
            new_trade_in.name,
            new_trade_in.attempt_number,
        ))
        return new_trade_in

    def _schedule_extra_trade_in_call_activity(self, reason, preferred_call_datetime=None):
        """Schedule a Call activity + Calendar Event with both Customer and Trade-In Inspector."""
        self.ensure_one()
        inspector = self.inspector_id or self.env['res.users'].sudo().browse(self._default_inspector_id())
        call_start = self._parse_call_datetime(preferred_call_datetime)
        attendee_partner_ids = list(dict.fromkeys(
            pid for pid in (self.partner_id.id, inspector.partner_id.id if inspector else False) if pid
        ))
        event = self.env['calendar.event'].sudo().create({
            'name': _('Extra Trade-In Call: %s (%s)', self.partner_id.display_name or self.name, self.name),
            'start': call_start,
            'stop': call_start + timedelta(minutes=30),
            'user_id': inspector.id if inspector else self.env.user.id,
            'partner_ids': [Command.set(attendee_partner_ids)],
            'res_model_id': self.env['ir.model']._get_id('automobile.trade.in'),
            'res_id': self.id,
            'description': _(
                'Extra Trade-In consultation requested by customer %s.\n'
                'Rejected Trade-In: %s (%s)\n'
                'Rejection Reason: %s',
                self.partner_id.display_name or '-',
                self.name,
                self.vehicle_display or '-',
                reason,
            ),
        })
        self.with_context(skip_state_lock=True).write({'extra_trade_in_call_event_id': event.id})
        self.message_post(body=_(
            'Scheduled Extra Trade-In Call Activity for Inspector %s with customer %s on %s (Event: %s).',
            inspector.name if inspector else '-',
            self.partner_id.display_name or '-',
            fields.Datetime.to_string(call_start),
            event.name,
        ))
        return event

    def action_customer_reject(self, reason=None, followup_action='none', preferred_call_datetime=None):
        """Execute workflow action: customer reject."""
        clean_reason = (reason or '').strip()
        if not clean_reason:
            raise UserError(_('Please provide a reason for rejecting the Trade-In valuation offer.'))
        if followup_action not in ('none', 're_examine', 'extra_trade_in'):
            followup_action = 'none'
        for rec in self:
            if rec.state not in ('passed', 'rejected') or rec.customer_response_date:
                raise UserError(_('Only Trade-In results awaiting customer response can be rejected.'))
            rec.with_context(skip_state_lock=True).write({
                'state': 'customer_rejected',
                'customer_response_date': fields.Datetime.now(),
                'customer_rejection_reason': clean_reason,
                'customer_followup_action': followup_action,
            })
            rec.message_post(body=_(
                'Customer %s REJECTED the Trade-In valuation offer.\nReason: %s\nFollow-Up: %s',
                rec.partner_id.display_name,
                clean_reason,
                dict(rec._fields['customer_followup_action'].selection).get(followup_action, followup_action),
            ))
            if rec.job_card_id:
                rec.job_card_id.sudo().message_post(body=_(
                    'Customer %s rejected Trade-In %s.\nReason: %s\nFollow-Up: %s',
                    rec.partner_id.display_name,
                    rec.name,
                    clean_reason,
                    dict(rec._fields['customer_followup_action'].selection).get(followup_action, followup_action),
                ))
            if followup_action == 're_examine':
                rec._create_reexamination_trade_in(clean_reason)
            elif followup_action == 'extra_trade_in':
                rec._schedule_extra_trade_in_call_activity(
                    clean_reason,
                    preferred_call_datetime=preferred_call_datetime,
                )
        return True

    def action_view_reexaminations(self):
        """Open window action for reexaminations."""
        self.ensure_one()
        return {
            'name': _('Re-Examination Attempts'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.trade.in',
            'view_mode': 'list,form',
            'domain': [('previous_trade_in_id', '=', self.id)],
        }

    def action_cancel(self):
        """Execute workflow action: cancel."""
        for rec in self:
            rec.with_context(skip_state_lock=True).write({'state': 'cancelled'})
        return True

    def _is_available_for_quotation(self, order=None):
        """Return True if this Trade-In is customer-accepted and not applied to another active quotation."""
        self.ensure_one()
        if self.state == 'customer_accepted':
            return True
        if self.state == 'applied':
            if not self.sale_order_id or self.sale_order_id.state == 'cancel':
                return True
            if order and self.sale_order_id == order:
                return True
        return False

    def action_apply_to_sale_order(self):
        """Execute workflow action: apply to sale order."""
        for rec in self:
            if rec.state != 'customer_accepted':
                raise UserError(_('Trade-In %s must be accepted by the customer before applying to a Quotation.', rec.name))
            if not rec.sale_order_id or rec.sale_order_id.state in ('sale', 'cancel'):
                raise UserError(_('A valid Draft/Sent Quotation must be linked to apply trade-in credit.'))
            product = rec.company_id._get_automobile_service_product('trade_in')
            if not product:
                raise UserError(_('Configure a Trade-In Deduction Product in Dealership Settings first.'))
            order = rec.sale_order_id
            existing_line = order.order_line.filtered(
                lambda l: l.automobile_line_type == 'trade_in' and l.trade_in_id == rec
            )[:1]
            if not existing_line:
                unlinked_lines = order.order_line.filtered(
                    lambda l: l.automobile_line_type == 'trade_in' and not l.trade_in_id
                )
                if len(unlinked_lines) == 1 and len(order.trade_in_ids | order.trade_in_id) <= 1:
                    existing_line = unlinked_lines
            vals = {
                'product_id': product.id,
                'name': _('Trade-In Credit: %s (%s)', rec.vehicle_display, rec.registration_number or rec.vin_number or rec.name),
                'product_uom_qty': 1.0,
                'price_unit': -abs(rec.assessed_value),
                'automobile_line_type': 'trade_in',
                'trade_in_id': rec.id,
            }
            if existing_line:
                existing_line.write(vals)
            else:
                vals.update({'order_id': order.id, 'sequence': 900})
                self.env['sale.order.line'].create(vals)
            if rec not in order.trade_in_ids:
                order.sudo().write({
                    'has_trade_in': True,
                    'trade_in_ids': [Command.link(rec.id)],
                    'trade_in_id': order.trade_in_id.id or rec.id,
                })
            order._sync_automobile_line_sections()
            rec.sudo().with_context(skip_state_lock=True).write({
                'sale_order_id': order.id,
                'state': 'applied',
            })
        return True

    def action_view_job_card(self):
        """Open window action for job card."""
        self.ensure_one()
        return {
            'name': _('Job Card'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.job.card',
            'res_id': self.job_card_id.id,
            'view_mode': 'form',
        }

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

    def get_customer_decision_urls(self):
        """Return customer decision urls."""
        self.ensure_one()
        base_url = (
            self.get_base_url()
            or self.env['ir.config_parameter'].sudo().get_str('web.base.url')
            or ''
        ).rstrip('/')
        token = self.access_token or ''
        return {
            'accept_url': f'{base_url}/automobile/trade_in/{self.id}/accept/{token}',
            'reject_url': f'{base_url}/automobile/trade_in/{self.id}/reject/{token}',
        }
