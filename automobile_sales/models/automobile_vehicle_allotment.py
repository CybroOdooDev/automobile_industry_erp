# -*- coding: utf-8 -*-

from markupsafe import Markup

from odoo import Command, api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError


class AutomobileVehicleAllotment(models.Model):
    """Inventory Manager Vehicle Allotment workflow triggered on Sales Order confirmation."""

    _name = 'automobile.vehicle.allotment'
    _description = 'Vehicle Allotment'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(
        string='Allotment Reference',
        required=True,
        copy=False,
        readonly=True,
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
        readonly=True,
    )
    state = fields.Selection(
        selection=[
            ('pending', 'Pending Allotment'),
            ('waiting_stock', 'Out of Stock'),
            ('allotted', 'Vehicle Allotted'),
            ('cancelled', 'Cancelled'),
        ],
        string='Status',
        default='pending',
        required=True,
        copy=False,
        tracking=True,
        group_expand='_expand_states',
    )
    allotment_type = fields.Selection(
        selection=[
            ('initial', 'Initial Order Allotment'),
            ('replacement', 'PDI Return Replacement'),
        ],
        string='Allotment Type',
        default='initial',
        required=True,
        readonly=True,
        copy=False,
        tracking=True,
    )
    source_pdi_id = fields.Many2one(
        'automobile.pdi',
        string='Source Failed PDI',
        readonly=True,
        copy=False,
        tracking=True,
        help='Failed PDI inspection that triggered this replacement vehicle allotment.',
    )

    # --- Customer & Sales Order Requirement ---
    sale_order_id = fields.Many2one(
        'sale.order',
        string='Sales Order',
        required=False,
        ondelete='cascade',
        index=True,
        copy=False,
        tracking=True,
        domain="[('is_automobile_order', '=', True), ('state', '=', 'sale'), ('fleet_vehicle_id', '=', False), ('partner_id', '=?', partner_id)]",
        help='Optional confirmed automobile Sales Order; selecting a Sales Order auto-fills Customer and Vehicle details.',
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        required=True,
        index=True,
        tracking=True,
        help='Customer for this vehicle allotment; selecting a Customer auto-fills phone, email, and any open confirmed Sales Order.',
    )
    customer_email = fields.Char(
        related='partner_id.email',
        string='Customer Email',
        readonly=True,
    )
    customer_phone = fields.Char(
        related='partner_id.phone',
        string='Customer Phone',
        readonly=True,
    )
    salesperson_id = fields.Many2one(
        'res.users',
        related='sale_order_id.user_id',
        string='Salesperson',
        store=True,
        readonly=True,
    )
    parent_fleet_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Parent Vehicle Model',
        required=True,
        domain="[('parent_model', '=', False)]",
        tracking=True,
        help='Parent Vehicle Model requested by the customer.',
    )
    fleet_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Vehicle Model',
        required=True,
        domain="[('parent_model', '!=', False), ('parent_model', '=?', parent_fleet_model_id)]",
        tracking=True,
        help='Child Vehicle Model / trim requested by the customer.',
    )
    vehicle_product_id = fields.Many2one(
        'product.product',
        string='Vehicle Variant',
        required=True,
        tracking=True,
        domain="[('is_vehicle', '=', True), ('fleet_model_id', '=?', fleet_model_id)]",
        help='Specific vehicle variant product needed by the customer.',
    )

    # --- Showroom Stock Availability & Fleet Selection ---
    available_fleet_vehicle_ids = fields.Many2many(
        'fleet.vehicle',
        string='Available Showroom Stock Vehicles',
        compute='_compute_available_fleet_vehicles',
        help='Unallocated Fleet Vehicles matching the customer model and variant currently in stage In Showroom Stock.',
    )
    available_fleet_count = fields.Integer(
        string='Available Showroom Units',
        compute='_compute_available_fleet_vehicles',
    )
    is_in_stock = fields.Boolean(
        string='In Showroom Stock',
        compute='_compute_available_fleet_vehicles',
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Allotted Fleet Vehicle',
        domain="[('id', 'in', available_fleet_vehicle_ids)]",
        copy=False,
        tracking=True,
        check_company=True,
        help='Select an available Showroom Stock vehicle to allot to this Sales Order.',
    )
    vin_sn = fields.Char(
        related='fleet_vehicle_id.vin_sn',
        string='Chassis / VIN No.',
        readonly=True,
    )
    engine_number = fields.Char(
        related='fleet_vehicle_id.engine_number',
        string='Engine No.',
        readonly=True,
    )
    lot_id = fields.Many2one(
        'stock.lot',
        related='fleet_vehicle_id.lot_id',
        string='Serial / Lot',
        readonly=True,
    )
    allotted_by_id = fields.Many2one(
        'res.users',
        string='Allotted By',
        readonly=True,
        copy=False,
        tracking=True,
    )
    allotted_date = fields.Datetime(
        string='Allotted Date',
        readonly=True,
        copy=False,
        tracking=True,
    )

    # --- Out-of-Stock Communication & Procurement ---
    out_of_stock_notified = fields.Boolean(
        string='Out-of-Stock Email Sent',
        readonly=True,
        copy=False,
        tracking=True,
    )
    out_of_stock_notified_date = fields.Datetime(
        string='Out-of-Stock Notified On',
        readonly=True,
        copy=False,
    )
    call_activity_scheduled = fields.Boolean(
        string='Customer Call Activity Scheduled',
        readonly=True,
        copy=False,
    )
    vendor_id = fields.Many2one(
        'res.partner',
        string='Preferred Vendor',
        domain="[('is_company', '=', True)]",
        tracking=True,
        help='Vendor used when the Inventory Manager creates a Purchase Order for an out-of-stock vehicle.',
    )
    purchase_order_ids = fields.One2many(
        'purchase.order',
        'automobile_allotment_id',
        string='Purchase Orders',
        readonly=True,
    )
    purchase_order_count = fields.Integer(
        string='Purchase Order Count',
        compute='_compute_purchase_order_count',
    )

    # --- Downstream Records Created After Allotment ---
    pdi_id = fields.Many2one(
        'automobile.pdi',
        string='PDI Checklist',
        readonly=True,
        copy=False,
        tracking=True,
    )
    insurance_policy_id = fields.Many2one(
        'automobile.insurance.policy',
        string='Insurance Policy',
        readonly=True,
        copy=False,
        tracking=True,
    )
    rto_id = fields.Many2one(
        'automobile.rto.registration',
        string='RTO Registration',
        readonly=True,
        copy=False,
        tracking=True,
    )
    picking_id = fields.Many2one(
        'stock.picking',
        string='Delivery Order',
        readonly=True,
        copy=False,
        tracking=True,
    )
    customisation_repair_id = fields.Many2one(
        'repair.order',
        string='Customisation Repair Order',
        readonly=True,
        copy=False,
        tracking=True,
        help='Repair Order created automatically when the Sales Order includes vehicle customisation accessories.',
    )
    customisation_repair_state = fields.Selection(
        related='customisation_repair_id.state',
        string='Customisation Status',
        readonly=True,
        compute_sudo=True,
    )
    notes = fields.Html(string='Allotment Notes', tracking=True)

    @api.model
    def _expand_states(self, values, domain):
        return ['pending', 'waiting_stock', 'allotted', 'cancelled']

    def _compute_purchase_order_count(self):
        for rec in self:
            rec.purchase_order_count = len(rec.purchase_order_ids)

    @api.depends('company_id', 'fleet_model_id', 'vehicle_product_id', 'fleet_vehicle_id', 'state')
    def _compute_available_fleet_vehicles(self):
        """Find unallocated Fleet Vehicles in stage In Showroom Stock matching model & variant."""
        FleetVehicle = self.env['fleet.vehicle'].sudo()
        Quant = self.env['stock.quant'].sudo()
        showroom_state = self.env.ref('automobile_sales.fleet_vehicle_state_showroom_stock', raise_if_not_found=False)
        for rec in self:
            if not rec.fleet_model_id and not rec.vehicle_product_id:
                rec.available_fleet_vehicle_ids = FleetVehicle
                rec.available_fleet_count = 0
                rec.is_in_stock = False
                continue
            comp = rec.company_id or self.env.company
            domain = [
                ('active', '=', True),
                ('vehicle_role', '=', 'showroom_stock'),
                ('sale_order_id', '=', False),
                ('company_id', 'in', [comp.id, False]),
            ]
            if showroom_state:
                domain.append(('state_id', '=', showroom_state.id))
            if rec.fleet_model_id and rec.vehicle_product_id:
                domain.extend([
                    '|',
                    ('product_id', '=', rec.vehicle_product_id.id),
                    ('model_id', '=', rec.fleet_model_id.id),
                ])
            elif rec.vehicle_product_id:
                domain.append(('product_id', '=', rec.vehicle_product_id.id))
            elif rec.fleet_model_id:
                domain.append(('model_id', '=', rec.fleet_model_id.id))

            candidates = FleetVehicle.search(domain, order='id asc')
            # Exclude any vehicle that failed PDI with Vendor Return disposition (awaiting supplier return)
            failed_return_veh_ids = set(
                self.env['automobile.pdi'].sudo().search([
                    ('state', '=', 'failed'),
                    ('failure_disposition', '=', 'vendor_return'),
                    ('fleet_vehicle_id', 'in', candidates.ids),
                ]).mapped('fleet_vehicle_id').ids
            ) if candidates else set()
            # Filter out vehicles whose linked serial lot has no unreserved stock on hand
            eligible = FleetVehicle
            for veh in candidates:
                if veh.id in failed_return_veh_ids:
                    continue
                if veh.lot_id and veh.product_id and veh.product_id.tracking in ('serial', 'lot'):
                    quants = Quant.search([
                        ('product_id', '=', veh.product_id.id),
                        ('lot_id', '=', veh.lot_id.id),
                        ('location_id.usage', '=', 'internal'),
                        ('company_id', 'in', [comp.id, False]),
                    ])
                    avail_qty = sum(max(q.quantity - q.reserved_quantity, 0.0) for q in quants)
                    if avail_qty < 1.0:
                        continue
                eligible |= veh
            # Keep a vehicle already selected/reserved on this pending allotment visible in the list
            if rec.state in ('pending', 'waiting_stock') and rec.fleet_vehicle_id:
                eligible |= rec.fleet_vehicle_id.sudo()
            rec.available_fleet_vehicle_ids = eligible
            rec.available_fleet_count = len(eligible)
            rec.is_in_stock = bool(eligible)

    @api.model
    def _check_inventory_manager_permission(self):
        if not (
            self.env.su
            or self.env.user.has_group('automobile_sales.group_automobile_inventory_manager')
            or self.env.user.has_group('automobile_sales.group_automobile_admin')
            or self.env.user.has_group('base.group_system')
        ):
            raise AccessError(_(
                'Only an Inventory Manager or Dealership Administrator can perform vehicle allotment and procurement actions.'
            ))

    @api.model
    def _get_inventory_managers(self):
        group = self.env.ref('automobile_sales.group_automobile_inventory_manager', raise_if_not_found=False)
        if group:
            users = self.env['res.users'].sudo().search([
                ('active', '=', True),
                ('share', '=', False),
                ('all_group_ids', 'in', [group.id]),
            ])
            if users:
                return users
        admin_group = self.env.ref('automobile_sales.group_automobile_admin', raise_if_not_found=False)
        if admin_group:
            users = self.env['res.users'].sudo().search([
                ('active', '=', True),
                ('share', '=', False),
                ('all_group_ids', 'in', [admin_group.id]),
            ], limit=1)
            if users:
                return users
        return self.env.user

    @api.model
    def _resolve_default_vendor_and_price(self, fleet_model=False, product=False, company=False):
        """Return (vendor_partner, cost_price) from Model Vendors or Product Seller info."""
        company = company or self.env.company
        if fleet_model and fleet_model.vendor_line_ids:
            vline = fleet_model.vendor_line_ids.filtered(
                lambda v: not v.company_id or v.company_id == company
            )[:1] or fleet_model.vendor_line_ids[:1]
            if vline and vline.partner_id:
                return vline.partner_id, vline.cost_price or 0.0
        if product and product.seller_ids:
            sinfo = product.seller_ids.filtered(
                lambda s: not s.company_id or s.company_id == company
            )[:1] or product.seller_ids[:1]
            if sinfo and sinfo.partner_id:
                return sinfo.partner_id, sinfo.price or 0.0
        return self.env['res.partner'], 0.0

    def _get_vehicle_display_label(self):
        self.ensure_one()
        parts = []
        if self.parent_fleet_model_id:
            parts.append(self.parent_fleet_model_id.display_name)
        if self.fleet_model_id and self.fleet_model_id != self.parent_fleet_model_id:
            parts.append(self.fleet_model_id.display_name)
        if self.vehicle_product_id:
            return self.vehicle_product_id.display_name
        return ' / '.join(parts) or '-'

    def _apply_sale_order_defaults(self, order):
        """Populate Customer, Vehicle Model/Variant, Company, and Vendor from a Sales Order."""
        self.ensure_one()
        if not order:
            return
        order_sudo = order.sudo()
        self.company_id = order_sudo.company_id or self.company_id
        if order_sudo.partner_id:
            self.partner_id = order_sudo.partner_id
        vehicle_line = order_sudo.order_line.filtered(
            lambda l: not l.display_type and (l.automobile_line_type == 'vehicle' or l.product_id.is_vehicle)
        )[:1]
        product = order_sudo.vehicle_product_id or vehicle_line.product_id
        child_model = order_sudo.fleet_model_id or (product.fleet_model_id if product else False)
        parent_model = order_sudo.parent_fleet_model_id or (child_model.parent_model if child_model else False)
        if parent_model:
            self.parent_fleet_model_id = parent_model
        if child_model:
            self.fleet_model_id = child_model
        if product:
            self.vehicle_product_id = product
        vendor, _price = self._resolve_default_vendor_and_price(
            fleet_model=child_model,
            product=product,
            company=order_sudo.company_id,
        )
        if vendor:
            self.vendor_id = vendor
        if self.fleet_vehicle_id and self.fleet_vehicle_id not in self.available_fleet_vehicle_ids:
            self.fleet_vehicle_id = False

    @api.onchange('sale_order_id')
    def _onchange_sale_order_id(self):
        """Auto-fill Customer and Vehicle fields when a Sales Order is selected, or clear order-driven fields when removed."""
        for rec in self:
            if rec.sale_order_id:
                rec._apply_sale_order_defaults(rec.sale_order_id)
            else:
                rec.parent_fleet_model_id = False
                rec.fleet_model_id = False
                rec.vehicle_product_id = False
                rec.fleet_vehicle_id = False
                rec.vendor_id = False

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        """When Customer is selected, auto-fill email/phone and find their related confirmed unallotted Sales Order."""
        SaleOrder = self.env['sale.order'].sudo()
        for rec in self:
            if not rec.partner_id:
                rec.sale_order_id = False
                rec.parent_fleet_model_id = False
                rec.fleet_model_id = False
                rec.vehicle_product_id = False
                rec.fleet_vehicle_id = False
                rec.vendor_id = False
                continue
            if rec.sale_order_id and rec.sale_order_id.sudo().partner_id != rec.partner_id:
                rec.sale_order_id = False
                rec.parent_fleet_model_id = False
                rec.fleet_model_id = False
                rec.vehicle_product_id = False
                rec.fleet_vehicle_id = False
                rec.vendor_id = False
            if not rec.sale_order_id:
                orders = SaleOrder.search([
                    ('is_automobile_order', '=', True),
                    ('state', '=', 'sale'),
                    ('fleet_vehicle_id', '=', False),
                    ('partner_id', '=', rec.partner_id.id),
                    ('company_id', 'in', [(rec.company_id or self.env.company).id, False]),
                ], order='id desc')
                # Prefer an order without an open allotment yet
                preferred = orders.filtered(
                    lambda o: not o.allotment_ids.filtered(lambda a: a.state in ('pending', 'waiting_stock'))
                )[:1] or orders[:1]
                if preferred:
                    rec.sale_order_id = preferred.id
                    rec._apply_sale_order_defaults(preferred)

    @api.onchange('parent_fleet_model_id')
    def _onchange_parent_fleet_model_id(self):
        """Cascade Parent Model -> Child Model -> Vehicle Variant."""
        for rec in self:
            if rec.sale_order_id:
                continue
            if not rec.parent_fleet_model_id:
                rec.fleet_model_id = False
                rec.vehicle_product_id = False
                rec.fleet_vehicle_id = False
                continue
            if rec.fleet_model_id and rec.fleet_model_id.parent_model != rec.parent_fleet_model_id:
                rec.fleet_model_id = False
                rec.vehicle_product_id = False
                rec.fleet_vehicle_id = False
            if not rec.fleet_model_id:
                children = self.env['fleet.vehicle.model'].search([
                    ('parent_model', '=', rec.parent_fleet_model_id.id),
                ], limit=2)
                if len(children) == 1:
                    rec.fleet_model_id = children.id
                    rec._onchange_fleet_model_id()

    @api.onchange('fleet_model_id')
    def _onchange_fleet_model_id(self):
        """Auto-fill Parent Model, Vehicle Variant product, and Preferred Vendor when Vehicle Model changes."""
        for rec in self:
            if rec.sale_order_id:
                continue
            if not rec.fleet_model_id:
                rec.vehicle_product_id = False
                rec.fleet_vehicle_id = False
                continue
            if rec.fleet_model_id.parent_model and rec.parent_fleet_model_id != rec.fleet_model_id.parent_model:
                rec.parent_fleet_model_id = rec.fleet_model_id.parent_model
            prod = rec.fleet_model_id.product_id or rec.fleet_model_id._get_default_vehicle_product()
            if prod:
                rec.vehicle_product_id = prod.id
            elif rec.vehicle_product_id and rec.vehicle_product_id.fleet_model_id != rec.fleet_model_id:
                rec.vehicle_product_id = False
            if not rec.vendor_id:
                vendor, _price = self._resolve_default_vendor_and_price(
                    fleet_model=rec.fleet_model_id,
                    product=rec.vehicle_product_id,
                    company=rec.company_id or self.env.company,
                )
                if vendor:
                    rec.vendor_id = vendor.id
            if rec.fleet_vehicle_id and rec.fleet_vehicle_id not in rec.available_fleet_vehicle_ids:
                rec.fleet_vehicle_id = False

    @api.onchange('vehicle_product_id')
    def _onchange_vehicle_product_id(self):
        """Sync models and clear mismatched fleet vehicle when Vehicle Variant changes."""
        for rec in self:
            if rec.sale_order_id:
                continue
            if rec.vehicle_product_id and rec.vehicle_product_id.fleet_model_id:
                if not rec.fleet_model_id:
                    rec.fleet_model_id = rec.vehicle_product_id.fleet_model_id
                if rec.vehicle_product_id.fleet_model_id.parent_model and not rec.parent_fleet_model_id:
                    rec.parent_fleet_model_id = rec.vehicle_product_id.fleet_model_id.parent_model
            if rec.fleet_vehicle_id and rec.fleet_vehicle_id not in rec.available_fleet_vehicle_ids:
                rec.fleet_vehicle_id = False

    @api.constrains('sale_order_id', 'partner_id', 'state')
    def _check_sale_order_partner_and_uniqueness(self):
        for rec in self:
            if not rec.sale_order_id:
                continue
            order = rec.sale_order_id.sudo()
            if order.partner_id and rec.partner_id and order.partner_id != rec.partner_id:
                raise ValidationError(_(
                    'Selected Sales Order %s belongs to %s, not %s.',
                    order.name,
                    order.partner_id.display_name,
                    rec.partner_id.display_name,
                ))
            if rec.state in ('pending', 'waiting_stock'):
                dup = self.sudo().search([
                    ('id', '!=', rec.id),
                    ('sale_order_id', '=', order.id),
                    ('state', 'in', ('pending', 'waiting_stock')),
                ], limit=1)
                if dup:
                    raise ValidationError(_(
                        'Sales Order %s already has an open Vehicle Allotment (%s).',
                        order.name,
                        dup.name,
                    ))

    @api.model_create_multi
    def create(self, vals_list):
        SaleOrder = self.env['sale.order'].sudo()
        FleetModel = self.env['fleet.vehicle.model'].sudo()
        Product = self.env['product.product'].sudo()
        for vals in vals_list:
            if not vals.get('name') or vals.get('name') == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('automobile.vehicle.allotment') or _('New')
            if vals.get('sale_order_id'):
                order = SaleOrder.browse(vals['sale_order_id'])
                if order.exists():
                    vals.setdefault('company_id', order.company_id.id)
                    if order.partner_id and not vals.get('partner_id'):
                        vals['partner_id'] = order.partner_id.id
                    vehicle_line = order.order_line.filtered(
                        lambda l: not l.display_type and (l.automobile_line_type == 'vehicle' or l.product_id.is_vehicle)
                    )[:1]
                    product = order.vehicle_product_id or vehicle_line.product_id
                    child_model = order.fleet_model_id or (product.fleet_model_id if product else False)
                    parent_model = order.parent_fleet_model_id or (child_model.parent_model if child_model else False)
                    if parent_model and not vals.get('parent_fleet_model_id'):
                        vals['parent_fleet_model_id'] = parent_model.id
                    if child_model and not vals.get('fleet_model_id'):
                        vals['fleet_model_id'] = child_model.id
                    if product and not vals.get('vehicle_product_id'):
                        vals['vehicle_product_id'] = product.id
            child_model = FleetModel.browse(vals['fleet_model_id']) if vals.get('fleet_model_id') else FleetModel
            product = Product.browse(vals['vehicle_product_id']) if vals.get('vehicle_product_id') else Product
            if child_model and not vals.get('parent_fleet_model_id') and child_model.parent_model:
                vals['parent_fleet_model_id'] = child_model.parent_model.id
            if child_model and not vals.get('vehicle_product_id'):
                prod = child_model.product_id or child_model._get_default_vehicle_product()
                if prod:
                    vals['vehicle_product_id'] = prod.id
                    product = prod
            if product and not vals.get('fleet_model_id') and product.fleet_model_id:
                vals['fleet_model_id'] = product.fleet_model_id.id
                child_model = product.fleet_model_id
                if child_model.parent_model and not vals.get('parent_fleet_model_id'):
                    vals['parent_fleet_model_id'] = child_model.parent_model.id
            if not vals.get('vendor_id') and (child_model or product):
                comp = self.env['res.company'].sudo().browse(vals['company_id']) if vals.get('company_id') else self.env.company
                vendor, _price = self._resolve_default_vendor_and_price(
                    fleet_model=child_model,
                    product=product,
                    company=comp,
                )
                if vendor:
                    vals['vendor_id'] = vendor.id
        records = super().create(vals_list)
        for rec in records:
            if rec.sale_order_id and not rec.sale_order_id.sudo().allotment_id:
                rec.sale_order_id.sudo().write({'allotment_id': rec.id})
        if not self.env.context.get('skip_allotment_init_notifications'):
            for rec in records:
                rec._initialize_post_create_state()
        return records

    def _reserve_fleet_vehicle_for_allotment(self, vehicle):
        """Move selected Fleet Vehicle to Reserved for Order and assign Customer; release any prior selection."""
        self.ensure_one()
        reserved_state = self.env.ref('automobile_sales.fleet_vehicle_state_reserved', raise_if_not_found=False)
        previous_vehicle = self.sudo().fleet_vehicle_id
        if previous_vehicle and previous_vehicle != vehicle and self.state != 'allotted':
            self._release_reserved_fleet_vehicle(previous_vehicle)
        if not vehicle:
            return
        veh_updates = {}
        if self.partner_id:
            veh_updates['customer_id'] = self.partner_id.id
        if self.sale_order_id:
            veh_updates['sale_order_id'] = self.sale_order_id.id
        if reserved_state:
            veh_updates['state_id'] = reserved_state.id
        if veh_updates:
            vehicle.sudo().with_context(
                skip_fleet_product_sync=True,
                allow_fleet_stage_transition=True,
            ).write(veh_updates)

    def _release_reserved_fleet_vehicle(self, vehicle=None):
        """Return reserved Showroom Stock Fleet Vehicle(s) back to In Showroom Stock and clear customer/order."""
        showroom_state = self.env.ref('automobile_sales.fleet_vehicle_state_showroom_stock', raise_if_not_found=False)
        reserved_state = self.env.ref('automobile_sales.fleet_vehicle_state_reserved', raise_if_not_found=False)
        for rec in self:
            target = (vehicle if vehicle is not None else rec.sudo().fleet_vehicle_id)
            if not target or not target.exists():
                continue
            target_sudo = target.sudo()
            if target_sudo.vehicle_role != 'showroom_stock':
                continue
            if reserved_state and target_sudo.state_id != reserved_state:
                continue
            if target_sudo.sale_order_id and rec.sudo().sale_order_id and target_sudo.sale_order_id != rec.sudo().sale_order_id:
                continue
            release_vals = {
                'customer_id': False,
                'sale_order_id': False,
            }
            if showroom_state:
                release_vals['state_id'] = showroom_state.id
            target_sudo.with_context(
                skip_fleet_product_sync=True,
                allow_fleet_stage_transition=True,
            ).write(release_vals)

    def write(self, vals):
        """Sync reserved Fleet Vehicle stage and customer when fleet_vehicle_id or partner_id changes."""
        old_vehicles = {rec.id: rec.sudo().fleet_vehicle_id for rec in self} if 'fleet_vehicle_id' in vals else {}
        res = super().write(vals)
        if 'fleet_vehicle_id' in vals:
            for rec in self:
                old_veh = old_vehicles.get(rec.id)
                new_veh = rec.sudo().fleet_vehicle_id
                if old_veh and old_veh != new_veh and rec.state != 'allotted':
                    rec._release_reserved_fleet_vehicle(old_veh)
                if new_veh and rec.state in ('pending', 'waiting_stock'):
                    rec._reserve_fleet_vehicle_for_allotment(new_veh)
        elif 'partner_id' in vals:
            for rec in self.filtered(lambda r: r.state in ('pending', 'waiting_stock') and r.fleet_vehicle_id):
                rec.sudo().fleet_vehicle_id.with_context(skip_fleet_product_sync=True).write({
                    'customer_id': rec.partner_id.id if rec.partner_id else False,
                })
        return res

    def _initialize_post_create_state(self):
        """Check showroom stock immediately after creation: notify Inventory Manager or trigger Out-of-Stock flow."""
        self.ensure_one()
        self.invalidate_recordset(['available_fleet_vehicle_ids', 'available_fleet_count', 'is_in_stock'])
        inv_managers = self._get_inventory_managers()
        primary_inv_mgr = inv_managers[:1]
        ref_label = self.sale_order_id.name if self.sale_order_id else self.name
        if self.is_in_stock:
            if self.state != 'pending':
                self.sudo().write({'state': 'pending'})
            self.sudo().activity_schedule(
                act_type_xmlid='mail.mail_activity_data_todo',
                date_deadline=fields.Date.context_today(self),
                summary=_('Allot Showroom Vehicle for %s (%s)', ref_label, self.partner_id.display_name),
                note=Markup(
                    '<p>%s</p>'
                    '<ul>'
                    '<li><strong>%s</strong> %s</li>'
                    '<li><strong>%s</strong> %s</li>'
                    '<li><strong>%s</strong> %s</li>'
                    '<li><strong>%s</strong> %s</li>'
                    '</ul>'
                ) % (
                    _('Vehicle Allotment ready. Please select and allot an available Showroom Stock vehicle.'),
                    _('Sales Order:'), self.sale_order_id.name if self.sale_order_id else '-',
                    _('Customer:'), self.partner_id.display_name or '-',
                    _('Model / Variant:'), self._get_vehicle_display_label(),
                    _('Available Showroom Units:'), self.available_fleet_count,
                ),
                user_id=primary_inv_mgr.id,
            )
            self.sudo().message_post(body=_(
                'Vehicle Allotment %s created for %s (%s). %s vehicle(s) available in Showroom Stock.',
                self.name,
                ref_label,
                self._get_vehicle_display_label(),
                self.available_fleet_count,
            ))
        else:
            self.sudo().write({'state': 'waiting_stock'})
            self.sudo()._notify_out_of_stock_customer()
            self.sudo().activity_schedule(
                act_type_xmlid='mail.mail_activity_data_todo',
                date_deadline=fields.Date.context_today(self),
                summary=_('Out of Stock: Create Purchase Order for %s (%s)', ref_label, self._get_vehicle_display_label()),
                note=Markup(
                    '<p>%s</p>'
                    '<p>%s <strong>%s</strong> (%s).</p>'
                ) % (
                    _('No vehicle is currently in In Showroom Stock for this allotment.'),
                    _('Please create a Purchase Order and receive the vehicle for'),
                    ref_label,
                    self._get_vehicle_display_label(),
                ),
                user_id=primary_inv_mgr.id,
            )

    def _notify_out_of_stock_customer(self, force_resend=False):
        """Send out-of-stock notification email to the customer and schedule a Call activity."""
        template = self.env.ref('automobile_sales.mail_template_vehicle_out_of_stock', raise_if_not_found=False)
        for rec in self:
            order = rec.sale_order_id
            partner = rec.partner_id
            email_sent_now = False
            if (force_resend or not rec.out_of_stock_notified) and template and partner and partner.email:
                rec.company_id._send_automobile_mail(
                    template,
                    rec.id,
                    recipient_partner=partner,
                    sender_user=self.env.user if not self.env.su else (order.user_id or self.env.user),
                    force_send=False,
                )
                rec.sudo().write({
                    'out_of_stock_notified': True,
                    'out_of_stock_notified_date': fields.Datetime.now(),
                })
                email_sent_now = True
                msg = _(
                    'Out-of-stock notification email sent to customer %s (%s) for %s. They will be informed once stock arrives.',
                    partner.display_name,
                    partner.email,
                    rec._get_vehicle_display_label(),
                )
                rec.sudo().message_post(body=msg)
                if order:
                    order.sudo().message_post(body=msg)
            elif (force_resend or not rec.out_of_stock_notified) and (not partner or not partner.email):
                rec.sudo().message_post(body=_(
                    'Customer %s has no email address configured; out-of-stock email could not be sent automatically.',
                    partner.display_name if partner else '-',
                ))

            if force_resend or not rec.call_activity_scheduled:
                assignee = rec._get_inventory_managers()[:1] or order.user_id or self.env.user
                contact_info = ' / '.join(
                    part for part in (partner.phone if partner else False, partner.email if partner else False) if part
                ) or '-'
                call_note = Markup(
                    '<p><strong>%s</strong></p>'
                    '<ul>'
                    '<li><strong>%s</strong> %s</li>'
                    '<li><strong>%s</strong> %s (%s)</li>'
                    '<li><strong>%s</strong> %s</li>'
                    '<li><strong>%s</strong> %s</li>'
                    '</ul>'
                ) % (
                    _('Vehicle Currently Out of Showroom Stock — Call Customer'),
                    _('Sales Order:'), order.name if order else '-',
                    _('Customer:'), partner.display_name if partner else '-', contact_info,
                    _('Requested Model / Variant:'), rec._get_vehicle_display_label(),
                    _('Action:'), _('Inform the customer that the vehicle is out of stock and we will update them once it arrives in stock.'),
                )
                rec.sudo().activity_schedule(
                    act_type_xmlid='mail.mail_activity_data_call',
                    date_deadline=fields.Date.context_today(rec),
                    summary=_('Call %s: Out of Stock for %s', partner.display_name if partner else '-', order.name if order else rec.name),
                    note=call_note,
                    user_id=assignee.id,
                )
                rec.sudo().write({'call_activity_scheduled': True})
                if not email_sent_now:
                    rec.sudo().message_post(body=_(
                        'Call activity scheduled for %s to contact customer %s regarding out-of-stock vehicle %s.',
                        assignee.name,
                        partner.display_name if partner else '-',
                        rec._get_vehicle_display_label(),
                    ))
        return True

    def action_notify_out_of_stock(self):
        """Manual action button to notify customer about out-of-stock status & schedule a Call activity."""
        self._check_inventory_manager_permission()
        for rec in self:
            if rec.state in ('allotted', 'cancelled'):
                raise UserError(_('Cannot send out-of-stock notice for an already allotted or cancelled allotment.'))
            rec.sudo().write({'state': 'waiting_stock'})
            rec._notify_out_of_stock_customer(force_resend=True)
        return True

    def action_refresh_stock(self):
        """Re-check showroom stock availability and move Waiting Stock records back to Pending if stock arrived."""
        for rec in self:
            if rec.state in ('allotted', 'cancelled'):
                continue
            rec.invalidate_recordset(['available_fleet_vehicle_ids', 'available_fleet_count', 'is_in_stock'])
            if rec.is_in_stock and rec.state == 'waiting_stock':
                rec.sudo().write({'state': 'pending'})
            elif not rec.is_in_stock and rec.state == 'pending':
                rec.sudo().write({'state': 'waiting_stock'})
        return True

    def action_create_purchase_order(self):
        """Inventory Manager creates a Purchase Order (RFQ) for an out-of-stock vehicle directly from Allotment."""
        self.ensure_one()
        self._check_inventory_manager_permission()
        if self.state in ('allotted', 'cancelled'):
            raise UserError(_('Cannot create a Purchase Order for an allotted or cancelled allotment.'))
        product = self.vehicle_product_id or (self.fleet_model_id._get_default_vehicle_product() if self.fleet_model_id else False)
        if not product:
            raise UserError(_('No Vehicle Variant product is configured on this allotment.'))
        vendor = self.vendor_id
        cost_price = 0.0
        if not vendor:
            vendor, cost_price = self._resolve_default_vendor_and_price(
                fleet_model=self.fleet_model_id,
                product=product,
                company=self.company_id,
            )
            if vendor:
                self.vendor_id = vendor.id
        else:
            if self.fleet_model_id and self.fleet_model_id.vendor_line_ids:
                vline = self.fleet_model_id.vendor_line_ids.filtered(lambda v: v.partner_id == vendor)[:1]
                if vline:
                    cost_price = vline.cost_price or 0.0
            if not cost_price and product.seller_ids:
                sinfo = product.seller_ids.filtered(lambda s: s.partner_id == vendor)[:1]
                if sinfo:
                    cost_price = sinfo.price or 0.0
        if not vendor:
            raise UserError(_(
                'Please select a Preferred Vendor on Allotment %s (or configure a Vendor on Vehicle Model %s) before creating a Purchase Order.',
                self.name,
                self.fleet_model_id.display_name or product.display_name,
            ))

        ref_label = self.sale_order_id.name if self.sale_order_id else self.name
        line_vals = {
            'product_id': product.id,
            'product_qty': 1.0,
            'name': _('%s (For %s / %s)', product.display_name, ref_label, self.name) if self.sale_order_id else _('%s (For %s)', product.display_name, self.name),
        }
        if cost_price > 0:
            line_vals['price_unit'] = cost_price

        po = self.env['purchase.order'].with_company(self.company_id).create({
            'partner_id': vendor.id,
            'origin': f'{self.sale_order_id.name} / {self.name}' if self.sale_order_id else self.name,
            'automobile_allotment_id': self.id,
            'automobile_sale_order_id': self.sale_order_id.id if self.sale_order_id else False,
            'automobile_source_pdi_id': self.source_pdi_id.id if self.source_pdi_id else False,
            'order_line': [Command.create(line_vals)],
        })
        self.message_post(body=_(
            'Purchase Order %s created for vendor %s (%s) by %s.',
            po.name,
            vendor.display_name,
            product.display_name,
            self.env.user.name,
        ))
        return {
            'name': _('Purchase Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'purchase.order',
            'res_id': po.id,
            'view_mode': 'form',
        }

    def action_allot_vehicle(self):
        """Allot the selected Showroom Stock fleet vehicle and create/sync Delivery, PDI, Insurance & RTO."""
        self._check_inventory_manager_permission()
        reserved_state = self.env.ref('automobile_sales.fleet_vehicle_state_reserved', raise_if_not_found=False)
        showroom_state = self.env.ref('automobile_sales.fleet_vehicle_state_showroom_stock', raise_if_not_found=False)
        for rec in self:
            if rec.state not in ('pending', 'waiting_stock'):
                raise UserError(_('Allotment %s is already %s.', rec.name, rec.state))
            order = rec.sale_order_id
            if order and order.state != 'sale':
                raise UserError(_('Sales Order %s must be confirmed before allotting a vehicle.', order.name))
            vehicle = rec.fleet_vehicle_id
            if not vehicle:
                raise UserError(_(
                    'Please select an available Fleet Vehicle from Showroom Stock on Allotment %s before allotting.',
                    rec.name,
                ))
            rec.invalidate_recordset(['available_fleet_vehicle_ids', 'available_fleet_count', 'is_in_stock'])
            is_already_reserved_here = bool(
                reserved_state
                and vehicle.state_id == reserved_state
                and rec.fleet_vehicle_id == vehicle
                and (not vehicle.sale_order_id or (order and vehicle.sale_order_id == order))
            )
            if vehicle.vehicle_role != 'showroom_stock' or (
                showroom_state
                and vehicle.state_id != showroom_state
                and not is_already_reserved_here
            ):
                raise UserError(_(
                    'Fleet Vehicle %s is not in "In Showroom Stock" stage and cannot be allotted.',
                    vehicle.display_name,
                ))
            if vehicle.sale_order_id and (not order or vehicle.sale_order_id != order):
                raise UserError(_(
                    'Fleet Vehicle %s is already allotted to Sales Order %s.',
                    vehicle.display_name,
                    vehicle.sale_order_id.name,
                ))
            if vehicle not in rec.available_fleet_vehicle_ids:
                raise UserError(_(
                    'Fleet Vehicle %s is not available in Showroom Stock for model/variant %s.',
                    vehicle.display_name,
                    rec._get_vehicle_display_label(),
                ))

            # 1. Reserve the Fleet Vehicle for this Sales Order & Customer
            veh_updates = {
                'customer_id': rec.partner_id.id,
            }
            if order:
                veh_updates['sale_order_id'] = order.id
            if reserved_state:
                veh_updates['state_id'] = reserved_state.id
            vehicle.sudo().with_context(
                skip_fleet_product_sync=True,
                allow_fleet_stage_transition=True,
            ).write(veh_updates)

            out_picking = self.env['stock.picking']
            if order:
                # 2. Link Fleet Vehicle on Sales Order
                order.sudo().write({
                    'fleet_vehicle_id': vehicle.id,
                    'allotment_id': rec.id,
                })

                # 3. Create or get Delivery Order (stock.picking) and reserve the exact allotted Chassis/Lot
                out_picking = order.sudo()._ensure_allotted_delivery_order(vehicle)

                # 4. Create or sync PDI, Insurance Policy, and RTO Registration with this exact Fleet Vehicle
                if rec.allotment_type == 'replacement' and rec.source_pdi_id:
                    order.sudo()._sync_replacement_vehicle_records(
                        vehicle=vehicle,
                        picking=out_picking,
                        source_pdi=rec.source_pdi_id,
                    )
                else:
                    order.sudo()._ensure_post_confirmation_records(picking=out_picking)

            # 5. Finalize Allotment record & close open To-Do activities
            rec.sudo().write({
                'state': 'allotted',
                'allotted_by_id': self.env.user.id,
                'allotted_date': fields.Datetime.now(),
                'picking_id': out_picking.id if out_picking else False,
                'pdi_id': order.pdi_id.id if order and order.pdi_id else False,
                'insurance_policy_id': order.insurance_policy_id.id if order and order.insurance_policy_id else False,
                'rto_id': order.rto_id.id if order and order.rto_id else False,
                'customisation_repair_id': order.customisation_repair_id.id if order and order.customisation_repair_id else False,
            })
            rec.sudo().activity_feedback(['mail.mail_activity_data_todo'])

            if order:
                custom_repair_note = (
                    _(', and Customisation Repair (%s)', order.customisation_repair_id.name)
                    if order.customisation_repair_id
                    else ''
                )
                summary_msg = _(
                    'Fleet Vehicle %s (Chassis/VIN: %s) allotted to Sales Order %s by %s. '
                    'Linked across Delivery (%s), PDI (%s), Insurance (%s), RTO (%s)%s.',
                    vehicle.display_name,
                    vehicle.vin_sn or '-',
                    order.name,
                    self.env.user.name,
                    out_picking.name if out_picking else '-',
                    order.pdi_id.name if order.pdi_id else '-',
                    order.insurance_policy_id.name if order.insurance_policy_id else '-',
                    order.rto_id.name if order.rto_id else '-',
                    custom_repair_note,
                )
                rec.sudo().message_post(body=summary_msg)
                order.sudo().message_post(body=summary_msg)
                rec._send_salesperson_vehicle_allotted_email()
            else:
                summary_msg = _(
                    'Fleet Vehicle %s (Chassis/VIN: %s) allotted to customer %s by %s.',
                    vehicle.display_name,
                    vehicle.vin_sn or '-',
                    rec.partner_id.display_name,
                    self.env.user.name,
                )
                rec.sudo().message_post(body=summary_msg)
        return True

    def _get_responsible_salesperson(self):
        """Return the Salesperson responsible for the linked Sales Order."""
        self.ensure_one()
        order = self.sudo().sale_order_id
        if not order:
            return self.env['res.users']
        return order.user_id or (order.job_card_id.user_id if order.job_card_id else self.env['res.users'])

    def _send_salesperson_vehicle_allotted_email(self):
        """Email the responsible Salesperson of the linked Sales Order when a vehicle is allotted."""
        template = self.env.ref('automobile_sales.mail_template_vehicle_allotted_salesperson', raise_if_not_found=False)
        for rec in self:
            order = rec.sudo().sale_order_id
            if not order:
                continue
            salesperson = rec._get_responsible_salesperson()
            if not template or not salesperson:
                continue
            recipient_partner = salesperson.partner_id
            target_email = salesperson.email or recipient_partner.email
            if not target_email:
                continue
            rec.company_id._send_automobile_mail(
                template,
                rec.id,
                recipient_partner=recipient_partner if recipient_partner.email else None,
                email_to=None if recipient_partner.email else target_email,
                sender_user=self.env.user,
                force_send=False,
            )
            msg = _(
                'Vehicle Allotted notification email sent to responsible Salesperson %s.',
                salesperson.name,
            )
            rec.sudo().message_post(body=msg)
            order.message_post(body=msg)

    def _get_connected_record_labels(self):
        """Return human-readable labels for any records connected to this Vehicle Allotment."""
        self.ensure_one()
        rec_sudo = self.sudo()
        links = []
        direct_checks = [
            ('sale_order_id', _('Sales Order')),
            ('source_pdi_id', _('Source Failed PDI')),
            ('picking_id', _('Delivery Order')),
            ('pdi_id', _('PDI Checklist')),
            ('insurance_policy_id', _('Insurance Policy')),
            ('rto_id', _('RTO Registration')),
            ('customisation_repair_id', _('Customisation Repair')),
        ]
        if rec_sudo.state == 'allotted' and rec_sudo.fleet_vehicle_id:
            links.append(f"{_('Fleet Vehicle')} ({rec_sudo.fleet_vehicle_id.display_name})")
        for field_name, label in direct_checks:
            linked = rec_sudo[field_name]
            if linked:
                entry = f'{label} ({linked.display_name})'
                if entry not in links:
                    links.append(entry)
        if rec_sudo.purchase_order_ids:
            names = ', '.join(rec_sudo.purchase_order_ids.mapped('display_name'))
            entry = f"{_('Purchase Order')} ({names})"
            if entry not in links:
                links.append(entry)

        reverse_checks = [
            ('sale.order', 'allotment_id', _('Sales Order')),
            ('purchase.order', 'automobile_allotment_id', _('Purchase Order')),
            ('repair.order', 'automobile_allotment_id', _('Repair Order')),
        ]
        for model_name, field_name, label in reverse_checks:
            if model_name not in self.env:
                continue
            recs = self.env[model_name].sudo().search([(field_name, '=', self.id)], limit=5)
            if recs:
                names = ', '.join(recs.mapped('display_name'))
                entry = f'{label} ({names})'
                if entry not in links:
                    links.append(entry)
        return links

    @api.ondelete(at_uninstall=False)
    def _check_unlink_connected_records(self):
        """Prevent deleting a Vehicle Allotment if it is allotted or connected to any record."""
        if self.env.context.get('install_mode'):
            return
        for rec in self:
            connected = rec._get_connected_record_labels()
            if connected:
                raise UserError(_(
                    'Cannot delete Vehicle Allotment %s because it is connected to the following record(s): %s.',
                    rec.name,
                    ', '.join(connected),
                ))
            if rec.state == 'allotted':
                raise UserError(_(
                    'Cannot delete Vehicle Allotment %s because a vehicle has already been allotted.',
                    rec.name,
                ))

    def unlink(self):
        """Release any reserved Fleet Vehicle back to In Showroom Stock when an allotment is deleted."""
        reserved_pairs = [
            (rec.sudo().fleet_vehicle_id, rec.sudo().sale_order_id)
            for rec in self
            if rec.sudo().fleet_vehicle_id
        ]
        res = super().unlink()
        showroom_state = self.env.ref('automobile_sales.fleet_vehicle_state_showroom_stock', raise_if_not_found=False)
        reserved_state = self.env.ref('automobile_sales.fleet_vehicle_state_reserved', raise_if_not_found=False)
        for vehicle, order in reserved_pairs:
            if not vehicle.exists() or vehicle.vehicle_role != 'showroom_stock':
                continue
            if reserved_state and vehicle.state_id != reserved_state:
                continue
            if vehicle.sale_order_id and order and vehicle.sale_order_id != order:
                continue
            release_vals = {'customer_id': False, 'sale_order_id': False}
            if showroom_state:
                release_vals['state_id'] = showroom_state.id
            vehicle.with_context(
                skip_fleet_product_sync=True,
                allow_fleet_stage_transition=True,
            ).write(release_vals)
        return res

    def action_cancel(self):
        """Cancel an unallotted vehicle allotment and release any reserved vehicle back to Showroom Stock."""
        self._check_inventory_manager_permission()
        for rec in self:
            if rec.state == 'allotted':
                raise UserError(_('Cannot cancel Allotment %s after a vehicle has already been allotted.', rec.name))
            rec._release_reserved_fleet_vehicle()
            rec.sudo().write({'state': 'cancelled', 'fleet_vehicle_id': False})
            rec.sudo().activity_feedback(['mail.mail_activity_data_todo'])
        return True

    @api.model
    def _notify_waiting_allotments_on_stock_arrival(self, fleet_vehicles, purchase_order=False):
        """When new Showroom Stock vehicles arrive via receipt, notify waiting allotments."""
        if not fleet_vehicles:
            return
        Allotment = self.sudo()
        matched = Allotment
        if purchase_order and purchase_order.automobile_allotment_id:
            if purchase_order.automobile_allotment_id.state in ('waiting_stock', 'pending'):
                matched |= purchase_order.automobile_allotment_id
        for veh in fleet_vehicles:
            domain = [
                ('state', '=', 'waiting_stock'),
                ('company_id', 'in', [veh.company_id.id if veh.company_id else self.env.company.id, False]),
            ]
            if veh.product_id and veh.model_id:
                domain.extend(['|', ('vehicle_product_id', '=', veh.product_id.id), ('fleet_model_id', '=', veh.model_id.id)])
            elif veh.product_id:
                domain.append(('vehicle_product_id', '=', veh.product_id.id))
            elif veh.model_id:
                domain.append(('fleet_model_id', '=', veh.model_id.id))
            else:
                continue
            matched |= Allotment.search(domain)

        if not matched:
            return
        inv_mgr = self._get_inventory_managers()[:1]
        vin_list = ', '.join(v.vin_sn or v.display_name for v in fleet_vehicles)
        for allotment in matched:
            allotment.invalidate_recordset(['available_fleet_vehicle_ids', 'available_fleet_count', 'is_in_stock'])
            if allotment.is_in_stock:
                if allotment.state == 'waiting_stock':
                    allotment.write({'state': 'pending'})
                ref_label = allotment.sale_order_id.name if allotment.sale_order_id else allotment.name
                allotment.activity_schedule(
                    act_type_xmlid='mail.mail_activity_data_todo',
                    date_deadline=fields.Date.context_today(allotment),
                    summary=_('Stock Arrived — Allot Vehicle for %s', ref_label),
                    note=_(
                        'Showroom stock received (%s). Please allot a vehicle for %s (%s) and inform customer %s.',
                        vin_list,
                        ref_label,
                        allotment._get_vehicle_display_label(),
                        allotment.partner_id.display_name or '-',
                    ),
                    user_id=inv_mgr.id,
                )
                allotment.message_post(body=_(
                    'New Showroom Stock arrived (%s). Allotment moved to Pending Allotment — ready to allot.',
                    vin_list,
                ))

    # --- Smart Button Window Actions ---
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
            'name': _('Allotted Fleet Vehicle'),
            'type': 'ir.actions.act_window',
            'res_model': 'fleet.vehicle',
            'res_id': self.fleet_vehicle_id.id,
            'view_mode': 'form',
        }

    def action_view_pdi(self):
        self.ensure_one()
        return {
            'name': _('PDI Checklist'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.pdi',
            'res_id': self.pdi_id.id,
            'view_mode': 'form',
        }

    def action_view_insurance_policy(self):
        self.ensure_one()
        return {
            'name': _('Insurance Policy'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.insurance.policy',
            'res_id': self.insurance_policy_id.id,
            'view_mode': 'form',
        }

    def action_view_rto(self):
        self.ensure_one()
        return {
            'name': _('RTO Registration'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.rto.registration',
            'res_id': self.rto_id.id,
            'view_mode': 'form',
        }

    def action_view_picking(self):
        self.ensure_one()
        return {
            'name': _('Delivery Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'stock.picking',
            'res_id': self.picking_id.id,
            'view_mode': 'form',
        }

    def action_view_customisation_repair(self):
        self.ensure_one()
        if not self.customisation_repair_id:
            return False
        return {
            'name': _('Customisation Repair Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'repair.order',
            'res_id': self.customisation_repair_id.id,
            'view_mode': 'form',
        }

    def action_view_purchase_orders(self):
        self.ensure_one()
        if len(self.purchase_order_ids) == 1:
            return {
                'name': _('Purchase Order'),
                'type': 'ir.actions.act_window',
                'res_model': 'purchase.order',
                'res_id': self.purchase_order_ids.id,
                'view_mode': 'form',
            }
        return {
            'name': _('Purchase Orders'),
            'type': 'ir.actions.act_window',
            'res_model': 'purchase.order',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.purchase_order_ids.ids)],
        }
