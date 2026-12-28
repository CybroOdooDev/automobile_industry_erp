# -*- coding: utf-8 -*-

import re

from odoo import Command, api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError


_PLATE_SYSTEM_WRITE_FIELDS = frozenset({
    'message_main_attachment_id',
    'message_follower_ids',
    'message_ids',
    'activity_ids',
})

_LASER_CODE_RE = re.compile(r'^[A-Z0-9-]{5,30}$')


class AutomobileLicensePlate(models.Model):
    """Vehicle License Plate (HSRP) model."""

    _name = 'automobile.license.plate'
    _description = 'Vehicle License Plate (HSRP)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    _rto_unique = models.Constraint(
        'unique(rto_id)',
        'Only one License Plate (HSRP) record can exist per RTO Registration.',
    )

    name = fields.Char(
        string='HSRP Reference',
        required=True,
        copy=False,
        default=lambda self: _('New'),
        tracking=True,
    )
    rto_id = fields.Many2one(
        'automobile.rto.registration',
        string='RTO Registration',
        required=False,
        copy=False,
        ondelete='cascade',
        domain="[('state', '!=', 'cancelled'), ('license_plate_id', '=', False)]",
        index=True,
        tracking=True,
        help='Optional RTO Registration linked to this License Plate.',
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
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='company_id.currency_id',
        store=True,
    )
    sale_order_id = fields.Many2one(
        'sale.order',
        related='rto_id.sale_order_id',
        string='Sales Order',
        store=True,
    )
    partner_id = fields.Many2one(
        'res.partner',
        compute='_compute_from_rto',
        store=True,
        readonly=False,
        string='Customer',
        tracking=True,
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        compute='_compute_from_rto',
        store=True,
        readonly=False,
        string='Fleet Vehicle (VIN)',
        tracking=True,
    )
    vehicle_product_id = fields.Many2one(
        'product.product',
        compute='_compute_vehicle_product_id',
        store=True,
        readonly=False,
        string='Vehicle Variant',
        tracking=True,
    )
    rto_state = fields.Selection(
        related='rto_id.state',
        string='RTO Status',
        store=True,
    )
    plate_number = fields.Char(
        compute='_compute_from_rto',
        store=True,
        readonly=False,
        string='Allotted Plate Number',
        tracking=True,
        help="Registration number embossed on the HSRP plates; automatically synced from the linked RTO Registration's Permanent Registration No.",
    )
    is_fancy_number = fields.Boolean(
        string='Fancy / Choice Number',
        compute='_compute_is_fancy_number',
        store=True,
        readonly=False,
    )
    fancy_status = fields.Selection(
        related='rto_id.fancy_status',
        string='Fancy Status',
        store=True,
    )
    state = fields.Selection(
        selection=[
            ('not_ordered', 'Not Ordered'),
            ('ordered', 'HSRP Ordered'),
            ('received', 'Plates Received'),
            ('affixed', 'Affixed on Vehicle'),
        ],
        string='Plate Status',
        default='not_ordered',
        required=True,
        copy=False,
        tracking=True,
    )
    hsrp_vendor_id = fields.Many2one(
        'res.partner',
        string='HSRP Vendor',
        copy=False,
        default=lambda self: self.env.company.automobile_hsrp_vendor_id,
        tracking=True,
        help='Authorized HSRP manufacturer/vendor from whom the license plates are ordered (defaults from Dealership Settings).',
    )
    hsrp_product_id = fields.Many2one(
        'product.product',
        string='HSRP Product',
        domain="[('purchase_ok', '=', True)]",
        copy=False,
        default=lambda self: self.env.company._get_automobile_hsrp_product(),
        tracking=True,
        help='Purchase product used on the HSRP Purchase Order generated for this plate set.',
    )
    hsrp_unit_cost = fields.Monetary(
        string='HSRP Cost',
        currency_field='currency_id',
        copy=False,
        tracking=True,
        help='Procurement cost of the HSRP plate set, automatically synced from the confirmed HSRP Purchase Order.',
    )
    hsrp_po_id = fields.Many2one(
        'purchase.order',
        string='HSRP Purchase Order',
        readonly=True,
        copy=False,
        tracking=True,
    )
    hsrp_po_state = fields.Selection(
        related='hsrp_po_id.state',
        string='PO Status',
        readonly=True,
        compute_sudo=True,
    )
    hsrp_order_no = fields.Char(
        string='HSRP Order No.',
        copy=False,
        tracking=True,
        help='Order reference number from the HSRP vendor or Purchase Order.',
    )
    hsrp_order_date = fields.Date(
        string='HSRP Order Date',
        copy=False,
        tracking=True,
        help='Date the HSRP plates were ordered from the vendor.',
    )
    hsrp_front_laser_code = fields.Char(
        string='Front Plate Laser Code',
        copy=False,
        tracking=True,
        help='Enter the unique laser-etched serial code printed on the front HSRP plate upon receipt.',
    )
    hsrp_rear_laser_code = fields.Char(
        string='Rear Plate Laser Code',
        copy=False,
        tracking=True,
        help='Enter the unique laser-etched serial code printed on the rear HSRP plate upon receipt.',
    )
    plate_affixed_date = fields.Date(
        string='Plate Affixed Date',
        copy=False,
        tracking=True,
        help='Date the HSRP plates were physically riveted onto the vehicle.',
    )
    plate_fitment_photo = fields.Image(
        string='Plate Fitment Photo',
        max_width=1024,
        max_height=1024,
        copy=False,
        help='Upload photo proof of the affixed HSRP plates on the vehicle before delivery.',
    )
    plate_allotted_email_sent = fields.Boolean(string='Plate Allotted Email Sent', copy=False, tracking=True)
    repair_order_id = fields.Many2one(
        'repair.order',
        string='Plate Fitment Repair Order',
        readonly=True,
        copy=False,
        tracking=True,
        help='Repair order created to affix the received HSRP plate onto the vehicle.',
    )
    repair_order_state = fields.Selection(
        related='repair_order_id.state',
        string='Repair Status',
        readonly=True,
        compute_sudo=True,
        help='Current status of the plate fitment repair order.',
    )
    notes = fields.Text(string='HSRP Notes', copy=False, tracking=True)
    is_editable = fields.Boolean(compute='_compute_is_editable')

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
                rec.is_fancy_number = False
                continue
            rec.company_id = rec.rto_id.company_id or rec.company_id
            rec.partner_id = rec.rto_id.partner_id
            rec.fleet_vehicle_id = rec.rto_id.fleet_vehicle_id
            rec.vehicle_product_id = rec.rto_id.vehicle_product_id
            rec.plate_number = rec.rto_id.perm_reg_no
            rec.is_fancy_number = bool(rec.rto_id.is_fancy_number and rec.rto_id.fancy_status == 'allotted')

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

    @api.depends('rto_id', 'rto_id.is_fancy_number', 'rto_id.fancy_status')
    def _compute_is_fancy_number(self):
        """Compute is fancy number."""
        for rec in self:
            if rec.rto_id:
                rec.is_fancy_number = bool(rec.rto_id.is_fancy_number and rec.rto_id.fancy_status == 'allotted')
            else:
                rec.is_fancy_number = False

    @api.depends('state', 'rto_id', 'rto_state')
    @api.depends_context('uid')
    def _compute_is_editable(self):
        """Allow Salesperson and Sales Manager to edit License Plate records (RTO Officers have no access)."""
        is_mgr = self.env.user.has_group('automobile_sales.group_automobile_sales_manager')
        is_sales = self.env.user.has_group('automobile_sales.group_automobile_salesperson')
        for rec in self:
            if is_mgr:
                rec.is_editable = True
            elif is_sales and rec.state != 'affixed':
                rec.is_editable = (not rec.rto_id) or (rec.rto_state in ('registered', 'completed'))
            else:
                rec.is_editable = False

    @staticmethod
    def _normalize_vals(vals):
        """Internal helper to normalize vals."""
        for fname in ('plate_number', 'hsrp_order_no', 'hsrp_front_laser_code', 'hsrp_rear_laser_code'):
            if fname in vals and isinstance(vals[fname], str):
                vals[fname] = vals[fname].strip().upper() or False
        return vals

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
                        'Only one active License Plate (HSRP) is allowed per Sales Order. Sales Order %s already has %s.',
                        rec.sale_order_id.name,
                        dup.name,
                    ))

    @api.constrains('hsrp_unit_cost')
    def _check_hsrp_unit_cost(self):
        """Validate constraints on hsrp unit cost."""
        for rec in self:
            if rec.hsrp_unit_cost < 0:
                raise ValidationError(_('HSRP Cost cannot be negative.'))

    @api.constrains('hsrp_order_no', 'company_id', 'rto_state')
    def _check_unique_hsrp_order_no(self):
        """Validate constraints on unique hsrp order no."""
        for rec in self.filtered('hsrp_order_no'):
            if rec.rto_state == 'cancelled':
                continue
            dup = self.sudo().search([
                ('id', '!=', rec.id),
                ('company_id', '=', rec.company_id.id),
                ('rto_state', '!=', 'cancelled'),
                ('hsrp_order_no', '=', rec.hsrp_order_no),
            ], limit=1)
            if dup:
                raise ValidationError(_(
                    'HSRP Order No. "%s" is already used on %s.',
                    rec.hsrp_order_no,
                    dup.name,
                ))

    @api.constrains('hsrp_front_laser_code', 'hsrp_rear_laser_code', 'company_id', 'rto_state')
    def _check_laser_codes(self):
        """Validate constraints on laser codes."""
        for rec in self:
            front = (rec.hsrp_front_laser_code or '').strip().upper()
            rear = (rec.hsrp_rear_laser_code or '').strip().upper()

            if front and rear and front == rear:
                raise ValidationError(_('Front and Rear HSRP Laser Codes must be different.'))
            codes = [c for c in (front, rear) if c]
            if codes and rec.rto_state != 'cancelled':
                dup = self.sudo().search([
                    ('id', '!=', rec.id),
                    ('rto_state', '!=', 'cancelled'),
                    '|',
                    ('hsrp_front_laser_code', 'in', codes),
                    ('hsrp_rear_laser_code', 'in', codes),
                ], limit=1)
                if dup:
                    raise ValidationError(_(
                        'One of the HSRP Laser Codes is already assigned to another License Plate record (%s).',
                        dup.name,
                    ))

    @api.constrains('hsrp_order_date', 'plate_affixed_date')
    def _check_plate_dates(self):
        """Validate constraints on plate dates."""
        today = fields.Date.context_today(self)
        for rec in self:
            reg_date = rec.rto_id.registration_date
            if rec.hsrp_order_date:
                if rec.hsrp_order_date > today:
                    raise ValidationError(_('HSRP Order Date cannot be in the future.'))
                if reg_date and rec.hsrp_order_date < reg_date:
                    raise ValidationError(_(
                        'HSRP Order Date (%s) cannot be earlier than the RTO Registration Date (%s).',
                        rec.hsrp_order_date,
                        reg_date,
                    ))
            if rec.plate_affixed_date:
                if rec.plate_affixed_date > today:
                    raise ValidationError(_('Plate Affixed Date cannot be in the future.'))
                min_date = rec.hsrp_order_date or reg_date
                if min_date and rec.plate_affixed_date < min_date:
                    raise ValidationError(_(
                        'Plate Affixed Date (%s) cannot be earlier than %s.',
                        rec.plate_affixed_date,
                        min_date,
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
                        'Cannot create a License Plate (HSRP) for cancelled RTO Registration %s.',
                        rto.name,
                    ))
                if rto.sale_order_id:
                    if rto.sale_order_id.id in seen_orders:
                        raise ValidationError(_(
                            'Multiple License Plate (HSRP) records cannot be created for Sales Order %s.',
                            rto.sale_order_id.name,
                        ))
                    existing = self.sudo().search([
                        ('sale_order_id', '=', rto.sale_order_id.id),
                        ('rto_state', '!=', 'cancelled'),
                    ], limit=1)
                    if existing:
                        raise ValidationError(_(
                            'Only one active License Plate (HSRP) is allowed per Sales Order. Sales Order %s already has %s.',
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
                vals['name'] = self.env['ir.sequence'].next_by_code('automobile.license.plate') or _('New')
            cleaned.append(vals)
        records = super().create(cleaned)
        for rec in records:
            if rec.rto_id and not rec.rto_id.license_plate_id:
                rec.rto_id.sudo().with_context(skip_state_lock=True).write({'license_plate_id': rec.id})
        records.filtered(
            lambda r: r.rto_state in ('registered', 'completed') and r.plate_number
        ).sudo()._send_customer_plate_email()
        return records

    def copy(self, default=None):
        """Handle copy."""
        raise UserError(_(
            'License Plate (HSRP) records cannot be duplicated. Only one active record is allowed per Sales Order.'
        ))

    def write(self, vals):
        """Update records while enforcing dealership workflow locks and syncs."""
        vals = self._normalize_vals(dict(vals))
        if 'fleet_vehicle_id' in vals and not vals['fleet_vehicle_id'] and 'plate_number' not in vals:
            if not any(self.mapped('rto_id')) and not vals.get('rto_id'):
                vals['plate_number'] = False
        old_rtos = {rec.id: rec.rto_id for rec in self} if 'rto_id' in vals else {}
        if (
            not self.env.context.get('skip_state_lock')
            and not self.env.su
            and not self.env.user.has_group('automobile_sales.group_automobile_sales_manager')
        ):
            written = set(vals.keys()) - _PLATE_SYSTEM_WRITE_FIELDS
            if written:
                locked = self.filtered(
                    lambda r: r.state == 'affixed'
                    or (r.rto_id and r.rto_state not in ('registered', 'completed'))
                )
                if locked:
                    raise AccessError(_(
                        'License Plate %s is locked. Only a Sales Manager can modify affixed or unregistered plate records.',
                        ', '.join(locked.mapped('name')),
                    ))
        res = super().write(vals)
        if 'rto_id' in vals:
            for rec in self:
                old_rto = old_rtos.get(rec.id)
                if old_rto and old_rto != rec.rto_id and old_rto.license_plate_id == rec:
                    old_rto.sudo().with_context(skip_state_lock=True).write({'license_plate_id': False})
                if rec.rto_id and not rec.rto_id.license_plate_id:
                    rec.rto_id.sudo().with_context(skip_state_lock=True).write({'license_plate_id': rec.id})
        return res

    @api.ondelete(at_uninstall=False)
    def _unlink_not_ordered_only(self):
        """Enforce deletion rule: not ordered only."""
        if any(rec.state != 'not_ordered' for rec in self):
            raise UserError(_('License Plate records cannot be deleted once HSRP has been ordered.'))

    def _check_rto_group(self):
        """Allow only Salesperson (for their own orders), Sales Manager, or Admin to manage License Plate (HSRP) records."""
        if (
            self.env.su
            or self.env.user.has_group('automobile_sales.group_automobile_sales_manager')
            or self.env.user.has_group('automobile_sales.group_automobile_admin')
            or self.env.user.has_group('base.group_system')
        ):
            return
        if not self.env.user.has_group('automobile_sales.group_automobile_salesperson'):
            raise AccessError(_('Only the Salesperson or Sales Manager can manage License Plate (HSRP) records.'))
        for rec in self:
            order = rec.sudo().sale_order_id
            if order and order.user_id and order.user_id != self.env.user:
                raise AccessError(_(
                    'Only the responsible Salesperson (%s) or a Sales Manager can manage License Plate %s.',
                    order.user_id.display_name,
                    rec.name,
                ))

    def _send_customer_plate_email(self, force_resend=False):
        """Automatically send license plate allotted notification email to the customer when RTO is registered."""
        template = self.env.ref('automobile_sales.mail_template_rto_plate_allotted_customer', raise_if_not_found=False)
        for rec in self:
            if not force_resend and rec.plate_allotted_email_sent:
                continue
            if rec.rto_state not in ('registered', 'completed') or not rec.plate_number:
                continue
            if template and rec.partner_id.email:
                rec.company_id._send_automobile_mail(
                    template,
                    rec.id,
                    recipient_partner=rec.partner_id,
                    sender_user=(rec.sale_order_id.user_id if rec.sale_order_id else False) or self.env.user,
                    force_send=False,
                )
                rec.with_context(skip_state_lock=True).write({'plate_allotted_email_sent': True})
                msg = _(
                    'License plate (%s) allotted email sent to %s (%s).',
                    rec.plate_number,
                    rec.partner_id.display_name,
                    rec.partner_id.email,
                )
                rec.message_post(body=msg)
                if rec.rto_id:
                    rec.rto_id.sudo().message_post(body=msg)

    def action_order_plate(self):
        """Execute workflow action: order plate."""
        self._check_rto_group()
        today = fields.Date.context_today(self)
        PurchaseOrder = self.env['purchase.order'].sudo()
        for rec in self:
            if rec.rto_id and rec.rto_state not in ('registered', 'completed'):
                raise UserError(_('RTO Registration must be Registered with a Permanent Number before ordering HSRP.'))
            if not (rec.plate_number and rec.plate_number.strip()):
                raise ValidationError(_('Please enter the Allotted Plate Number before ordering HSRP for %s.', rec.name))
            if rec.state != 'not_ordered':
                raise UserError(_('HSRP has already been ordered for %s.', rec.name))
            vendor = rec.hsrp_vendor_id or rec.company_id.automobile_hsrp_vendor_id
            if not vendor:
                raise UserError(_('Please select an HSRP Vendor before ordering HSRP for %s.', rec.name))
            product = rec.hsrp_product_id or rec.company_id._get_automobile_hsrp_product()
            unit_price = rec.hsrp_unit_cost or product.standard_price or product.list_price or 0.0

            po = rec.sudo().hsrp_po_id
            if not po:
                desc = _(
                    'HSRP License Plate — %(plate)s',
                    plate=rec.plate_number,
                )
                po = PurchaseOrder.create({
                    'partner_id': vendor.id,
                    'company_id': rec.company_id.id,
                    'origin': f'{rec.name} / {rec.plate_number}',
                    'automobile_sale_order_id': rec.sale_order_id.id if rec.sale_order_id else False,
                    'automobile_license_plate_id': rec.id,
                    'order_line': [Command.create({
                        'product_id': product.id,
                        'name': desc,
                        'product_qty': 1.0,
                        'price_unit': unit_price,
                        'date_planned': fields.Datetime.now(),
                    })],
                })
                if unit_price > 0:
                    po.button_confirm()

            rec.sudo().with_context(skip_state_lock=True).write({
                'state': 'ordered',
                'hsrp_vendor_id': vendor.id,
                'hsrp_product_id': product.id,
                'hsrp_unit_cost': unit_price,
                'hsrp_po_id': po.id,
                'hsrp_order_no': rec.hsrp_order_no or po.name,
                'hsrp_order_date': rec.hsrp_order_date or today,
            })
            msg = _(
                'HSRP Purchase Order %s created & confirmed for vendor %s (Plate: %s).',
                po.name,
                vendor.display_name,
                rec.plate_number,
            )
            rec.message_post(body=msg)
            if rec.rto_id:
                rec.rto_id.sudo().message_post(body=msg)
        return True

    def _receive_hsrp_purchase_order(self):
        """Automatically receive the linked HSRP Purchase Order (validate incoming receipts / receive service lines)."""
        for rec in self:
            po = rec.hsrp_po_id.sudo()
            if not po:
                continue
            if po.state == 'cancel':
                raise UserError(_(
                    'Linked HSRP Purchase Order %s is cancelled and cannot be received.',
                    po.name,
                ))
            if po.state in ('draft', 'sent', 'to approve'):
                po.button_confirm()
            open_receipts = po.picking_ids.filtered(
                lambda p: p.picking_type_code == 'incoming' and p.state not in ('done', 'cancel')
            )
            for receipt in open_receipts:
                if receipt.state == 'draft':
                    receipt.action_confirm()
                for move in receipt.move_ids.filtered(lambda m: m.state not in ('done', 'cancel')):
                    move.write({
                        'quantity': move.product_uom_qty,
                        'picked': True,
                    })
                receipt.with_context(skip_backorder=True, skip_sms=True).button_validate()
            for line in po.order_line.filtered(
                lambda l: not l.display_type and l.product_id.type == 'service' and l.qty_received < l.product_qty
            ):
                line.qty_received = line.product_qty

    def _ensure_plate_fitment_repair_order(self):
        """Create and confirm a Repair Order to fix the received license plate onto the vehicle."""
        RepairOrder = self.env['repair.order'].sudo()
        for rec in self:
            if rec.repair_order_id and rec.repair_order_id.state != 'cancel':
                continue
            product = rec.vehicle_product_id or rec.fleet_vehicle_id.product_id
            if not product:
                continue
            out_picking = rec.sale_order_id.picking_ids.filtered(
                lambda p: p.picking_type_code == 'outgoing' and p.state != 'cancel'
            )[:1] if rec.sale_order_id else self.env['stock.picking']
            responsible = (
                (rec.sale_order_id.user_id if rec.sale_order_id else False)
                or (rec.rto_id.rto_user_id if rec.rto_id else False)
                or self.env.user
            )
            lot = RepairOrder._resolve_repair_lot(
                product,
                fleet_vehicle=rec.fleet_vehicle_id,
                picking=out_picking,
                company=rec.company_id,
            )
            repair = RepairOrder.with_company(rec.company_id).create({
                'product_id': product.id,
                'lot_id': lot.id if lot else False,
                'fleet_vehicle_id': rec.fleet_vehicle_id.id if rec.fleet_vehicle_id else False,
                'company_id': rec.company_id.id,
                'picking_id': out_picking.id if out_picking else False,
                'partner_id': rec.partner_id.id if rec.partner_id else False,
                'user_id': responsible.id,
                'internal_notes': _(
                    'Fix HSRP License Plate %s onto vehicle %s (VIN: %s, Front Laser: %s, Rear Laser: %s).',
                    rec.plate_number or rec.name,
                    product.display_name,
                    rec.fleet_vehicle_id.vin_sn or '-',
                    rec.hsrp_front_laser_code or '-',
                    rec.hsrp_rear_laser_code or '-',
                ),
                'automobile_license_plate_id': rec.id,
                'automobile_sale_order_id': rec.sale_order_id.id if rec.sale_order_id else False,
            })
            repair.action_validate()
            rec.with_context(skip_state_lock=True).sudo().write({'repair_order_id': repair.id})
            msg = _(
                'Plate Fitment Repair Order %s created and confirmed for HSRP %s.',
                repair.name,
                rec.plate_number or rec.name,
            )
            rec.message_post(body=msg)
            if rec.rto_id:
                rec.rto_id.sudo().message_post(body=msg)
        return True

    def action_receive_plate(self):
        """Mark HSRP plates as Received (required before fixing/affixing plates onto the vehicle)."""
        self._check_rto_group()
        for rec in self:
            if rec.state not in ('not_ordered', 'ordered'):
                raise UserError(_('HSRP plates for %s have already been marked %s.', rec.name, rec.state))
            rec.sudo().with_context(skip_state_lock=True).write({'state': 'received'})
            rec.sudo()._receive_hsrp_purchase_order()
            rec.sudo()._ensure_plate_fitment_repair_order()
            hsrp_po = rec.sudo().hsrp_po_id
            if hsrp_po:
                msg = _(
                    'HSRP plates received at dealership for %s by %s (Purchase Order %s received automatically). Ready to fix on vehicle.',
                    rec.plate_number,
                    self.env.user.name,
                    hsrp_po.name,
                )
            else:
                msg = _('HSRP plates received at dealership for %s by %s. Ready to fix on vehicle.', rec.plate_number, self.env.user.name)
            rec.message_post(body=msg)
            if rec.rto_id:
                rec.rto_id.sudo().message_post(body=msg)
        return True

    def action_affix_plate(self):
        """Confirm HSRP plates are affixed on the vehicle (requires Plates Received first)."""
        self._check_rto_group()
        today = fields.Date.context_today(self)
        for rec in self:
            if rec.rto_id and rec.rto_state not in ('registered', 'completed'):
                raise UserError(_('RTO Registration must be marked Registered before confirming HSRP fitment.'))
            if rec.state != 'received':
                raise UserError(_(
                    'Please mark the HSRP plates as Received first before fixing/affixing them on the vehicle for %s.',
                    rec.name,
                ))
            rec.sudo().with_context(skip_state_lock=True).write({
                'state': 'affixed',
                'plate_affixed_date': rec.plate_affixed_date or today,
            })
            if rec.fleet_vehicle_id and rec.plate_number and rec.fleet_vehicle_id.license_plate != rec.plate_number:
                rec.fleet_vehicle_id.sudo().with_context(skip_fleet_product_sync=True).write({
                    'license_plate': rec.plate_number,
                })
            repair_sudo = rec.sudo().repair_order_id
            if (
                not self.env.context.get('skip_repair_sync')
                and repair_sudo
                and repair_sudo.state not in ('done', 'cancel')
            ):
                if repair_sudo.state == 'draft':
                    repair_sudo.action_validate()
                if repair_sudo.state not in ('done', 'cancel'):
                    repair_sudo.with_context(skip_plate_sync=True).action_repair_done()
            msg = _(
                'HSRP affixed on vehicle %s (Front: %s, Rear: %s).',
                rec.plate_number,
                rec.hsrp_front_laser_code or '-',
                rec.hsrp_rear_laser_code or '-',
            )
            rec.message_post(body=msg)
            if rec.rto_id:
                rec.rto_id.sudo().message_post(body=msg)
            if rec.sale_order_id:
                rec.sale_order_id.sudo()._sync_automobile_delivery_readiness()
        return True

    def action_view_purchase_order(self):
        """Open window action for purchase order."""
        self.ensure_one()
        if not self.hsrp_po_id:
            return False
        return {
            'name': _('HSRP Purchase Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'purchase.order',
            'res_id': self.hsrp_po_id.id,
            'view_mode': 'form',
        }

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

    def action_view_repair_order(self):
        """Open the plate fitment repair order linked to this license plate."""
        self.ensure_one()
        if not self.repair_order_id:
            return False
        return {
            'name': _('Plate Fitment Repair Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'repair.order',
            'res_id': self.repair_order_id.id,
            'view_mode': 'form',
        }
