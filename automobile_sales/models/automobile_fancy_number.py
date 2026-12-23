# -*- coding: utf-8 -*-

import base64
import binascii

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError


_FANCY_SYSTEM_WRITE_FIELDS = frozenset({
    'message_main_attachment_id',
    'message_follower_ids',
    'message_ids',
    'activity_ids',
})


_FANCY_EDITABLE_RTO_STATES = (
    'draft',
    'submitted',
    'payment_requested',
    'payment_initiated',
    'registration',
)


class AutomobileFancyNumber(models.Model):
    """Vehicle Fancy / Choice Number Request model."""

    _name = 'automobile.fancy.number'
    _description = 'Vehicle Fancy / Choice Number Request'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    _rto_unique = models.Constraint(
        'unique(rto_id)',
        'Only one Fancy / Choice Number Request can exist per RTO Registration.',
    )

    name = fields.Char(
        string='Fancy Request Ref.',
        required=True,
        copy=False,
        default=lambda self: _('New'),
        tracking=True,
        help='Fancy Request Ref. for this record.',
    )
    rto_id = fields.Many2one(
        'automobile.rto.registration',
        string='RTO Registration',
        required=True,
        copy=False,
        ondelete='cascade',
        index=True,
        tracking=True,
        help='RTO Registration linked to this record.',
    )
    company_id = fields.Many2one(
        'res.company',
        related='rto_id.company_id',
        string='Company',
        store=True,
        index=True,
        help='Company referenced from rto_id.company_id.',
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='company_id.currency_id',
        store=True,
        help='Currency referenced from company_id.currency_id.',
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
        related='rto_id.partner_id',
        string='Customer',
        store=True,
        help='Customer referenced from rto_id.partner_id.',
    )
    vehicle_product_id = fields.Many2one(
        'product.product',
        related='rto_id.vehicle_product_id',
        string='Vehicle Variant',
        store=True,
        help='Vehicle Variant referenced from rto_id.vehicle_product_id.',
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        related='rto_id.fleet_vehicle_id',
        string='Fleet Vehicle (VIN)',
        store=True,
        help='Fleet Vehicle (VIN) referenced from rto_id.fleet_vehicle_id.',
    )
    rto_state = fields.Selection(
        related='rto_id.state',
        string='RTO Status',
        store=True,
        help='RTO Status referenced from rto_id.state.',
    )
    state = fields.Selection(
        selection=[
            ('requested', 'Requested'),
            ('auction_pending', 'Booked / Auction Pending'),
            ('allotted', 'Allotted'),
            ('fallback_regular', 'Fallback to Regular Number'),
        ],
        string='Status',
        default='requested',
        required=True,
        copy=False,
        tracking=True,
        help='Current selection for status.',
    )
    fancy_requested_no = fields.Char(
        string='Requested Fancy / Choice No.',
        copy=False,
        tracking=True,
        help='Requested Fancy / Choice No. for this record.',
    )
    allotted_number = fields.Char(
        string='Allotted Fancy Number',
        copy=False,
        tracking=True,
        help='Allotted Fancy Number for this record.',
    )
    fancy_booking_ref = fields.Char(
        string='Booking / Allotment Ref.',
        copy=False,
        tracking=True,
        help='Booking / Allotment Ref. for this record.',
    )
    fancy_allotment_expiry = fields.Date(
        string='Allotment Valid Upto',
        copy=False,
        tracking=True,
        help='Allotment Valid Upto for this record.',
    )
    fancy_fee_paid_by = fields.Selection(
        selection=[
            ('customer', 'Paid Directly by Customer'),
            ('dealership', 'Paid by Dealership (Bill Customer)'),
        ],
        string='Fancy Fee Paid By',
        default='customer',
        required=True,
        copy=False,
        tracking=True,
        help='Current selection for fancy fee paid by.',
    )
    fancy_number_fee = fields.Monetary(
        string='Fancy Number Fee',
        currency_field='currency_id',
        copy=False,
        tracking=True,
        help='Fancy Number Fee value recorded for this record.',
    )
    fancy_allotment_doc = fields.Binary(
        string='Allotment Letter (PDF)',
        attachment=True,
        copy=False,
        help='Allotment Letter (PDF) for this record.',
    )
    fancy_allotment_filename = fields.Char(string='Allotment Letter Filename', copy=False, help='Allotment Letter Filename for this record.')
    notes = fields.Text(string='Notes', copy=False, tracking=True, help='Notes for this record.')
    is_editable = fields.Boolean(compute='_compute_is_editable', help='Indicates whether is editable is enabled or active.')

    @api.onchange('rto_id')
    def _onchange_rto_id(self):
        """Prefill fancy request details from RTO, or clear them when RTO Registration is removed."""
        for rec in self:
            if not rec.rto_id:
                rec.fancy_requested_no = False
                rec.allotted_number = False
                rec.fancy_booking_ref = False
                rec.fancy_allotment_expiry = False
                rec.fancy_number_fee = 0.0
                rec.fancy_allotment_doc = False
                rec.fancy_allotment_filename = False
                continue
            if rec.rto_id.fancy_requested_no and not rec.fancy_requested_no:
                rec.fancy_requested_no = rec.rto_id.fancy_requested_no
            if rec.rto_id.fancy_number_fee and not rec.fancy_number_fee:
                rec.fancy_number_fee = rec.rto_id.fancy_number_fee

    def _compute_is_editable(self):
        """Compute is editable."""
        is_rto = self.env.user.has_group('automobile_sales.group_rto_registration')
        for rec in self:
            rec.is_editable = (
                is_rto
                and rec.rto_state in _FANCY_EDITABLE_RTO_STATES
                and rec.state in ('requested', 'auction_pending')
            )

    @staticmethod
    def _normalize_vals(vals):
        """Internal helper to normalize vals."""
        for fname in ('fancy_requested_no', 'allotted_number', 'fancy_booking_ref'):
            if fname in vals and isinstance(vals[fname], str):
                vals[fname] = vals[fname].strip().upper() or False
        return vals

    def _validate_allotment_pdf(self):
        """Internal helper to validate allotment pdf."""
        for rec in self:
            if rec.fancy_allotment_doc:
                fname = (rec.fancy_allotment_filename or '').strip()
                if fname and not fname.lower().endswith('.pdf'):
                    raise ValidationError(_(
                        'Allotment Letter "%s" must be a PDF file (.pdf).',
                        fname,
                    ))
                data = rec.fancy_allotment_doc
                if hasattr(data, 'content'):
                    raw_bytes = data.content or b''
                elif isinstance(data, (bytes, bytearray)) and bytes(data).startswith(b'%PDF'):
                    raw_bytes = bytes(data)
                else:
                    try:
                        raw_bytes = base64.b64decode(data)
                    except (binascii.Error, TypeError, ValueError) as err:
                        raise ValidationError(_('Allotment Letter must be a valid PDF file.')) from err
                if not raw_bytes.startswith(b'%PDF'):
                    raise ValidationError(_(
                        'Invalid Allotment Letter on %s. Only valid PDF files are allowed.',
                        rec.name,
                    ))
            elif rec.state == 'allotted':
                raise ValidationError(_(
                    'Allotment Letter (PDF) proof is required for %s once Fancy Number is Allotted.',
                    rec.name,
                ))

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
                        'Only one active Fancy Number Request is allowed per Sales Order. Sales Order %s already has %s.',
                        rec.sale_order_id.name,
                        dup.name,
                    ))

    @api.constrains('fancy_number_fee')
    def _check_fancy_number_fee(self):
        """Validate constraints on fancy number fee."""
        for rec in self:
            if rec.fancy_number_fee < 0:
                raise ValidationError(_('Fancy Number Fee cannot be negative.'))

    @api.constrains('fancy_allotment_doc', 'fancy_allotment_filename', 'state')
    def _check_allotment_pdf(self):
        """Validate constraints on allotment pdf."""
        self._validate_allotment_pdf()

    def _check_rto_group(self):
        """Validate constraints on rto group."""
        if not self.env.user.has_group('automobile_sales.group_rto_registration'):
            raise AccessError(_('Only RTO Registration Team members can manage Fancy Number Requests.'))

    @api.model_create_multi
    def create(self, vals_list):
        """Create records with automobile dealership defaults and validations."""
        Rto = self.env['automobile.rto.registration'].sudo()
        cleaned = []
        seen_orders = set()
        for vals in vals_list:
            vals = self._normalize_vals(dict(vals))
            if 'fancy_allotment_doc' in vals and not vals['fancy_allotment_doc'] and 'fancy_allotment_filename' not in vals:
                vals['fancy_allotment_filename'] = False
            if vals.get('rto_id'):
                rto = Rto.browse(vals['rto_id'])
                if rto.state == 'cancelled':
                    raise ValidationError(_(
                        'Cannot create a Fancy Number Request for cancelled RTO Registration %s.',
                        rto.name,
                    ))
                if rto.sale_order_id:
                    if rto.sale_order_id.id in seen_orders:
                        raise ValidationError(_(
                            'Multiple Fancy Number Requests cannot be created for Sales Order %s.',
                            rto.sale_order_id.name,
                        ))
                    existing = self.sudo().search([
                        ('sale_order_id', '=', rto.sale_order_id.id),
                        ('rto_state', '!=', 'cancelled'),
                    ], limit=1)
                    if existing:
                        raise ValidationError(_(
                            'Only one active Fancy Number Request is allowed per Sales Order. Sales Order %s already has %s.',
                            rto.sale_order_id.name,
                            existing.name,
                        ))
                    seen_orders.add(rto.sale_order_id.id)
            if not vals.get('name') or vals.get('name') == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('automobile.fancy.number') or _('New')
            cleaned.append(vals)
        return super().create(cleaned)

    def copy(self, default=None):
        """Handle copy."""
        raise UserError(_(
            'Fancy Number Requests cannot be duplicated. Only one active record is allowed per Sales Order.'
        ))

    def write(self, vals):
        """Update records while enforcing dealership workflow locks and syncs."""
        vals = self._normalize_vals(dict(vals))
        if 'fancy_allotment_doc' in vals and not vals['fancy_allotment_doc'] and 'fancy_allotment_filename' not in vals:
            vals['fancy_allotment_filename'] = False
        if not self.env.context.get('skip_state_lock') and not self.env.su:
            written = set(vals.keys()) - _FANCY_SYSTEM_WRITE_FIELDS
            if written:
                self._check_rto_group()
                for rec in self:
                    if rec.rto_state not in _FANCY_EDITABLE_RTO_STATES or rec.state in ('allotted', 'fallback_regular'):
                        if not (written <= {'notes'}):
                            raise AccessError(_(
                                'Fancy Number Request %s is locked in its current stage. Only Notes can be updated.',
                                rec.name,
                            ))
        res = super().write(vals)
        if {'fancy_allotment_doc', 'fancy_allotment_filename', 'state'} & set(vals):
            self._validate_allotment_pdf()
        if {'fancy_number_fee', 'fancy_fee_paid_by', 'state'} & set(vals):
            self.filtered(lambda r: r.state == 'allotted').mapped('rto_id').sudo()._sync_charges_to_sale_order()
        return res

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        """Enforce deletion rule: draft only."""
        for rec in self:
            if rec.rto_state not in _FANCY_EDITABLE_RTO_STATES or rec.state == 'allotted':
                raise UserError(_(
                    'Fancy Number Request %s cannot be deleted once allotted or after RTO Registration is submitted.',
                    rec.name,
                ))

    # --- Workflow Actions (RTO Group) ---
    def action_start_auction(self):
        """Execute workflow action: start auction."""
        self._check_rto_group()
        for rec in self:
            if rec.rto_state not in _FANCY_EDITABLE_RTO_STATES:
                raise UserError(_('Fancy number booking can only be updated before RTO Registration is Registered.'))
            if rec.state != 'requested':
                raise UserError(_('Only Requested fancy number requests can start booking/auction.'))
            if not (rec.fancy_requested_no and rec.fancy_requested_no.strip()):
                raise UserError(_('Please enter the Requested Fancy / Choice Number first.'))
            rec.with_context(skip_state_lock=True).write({'state': 'auction_pending'})
            msg = _('Fancy number booking/auction initiated for %s (%s).', rec.fancy_requested_no, rec.name)
            rec.message_post(body=msg)
            rec.rto_id.sudo().message_post(body=msg)
        return True

    def action_mark_allotted(self):
        """Execute workflow action: mark allotted."""
        self._check_rto_group()
        today = fields.Date.context_today(self)
        for rec in self:
            if rec.rto_state not in _FANCY_EDITABLE_RTO_STATES:
                raise UserError(_('Fancy number allotment can only be confirmed before RTO Registration is Registered.'))
            if rec.state not in ('requested', 'auction_pending'):
                raise UserError(_('Fancy number request %s must be Requested or Auction Pending to confirm allotment.', rec.name))
            allotted_no = (rec.allotted_number or rec.fancy_requested_no or '').strip().upper()
            if not allotted_no:
                raise UserError(_('Please enter the Requested / Allotted Fancy Number before confirming allotment.'))
            if rec.fancy_allotment_expiry and rec.fancy_allotment_expiry < today:
                raise UserError(_(
                    'Fancy Allotment Valid Upto date (%s) cannot be in the past.',
                    rec.fancy_allotment_expiry,
                ))
            if rec.fancy_fee_paid_by == 'dealership' and rec.fancy_number_fee <= 0:
                raise UserError(_(
                    'Please enter the Fancy Number Fee paid by the dealership for %s so it can be billed on the Sales Order.',
                    rec.name,
                ))
            if not rec.fancy_allotment_doc:
                raise UserError(_(
                    'Please upload the Allotment Letter (PDF) document as proof before confirming allotment for %s.',
                    rec.name,
                ))
            rec._validate_allotment_pdf()
            rec.with_context(skip_state_lock=True).write({
                'state': 'allotted',
                'allotted_number': allotted_no,
            })
            rec.rto_id.sudo().with_context(skip_state_lock=True).write({
                'perm_reg_no': allotted_no,
            })
            rec.rto_id.sudo()._sync_charges_to_sale_order()
            msg = _(
                'Fancy number %s allotted (%s, Ref: %s). RTO Registration %s can now be submitted.',
                allotted_no,
                rec.name,
                rec.fancy_booking_ref or '-',
                rec.rto_id.name,
            )
            rec.message_post(body=msg)
            rec.rto_id.sudo().message_post(body=msg)
        return True

    def action_fallback_regular(self):
        """Execute workflow action: fallback regular."""
        self._check_rto_group()
        for rec in self:
            if rec.rto_state not in _FANCY_EDITABLE_RTO_STATES:
                raise UserError(_('Fancy number fallback can only be set before RTO Registration is Registered.'))
            if rec.state not in ('requested', 'auction_pending'):
                raise UserError(_('Fancy number request %s must be Requested or Auction Pending to fallback to regular.', rec.name))
            prev_numbers = {
                (rec.allotted_number or '').strip().upper(),
                (rec.fancy_requested_no or '').strip().upper(),
            } - {''}
            rec.with_context(skip_state_lock=True).write({
                'state': 'fallback_regular',
                'allotted_number': False,
                'fancy_booking_ref': False,
                'fancy_allotment_expiry': False,
                'fancy_number_fee': 0.0,
                'fancy_allotment_doc': False,
                'fancy_allotment_filename': False,
            })
            rto_plate = (rec.rto_id.perm_reg_no or '').strip().upper()
            if rto_plate and rto_plate in prev_numbers:
                rec.rto_id.sudo().with_context(skip_state_lock=True).write({'perm_reg_no': False})
            rec.rto_id.sudo()._remove_unbilled_fancy_so_line()
            msg = _(
                'Fancy number request %s fell back to regular RTO number. RTO Registration %s can now be submitted.',
                rec.name,
                rec.rto_id.name,
            )
            rec.message_post(body=msg)
            rec.rto_id.sudo().message_post(body=msg)
        return True

    def action_retry(self):
        """Execute workflow action: retry."""
        self._check_rto_group()
        for rec in self:
            if rec.rto_state not in _FANCY_EDITABLE_RTO_STATES:
                raise UserError(_('Fancy number request can only be retried before RTO Registration is Registered.'))
            if rec.state != 'fallback_regular':
                raise UserError(_('Only Fallback to Regular fancy requests can be retried.'))
            rec.with_context(skip_state_lock=True).write({'state': 'requested'})
            msg = _('Fancy number request %s reopened to try another choice number.', rec.name)
            rec.message_post(body=msg)
            rec.rto_id.sudo().message_post(body=msg)
        return True

    # --- Navigation Smart Buttons ---
    def action_view_rto(self):
        """Open window action for rto."""
        self.ensure_one()
        return {
            'name': _('RTO Registration'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.rto.registration',
            'res_id': self.rto_id.id,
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
