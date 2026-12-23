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
    """Vehicle RC Book model."""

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
        help='RC Reference for this record.',
    )
    rto_id = fields.Many2one(
        'automobile.rto.registration',
        string='RTO Registration',
        required=False,
        copy=False,
        ondelete='cascade',
        domain="[('state', '!=', 'cancelled'), ('rc_book_id', '=', False)]",
        index=True,
        tracking=True,
        help='Optional RTO Registration linked to this RC Book.',
    )
    company_id = fields.Many2one(
        'res.company',
        compute='_compute_from_rto',
        store=True,
        readonly=False,
        required=True,
        default=lambda self: self.env.company,
        string='Company',
        index=True,
        help='Company linked to this RC Book.',
    )
    sale_order_id = fields.Many2one(
        'sale.order',
        related='rto_id.sale_order_id',
        string='Sales Order',
        store=True,
        help='Sales Order referenced from rto_id.sale_order_id.',
    )
    partner_id = fields.Many2one(
        'res.partner',
        compute='_compute_from_rto',
        store=True,
        readonly=False,
        string='Customer',
        tracking=True,
        help='Customer linked to this RC Book.',
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        compute='_compute_from_rto',
        store=True,
        readonly=False,
        string='Fleet Vehicle (VIN)',
        tracking=True,
        help='Fleet Vehicle (VIN) linked to this RC Book.',
    )
    vehicle_product_id = fields.Many2one(
        'product.product',
        compute='_compute_vehicle_product_id',
        store=True,
        readonly=False,
        string='Vehicle Variant',
        tracking=True,
        help='Vehicle Variant linked to this RC Book.',
    )
    rto_state = fields.Selection(
        related='rto_id.state',
        string='RTO Status',
        store=True,
        help='RTO Status referenced from rto_id.state.',
    )
    plate_number = fields.Char(
        compute='_compute_from_rto',
        store=True,
        readonly=False,
        string='Registration / Plate No.',
        tracking=True,
        help='Registration / Plate Number for this RC Book.',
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
        help='Current selection for rc book status.',
    )
    rc_number = fields.Char(string='RC Number', copy=False, tracking=True, help='RC Number for this record.')
    rc_issue_date = fields.Date(string='RC Issue Date', copy=False, tracking=True, help='RC Issue Date for this record.')
    rc_valid_upto = fields.Date(string='RC Valid Upto', copy=False, tracking=True, help='RC Valid Upto for this record.')
    rc_digital_copy = fields.Binary(string='RC Document (PDF)', attachment=True, copy=False, help='RC Document (PDF) for this record.')
    rc_digital_filename = fields.Char(string='RC PDF Filename', copy=False, help='RC PDF Filename for this record.')
    notes = fields.Text(string='RC Notes', copy=False, tracking=True, help='RC Notes for this record.')
    is_editable = fields.Boolean(compute='_compute_is_editable', help='Indicates whether is editable is enabled or active.')

    @api.depends(
        'rto_id',
        'rto_id.company_id',
        'rto_id.partner_id',
        'rto_id.fleet_vehicle_id',
        'rto_id.perm_reg_no',
    )
    def _compute_from_rto(self):
        """Sync Company, Customer, Fleet Vehicle, and Plate No. from RTO, or clear when RTO is removed."""
        for rec in self:
            if rec.rto_id:
                rec.company_id = rec.rto_id.company_id or rec.company_id or self.env.company
                rec.partner_id = rec.rto_id.partner_id
                rec.fleet_vehicle_id = rec.rto_id.fleet_vehicle_id
                rec.plate_number = rec.rto_id.perm_reg_no
            else:
                if not rec.company_id:
                    rec.company_id = self.env.company
                rec.partner_id = False
                rec.fleet_vehicle_id = False
                rec.plate_number = False

    @api.depends(
        'rto_id',
        'rto_id.vehicle_product_id',
        'fleet_vehicle_id',
        'fleet_vehicle_id.product_id',
        'fleet_vehicle_id.model_id.product_id',
    )
    def _compute_vehicle_product_id(self):
        """Auto-fill Vehicle Variant from RTO or Fleet Vehicle, or clear when both are removed."""
        for rec in self:
            if rec.rto_id and rec.rto_id.vehicle_product_id:
                rec.vehicle_product_id = rec.rto_id.vehicle_product_id
            elif rec.fleet_vehicle_id and (rec.fleet_vehicle_id.product_id or rec.fleet_vehicle_id.model_id.product_id):
                rec.vehicle_product_id = rec.fleet_vehicle_id.product_id or rec.fleet_vehicle_id.model_id.product_id
            else:
                rec.vehicle_product_id = False

    @api.onchange('rto_id')
    def _onchange_rto_id(self):
        """Populate details from selected RTO Registration, or clear them when removed."""
        for rec in self:
            if not rec.rto_id:
                rec.partner_id = False
                rec.fleet_vehicle_id = False
                rec.vehicle_product_id = False
                rec.plate_number = False
                rec.rc_number = False
                continue
            rec.company_id = rec.rto_id.company_id or rec.company_id
            rec.partner_id = rec.rto_id.partner_id
            rec.fleet_vehicle_id = rec.rto_id.fleet_vehicle_id
            rec.vehicle_product_id = rec.rto_id.vehicle_product_id
            rec.plate_number = rec.rto_id.perm_reg_no
            if rec.rto_id.perm_reg_no and not rec.rc_number:
                rec.rc_number = rec.rto_id.perm_reg_no

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        """Clear Fleet Vehicle and derived fields when Customer is removed or mismatched (manual mode)."""
        for rec in self:
            if rec.rto_id:
                continue
            if not rec.partner_id:
                rec.fleet_vehicle_id = False
                rec.vehicle_product_id = False
                rec.plate_number = False
            elif rec.fleet_vehicle_id:
                owner = rec.fleet_vehicle_id.customer_id or rec.fleet_vehicle_id.sale_order_id.partner_id
                if owner and owner != rec.partner_id:
                    rec.fleet_vehicle_id = False
                    rec.vehicle_product_id = False
                    rec.plate_number = False

    @api.onchange('fleet_vehicle_id')
    def _onchange_fleet_vehicle_id(self):
        """Populate customer, vehicle variant, and plate number from Fleet Vehicle, or clear them when removed."""
        for rec in self:
            if rec.rto_id:
                continue
            vehicle = rec.fleet_vehicle_id
            if not vehicle:
                rec.partner_id = False
                rec.vehicle_product_id = False
                rec.plate_number = False
                continue
            if not rec.partner_id:
                owner = vehicle.customer_id or vehicle.sale_order_id.partner_id
                if owner:
                    rec.partner_id = owner
            prod = vehicle.product_id or vehicle.model_id.product_id
            if prod:
                rec.vehicle_product_id = prod
            if vehicle.license_plate and not rec.plate_number:
                rec.plate_number = vehicle.license_plate

    @api.depends('state', 'rto_id', 'rto_state')
    def _compute_is_editable(self):
        """Compute is editable."""
        is_mgr = self.env.user.has_group('automobile_sales.group_automobile_sales_manager')
        is_rto = self.env.user.has_group('automobile_sales.group_rto_registration')
        for rec in self:
            if is_mgr:
                rec.is_editable = True
            elif is_rto and rec.state != 'digital_issued':
                rec.is_editable = (not rec.rto_id) or (rec.rto_state in ('registered', 'completed'))
            else:
                rec.is_editable = False

    @staticmethod
    def _normalize_vals(vals):
        """Internal helper to normalize vals."""
        if 'rc_number' in vals and isinstance(vals['rc_number'], str):
            vals['rc_number'] = vals['rc_number'].strip().upper() or False
        if 'plate_number' in vals and isinstance(vals['plate_number'], str):
            vals['plate_number'] = vals['plate_number'].strip().upper() or False
        return vals

    def _validate_pdf_document(self):
        """Internal helper to validate pdf document."""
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
        """Validate constraints on rc pdf."""
        self._validate_pdf_document()

    @api.constrains('rto_id', 'sale_order_id', 'rto_state')
    def _check_unique_sale_order(self):
        """Validate constraints on unique sale order."""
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
        """Validate constraints on rc number."""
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
        """Validate constraints on rc dates."""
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
        """Create records with automobile dealership defaults and validations."""
        Rto = self.env['automobile.rto.registration'].sudo()
        FleetVehicle = self.env['fleet.vehicle'].sudo()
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
                vals.setdefault('company_id', rto.company_id.id)
                if not vals.get('partner_id') and rto.partner_id:
                    vals['partner_id'] = rto.partner_id.id
                if not vals.get('fleet_vehicle_id') and rto.fleet_vehicle_id:
                    vals['fleet_vehicle_id'] = rto.fleet_vehicle_id.id
                if not vals.get('vehicle_product_id') and rto.vehicle_product_id:
                    vals['vehicle_product_id'] = rto.vehicle_product_id.id
                if not vals.get('plate_number') and rto.perm_reg_no:
                    vals['plate_number'] = rto.perm_reg_no
            elif vals.get('fleet_vehicle_id'):
                vehicle = FleetVehicle.browse(vals['fleet_vehicle_id'])
                if vehicle.exists():
                    if not vals.get('partner_id'):
                        owner = vehicle.customer_id or vehicle.sale_order_id.partner_id
                        if owner:
                            vals['partner_id'] = owner.id
                    if not vals.get('vehicle_product_id'):
                        prod = vehicle.product_id or vehicle.model_id.product_id
                        if prod:
                            vals['vehicle_product_id'] = prod.id
                    if not vals.get('plate_number') and vehicle.license_plate:
                        vals['plate_number'] = vehicle.license_plate
            vals.setdefault('company_id', self.env.company.id)
            if not vals.get('name') or vals.get('name') == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('automobile.rc.book') or _('New')
            cleaned.append(vals)
        records = super().create(cleaned)
        for rec in records:
            if rec.rto_id and not rec.rto_id.rc_book_id:
                rec.rto_id.sudo().with_context(skip_state_lock=True).write({'rc_book_id': rec.id})
        return records

    def copy(self, default=None):
        """Handle copy."""
        raise UserError(_(
            'RC Book records cannot be duplicated. Only one active record is allowed per Sales Order.'
        ))

    def write(self, vals):
        """Update records while enforcing dealership workflow locks and syncs."""
        vals = self._normalize_vals(dict(vals))
        if 'rc_digital_copy' in vals and not vals['rc_digital_copy'] and 'rc_digital_filename' not in vals:
            vals['rc_digital_filename'] = False
        if 'fleet_vehicle_id' in vals and not vals['fleet_vehicle_id'] and 'plate_number' not in vals:
            if not any(self.mapped('rto_id')) and not vals.get('rto_id'):
                vals['plate_number'] = False
        old_rtos = {rec.id: rec.rto_id for rec in self} if 'rto_id' in vals else {}
        if not self.env.context.get('skip_state_lock') and not self.env.su:
            written = set(vals.keys()) - _RC_SYSTEM_WRITE_FIELDS
            if written:
                self._check_rto_group()
                if not self.env.user.has_group('automobile_sales.group_automobile_sales_manager'):
                    locked = self.filtered(
                        lambda r: r.state == 'digital_issued'
                        or (r.rto_id and r.rto_state not in ('registered', 'completed'))
                    )
                    if locked:
                        raise AccessError(_(
                            'RC Book %s is locked. Only a Sales Manager can modify issued or unregistered RC records.',
                            ', '.join(locked.mapped('name')),
                        ))
        res = super().write(vals)
        if 'rto_id' in vals:
            for rec in self:
                old_rto = old_rtos.get(rec.id)
                if old_rto and old_rto != rec.rto_id and old_rto.rc_book_id == rec:
                    old_rto.sudo().with_context(skip_state_lock=True).write({'rc_book_id': False})
                if rec.rto_id and not rec.rto_id.rc_book_id:
                    rec.rto_id.sudo().with_context(skip_state_lock=True).write({'rc_book_id': rec.id})
        if {'rc_digital_copy', 'rc_digital_filename', 'state'} & set(vals):
            self._validate_pdf_document()
        return res

    @api.ondelete(at_uninstall=False)
    def _unlink_pending_only(self):
        """Enforce deletion rule: pending only."""
        if any(rec.state != 'pending' for rec in self):
            raise UserError(_('RC Book records cannot be deleted once Digital RC has been issued.'))

    def _check_rto_group(self):
        """Validate constraints on rto group."""
        if self.env.su or self.env.user.has_group('automobile_sales.group_automobile_sales_manager'):
            return
        if not self.env.user.has_group('automobile_sales.group_rto_registration'):
            raise AccessError(_('Only Registration Group members can manage RC Book records.'))
        for rec in self:
            if rec.rto_id and rec.rto_id.rto_user_id and rec.rto_id.rto_user_id != self.env.user:
                raise AccessError(_(
                    'Only the assigned RTO Member (%s) or a Sales Manager can manage RC Book %s.',
                    rec.rto_id.rto_user_id.display_name,
                    rec.name,
                ))

    def action_rc_digital_issued(self):
        """Execute workflow action: rc digital issued."""
        self._check_rto_group()
        for rec in self:
            if rec.rto_id and rec.rto_state not in ('registered', 'completed'):
                raise UserError(_('RTO Registration must be in Registered or Completed state before issuing the RC Book.'))
            if rec.state != 'pending':
                raise UserError(_('RC Book %s is already marked Digital RC Issued.', rec.name))
            missing_fields = []
            if not rec.partner_id:
                missing_fields.append(_('Customer'))
            if not rec.vehicle_product_id:
                missing_fields.append(_('Vehicle Variant'))
            if not rec.fleet_vehicle_id:
                missing_fields.append(_('Fleet Vehicle (VIN)'))
            if not (rec.plate_number and rec.plate_number.strip()):
                missing_fields.append(_('Registration / Plate No.'))
            if not (rec.rc_number and rec.rc_number.strip()):
                missing_fields.append(_('RC Number'))
            if not rec.rc_issue_date:
                missing_fields.append(_('RC Issue Date'))
            if not rec.rc_valid_upto:
                missing_fields.append(_('RC Valid Upto'))
            if not rec.rc_digital_copy:
                missing_fields.append(_('RC Document (PDF)'))
            if missing_fields:
                raise ValidationError(_(
                    'The following fields are required before marking RC Book %s as Digital RC Issued:\n- %s',
                    rec.name,
                    '\n- '.join(missing_fields),
                ))
            rec._validate_pdf_document()
            rc_no = rec.rc_number.strip().upper()
            rec.with_context(skip_state_lock=True).write({
                'state': 'digital_issued',
                'rc_number': rc_no,
            })
            if rec.rto_id:
                msg = _(
                    'Digital RC issued (RC No: %s, Valid Upto: %s). Registration button is now available on RTO %s.',
                    rc_no,
                    rec.rc_valid_upto,
                    rec.rto_id.name,
                )
            else:
                msg = _(
                    'Digital RC issued (RC No: %s, Valid Upto: %s).',
                    rc_no,
                    rec.rc_valid_upto,
                )
            rec.message_post(body=msg)
            if rec.rto_id:
                rec.rto_id.sudo().message_post(body=msg)
        return True

    def action_view_rto(self):
        """Open window action for rto."""
        self.ensure_one()
        if not self.rto_id:
            return False
        return {
            'name': _('RTO Registration'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.rto.registration',
            'res_id': self.rto_id.id,
            'view_mode': 'form',
        }

    def action_view_fleet_vehicle(self):
        """Open window action for fleet vehicle."""
        self.ensure_one()
        if not self.fleet_vehicle_id:
            return False
        return {
            'name': _('Fleet Vehicle'),
            'type': 'ir.actions.act_window',
            'res_model': 'fleet.vehicle',
            'res_id': self.fleet_vehicle_id.id,
            'view_mode': 'form',
        }
