# -*- coding: utf-8 -*-

import base64
import binascii
import re
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError


_RC_SYSTEM_WRITE_FIELDS = frozenset({
    'message_main_attachment_id',
    'message_follower_ids',
    'message_ids',
    'activity_ids',
})

_RC_NUMBER_RE = re.compile(r'^[A-Z0-9/-]{5,30}$')


class AutomobileRcBook(models.Model):
    _name = 'automobile.rc.book'
    _description = 'Vehicle RC Book'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    _rto_unique = models.Constraint(
        'unique(rto_id)',
        'Only one RC Book record can exist per RTO Registration.',
    )

    name = fields.Char(
        string='RC Reference',
        required=True,
        copy=False,
        default=lambda self: _('New'),
        tracking=True,
    )
    rto_id = fields.Many2one(
        'automobile.rto.registration',
        string='RTO Registration',
        required=True,
        copy=False,
        ondelete='cascade',
        index=True,
        tracking=True,
    )
    company_id = fields.Many2one(
        'res.company',
        related='rto_id.company_id',
        string='Company',
        store=True,
        index=True,
    )
    sale_order_id = fields.Many2one(
        'sale.order',
        related='rto_id.sale_order_id',
        string='Sales Order',
        store=True,
    )
    partner_id = fields.Many2one(
        'res.partner',
        related='rto_id.partner_id',
        string='Customer',
        store=True,
    )
    vehicle_product_id = fields.Many2one(
        'product.product',
        related='rto_id.vehicle_product_id',
        string='Vehicle Variant',
        store=True,
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        related='rto_id.fleet_vehicle_id',
        string='Fleet Vehicle (VIN)',
        store=True,
    )
    rto_state = fields.Selection(
        related='rto_id.state',
        string='RTO Status',
        store=True,
    )
    plate_number = fields.Char(
        related='rto_id.perm_reg_no',
        string='Registration / Plate No.',
        store=True,
    )
    state = fields.Selection(
        selection=[
            ('pending', 'Pending'),
            ('digital_issued', 'Digital RC Issued'),
        ],
        string='RC Book Status',
        default='pending',
        required=True,
        copy=False,
        tracking=True,
    )
    rc_number = fields.Char(string='RC Number', copy=False, tracking=True)
    rc_issue_date = fields.Date(string='RC Issue Date', copy=False, tracking=True)
    rc_valid_upto = fields.Date(string='RC Valid Upto', copy=False, tracking=True)
    rc_digital_copy = fields.Binary(string='RC Document (PDF)', attachment=True, copy=False)
    rc_digital_filename = fields.Char(string='RC PDF Filename', copy=False)
    notes = fields.Text(string='RC Notes', copy=False, tracking=True)
    is_editable = fields.Boolean(compute='_compute_is_editable')

    def _compute_is_editable(self):
        is_mgr = self.env.user.has_group('automobile_sales.group_automobile_sales_manager')
        is_rto = self.env.user.has_group('automobile_sales.group_rto_registration')
        for rec in self:
            rec.is_editable = is_mgr or (
                is_rto
                and rec.rto_state in ('registered', 'completed')
                and rec.state != 'digital_issued'
            )

    @staticmethod
    def _normalize_vals(vals):
        if 'rc_number' in vals and isinstance(vals['rc_number'], str):
            vals['rc_number'] = vals['rc_number'].strip().upper() or False
        return vals

    def _validate_pdf_document(self):
        for rec in self:
            if rec.rc_digital_copy:
                fname = (rec.rc_digital_filename or '').strip()
                if fname and not fname.lower().endswith('.pdf'):
                    raise ValidationError(_(
                        'RC Document "%s" must be a PDF file (.pdf).',
                        fname,
                    ))
                data = rec.rc_digital_copy
                if hasattr(data, 'content'):
                    raw_bytes = data.content or b''
                elif isinstance(data, (bytes, bytearray)) and bytes(data).startswith(b'%PDF'):
                    raw_bytes = bytes(data)
                else:
                    try:
                        raw_bytes = base64.b64decode(data)
                    except (binascii.Error, TypeError, ValueError) as err:
                        raise ValidationError(_('RC Document must be a valid PDF file.')) from err
                if not raw_bytes.startswith(b'%PDF'):
                    raise ValidationError(_(
                        'Invalid RC Document on %s. Only valid PDF files are allowed.',
                        rec.name,
                    ))
            elif rec.state == 'digital_issued':
                raise ValidationError(_(
                    'RC Document (PDF) is required for %s once Digital RC is Issued.',
                    rec.name,
                ))

    @api.constrains('rc_digital_copy', 'rc_digital_filename', 'state')
    def _check_rc_pdf(self):
        self._validate_pdf_document()

    @api.constrains('rto_id', 'sale_order_id', 'rto_state')
    def _check_unique_sale_order(self):
        for rec in self:
            if rec.sale_order_id and rec.rto_state != 'cancelled':
                dup = self.sudo().search([
                    ('id', '!=', rec.id),
                    ('sale_order_id', '=', rec.sale_order_id.id),
                    ('rto_state', '!=', 'cancelled'),
                ], limit=1)
                if dup:
                    raise ValidationError(_(
                        'Only one active RC Book is allowed per Sales Order. Sales Order %s already has %s.',
                        rec.sale_order_id.name,
                        dup.name,
                    ))

    @api.constrains('rc_number', 'company_id', 'rto_state')
    def _check_rc_number(self):
        for rec in self.filtered('rc_number'):
            code = rec.rc_number.strip().upper()
            if not _RC_NUMBER_RE.fullmatch(code):
                raise ValidationError(_(
                    'RC Number "%s" must be 5-30 alphanumeric characters (letters, digits, hyphens, or slashes).',
                    code,
                ))
            if rec.rto_state != 'cancelled':
                dup = self.sudo().search([
                    ('id', '!=', rec.id),
                    ('company_id', '=', rec.company_id.id),
                    ('rto_state', '!=', 'cancelled'),
                    ('rc_number', '=', code),
                ], limit=1)
                if dup:
                    raise ValidationError(_(
                        'RC Number "%s" is already assigned to %s.',
                        code,
                        dup.name,
                    ))

    @api.constrains('rc_issue_date', 'rc_valid_upto')
    def _check_rc_dates(self):
        today = fields.Date.context_today(self)
        for rec in self:
            reg_date = rec.rto_id.registration_date
            if rec.rc_issue_date:
                if rec.rc_issue_date > today:
                    raise ValidationError(_('RC Issue Date cannot be in the future.'))
                if reg_date and rec.rc_issue_date < reg_date:
                    raise ValidationError(_(
                        'RC Issue Date (%s) cannot be earlier than the RTO Registration Date (%s).',
                        rec.rc_issue_date,
                        reg_date,
                    ))
            if rec.rc_valid_upto:
                base_date = rec.rc_issue_date or reg_date or today
                if rec.rc_valid_upto <= base_date:
                    raise ValidationError(_(
                        'RC Valid Upto (%s) must be strictly after %s.',
                        rec.rc_valid_upto,
                        base_date,
                    ))

    @api.model_create_multi
    def create(self, vals_list):
        Rto = self.env['automobile.rto.registration'].sudo()
        cleaned = []
        seen_orders = set()
        for vals in vals_list:
            vals = self._normalize_vals(dict(vals))
            if vals.get('rto_id'):
                rto = Rto.browse(vals['rto_id'])
                if rto.state == 'cancelled':
                    raise ValidationError(_(
                        'Cannot create an RC Book for cancelled RTO Registration %s.',
                        rto.name,
                    ))
                if rto.sale_order_id:
                    if rto.sale_order_id.id in seen_orders:
                        raise ValidationError(_(
                            'Multiple RC Book records cannot be created for Sales Order %s.',
                            rto.sale_order_id.name,
                        ))
                    existing = self.sudo().search([
                        ('sale_order_id', '=', rto.sale_order_id.id),
                        ('rto_state', '!=', 'cancelled'),
                    ], limit=1)
                    if existing:
                        raise ValidationError(_(
                            'Only one active RC Book is allowed per Sales Order. Sales Order %s already has %s.',
                            rto.sale_order_id.name,
                            existing.name,
                        ))
                    seen_orders.add(rto.sale_order_id.id)
            if not vals.get('name') or vals.get('name') == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('automobile.rc.book') or _('New')
            cleaned.append(vals)
        return super().create(cleaned)

    def copy(self, default=None):
        raise UserError(_(
            'RC Book records cannot be duplicated. Only one active record is allowed per Sales Order.'
        ))

    def write(self, vals):
        vals = self._normalize_vals(dict(vals))
        if not self.env.context.get('skip_state_lock') and not self.env.su:
            written = set(vals.keys()) - _RC_SYSTEM_WRITE_FIELDS
            if written:
                self._check_rto_group()
                if not self.env.user.has_group('automobile_sales.group_automobile_sales_manager'):
                    locked = self.filtered(
                        lambda r: r.state == 'digital_issued' or r.rto_state not in ('registered', 'completed')
                    )
                    if locked:
                        raise AccessError(_(
                            'RC Book %s is locked. Only a Sales Manager can modify issued or unregistered RC records.',
                            ', '.join(locked.mapped('name')),
                        ))
        res = super().write(vals)
        if {'rc_digital_copy', 'rc_digital_filename', 'state'} & set(vals):
            self._validate_pdf_document()
        return res

    @api.ondelete(at_uninstall=False)
    def _unlink_pending_only(self):
        if any(rec.state != 'pending' for rec in self):
            raise UserError(_('RC Book records cannot be deleted once Digital RC has been issued.'))

    def _check_rto_group(self):
        if self.env.su or self.env.user.has_group('automobile_sales.group_automobile_sales_manager'):
            return
        if not self.env.user.has_group('automobile_sales.group_rto_registration'):
            raise AccessError(_('Only Registration Group members can manage RC Book records.'))
        for rec in self:
            if rec.rto_id.rto_user_id and rec.rto_id.rto_user_id != self.env.user:
                raise AccessError(_(
                    'Only the assigned RTO Member (%s) or a Sales Manager can manage RC Book %s.',
                    rec.rto_id.rto_user_id.display_name,
                    rec.name,
                ))

    def action_rc_digital_issued(self):
        self._check_rto_group()
        today = fields.Date.context_today(self)
        for rec in self:
            if rec.rto_state not in ('registered', 'completed'):
                raise UserError(_('RTO Registration must be in Submitted or Registered state before issuing the RC Book.'))
            if rec.state != 'pending':
                raise UserError(_('RC Book %s is already marked Digital RC Issued.', rec.name))
            if not rec.rc_digital_copy:
                raise UserError(_('Please upload the RC Document (PDF) before marking Digital RC Issued.'))
            rec._validate_pdf_document()
            rc_no = (rec.rc_number or rec.plate_number or '').strip().upper() or False
            issue_date = rec.rc_issue_date or today
            valid_upto = rec.rc_valid_upto or (issue_date + relativedelta(years=15))
            rec.with_context(skip_state_lock=True).write({
                'state': 'digital_issued',
                'rc_number': rc_no,
                'rc_issue_date': issue_date,
                'rc_valid_upto': valid_upto,
            })
            msg = _(
                'Digital RC issued (RC No: %s, Valid Upto: %s). Registration button is now available on RTO %s.',
                rc_no or 'Pending Reg No.',
                valid_upto,
                rec.rto_id.name,
            )
            rec.message_post(body=msg)
            rec.rto_id.sudo().message_post(body=msg)
        return True

    def action_view_rto(self):
        self.ensure_one()
        return {
            'name': _('RTO Registration'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.rto.registration',
            'res_id': self.rto_id.id,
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

    def action_view_fleet_vehicle(self):
        self.ensure_one()
        return {
            'name': _('Fleet Vehicle'),
            'type': 'ir.actions.act_window',
            'res_model': 'fleet.vehicle',
            'res_id': self.fleet_vehicle_id.id,
            'view_mode': 'form',
        }
