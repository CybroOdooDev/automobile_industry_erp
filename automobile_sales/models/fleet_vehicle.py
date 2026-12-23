# -*- coding: utf-8 -*-

from odoo import Command, api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class AutomobileSafetyFeature(models.Model):
    """Vehicle Feature model."""

    _name = 'automobile.safety.feature'
    _description = 'Vehicle Feature'
    _order = 'name'

    name = fields.Char(string='Feature', required=True, translate=True, help='Feature for this record.')
    color = fields.Integer(string='Color', help='Color value recorded for this record.')
    vehicle_type_ids = fields.Many2many(
        'fleet.vehicle.type',
        'automobile_feature_vehicle_type_rel',
        'feature_id',
        'vehicle_type_id',
        string='Supported Vehicle Types',
        help='Related supported vehicle types associated with this record.',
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

    name = fields.Char(string='Airbag Type', required=True, translate=True, help='Airbag Type for this record.')
    code = fields.Char(string='Code', help='Code for this record.')
    sequence = fields.Integer(default=10, help='Sequence value recorded for this record.')
    color = fields.Integer(string='Color', help='Color value recorded for this record.')
    active = fields.Boolean(default=True, help='Indicates whether active is enabled or active.')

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
        help='Parent Model linked to this record.',
    )
    model_id = fields.Many2one(
        domain="[('parent_model', '!=', False), ('parent_model', '=', parent_model_id)]",
        help='Model for this record.',
    )
    customer_id = fields.Many2one(
        'res.partner',
        string='Customer',
        tracking=True,
        check_company=True,
        help='Customer associated with this vehicle.',
    )
    vehicle_role = fields.Selection(
        selection=[
            ('showroom_stock', 'Showroom Stock (Physical VIN)'),
            ('demo_test_drive', 'Demo / Test Drive Vehicle'),
            ('customer_sold', 'Customer / Delivered'),
            ('trade_in', 'Trade-In Vehicle'),
            ('internal_fleet', 'Internal Fleet'),
        ],
        string='Dealership Role',
        default='showroom_stock',
        required=True,
        tracking=True,
        group_expand='_expand_vehicle_roles',
        help='Current selection for dealership role.',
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
        help='Color for this record.',
    )
    trailer_hook = fields.Boolean(
        compute='_compute_model_extra_specs',
        store=True,
        readonly=False,
        help='Indicates whether trailer hook is enabled or active.',
    )
    frame_type = fields.Selection(
        compute='_compute_model_extra_specs',
        store=True,
        readonly=False,
        help='Current selection for frame type.',
    )
    frame_size = fields.Float(
        compute='_compute_model_extra_specs',
        store=True,
        readonly=False,
        help='Frame size value recorded for this record.',
    )
    power_unit = fields.Selection(
        compute='_compute_model_extra_specs',
        store=True,
        readonly=False,
        help='Current selection for power unit.',
    )
    drive_type = fields.Selection(
        related='model_id.drive_type',
        string='Drive Type',
        readonly=True,
        help='Drive Type referenced from model_id.drive_type.',
    )
    fuel_capacity = fields.Float(
        string='Fuel Capacity (L)',
        related='model_id.fuel_capacity',
        store=True,
        readonly=True,
        help='Fuel Capacity (L) referenced from model_id.fuel_capacity.',
    )
    airbag_count = fields.Integer(
        string='Airbag Count',
        compute='_compute_airbag_count',
        store=True,
        readonly=True,
        help='Airbag Count value recorded for this record.',
    )
    vehicle_type_model_id = fields.Many2one(
        'fleet.vehicle.type',
        related='model_id.vehicle_type_model_id',
        string='Vehicle Type',
        store=True,
        readonly=True,
        help='Vehicle Type referenced from model_id.vehicle_type_model_id.',
    )
    supports_airbags = fields.Boolean(
        string='Supports Airbags',
        compute='_compute_supports_airbags',
        help='Indicates whether supports airbags is enabled or active.',
    )
    has_airbags = fields.Boolean(
        string='Enable Airbags',
        default=False,
        tracking=True,
        help='Indicates whether enable airbags is enabled or active.',
    )
    airbag_type_ids = fields.Many2many(
        'automobile.airbag.type',
        'fleet_vehicle_airbag_type_rel',
        'vehicle_id',
        'airbag_type_id',
        string='Airbag Types',
        tracking=True,
        help='Related airbag types associated with this record.',
    )
    safety_feature_ids = fields.Many2many(
        'automobile.safety.feature',
        'fleet_vehicle_feature_rel',
        'vehicle_id',
        'feature_id',
        string='Features',
        domain="[('vehicle_type_ids', 'in', [vehicle_type_model_id])]",
        help='Related features associated with this record.',
    )
    product_id = fields.Many2one(
        'product.product',
        string='Vehicle Product',
        domain="[('is_vehicle', '=', True), ('fleet_model_id', '=?', model_id)]",
        copy=False,
        tracking=True,
        index=True,
        help='Vehicle Product linked to this record.',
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
        help='Assigned Sales Order linked to this record.',
    )
    trade_in_id = fields.Many2one(
        'automobile.trade.in',
        string='Trade-In Evaluation',
        copy=False,
        tracking=True,
        help='Trade-In Evaluation linked to this record.',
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
        help='Insurance Status referenced from insurance_policy_id.state.',
    )
    insurance_company_id = fields.Many2one(
        'res.partner',
        related='insurance_policy_id.insurance_company_id',
        string='Insurance Company',
        store=True,
        readonly=True,
        help='Insurance Company referenced from insurance_policy_id.insurance_company_id.',
    )
    insurance_agent_id = fields.Many2one(
        'res.partner',
        related='insurance_policy_id.agent_id',
        string='Insurance Agent',
        store=True,
        readonly=True,
        help='Insurance Agent referenced from insurance_policy_id.agent_id.',
    )
    insurance_line_id = fields.Many2one(
        'automobile.vehicle.insurance.line',
        related='insurance_policy_id.insurance_line_id',
        string='Insurance Plan',
        store=True,
        readonly=True,
        help='Insurance Plan referenced from insurance_policy_id.insurance_line_id.',
    )
    insurance_coverage_type_id = fields.Many2one(
        'automobile.insurance.coverage.type',
        related='insurance_policy_id.coverage_type_id',
        string='Coverage Type',
        store=True,
        readonly=True,
        help='Coverage Type referenced from insurance_policy_id.coverage_type_id.',
    )
    insurance_type = fields.Selection(
        related='insurance_policy_id.insurance_type',
        string='Coverage Type (Legacy)',
        store=True,
        readonly=True,
        help='Coverage Type referenced from insurance_policy_id.insurance_type.',
    )
    insurance_duration_years = fields.Selection(
        related='insurance_policy_id.duration_years',
        string='Insurance Duration (Years)',
        store=True,
        readonly=True,
        help='Insurance Duration referenced from insurance_policy_id.duration_years.',
    )
    insurance_policy_number = fields.Char(
        related='insurance_policy_id.policy_number',
        string='Policy Number',
        store=True,
        readonly=True,
        help='Policy Number referenced from insurance_policy_id.policy_number.',
    )
    insurance_start_date = fields.Date(
        related='insurance_policy_id.start_date',
        string='Insurance Start Date',
        store=True,
        readonly=True,
        help='Insurance Start Date referenced from insurance_policy_id.start_date.',
    )
    insurance_expiry_date = fields.Date(
        related='insurance_policy_id.expiry_date',
        string='Insurance Expiry Date',
        store=True,
        readonly=True,
        help='Insurance Expiry Date referenced from insurance_policy_id.expiry_date.',
    )
    insurance_customer_amount = fields.Monetary(
        related='insurance_policy_id.customer_amount',
        string='Insurance Premium',
        currency_field='currency_id',
        store=True,
        readonly=True,
        help='Insurance Premium referenced from insurance_policy_id.customer_amount.',
    )
    insurance_attachment_ids = fields.Many2many(
        'ir.attachment',
        related='insurance_policy_id.policy_attachment_ids',
        string='Policy Documents',
        readonly=True,
        help='Policy Documents referenced from insurance_policy_id.policy_attachment_ids.',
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
        help='Number of issued insurance policies linked to this vehicle.',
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
        help='RTO Status referenced from rto_id.state.',
    )
    rto_office = fields.Char(
        related='rto_id.rto_office',
        string='RTO Office',
        store=True,
        readonly=True,
        help='RTO Office referenced from rto_id.rto_office.',
    )
    rto_application_no = fields.Char(
        related='rto_id.application_no',
        string='RTO Application Number',
        store=True,
        readonly=True,
        help='RTO Application Number referenced from rto_id.application_no.',
    )
    rto_perm_reg_no = fields.Char(
        related='rto_id.perm_reg_no',
        string='Permanent Registration No.',
        store=True,
        readonly=True,
        help='Permanent Registration Number referenced from rto_id.perm_reg_no.',
    )
    rto_registration_date = fields.Date(
        related='rto_id.registration_date',
        string='Registration Date',
        store=True,
        readonly=True,
        help='Registration Date referenced from rto_id.registration_date.',
    )
    rto_user_id = fields.Many2one(
        'res.users',
        related='rto_id.rto_user_id',
        string='RTO Officer',
        store=True,
        readonly=True,
        help='RTO Officer referenced from rto_id.rto_user_id.',
    )
    rto_rc_book_id = fields.Many2one(
        'automobile.rc.book',
        related='rto_id.rc_book_id',
        string='RC Book',
        store=True,
        readonly=True,
        help='RC Book referenced from rto_id.rc_book_id.',
    )
    rto_rc_number = fields.Char(
        related='rto_id.rc_number',
        string='RC Number',
        store=True,
        readonly=True,
        help='RC Number referenced from rto_id.rc_number.',
    )
    rto_license_plate_id = fields.Many2one(
        'automobile.license.plate',
        related='rto_id.license_plate_id',
        string='License Plate (HSRP)',
        store=True,
        readonly=True,
        help='HSRP License Plate record referenced from rto_id.license_plate_id.',
    )
    stock_qty_available = fields.Float(
        string='Variant On Hand (Showroom)',
        compute='_compute_stock_qty_available',
        help='Variant On Hand (Showroom) value recorded for this record.',
    )

    @api.model
    def _expand_vehicle_roles(self, values, domain):
        """Always display all Dealership Role stages in order in Kanban view."""
        return [key for key, _label in self._fields['vehicle_role'].selection]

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
            else:
                vehicle.has_airbags = False
                vehicle.airbag_type_ids = [Command.clear()]
                vehicle.safety_feature_ids = [Command.clear()]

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
        for vehicle in self.filtered(lambda v: v.vin_sn and v.product_id and v.active):
            dup = self.search([
                ('id', '!=', vehicle.id),
                ('vin_sn', '=', vehicle.vin_sn),
                ('product_id', '=', vehicle.product_id.id),
                ('company_id', '=', vehicle.company_id.id),
                ('active', '=', True),
            ], limit=1)
            if dup:
                raise ValidationError(_(
                    'VIN / Chassis Number "%s" already exists for variant %s in %s (%s).',
                    vehicle.vin_sn,
                    vehicle.product_id.display_name,
                    vehicle.company_id.name,
                    dup.display_name,
                ))

    @api.depends('product_id', 'company_id')
    def _compute_stock_qty_available(self):
        """Compute stock qty available."""
        Quant = self.env['stock.quant'].sudo()
        for vehicle in self:
            if not vehicle.product_id:
                vehicle.stock_qty_available = 0.0
                continue
            comp = vehicle.company_id or self.env.company
            quants = Quant.search([
                ('product_id', '=', vehicle.product_id.id),
                ('company_id', '=', comp.id),
                ('location_id.usage', '=', 'internal'),
            ])
            vehicle.stock_qty_available = sum(max(q.quantity - q.reserved_quantity, 0.0) for q in quants)

    def _get_variant_attribute_pairs(self):
        """Return variant attribute pairs."""
        self.ensure_one()
        pairs = []

        def _get_attr(xmlid, default_name):
            attr = self.env.ref(f'automobile_sales.{xmlid}', raise_if_not_found=False)
            if not attr:
                attr = self.env['product.attribute'].sudo().search([('name', '=', default_name)], limit=1)
            if not attr:
                attr = self.env['product.attribute'].sudo().create({
                    'name': default_name,
                    'create_variant': 'dynamic',
                })
            return attr

        if self.fuel_type:
            fuel_labels = dict(self._fields['fuel_type']._description_selection(self.env))
            pairs.append((_get_attr('attr_vehicle_fuel', 'Fuel Type'), fuel_labels.get(self.fuel_type, self.fuel_type)))
        if self.transmission:
            trans_labels = dict(self._fields['transmission']._description_selection(self.env))
            pairs.append((_get_attr('attr_vehicle_transmission', 'Transmission'), trans_labels.get(self.transmission, self.transmission)))
        if self.color and self.color.strip():
            pairs.append((_get_attr('attr_vehicle_color', 'Color'), self.color.strip()))
        return pairs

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
            chassis_no = (
                (self.vin_sn or '').strip()
                or f'VEH-{self.id}'
            )
            engine_no = (self.engine_number or '').strip() or f'ENG-{chassis_no}'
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
            updates = {}
            if self.lot_id != lot:
                updates['lot_id'] = lot.id
            if not self.vin_sn:
                updates['vin_sn'] = chassis_no
            if self.engine_number != engine_no:
                updates['engine_number'] = engine_no
            if updates:
                self.with_context(skip_fleet_product_sync=True).write(updates)
            existing_qty = sum(Quant._gather(self.product_id, warehouse.lot_stock_id, lot_id=lot).mapped('quantity'))
            if existing_qty < 1.0:
                Quant.with_context(inventory_mode=True).create({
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

    @api.constrains('vin_sn', 'engine_number', 'company_id', 'active')
    def _check_unique_engine_number(self):
        """Ensure Chassis/VIN and Engine Number are unique and not identical across active vehicles."""
        for vehicle in self.filtered(lambda v: v.active):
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
                ], limit=1)
                if dup_eng_self:
                    raise ValidationError(_(
                        'Chassis Number "%s" matches an existing Engine Number on vehicle %s.',
                        vin,
                        dup_eng_self.display_name,
                    ))

    @api.model_create_multi
    def create(self, vals_list):
        """Create records with automobile dealership defaults and validations."""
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
        return vehicles

    def write(self, vals):
        """Update records while enforcing dealership workflow locks and syncs."""
        vals = self._normalize_fleet_vals(dict(vals))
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

    def action_sync_product_variant(self):
        """Execute workflow action: sync product variant."""
        for vehicle in self:
            if not vehicle.model_id:
                raise UserError(_('Please select a Vehicle Model before syncing its Product Variant.'))
            vehicle._sync_product_variant()
        return True

    def action_receive_into_stock(self):
        """Execute workflow action: receive into stock."""
        for vehicle in self:
            if vehicle.vehicle_role != 'showroom_stock':
                raise UserError(_('Only Showroom Stock vehicles can be received into inventory.'))
            vehicle._sync_product_variant()
            vehicle._receive_into_showroom_stock(vehicle.company_id or self.env.company)
        return True

    def action_view_product_variant(self):
        """Open window action for product variant."""
        self.ensure_one()
        if not self.product_id:
            self._sync_product_variant()
        return {
            'name': _('Vehicle Product Variant'),
            'type': 'ir.actions.act_window',
            'res_model': 'product.product',
            'res_id': self.product_id.id,
            'view_mode': 'form',
        }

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
