# -*- coding: utf-8 -*-

from lxml import etree

from odoo import Command, api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError


class AutomobileSafetyFeature(models.Model):
    """Vehicle Feature model."""

    _name = 'automobile.safety.feature'
    _description = 'Vehicle Feature'
    _order = 'name'

    name = fields.Char(string='Feature', required=True, translate=True)
    color = fields.Integer(string='Color')
    vehicle_type_ids = fields.Many2many(
        'fleet.vehicle.type',
        'automobile_feature_vehicle_type_rel',
        'feature_id',
        'vehicle_type_id',
        string='Supported Vehicle Types',
        help='Restricts this feature so it can only be selected on models and vehicles of these Vehicle Types.',
    )

    _name_unique = models.Constraint(
        'unique(name)',
        'Feature name must be unique.',
    )


class AutomobileAirbagType(models.Model):
    """Vehicle Airbag Type model."""

    _name = 'automobile.airbag.type'
    _description = 'Vehicle Airbag Type'
    _order = 'sequence, name'

    name = fields.Char(string='Airbag Type', required=True, translate=True)
    code = fields.Char(string='Code')
    sequence = fields.Integer(default=10)
    color = fields.Integer(string='Color')
    active = fields.Boolean(default=True)

    # _name_unique = models.Constraint(
    #     'unique(name)',
    #     'Airbag Type name must be unique.',
    # )

    def _load_records_create(self, vals_list):
        """Reuse existing airbag type records if a matching name already exists in DB."""
        res_ids = []
        AirbagType = self.sudo().with_context(active_test=False)
        for vals in vals_list:
            name = vals.get('name')
            existing = AirbagType
            if name:
                existing = AirbagType.search([('name', '=', name)], limit=1)
                if not existing and self.env.lang != 'en_US':
                    existing = AirbagType.with_context(lang='en_US').search([('name', '=', name)], limit=1)
            if existing:
                existing.write(vals)
                res_ids.append(existing.id)
            else:
                created = super(AutomobileAirbagType, self)._load_records_create([vals])
                res_ids.append(created.id)
        return self.browse(res_ids)


class FleetVehicle(models.Model):
    """Automobile dealership extensions for fleet.vehicle."""

    _inherit = 'fleet.vehicle'

    parent_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Parent Model',
        domain="[('parent_model', '=', False)]",
        tracking=True,
        help='Select the Parent Vehicle Model first to filter available Child Models (trims/variants) for this vehicle.',
    )
    model_id = fields.Many2one(
        domain="[('parent_model', '!=', False), ('parent_model', '=', parent_model_id)]",
    )
    manager_id = fields.Many2one(
        'res.users',
        string='Fleet Manager',
        domain=lambda self: self._get_inventory_manager_domain(),
        default=lambda self: self._default_inventory_manager(),
        tracking=True,
        help='Inventory Manager responsible for this vehicle.',
    )
    customer_id = fields.Many2one(
        'res.partner',
        string='Customer',
        tracking=True,
        check_company=True,
        help='Customer associated with this vehicle.',
    )
    vendor_id = fields.Many2one(
        'res.partner',
        string='Vendor',
        domain="[('id', 'in', allowed_vendor_ids)]",
        copy=False,
        tracking=True,
        check_company=True,
        help='Vendor from the linked Purchase Order, or selectable from the Child Model vendors when no Purchase Order is connected.',
    )
    purchase_order_id = fields.Many2one(
        'purchase.order',
        string='Purchase Order',
        copy=False,
        readonly=True,
        tracking=True,
        help='Purchase Order from which this vehicle was received into stock.',
    )
    has_purchase_order = fields.Boolean(
        string='Has Linked Purchase Order',
        compute='_compute_purchase_order_and_vendors',
        compute_sudo=True,
    )
    allowed_vendor_ids = fields.Many2many(
        'res.partner',
        string='Child Model Vendors',
        compute='_compute_purchase_order_and_vendors',
        compute_sudo=True,
    )
    vehicle_role = fields.Selection(
        selection=[
            ('showroom_stock', 'Showroom Stock (Physical VIN)'),
            ('demo_test_drive', 'Demo / Test Drive Vehicle'),
            ('customer_sold', 'Customer / Delivered'),
            ('trade_in', 'Trade-In Vehicle'),
            ('internal_fleet', 'Internal Fleet'),
            ('vendor_returned', 'Returned to Vendor'),
        ],
        string='Dealership Role',
        default='showroom_stock',
        required=True,
        tracking=True,
        group_expand='_expand_vehicle_roles',
        help='Controls where this vehicle can be used: Showroom Stock for customer allocation/delivery, Demo for test drives, Customer/Delivered for sold units, Trade-In for evaluated used vehicles, Internal Fleet, or Returned to Vendor for units sent back to supplier.',
    )
    test_drive_extra_charge_per_km = fields.Monetary(
        string='Extra Charge per KM',
        currency_field='currency_id',
        tracking=True,
        help='Extra charge per kilometer when the test drive KM limit is exceeded.',
    )
    available_state_ids = fields.Many2many(
        'fleet.vehicle.state',
        string='Available Stages',
        compute='_compute_available_state_ids',
    )
    color = fields.Char(
        compute='_compute_model_extra_specs',
        store=True,
        readonly=False,
    )
    trailer_hook = fields.Boolean(
        compute='_compute_model_extra_specs',
        store=True,
        readonly=False,
    )
    frame_type = fields.Selection(
        compute='_compute_model_extra_specs',
        store=True,
        readonly=False,
    )
    frame_size = fields.Float(
        compute='_compute_model_extra_specs',
        store=True,
        readonly=False,
    )
    power_unit = fields.Selection(
        compute='_compute_model_extra_specs',
        store=True,
        readonly=False,
    )
    drive_type = fields.Selection(
        related='model_id.drive_type',
        string='Drive Type',
        readonly=True,
    )
    fuel_capacity = fields.Float(
        string='Fuel Capacity (L)',
        related='model_id.fuel_capacity',
        store=True,
        readonly=True,
    )
    battery_capacity = fields.Float(
        string='Battery Capacity (kWh)',
        related='model_id.battery_capacity',
        store=True,
        readonly=True,
    )
    airbag_count = fields.Integer(
        string='Airbag Count',
        compute='_compute_airbag_count',
        store=True,
        readonly=True,
    )
    vehicle_type_model_id = fields.Many2one(
        'fleet.vehicle.type',
        related='model_id.vehicle_type_model_id',
        string='Vehicle Type',
        store=True,
        readonly=True,
    )
    supports_airbags = fields.Boolean(
        string='Supports Airbags',
        compute='_compute_supports_airbags',
    )
    has_airbags = fields.Boolean(
        string='Enable Airbags',
        default=False,
        tracking=True,
        help='Enable to specify the airbag types equipped on this physical vehicle (available only when the Vehicle Type supports airbags).',
    )
    airbag_type_ids = fields.Many2many(
        'automobile.airbag.type',
        'fleet_vehicle_airbag_type_rel',
        'vehicle_id',
        'airbag_type_id',
        string='Airbag Types',
        tracking=True,
    )
    safety_feature_ids = fields.Many2many(
        'automobile.safety.feature',
        'fleet_vehicle_feature_rel',
        'vehicle_id',
        'feature_id',
        string='Features',
        domain="[('vehicle_type_ids', 'in', [vehicle_type_model_id])]",
    )
    product_id = fields.Many2one(
        'product.product',
        string='Vehicle Product',
        domain="[('is_vehicle', '=', True), ('fleet_model_id', '=?', model_id)]",
        copy=False,
        tracking=True,
        index=True,
        help='Sellable inventory product variant represented by this physical vehicle unit.',
    )
    engine_number = fields.Char(
        string='Engine Number',
        copy=False,
        tracking=True,
        index=True,
        help='Unique Engine Number for this vehicle.',
    )
    lot_id = fields.Many2one(
        'stock.lot',
        string='Serial / Lot (Chassis)',
        copy=False,
        tracking=True,
        index=True,
        check_company=True,
        help='Inventory serial lot record linked to this physical vehicle.',
    )
    sale_order_id = fields.Many2one(
        'sale.order',
        string='Assigned Sales Order',
        copy=False,
        tracking=True,
        check_company=True,
        help='Sales Order to which this physical VIN is currently allocated or delivered.',
    )
    return_picking_id = fields.Many2one(
        'stock.picking',
        string='Vendor Return Transfer',
        copy=False,
        readonly=True,
        tracking=True,
        check_company=True,
        help='Completed supplier return transfer through which this vehicle was returned to the vendor.',
    )
    trade_in_id = fields.Many2one(
        'automobile.trade.in',
        string='Trade-In Evaluation',
        copy=False,
        tracking=True,
        help='Trade-In inspection record from which this used vehicle was acquired into dealership fleet.',
    )
    insurance_policy_id = fields.Many2one(
        'automobile.insurance.policy',
        string='Insurance Policy',
        copy=False,
        tracking=True,
        help='Active issued Insurance Policy linked to this vehicle.',
    )
    insurance_policy_state = fields.Selection(
        related='insurance_policy_id.state',
        string='Insurance Status',
        store=True,
        readonly=True,
    )
    insurance_company_id = fields.Many2one(
        'res.partner',
        related='insurance_policy_id.insurance_company_id',
        string='Insurance Company',
        store=True,
        readonly=True,
    )
    insurance_agent_id = fields.Many2one(
        'res.partner',
        related='insurance_policy_id.agent_id',
        string='Insurance Agent',
        store=True,
        readonly=True,
    )
    insurance_line_id = fields.Many2one(
        'automobile.vehicle.insurance.line',
        related='insurance_policy_id.insurance_line_id',
        string='Insurance Plan',
        store=True,
        readonly=True,
    )
    insurance_coverage_type_id = fields.Many2one(
        'automobile.insurance.coverage.type',
        related='insurance_policy_id.coverage_type_id',
        string='Coverage Type',
        store=True,
        readonly=True,
    )
    insurance_duration_years = fields.Selection(
        related='insurance_policy_id.duration_years',
        string='Insurance Duration (Years)',
        store=True,
        readonly=True,
    )
    insurance_policy_number = fields.Char(
        related='insurance_policy_id.policy_number',
        string='Policy Number',
        store=True,
        readonly=True,
    )
    insurance_start_date = fields.Date(
        related='insurance_policy_id.start_date',
        string='Insurance Start Date',
        store=True,
        readonly=True,
    )
    insurance_expiry_date = fields.Date(
        related='insurance_policy_id.expiry_date',
        string='Insurance Expiry Date',
        store=True,
        readonly=True,
    )
    insurance_customer_amount = fields.Monetary(
        related='insurance_policy_id.customer_amount',
        string='Insurance Premium',
        currency_field='currency_id',
        store=True,
        readonly=True,
    )
    insurance_attachment_ids = fields.Many2many(
        'ir.attachment',
        related='insurance_policy_id.policy_attachment_ids',
        string='Policy Documents',
        readonly=True,
    )
    issued_insurance_policy_ids = fields.One2many(
        'automobile.insurance.policy',
        'fleet_vehicle_id',
        string='Issued Insurance Policies',
        domain=[('state', '=', 'issued')],
        readonly=True,
        help='All issued insurance policies recorded for this vehicle.',
    )
    issued_insurance_count = fields.Integer(
        string='Insurance Policies',
        compute='_compute_issued_insurance_count',
        compute_sudo=True,
    )
    rto_id = fields.Many2one(
        'automobile.rto.registration',
        string='RTO Registration',
        copy=False,
        tracking=True,
        help='Active RTO Registration linked to this vehicle.',
    )
    rto_state = fields.Selection(
        related='rto_id.state',
        string='RTO Status',
        store=True,
        readonly=True,
    )
    rto_office = fields.Char(
        related='rto_id.rto_office',
        string='RTO Office',
        store=True,
        readonly=True,
    )
    rto_application_no = fields.Char(
        related='rto_id.application_no',
        string='RTO Application Number',
        store=True,
        readonly=True,
    )
    rto_perm_reg_no = fields.Char(
        related='rto_id.perm_reg_no',
        string='Permanent Registration No.',
        store=True,
        readonly=True,
    )
    rto_registration_date = fields.Date(
        related='rto_id.registration_date',
        string='Registration Date',
        store=True,
        readonly=True,
    )
    rto_user_id = fields.Many2one(
        'res.users',
        related='rto_id.rto_user_id',
        string='RTO Officer',
        store=True,
        readonly=True,
    )
    rto_rc_state = fields.Selection(
        related='rto_id.rc_state',
        string='RC Book Status',
        store=True,
        readonly=True,
    )
    rto_rc_number = fields.Char(
        related='rto_id.rc_number',
        string='RC Number',
        store=True,
        readonly=True,
    )
    rto_license_plate_id = fields.Many2one(
        'automobile.license.plate',
        related='rto_id.license_plate_id',
        string='License Plate (HSRP)',
        store=True,
        readonly=True,
    )
    is_in_showroom_stock = fields.Boolean(
        string='Is In Showroom Stock',
        compute='_compute_demo_transition_flags',
        compute_sudo=True,
    )
    is_demo_test_drive = fields.Boolean(
        string='Is Demo Test Drive',
        compute='_compute_demo_transition_flags',
        compute_sudo=True,
    )
    has_test_drive_usage = fields.Boolean(
        string='Used in Test Drive',
        compute='_compute_demo_transition_flags',
        compute_sudo=True,
        help='True if this vehicle has any Test Drive record or recorded odometer reading.',
    )
    can_move_back_to_showroom = fields.Boolean(
        string='Can Move Back to Showroom Stock',
        compute='_compute_demo_transition_flags',
        compute_sudo=True,
    )
    is_fleet_editable = fields.Boolean(
        string='Editable in Current Stage',
        compute='_compute_is_fleet_editable',
    )

    @api.model
    @api.model
    def _get_inventory_manager_domain(self):
        """Restrict Fleet Manager selection to active internal users in the Inventory Manager group."""
        group = self.env.ref('automobile_sales.group_automobile_inventory_manager', raise_if_not_found=False)
        if group:
            return [('share', '=', False), ('all_group_ids', 'in', [group.id])]
        return [('share', '=', False)]

    @api.model
    def _default_inventory_manager(self):
        """Default Fleet Manager to the current Inventory Manager or first active Inventory Manager."""
        group = self.env.ref('automobile_sales.group_automobile_inventory_manager', raise_if_not_found=False)
        if not group:
            return False
        if (
            not self.env.su
            and not self.env.user.share
            and self.env.user.has_group('automobile_sales.group_automobile_inventory_manager')
        ):
            return self.env.user
        users = self.env['res.users'].sudo().search([
            ('active', '=', True),
            ('share', '=', False),
            ('all_group_ids', 'in', [group.id]),
        ], order='id asc')
        dedicated = users.filtered(
            lambda u: not u._is_system() and not u.has_group('automobile_sales.group_automobile_admin')
        )
        return (dedicated or users)[:1] or False

    @api.constrains('manager_id')
    def _check_manager_is_inventory_manager(self):
        """Ensure Fleet Manager belongs to the Inventory Manager group."""
        if self.env.context.get('install_mode'):
            return
        group = self.env.ref('automobile_sales.group_automobile_inventory_manager', raise_if_not_found=False)
        if not group:
            return
        for rec in self.filtered('manager_id'):
            if not rec.manager_id.sudo().has_group('automobile_sales.group_automobile_inventory_manager'):
                raise ValidationError(_(
                    'Fleet Manager %s must belong to the Inventory Manager group.',
                    rec.manager_id.display_name,
                ))

    def _expand_vehicle_roles(self, values, domain):
        """Display dealership role stages in order in Kanban view (excluding Internal Fleet)."""
        return [key for key, _label in self._fields['vehicle_role'].selection if key != 'internal_fleet']

    @api.model
    def _get_role_state_xmlids(self, role):
        """Return (default_state_xmlid, allowed_state_xmlids) for a Dealership Role."""
        mapping = {
            'showroom_stock': (
                'automobile_sales.fleet_vehicle_state_showroom_stock',
                (
                    'automobile_sales.fleet_vehicle_state_showroom_stock',
                    'automobile_sales.fleet_vehicle_state_reserved',
                    'fleet.fleet_vehicle_state_registered',
                    'automobile_sales.fleet_vehicle_state_delivered',
                ),
            ),
            'demo_test_drive': (
                'automobile_sales.fleet_vehicle_state_demo',
                (
                    'automobile_sales.fleet_vehicle_state_demo',
                    'fleet.fleet_vehicle_state_registered',
                    'fleet.fleet_vehicle_state_downgraded',
                ),
            ),
            'customer_sold': (
                'automobile_sales.fleet_vehicle_state_delivered',
                (
                    'fleet.fleet_vehicle_state_registered',
                    'automobile_sales.fleet_vehicle_state_delivered',
                ),
            ),
            'trade_in': (
                'automobile_sales.fleet_vehicle_state_trade_in',
                (
                    'automobile_sales.fleet_vehicle_state_trade_in',
                    'automobile_sales.fleet_vehicle_state_showroom_stock',
                    'automobile_sales.fleet_vehicle_state_delivered',
                ),
            ),
            'internal_fleet': (
                'fleet.fleet_vehicle_state_registered',
                (
                    'fleet.fleet_vehicle_state_new_request',
                    'fleet.fleet_vehicle_state_to_order',
                    'fleet.fleet_vehicle_state_registered',
                    'fleet.fleet_vehicle_state_downgraded',
                ),
            ),
            'vendor_returned': (
                'automobile_sales.fleet_vehicle_state_returned',
                (
                    'automobile_sales.fleet_vehicle_state_returned',
                ),
            ),
        }
        return mapping.get(role, mapping['showroom_stock'])

    @api.model
    def _get_default_state_for_role(self, role):
        default_xmlid, _allowed = self._get_role_state_xmlids(role)
        return self.env.ref(default_xmlid, raise_if_not_found=False)

    @api.model
    def _get_role_for_state(self, state_id):
        if not state_id:
            return False
        state_to_role = {
            'automobile_sales.fleet_vehicle_state_showroom_stock': 'showroom_stock',
            'automobile_sales.fleet_vehicle_state_reserved': 'showroom_stock',
            'automobile_sales.fleet_vehicle_state_demo': 'demo_test_drive',
            'automobile_sales.fleet_vehicle_state_delivered': 'customer_sold',
            'automobile_sales.fleet_vehicle_state_trade_in': 'trade_in',
            'automobile_sales.fleet_vehicle_state_returned': 'vendor_returned',
        }
        for xmlid, role in state_to_role.items():
            rec = self.env.ref(xmlid, raise_if_not_found=False)
            if rec and rec.id == state_id:
                return role
        return False

    @api.depends('vehicle_role')
    def _compute_available_state_ids(self):
        for vehicle in self:
            _default_xmlid, allowed_xmlids = self._get_role_state_xmlids(vehicle.vehicle_role)
            state_ids = []
            for xmlid in allowed_xmlids:
                state = self.env.ref(xmlid, raise_if_not_found=False)
                if state:
                    state_ids.append(state.id)
            if vehicle.state_id and vehicle.state_id.id not in state_ids:
                state_ids.append(vehicle.state_id.id)
            vehicle.available_state_ids = [Command.set(state_ids)]

    def init(self):
        """Migrate removed catalog_spec role and align existing vehicle stages with Dealership Role."""
        super().init()
        self.env.cr.execute(
            "UPDATE fleet_vehicle SET vehicle_role = 'showroom_stock' WHERE vehicle_role = 'catalog_spec'"
        )

    @api.onchange('vehicle_role')
    def _onchange_vehicle_role(self):
        """Sync stage (state_id) automatically when Dealership Role changes."""
        for vehicle in self:
            default_state = self._get_default_state_for_role(vehicle.vehicle_role)
            if default_state:
                vehicle.state_id = default_state
            if vehicle.vehicle_role != 'demo_test_drive':
                vehicle.test_drive_extra_charge_per_km = 0.0

    @api.onchange('parent_model_id')
    def _onchange_parent_model_id(self):
        """Update dependent fields when parent model changes."""
        for vehicle in self:
            if vehicle.model_id and vehicle.model_id.parent_model != vehicle.parent_model_id:
                vehicle.model_id = False
                vehicle.product_id = False

    @api.model
    def _compatible_model_feature_ids(self, model):
        """Internal helper to compatible model feature."""
        if not model or not model.safety_feature_ids:
            return []
        vtype = model.vehicle_type_model_id
        features = (
            model.safety_feature_ids.filtered(lambda f: vtype in f.vehicle_type_ids)
            if vtype
            else model.safety_feature_ids
        )
        return features.ids

    @api.depends(
        'purchase_order_id',
        'lot_id',
        'model_id',
        'model_id.seller_ids.partner_id',
        'model_id.vendors',
        'product_id',
        'product_id.seller_ids.partner_id',
        'vendor_id',
    )
    def _compute_purchase_order_and_vendors(self):
        """Determine whether a Purchase Order is linked and compute selectable vendors from the Child Model."""
        MoveLine = self.env['stock.move.line'].sudo()
        Partner = self.env['res.partner'].sudo()
        for vehicle in self:
            po = vehicle.sudo().purchase_order_id
            if not po and vehicle.lot_id:
                in_ml = MoveLine.search([
                    ('lot_id', '=', vehicle.lot_id.id),
                    ('picking_id.picking_type_code', '=', 'incoming'),
                    ('picking_id.purchase_id', '!=', False),
                    ('state', '=', 'done'),
                ], order='id desc', limit=1)
                if in_ml:
                    po = in_ml.picking_id.purchase_id
            vehicle.has_purchase_order = bool(po)
            model = vehicle.sudo().model_id
            allowed = Partner
            if model:
                allowed |= model.seller_ids.mapped('partner_id') | model.vendors
            if vehicle.sudo().product_id:
                allowed |= vehicle.sudo().product_id.seller_ids.mapped('partner_id')
            if po and po.partner_id:
                allowed |= po.partner_id
            if po and vehicle.sudo().vendor_id:
                allowed |= vehicle.sudo().vendor_id
            vehicle.allowed_vendor_ids = allowed

    @api.constrains('vendor_id', 'model_id', 'purchase_order_id')
    def _check_vendor_from_child_model(self):
        """When no Purchase Order is connected, ensure selected Vendor is configured on the Child Model."""
        if self.env.context.get('install_mode'):
            return
        for vehicle in self.filtered(lambda v: v.vendor_id and v.model_id and not v.has_purchase_order):
            allowed = vehicle.sudo().allowed_vendor_ids
            if allowed and vehicle.vendor_id not in allowed:
                raise ValidationError(_(
                    'Vendor %s is not configured on Child Vehicle Model %s. Please select one of the Child Model vendors (%s).',
                    vehicle.vendor_id.display_name,
                    vehicle.model_id.display_name,
                    ', '.join(allowed.mapped('display_name')),
                ))

    @api.onchange('model_id')
    def _onchange_child_model_id(self):
        """Update dependent fields when child model changes."""
        for vehicle in self:
            if vehicle.model_id:
                if vehicle.model_id.parent_model and vehicle.parent_model_id != vehicle.model_id.parent_model:
                    vehicle.parent_model_id = vehicle.model_id.parent_model
                if vehicle.model_id.product_id:
                    vehicle.product_id = vehicle.model_id.product_id
                vehicle.has_airbags = bool(vehicle.model_id.supports_airbags and vehicle.model_id.has_airbags)
                vehicle.airbag_type_ids = (
                    [Command.set(vehicle.model_id.airbag_type_ids.ids)]
                    if (vehicle.has_airbags and vehicle.model_id.airbag_type_ids)
                    else [Command.clear()]
                )
                vehicle.safety_feature_ids = [Command.set(self._compatible_model_feature_ids(vehicle.model_id))]
                if not vehicle.has_purchase_order:
                    child_vendors = vehicle.model_id.seller_ids.mapped('partner_id') | vehicle.model_id.vendors
                    if vehicle.product_id:
                        child_vendors |= vehicle.product_id.seller_ids.mapped('partner_id')
                    if vehicle.vendor_id and vehicle.vendor_id not in child_vendors:
                        vehicle.vendor_id = False
            else:
                vehicle.has_airbags = False
                vehicle.airbag_type_ids = [Command.clear()]
                vehicle.safety_feature_ids = [Command.clear()]
                if not vehicle.has_purchase_order:
                    vehicle.vendor_id = False

    @api.depends('model_id', 'category_id', 'category_id.seats')
    def _compute_seats(self):
        """Compute seats."""
        super()._compute_seats()
        for vehicle in self:
            if vehicle.category_id and vehicle.category_id.seats:
                vehicle.seats = vehicle.category_id.seats

    @api.depends('model_id', 'category_id', 'category_id.doors')
    def _compute_doors(self):
        """Compute doors."""
        super()._compute_doors()
        for vehicle in self:
            if vehicle.category_id and vehicle.category_id.doors:
                vehicle.doors = vehicle.category_id.doors

    @api.depends('model_id', 'model_id.has_airbags', 'model_id.vehicle_type_model_id.has_airbags')
    def _compute_supports_airbags(self):
        """Compute supports airbags."""
        for vehicle in self:
            vtype = vehicle.model_id.vehicle_type_model_id
            vehicle.supports_airbags = bool(vtype.has_airbags if vtype else vehicle.model_id.has_airbags)

    @api.depends('airbag_type_ids', 'has_airbags', 'model_id.has_airbags', 'model_id.vehicle_type_model_id.has_airbags')
    def _compute_airbag_count(self):
        """Compute airbag count."""
        for vehicle in self:
            vtype = vehicle.model_id.vehicle_type_model_id
            supports = bool(vtype.has_airbags if vtype else vehicle.model_id.has_airbags)
            vehicle.airbag_count = len(vehicle.airbag_type_ids) if (supports and vehicle.has_airbags) else 0

    @api.onchange('has_airbags', 'model_id')
    def _onchange_airbag_options(self):
        """Update dependent fields when airbag options changes."""
        for vehicle in self:
            if not vehicle.supports_airbags:
                vehicle.has_airbags = False
                vehicle.airbag_type_ids = [Command.clear()]
            elif not vehicle.has_airbags:
                vehicle.airbag_type_ids = [Command.clear()]
            vtype = vehicle.model_id.vehicle_type_model_id
            if vtype and vehicle.safety_feature_ids:
                vehicle.safety_feature_ids = vehicle.safety_feature_ids.filtered(
                    lambda f: vtype in f.vehicle_type_ids
                )

    @api.depends('model_id')
    def _compute_model_extra_specs(self):
        """Compute model extra specs."""
        for vehicle in self:
            model = vehicle.model_id
            if not model:
                if not vehicle.power_unit:
                    vehicle.power_unit = 'power'
                continue
            vehicle.color = model.color or vehicle.color
            vehicle.trailer_hook = model.trailer_hook
            vehicle.frame_type = model.frame_type
            vehicle.frame_size = model.frame_size
            vehicle.power_unit = model.power_unit or vehicle.power_unit or 'power'

    @api.constrains('test_drive_extra_charge_per_km')
    def _check_test_drive_extra_charge_per_km(self):
        """Validate that extra charge per km is non-negative."""
        for vehicle in self:
            if vehicle.test_drive_extra_charge_per_km < 0:
                raise ValidationError(_('Extra Charge per KM cannot be negative.'))

    @api.constrains('model_id', 'safety_feature_ids')
    def _check_features_match_vehicle_type(self):
        """Validate constraints on features match vehicle type."""
        for vehicle in self:
            vtype = vehicle.vehicle_type_model_id
            if not vtype or not vehicle.safety_feature_ids:
                continue
            invalid = vehicle.safety_feature_ids.filtered(lambda f: vtype not in f.vehicle_type_ids)
            if invalid:
                raise ValidationError(_(
                    'Features (%s) are not supported for vehicle type %s.',
                    ', '.join(invalid.mapped('name')),
                    vtype.display_name,
                ))

    @api.constrains('vin_sn', 'product_id', 'company_id', 'active')
    def _check_unique_vin_per_product(self):
        """Validate constraints on unique vin per product."""
        for vehicle in self.filtered(lambda v: v.vin_sn and v.product_id and v.active and v.vehicle_role != 'vendor_returned'):
            dup = self.search([
                ('id', '!=', vehicle.id),
                ('vin_sn', '=', vehicle.vin_sn),
                ('product_id', '=', vehicle.product_id.id),
                ('company_id', '=', vehicle.company_id.id),
                ('active', '=', True),
                ('vehicle_role', '!=', 'vendor_returned'),
            ], limit=1)
            if dup:
                raise ValidationError(_(
                    'VIN / Chassis Number "%s" already exists for variant %s in %s (%s).',
                    vehicle.vin_sn,
                    vehicle.product_id.display_name,
                    vehicle.company_id.name,
                    dup.display_name,
                ))

    def _sync_product_variant(self, preserve_explicit_product=False):
        """Resolve the single linked product.product for the child vehicle model and sync price/stock."""
        for vehicle in self:
            if not vehicle.model_id or vehicle.vehicle_role == 'internal_fleet':
                continue
            base_product = vehicle.model_id._ensure_vehicle_product()
            if not base_product:
                continue
            parent_id = vehicle.model_id.parent_model.id if vehicle.model_id.parent_model else False

            if preserve_explicit_product and vehicle.product_id and vehicle.product_id.fleet_model_id == vehicle.model_id:
                variant = vehicle.product_id
            else:
                variant = base_product

            if variant:
                variant_vals = {}
                if not variant.is_vehicle:
                    variant_vals['is_vehicle'] = True
                if variant.is_vehicle_accessory:
                    variant_vals['is_vehicle_accessory'] = False
                if not variant.is_storable:
                    variant_vals['is_storable'] = True
                if variant.tracking != 'serial':
                    variant_vals['tracking'] = 'serial'
                if variant.store_by != 'serial_engine':
                    variant_vals['store_by'] = 'serial_engine'
                if variant.fleet_model_id != vehicle.model_id:
                    variant_vals['fleet_model_id'] = vehicle.model_id.id
                if variant.parent_fleet_model_id.id != parent_id:
                    variant_vals['parent_fleet_model_id'] = parent_id
                if vehicle.car_value > 0 and vehicle.vehicle_role in ('showroom_stock', 'demo_test_drive'):
                    if variant.list_price <= 0:
                        variant_vals['list_price'] = vehicle.car_value
                    if variant.fleet_catalog_price != vehicle.car_value:
                        variant_vals['fleet_catalog_price'] = vehicle.car_value
                if variant_vals:
                    variant.sudo().with_context(
                        skip_fleet_flag_lock=True,
                        allow_vehicle_product_create=True,
                    ).write(variant_vals)
                if vehicle.product_id != variant:
                    vehicle.with_context(skip_fleet_product_sync=True).write({'product_id': variant.id})

    def _receive_into_showroom_stock(self, company):
        """Internal helper to receive into showroom stock."""
        self.ensure_one()
        if not self.product_id:
            return
        Quant = self.env['stock.quant'].sudo()
        warehouse = self.env['stock.warehouse'].sudo().search([('company_id', '=', company.id)], limit=1)
        if not warehouse:
            return
        if self.product_id.tracking == 'serial':
            Lot = self.env['stock.lot'].sudo().with_company(company)
            chassis_no = (self.vin_sn or '').strip()
            engine_no = (self.engine_number or '').strip()
            if not chassis_no or not engine_no:
                raise ValidationError(_(
                    'Chassis Number (VIN) and Engine Number must be entered manually for vehicle %s before receiving into showroom stock.',
                    self.display_name,
                ))
            serial_name = Lot._format_serial_engine_name(chassis_no, engine_no)
            lot = Lot.search([
                ('chassis_number', '=', chassis_no),
                ('product_id', '=', self.product_id.id),
                ('company_id', '=', company.id),
            ], limit=1) or Lot.search([
                ('name', '=', serial_name),
                ('product_id', '=', self.product_id.id),
                ('company_id', '=', company.id),
            ], limit=1)
            if not lot:
                lot = Lot.create({
                    'name': serial_name,
                    'chassis_number': chassis_no,
                    'engine_number': engine_no,
                    'product_id': self.product_id.id,
                    'company_id': company.id,
                })
            if self.lot_id != lot:
                self.with_context(skip_fleet_product_sync=True).write({'lot_id': lot.id})
            existing_qty = sum(Quant._gather(self.product_id, warehouse.lot_stock_id, lot_id=lot).mapped('quantity'))
            if existing_qty < 1.0:
                Quant.with_context(inventory_mode=True, skip_auto_fleet_create=True).create({
                    'product_id': self.product_id.id,
                    'location_id': warehouse.lot_stock_id.id,
                    'lot_id': lot.id,
                    'inventory_quantity': 1.0,
                }).action_apply_inventory()
            return
        current_qty = sum(Quant._gather(self.product_id, warehouse.lot_stock_id).mapped('quantity'))
        Quant.with_context(inventory_mode=True).create({
            'product_id': self.product_id.id,
            'location_id': warehouse.lot_stock_id.id,
            'inventory_quantity': current_qty + 1.0,
        }).action_apply_inventory()

    @api.model
    def _normalize_fleet_vals(self, vals):
        """Internal helper to normalize fleet vals."""
        if 'license_plate' in vals and isinstance(vals['license_plate'], str):
            vals['license_plate'] = vals['license_plate'].strip() or False
        if 'vin_sn' in vals and isinstance(vals['vin_sn'], str):
            vals['vin_sn'] = vals['vin_sn'].strip() or False
        if 'engine_number' in vals and isinstance(vals['engine_number'], str):
            vals['engine_number'] = vals['engine_number'].strip() or False
        return vals

    @api.constrains('parent_model_id', 'model_id', 'product_id', 'vin_sn', 'engine_number', 'vehicle_role')
    def _check_required_vehicle_fields(self):
        """Require Parent Model, Child Model, Product, Chassis Number, and Engine Number on dealership vehicles."""
        if self.env.context.get('install_mode'):
            return
        for vehicle in self:
            if vehicle.vehicle_role in ('trade_in', 'internal_fleet', 'vendor_returned'):
                continue
            missing = []
            if not vehicle.parent_model_id:
                missing.append(_('Parent Model'))
            if not vehicle.model_id:
                missing.append(_('Child Model'))
            if not vehicle.product_id:
                missing.append(_('Vehicle Product'))
            if not (vehicle.vin_sn or '').strip():
                missing.append(_('Chassis Number'))
            if not (vehicle.engine_number or '').strip():
                missing.append(_('Engine Number'))
            if missing:
                raise ValidationError(_(
                    'Please enter the following required fields on Fleet Vehicle %s:\n- %s',
                    vehicle.display_name or _('New'),
                    '\n- '.join(missing),
                ))

    @api.constrains('vin_sn', 'engine_number', 'company_id', 'active')
    def _check_unique_engine_number(self):
        """Ensure Chassis/VIN and Engine Number are unique and not identical across active non-returned vehicles."""
        for vehicle in self.filtered(lambda v: v.active and v.vehicle_role != 'vendor_returned'):
            vin = (vehicle.vin_sn or '').strip()
            engine = (vehicle.engine_number or '').strip()
            if vin and engine and vin.casefold() == engine.casefold():
                raise ValidationError(_(
                    'Chassis Number and Engine Number cannot be the same (%s).',
                    vin,
                ))
            if engine:
                dup = self.search([
                    ('id', '!=', vehicle.id),
                    ('engine_number', '=', engine),
                    ('company_id', 'in', [vehicle.company_id.id, False]),
                    ('active', '=', True),
                    ('vehicle_role', '!=', 'vendor_returned'),
                ], limit=1)
                if dup:
                    raise ValidationError(_(
                        'Engine Number "%s" already exists on vehicle %s.',
                        engine,
                        dup.display_name,
                    ))
                dup_vin = self.search([
                    ('id', '!=', vehicle.id),
                    ('vin_sn', '=', engine),
                    ('company_id', 'in', [vehicle.company_id.id, False]),
                    ('active', '=', True),
                    ('vehicle_role', '!=', 'vendor_returned'),
                ], limit=1)
                if dup_vin:
                    raise ValidationError(_(
                        'Engine Number "%s" matches an existing Chassis Number on vehicle %s.',
                        engine,
                        dup_vin.display_name,
                    ))
            if vin:
                dup_vin_self = self.search([
                    ('id', '!=', vehicle.id),
                    ('vin_sn', '=', vin),
                    ('company_id', 'in', [vehicle.company_id.id, False]),
                    ('active', '=', True),
                    ('vehicle_role', '!=', 'vendor_returned'),
                ], limit=1)
                if dup_vin_self:
                    raise ValidationError(_(
                        'Chassis Number "%s" already exists on vehicle %s.',
                        vin,
                        dup_vin_self.display_name,
                    ))
                dup_eng_self = self.search([
                    ('id', '!=', vehicle.id),
                    ('engine_number', '=', vin),
                    ('company_id', 'in', [vehicle.company_id.id, False]),
                    ('active', '=', True),
                    ('vehicle_role', '!=', 'vendor_returned'),
                ], limit=1)
                if dup_eng_self:
                    raise ValidationError(_(
                        'Chassis Number "%s" matches an existing Engine Number on vehicle %s.',
                        vin,
                        dup_eng_self.display_name,
                    ))

    @api.model
    def _is_inventory_manager_user(self):
        user = self.env.user
        return bool(
            user.has_group('automobile_sales.group_automobile_inventory_manager')
            or user.has_group('automobile_sales.group_automobile_admin')
            or user.has_group('base.group_system')
        )

    @api.model
    def _strip_unauthorized_fleet_buttons(self, arch_str):
        """Remove optional smart buttons (e.g. account_fleet Bills) when user lacks target model access."""
        if not arch_str or self.env.su:
            return arch_str
        can_read_move = self.env['account.move'].has_access('read')
        can_create = self._is_inventory_manager_user()
        if can_read_move and can_create:
            return arch_str
        root = etree.fromstring(arch_str.encode('utf-8'))
        changed = False
        if not can_create and root.tag in ('list', 'tree', 'kanban', 'form'):
            root.set('create', '0')
            root.set('edit', '0')
            root.set('delete', '0')
            changed = True
        if not can_read_move and root.tag == 'form':
            for btn in root.xpath(".//button[@name='action_view_bills']"):
                parent = btn.getparent()
                if parent is not None:
                    parent.remove(btn)
                    changed = True
        return etree.tostring(root, encoding='unicode') if changed else arch_str

    @api.model
    def get_view(self, view_id=None, view_type='form', **options):
        """Hide Create and unauthorized optional smart buttons on Fleet Vehicle views."""
        res = super().get_view(view_id=view_id, view_type=view_type, **options)
        if res and res.get('arch'):
            res['arch'] = self._strip_unauthorized_fleet_buttons(res['arch'])
        return res

    @api.model
    def get_views(self, views, options=None):
        """Hide the New/Create button and unauthorized optional smart buttons on Fleet Vehicle views."""
        res = super().get_views(views, options=options)
        if not self.env.su:
            for view_type in ('list', 'kanban', 'form'):
                view_info = res.get('views', {}).get(view_type)
                if view_info and view_info.get('arch'):
                    view_info['arch'] = self._strip_unauthorized_fleet_buttons(view_info['arch'])
        return res

    @api.depends('vehicle_role', 'state_id', 'sale_order_id', 'odometer')
    def _compute_demo_transition_flags(self):
        """Compute visibility flags for Showroom Stock <-> Demo Test Drive transitions."""
        showroom_state = self.env.ref('automobile_sales.fleet_vehicle_state_showroom_stock', raise_if_not_found=False)
        demo_state = self.env.ref('automobile_sales.fleet_vehicle_state_demo', raise_if_not_found=False)
        TestDrive = self.env['automobile.test.drive'].sudo()
        Odometer = self.env['fleet.vehicle.odometer'].sudo()
        real_ids = [vid for vid in self.ids if isinstance(vid, int)]
        td_veh_ids = set(
            TestDrive.search([('fleet_vehicle_id', 'in', real_ids)]).mapped('fleet_vehicle_id').ids
        ) if real_ids else set()
        odo_veh_ids = set(
            Odometer.search([('vehicle_id', 'in', real_ids), ('value', '>', 0.0)]).mapped('vehicle_id').ids
        ) if real_ids else set()
        for vehicle in self:
            in_showroom = bool(
                vehicle.vehicle_role == 'showroom_stock'
                and (not showroom_state or vehicle.state_id == showroom_state)
                and not vehicle.sale_order_id
            )
            in_demo = bool(
                vehicle.vehicle_role == 'demo_test_drive'
                and (not demo_state or vehicle.state_id == demo_state)
            )
            used_in_td = bool(
                (vehicle.id in td_veh_ids)
                or (vehicle.id in odo_veh_ids)
                or ((vehicle.odometer or 0.0) > 0.0)
            )
            vehicle.is_in_showroom_stock = in_showroom
            vehicle.is_demo_test_drive = in_demo
            vehicle.has_test_drive_usage = used_in_td
            vehicle.can_move_back_to_showroom = bool(in_demo and not used_in_td)

    @api.depends('vehicle_role', 'state_id')
    def _compute_is_fleet_editable(self):
        """Return True only for Inventory Manager / Admin on Showroom Stock or Demo Test Drive vehicles."""
        showroom_state = self.env.ref('automobile_sales.fleet_vehicle_state_showroom_stock', raise_if_not_found=False)
        demo_state = self.env.ref('automobile_sales.fleet_vehicle_state_demo', raise_if_not_found=False)
        is_mgr = self._is_inventory_manager_user()
        for vehicle in self:
            if not is_mgr:
                vehicle.is_fleet_editable = False
                continue
            if not vehicle._origin.id:
                vehicle.is_fleet_editable = True
                continue
            in_showroom = bool(
                vehicle.vehicle_role == 'showroom_stock'
                and (not showroom_state or vehicle.state_id == showroom_state)
            )
            in_demo = bool(
                vehicle.vehicle_role == 'demo_test_drive'
                and (not demo_state or vehicle.state_id == demo_state)
            )
            vehicle.is_fleet_editable = bool(in_showroom or in_demo)

    @api.model_create_multi
    def create(self, vals_list):
        """Restrict Fleet Vehicle creation to Inventory Manager, enforce automatic initial stage, and update inventory."""
        is_system_create = bool(
            self.env.context.get('allow_system_fleet_create')
            or self.env.context.get('install_mode')
        )
        if not is_system_create and not self.env.su and not self._is_inventory_manager_user():
            raise AccessError(_('Only an Inventory Manager can create new Fleet Vehicles.'))

        cleaned = [self._normalize_fleet_vals(dict(vals)) for vals in vals_list]
        Model = self.env['fleet.vehicle.model']
        for vals in cleaned:
            role = vals.get('vehicle_role') or 'showroom_stock'
            if not vals.get('state_id'):
                default_state = self._get_default_state_for_role(role)
                if default_state:
                    vals['state_id'] = default_state.id
            elif 'vehicle_role' not in vals:
                inferred_role = self._get_role_for_state(vals['state_id'])
                if inferred_role:
                    vals['vehicle_role'] = inferred_role
            if vals.get('model_id'):
                child = Model.browse(vals['model_id'])
                if not vals.get('parent_model_id') and child.parent_model:
                    vals['parent_model_id'] = child.parent_model.id
                if 'has_airbags' not in vals and child.supports_airbags and child.airbag_type_ids:
                    vals['has_airbags'] = bool(child.has_airbags)
                if 'airbag_type_ids' not in vals and child.supports_airbags and child.has_airbags and child.airbag_type_ids:
                    vals['airbag_type_ids'] = [Command.set(child.airbag_type_ids.ids)]
                if 'safety_feature_ids' not in vals:
                    feat_ids = self._compatible_model_feature_ids(child)
                    if feat_ids:
                        vals['safety_feature_ids'] = [Command.set(feat_ids)]
        vehicles = super().create(cleaned)
        for vehicle in vehicles:
            cleanup_vals = {}
            if not vehicle.supports_airbags and (vehicle.has_airbags or vehicle.airbag_type_ids):
                cleanup_vals.update({
                    'has_airbags': False,
                    'airbag_type_ids': [Command.clear()],
                })
            if vehicle.vehicle_role != 'demo_test_drive' and vehicle.test_drive_extra_charge_per_km > 0:
                cleanup_vals['test_drive_extra_charge_per_km'] = 0.0
            if cleanup_vals:
                super(FleetVehicle, vehicle).write(cleanup_vals)
        if not self.env.context.get('skip_fleet_product_sync'):
            eligible_roles = ('showroom_stock', 'demo_test_drive')
            for vehicle, vals in zip(vehicles, cleaned):
                if vehicle.model_id and vehicle.vehicle_role in eligible_roles:
                    vehicle._sync_product_variant(preserve_explicit_product=bool(vals.get('product_id')))

        # When Inventory Manager manually creates Showroom Stock vehicles, automatically update inventory quantity (+1)
        if (
            not self.env.context.get('skip_auto_stock_receive')
            and not self.env.context.get('install_mode')
            and not self.env.context.get('allow_system_fleet_create')
        ):
            manual_showroom = vehicles.filtered(
                lambda v: v.vehicle_role == 'showroom_stock' and v.product_id
            )
            for vehicle in manual_showroom:
                vehicle.sudo()._receive_into_showroom_stock(vehicle.company_id or self.env.company)
            if manual_showroom:
                self.env['automobile.vehicle.allotment'].sudo()._notify_waiting_allotments_on_stock_arrival(
                    manual_showroom
                )
        return vehicles

    def write(self, vals):
        """Lock Fleet Vehicle stage & role against manual edits; allow only automated workflow transitions."""
        vals = self._normalize_fleet_vals(dict(vals))
        system_fields = {'message_main_attachment_id', 'message_follower_ids', 'message_ids', 'activity_ids'}
        non_system_fields = set(vals) - system_fields
        is_system_write = bool(
            self.env.su
            or self.env.context.get('allow_fleet_stage_transition')
            or self.env.context.get('install_mode')
            or self.env.context.get('skip_fleet_edit_lock')
        )
        if non_system_fields and not is_system_write:
            if not self._is_inventory_manager_user():
                raise AccessError(_('Only an Inventory Manager or Dealership Administrator can modify Fleet Vehicles.'))
            showroom_state = self.env.ref('automobile_sales.fleet_vehicle_state_showroom_stock', raise_if_not_found=False)
            demo_state = self.env.ref('automobile_sales.fleet_vehicle_state_demo', raise_if_not_found=False)
            for vehicle in self:
                in_showroom = bool(
                    vehicle.vehicle_role == 'showroom_stock'
                    and (not showroom_state or vehicle.state_id == showroom_state)
                )
                in_demo = bool(
                    vehicle.vehicle_role == 'demo_test_drive'
                    and (not demo_state or vehicle.state_id == demo_state)
                )
                if not (in_showroom or in_demo):
                    raise AccessError(_(
                        'Fleet Vehicle %s (%s) is read-only in its current stage/role (%s / %s). '
                        'Only Showroom Stock and Demo Test Drive vehicles can be edited.',
                        vehicle.display_name,
                        vehicle.vin_sn or '-',
                        vehicle.state_id.name or '-',
                        vehicle.vehicle_role or '-',
                    ))
        if (
            ('state_id' in vals or 'vehicle_role' in vals)
            and not self.env.context.get('allow_fleet_stage_transition')
            and not self.env.context.get('install_mode')
        ):
            stage_changed = False
            if 'state_id' in vals:
                target_state = vals['state_id'] or False
                if any((v.state_id.id or False) != target_state for v in self):
                    stage_changed = True
            if 'vehicle_role' in vals:
                target_role = vals['vehicle_role'] or False
                if any((v.vehicle_role or False) != target_role for v in self):
                    stage_changed = True
            if stage_changed:
                raise UserError(_(
                    'Vehicle stages cannot be changed manually. Stages are updated automatically through dealership workflows '
                    '(use the "Move to Demo Test Drive" / "Move Back to Showroom Stock" buttons for Demo transfers).'
                ))
        if 'vehicle_role' in vals and 'state_id' not in vals:
            default_state = self._get_default_state_for_role(vals['vehicle_role'])
            if default_state:
                vals['state_id'] = default_state.id
        elif 'state_id' in vals and 'vehicle_role' not in vals:
            inferred_role = self._get_role_for_state(vals['state_id'])
            if inferred_role:
                vals['vehicle_role'] = inferred_role
        if vals.get('model_id'):
            child = self.env['fleet.vehicle.model'].browse(vals['model_id'])
            if 'parent_model_id' not in vals and child.parent_model:
                vals['parent_model_id'] = child.parent_model.id
            if 'has_airbags' not in vals and child.supports_airbags and child.airbag_type_ids:
                vals['has_airbags'] = bool(child.has_airbags)
            if 'airbag_type_ids' not in vals:
                vals['airbag_type_ids'] = (
                    [Command.set(child.airbag_type_ids.ids)]
                    if (child.supports_airbags and child.has_airbags and child.airbag_type_ids)
                    else [Command.clear()]
                )
            if 'safety_feature_ids' not in vals:
                vals['safety_feature_ids'] = [Command.set(self._compatible_model_feature_ids(child))]
        if vals.get('has_airbags') is False and 'airbag_type_ids' not in vals:
            vals['airbag_type_ids'] = [Command.clear()]
        res = super().write(vals)
        for vehicle in self:
            cleanup_vals = {}
            if not vehicle.supports_airbags and (vehicle.has_airbags or vehicle.airbag_type_ids):
                cleanup_vals.update({
                    'has_airbags': False,
                    'airbag_type_ids': [Command.clear()],
                })
            if vehicle.vehicle_role != 'demo_test_drive' and vehicle.test_drive_extra_charge_per_km > 0:
                cleanup_vals['test_drive_extra_charge_per_km'] = 0.0
            if cleanup_vals:
                super(FleetVehicle, vehicle).write(cleanup_vals)
        if not self.env.context.get('skip_fleet_product_sync'):
            triggers = {'model_id', 'fuel_type', 'transmission', 'color', 'car_value', 'vin_sn', 'vehicle_role', 'product_id'}
            if triggers & set(vals):
                preserve = bool('product_id' in vals)
                self.filtered(
                    lambda v: v.model_id and v.vehicle_role in ('showroom_stock', 'demo_test_drive')
                )._sync_product_variant(preserve_explicit_product=preserve)
        return res

    def _get_connected_record_labels(self):
        """Return human-readable labels for any records connected to this Fleet Vehicle."""
        self.ensure_one()
        links = []
        if self.sale_order_id:
            links.append(_('Sales Order (%s)', self.sale_order_id.name))
        if self.rto_id:
            links.append(_('RTO Registration (%s)', self.rto_id.name))
        if self.insurance_policy_id:
            links.append(_('Insurance Policy (%s)', self.insurance_policy_id.name))
        if self.trade_in_id:
            links.append(_('Trade-In (%s)', self.trade_in_id.name))

        reverse_checks = [
            ('sale.order', 'fleet_vehicle_id', _('Sales Order')),
            ('automobile.vehicle.allotment', 'fleet_vehicle_id', _('Vehicle Allotment')),
            ('automobile.pdi', 'fleet_vehicle_id', _('PDI Checklist')),
            ('automobile.rto.registration', 'fleet_vehicle_id', _('RTO Registration')),
            ('automobile.insurance.policy', 'fleet_vehicle_id', _('Insurance Policy')),
            ('automobile.license.plate', 'fleet_vehicle_id', _('License Plate (HSRP)')),
            ('automobile.fancy.number', 'fleet_vehicle_id', _('Fancy Number Request')),
            ('automobile.test.drive', 'fleet_vehicle_id', _('Test Drive')),
            ('automobile.trade.in', 'fleet_vehicle_id', _('Trade-In')),
            ('repair.order', 'fleet_vehicle_id', _('Repair Order')),
            ('stock.picking', 'fleet_vehicle_id', _('Stock Transfer / Delivery')),
            ('fleet.vehicle.odometer', 'vehicle_id', _('Odometer Log')),
            ('fleet.vehicle.log.services', 'vehicle_id', _('Service Log')),
            ('fleet.vehicle.log.contract', 'vehicle_id', _('Contract')),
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

    def _remove_from_showroom_stock(self):
        """Subtract 1 unit from internal inventory stock when an unconnected Fleet Vehicle is deleted."""
        Quant = self.env['stock.quant'].sudo()
        Lot = self.env['stock.lot'].sudo()
        for vehicle in self:
            if not vehicle.product_id or not vehicle.product_id.is_storable:
                continue
            company = vehicle.company_id or self.env.company
            if vehicle.product_id.tracking == 'serial':
                lot = vehicle.lot_id
                if not lot and vehicle.vin_sn:
                    chassis_no = vehicle.vin_sn.strip()
                    lot = Lot.search([
                        ('product_id', '=', vehicle.product_id.id),
                        ('company_id', 'in', [company.id, False]),
                        '|',
                        ('chassis_number', '=', chassis_no),
                        ('name', '=', chassis_no),
                    ], limit=1)
                if not lot:
                    continue
                quants = Quant.search([
                    ('product_id', '=', vehicle.product_id.id),
                    ('lot_id', '=', lot.id),
                    ('company_id', 'in', [company.id, False]),
                    ('location_id.usage', '=', 'internal'),
                    ('quantity', '>', 0.0),
                ])
                if any(q.reserved_quantity > 0.0 for q in quants):
                    raise UserError(_(
                        'Cannot delete Fleet Vehicle %s because its serial stock (%s) is currently reserved on an active transfer.',
                        vehicle.display_name,
                        lot.name,
                    ))
                for quant in quants:
                    new_qty = max(quant.quantity - 1.0, 0.0)
                    quant.with_context(inventory_mode=True).write({'inventory_quantity': new_qty})
                    quant.with_context(allow_vehicle_stock_removal=True).action_apply_inventory()
            else:
                quants = Quant.search([
                    ('product_id', '=', vehicle.product_id.id),
                    ('company_id', 'in', [company.id, False]),
                    ('location_id.usage', '=', 'internal'),
                    ('quantity', '>', 0.0),
                ], order='quantity desc')
                target = quants.filtered(lambda q: (q.quantity - q.reserved_quantity) >= 1.0)[:1]
                if target:
                    new_qty = max(target.quantity - 1.0, 0.0)
                    target.with_context(inventory_mode=True).write({'inventory_quantity': new_qty})
                    target.with_context(allow_vehicle_stock_removal=True).action_apply_inventory()

    def unlink(self):
        """Allow deleting Fleet Vehicles only if unconnected to any record, and subtract their stock quantity."""
        is_vendor_return = bool(self.env.context.get('allow_returned_fleet_unlink'))
        is_install = bool(self.env.context.get('install_mode'))
        if not is_vendor_return and not is_install:
            if not self.env.su and not self._is_inventory_manager_user():
                raise AccessError(_('Only an Inventory Manager or Dealership Administrator can delete Fleet Vehicles.'))
            for vehicle in self:
                connected = vehicle._get_connected_record_labels()
                if connected:
                    raise UserError(_(
                        'Cannot delete Fleet Vehicle %s because it is connected to the following record(s):\n- %s',
                        vehicle.display_name,
                        '\n- '.join(connected),
                    ))
            self._remove_from_showroom_stock()
        return super().unlink()

    def action_move_to_demo_test_drive(self):
        """Move an unallocated In Showroom Stock vehicle to Demo Test Drive stage (kept in internal stock)."""
        if not self.env.su and not self._is_inventory_manager_user():
            raise AccessError(_('Only an Inventory Manager can move a Showroom Stock vehicle to Demo Test Drive.'))
        showroom_state = self.env.ref('automobile_sales.fleet_vehicle_state_showroom_stock', raise_if_not_found=False)
        demo_state = self.env.ref('automobile_sales.fleet_vehicle_state_demo', raise_if_not_found=False)
        for vehicle in self:
            if vehicle.vehicle_role != 'showroom_stock' or (showroom_state and vehicle.state_id != showroom_state):
                raise UserError(_(
                    'Only vehicles currently in "In Showroom Stock" stage can be moved to Demo Test Drive (%s).',
                    vehicle.display_name,
                ))
            if vehicle.sale_order_id:
                raise UserError(_(
                    'Vehicle %s is allotted to Sales Order %s and cannot be moved to Demo Test Drive.',
                    vehicle.display_name,
                    vehicle.sale_order_id.name,
                ))
            vals = {'vehicle_role': 'demo_test_drive'}
            if demo_state:
                vals['state_id'] = demo_state.id
            vehicle.sudo().with_context(
                allow_fleet_stage_transition=True,
                skip_fleet_product_sync=True,
            ).write(vals)
            vehicle.message_post(body=_(
                'Vehicle moved from In Showroom Stock to Demo Test Drive by %s.',
                self.env.user.name,
            ))
        return True

    def action_move_to_showroom_stock(self):
        """Move a Demo Test Drive vehicle back to In Showroom Stock ONLY if never used in any Test Drive / odometer not updated."""
        if not self.env.su and not self._is_inventory_manager_user():
            raise AccessError(_('Only an Inventory Manager can move a Demo vehicle back to Showroom Stock.'))
        showroom_state = self.env.ref('automobile_sales.fleet_vehicle_state_showroom_stock', raise_if_not_found=False)
        demo_state = self.env.ref('automobile_sales.fleet_vehicle_state_demo', raise_if_not_found=False)
        TestDrive = self.env['automobile.test.drive'].sudo()
        Odometer = self.env['fleet.vehicle.odometer'].sudo()
        moved_vehicles = self.env['fleet.vehicle'].sudo()
        for vehicle in self:
            if vehicle.vehicle_role != 'demo_test_drive' or (demo_state and vehicle.state_id != demo_state):
                raise UserError(_(
                    'Only vehicles currently in "Demo Test Drive" stage can be moved back to Showroom Stock (%s).',
                    vehicle.display_name,
                ))
            td_count = TestDrive.search_count([('fleet_vehicle_id', '=', vehicle.id)])
            if td_count > 0:
                raise UserError(_(
                    'Vehicle %s cannot be moved back to Showroom Stock because it has been used in %s Test Drive record(s).',
                    vehicle.display_name,
                    td_count,
                ))
            odo_count = Odometer.search_count([('vehicle_id', '=', vehicle.id), ('value', '>', 0.0)])
            if (vehicle.odometer or 0.0) > 0.0 or odo_count > 0:
                raise UserError(_(
                    'Vehicle %s cannot be moved back to Showroom Stock because its odometer has already been updated (%s km).',
                    vehicle.display_name,
                    vehicle.odometer or 0.0,
                ))
            vals = {
                'vehicle_role': 'showroom_stock',
                'test_drive_extra_charge_per_km': 0.0,
            }
            if showroom_state:
                vals['state_id'] = showroom_state.id
            vehicle.sudo().with_context(
                allow_fleet_stage_transition=True,
                skip_fleet_product_sync=True,
            ).write(vals)
            vehicle.message_post(body=_(
                'Unused Demo vehicle moved back to In Showroom Stock by %s.',
                self.env.user.name,
            ))
            moved_vehicles |= vehicle
        if moved_vehicles:
            self.env['automobile.vehicle.allotment'].sudo()._notify_waiting_allotments_on_stock_arrival(
                moved_vehicles
            )
        return True

    @api.depends('issued_insurance_policy_ids')
    def _compute_issued_insurance_count(self):
        """Compute number of issued insurance policies for this vehicle."""
        for vehicle in self:
            vehicle.issued_insurance_count = len(vehicle.issued_insurance_policy_ids)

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

    def action_view_insurance_policy(self):
        """Open issued insurance policy or policies linked to this fleet vehicle."""
        self.ensure_one()
        issued = self.issued_insurance_policy_ids
        if len(issued) > 1:
            return {
                'name': _('Issued Insurance Policies'),
                'type': 'ir.actions.act_window',
                'res_model': 'automobile.insurance.policy',
                'view_mode': 'list,form',
                'domain': [('id', 'in', issued.ids)],
                'context': {'create': False},
            }
        policy = (
            self.insurance_policy_id
            if self.insurance_policy_id and self.insurance_policy_id.state == 'issued'
            else (issued[:1] or self.insurance_policy_id)
        )
        if not policy:
            return False
        return {
            'name': _('Insurance Policy'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.insurance.policy',
            'res_id': policy.id,
            'view_mode': 'form',
        }

    def action_view_rto(self):
        """Open RTO Registration linked to this fleet vehicle."""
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

    def action_select_for_allotment(self):
        """Select this Showroom Stock vehicle on the calling Vehicle Allotment record."""
        self.ensure_one()
        Allotment = self.env['automobile.vehicle.allotment']
        Allotment._check_inventory_manager_permission()
        allotment_id = self.env.context.get('allotment_id')
        if not allotment_id:
            return False
        allotment = Allotment.browse(allotment_id)
        if not allotment.exists():
            return False
        if allotment.state in ('allotted', 'cancelled'):
            raise UserError(_('Allotment %s is already %s and cannot be modified.', allotment.name, allotment.state))
        allotment.invalidate_recordset(['available_fleet_vehicle_ids', 'available_fleet_count', 'is_in_stock'])
        if self not in allotment.available_fleet_vehicle_ids:
            raise UserError(_(
                'Fleet Vehicle %s is not available in Showroom Stock for allotment %s.',
                self.display_name,
                allotment.name,
            ))
        allotment.write({'fleet_vehicle_id': self.id})
        return True

    def copy(self, default=None):
        """Support duplicating a Fleet Vehicle when unique Chassis & Engine numbers are provided."""
        if not self.env.su and not self._is_inventory_manager_user():
            raise AccessError(_('Only an Inventory Manager can duplicate Fleet Vehicles.'))
        default = dict(default or {})
        default.setdefault('vehicle_role', 'showroom_stock')
        if len(self) == 1 and self.product_id and 'product_id' not in default:
            default['product_id'] = self.product_id.id
        if (
            default.get('vehicle_role') not in ('trade_in', 'internal_fleet', 'vendor_returned')
            and (not (default.get('vin_sn') or '').strip() or not (default.get('engine_number') or '').strip())
        ):
            raise UserError(_(
                'Please enter a unique Chassis Number and Engine Number when duplicating a Fleet Vehicle.'
            ))
        return super().copy(default=default)

    def action_duplicate_vehicle(self):
        """Open a new pre-filled Fleet Vehicle form so the user can enter a new Chassis & Engine Number."""
        self.ensure_one()
        if not self.env.su and not self._is_inventory_manager_user():
            raise AccessError(_('Only an Inventory Manager can duplicate Fleet Vehicles.'))
        showroom_state = self._get_default_state_for_role('showroom_stock')
        ctx = dict(self.env.context)
        ctx.update({
            'default_parent_model_id': self.parent_model_id.id if self.parent_model_id else False,
            'default_model_id': self.model_id.id if self.model_id else False,
            'default_product_id': self.product_id.id if self.product_id else False,
            'default_vendor_id': self.vendor_id.id if self.vendor_id else False,
            'default_vehicle_role': 'showroom_stock',
            'default_state_id': showroom_state.id if showroom_state else False,
            'default_car_value': self.car_value,
            'default_color': self.color,
            'default_trailer_hook': self.trailer_hook,
            'default_frame_type': self.frame_type,
            'default_frame_size': self.frame_size,
            'default_power_unit': self.power_unit,
            'default_has_airbags': self.has_airbags,
            'default_airbag_type_ids': [Command.set(self.airbag_type_ids.ids)],
            'default_safety_feature_ids': [Command.set(self.safety_feature_ids.ids)],
            'default_company_id': (self.company_id or self.env.company).id,
            'default_vin_sn': False,
            'default_engine_number': False,
            'default_license_plate': False,
            'default_lot_id': False,
            'default_customer_id': False,
            'default_sale_order_id': False,
        })
        return {
            'name': _('Duplicate Fleet Vehicle'),
            'type': 'ir.actions.act_window',
            'res_model': 'fleet.vehicle',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'current',
            'context': ctx,
        }
