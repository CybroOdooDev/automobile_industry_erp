# -*- coding: utf-8 -*-

from odoo import Command, api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError

MODEL_SPEC_FIELD_MAP = {
    'model_year': 'model_year',
    'seats': 'seats',
    'doors': 'doors',
    'color': 'color',
    'trailer_hook': 'trailer_hook',
    'frame_type': 'frame_type',
    'frame_size': 'frame_size',
    'electric_assistance': 'electric_assistance',
    'default_fuel_type': 'fuel_type',
    'transmission': 'transmission',
    'power': 'power',
    'power_unit': 'power_unit',
    'horsepower': 'horsepower',
    'vehicle_range': 'vehicle_range',
    'range_unit': 'range_unit',
    'default_co2': 'co2',
    'co2_standard': 'co2_standard',
}

CHILD_DISPLAY_INFO_FIELDS = {
    'name',
    'brand_id',
    'parent_model',
    'model_year',
    'default_fuel_type',
    'transmission',
    'drive_type',
    'color',
    'seats',
    'doors',
    'fuel_capacity',
    'battery_capacity',
    'power',
    'horsepower',
    'power_unit',
}

class FleetVehicleModelAttributeLine(models.Model):
    """Vehicle Model Variant Attribute Line model."""

    _name = 'fleet.vehicle.model.attribute.line'
    _description = 'Vehicle Model Variant Attribute Line'
    _order = 'sequence, id'

    model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Vehicle Model',
        required=True,
        ondelete='cascade',
        index=True,
    )
    sequence = fields.Integer(default=10)
    attribute_id = fields.Many2one(
        'product.attribute',
        string='Attribute',
        required=True,
        ondelete='restrict',
    )
    value_ids = fields.Many2many(
        'product.attribute.value',
        'fleet_vehicle_model_attr_val_rel',
        'line_id',
        'value_id',
        string='Attribute Values',
        domain="[('attribute_id', '=', attribute_id)]",
        required=True,
    )

    @api.constrains('model_id', 'attribute_id')
    def _check_unique_attribute_per_model(self):
        """Validate constraints on unique attribute per model."""
        for line in self:
            dup = self.search([
                ('id', '!=', line.id),
                ('model_id', '=', line.model_id.id),
                ('attribute_id', '=', line.attribute_id.id),
            ], limit=1)
            if dup:
                raise ValidationError(_(
                    'Attribute "%s" is already added on vehicle model %s.',
                    line.attribute_id.name,
                    line.model_id.display_name or line.model_id.name,
                ))

    @api.onchange('attribute_id')
    def _onchange_attribute_id(self):
        """Update dependent fields when attribute changes."""
        for line in self:
            line.value_ids = line.value_ids.filtered(lambda v: v.attribute_id == line.attribute_id)


class FleetVehicleModel(models.Model):
    """Automobile dealership extensions for fleet.vehicle.model."""

    _inherit = 'fleet.vehicle.model'

    vehicle_type_model_id = fields.Many2one(
        'fleet.vehicle.type',
        string='Vehicle Type',
        tracking=True,
        help="Determines the vehicle's base layout, applicable safety features, airbag support, and default Road Tax (%) used on quotations.",
    )
    has_airbags = fields.Boolean(
        string='Supports Airbags',
        default=False,
        tracking=True,
        help='Enable if vehicles of this model support airbags.',
    )
    supports_airbags = fields.Boolean(
        string='Supports Airbags',
        compute='_compute_supports_airbags',
    )
    parent_model = fields.Many2one(
        'fleet.vehicle.model',
        string='Parent Model',
        domain="[('parent_model', '=', False), ('id', '!=', id)]",
        ondelete='restrict',
        index=True,
        tracking=True,
        help='Leave empty to define a Parent Model. Select a Parent Model to configure a Child Model with full specifications.',
    )
    child_model_ids = fields.One2many(
        'fleet.vehicle.model',
        'parent_model',
        string='Child Models',
    )
    child_model_count = fields.Integer(
        string='Child Models',
        compute='_compute_child_model_count',
    )
    currency_id = fields.Many2one(
        'res.currency',
        string='Currency',
        compute='_compute_currency_id',
    )
    base_list_price = fields.Monetary(
        string='Base Ex-Showroom Price',
        currency_field='currency_id',
        tracking=True,
        help='Default sales price applied to the linked Vehicle Product and new vehicle variants.',
    )
    product_id = fields.Many2one(
        'product.product',
        string='Sales Product',
        copy=False,
        ondelete='set null',
        domain="[('is_vehicle', '=', True)]",
        tracking=True,
        help='Storable vehicle product template/variant automatically synced with this Child Model for quotations, purchase orders, and serial-tracked stock.',
    )
    attribute_line_ids = fields.One2many(
        'fleet.vehicle.model.attribute.line',
        'model_id',
        string='Variant Attributes',
        copy=True,
        help='Define variant attributes (such as Color or Trim) to generate distinct sellable Vehicle Product Variants under this Child Model.',
    )
    product_variant_ids = fields.One2many(
        'product.product',
        'fleet_model_id',
        string='Vehicle Product Variants',
        readonly=False,
    )
    product_variant_count = fields.Integer(
        string='Products',
        compute='_compute_product_variant_count',
    )
    qty_available = fields.Float(
        string='Quantity On Hand',
        compute='_compute_qty_available',
        compute_sudo=True,
        digits='Product Unit',
        help='On-hand stock quantity of the linked vehicle product for this child model.',
    )
    color = fields.Char(
        string='Color',
        tracking=True,
        help='Default color of the vehicle model.',
    )
    trailer_hook = fields.Boolean(
        default=False,
        string='Trailer Hitch',
        tracking=True,
        help="A trailer hitch is a device attached to a vehicle's chassis for towing purposes, "
             "such as pulling trailers, boats, or other vehicles.",
    )
    frame_type = fields.Selection(
        selection=[('diamant', 'Diamant'), ('trapez', 'Trapez'), ('wave', 'Wave')],
        string='Bike Frame Type',
        tracking=True,
        help='Select the frame geometry for two-wheeler models (shown when Base Layout is Bike).',
    )
    frame_size = fields.Float(
        string='Frame Size',
        tracking=True,
        help='Enter the bike frame size measurement (e.g., in cm or inches) for two-wheeler specifications.',
    )
    fuel_capacity = fields.Float(
        string='Fuel Capacity (L)',
        tracking=True,
        help='Fuel tank capacity in liters for non-electric vehicles.',
    )
    battery_capacity = fields.Float(
        string='Battery Capacity (kWh)',
        tracking=True,
        help='Battery pack capacity in kWh for electric vehicles.',
    )
    airbag_type_ids = fields.Many2many(
        'automobile.airbag.type',
        'fleet_vehicle_model_airbag_type_rel',
        'model_id',
        'airbag_type_id',
        string='Airbag Types',
        tracking=True,
        help='Airbag types equipped in this vehicle model.',
    )
    airbag_count = fields.Integer(
        string='Airbags',
        compute='_compute_airbag_count',
        store=True,
        readonly=True,
        tracking=True,
        help='Number of airbags equipped in this vehicle model (computed from Airbag Types).',
    )
    safety_feature_ids = fields.Many2many(
        'automobile.safety.feature',
        'fleet_vehicle_model_safety_feature_rel',
        'model_id',
        'feature_id',
        string='Features',
        domain="[('vehicle_type_ids', 'in', [vehicle_type_model_id])]",
        tracking=True,
        help='Features installed on this vehicle model (filtered by selected Vehicle Type).',
    )
    customization_possible = fields.Boolean(
        string='Customization Possible',
        tracking=True,
        help='Enable if customisations or dealership accessories are possible for this vehicle model.',
    )
    possible_customization_ids = fields.Many2many(
        'product.product',
        'fleet_vehicle_model_customization_product_rel',
        'model_id',
        'product_id',
        string='Possible Customizations',
        domain="[('is_vehicle_accessory', '=', True)]",
        tracking=True,
        help='Accessories and customisations available for this vehicle model.',
    )
    seller_ids = fields.One2many(
        related='product_id.product_tmpl_id.seller_ids',
        readonly=False,
        string='Model Vendors',
        help='Vendors and purchase cost prices managed directly on the linked vehicle product (product.supplierinfo).',
    )
    purchase_order_ids = fields.One2many(
        'purchase.order',
        'automobile_fleet_model_id',
        string='Purchase Orders',
        readonly=True,
    )
    purchase_order_count = fields.Integer(
        string='Purchase Orders',
        compute='_compute_purchase_order_count',
        compute_sudo=True,
    )
    stock_quant_ids = fields.Many2many(
        'stock.quant',
        string='On-Hand Stock Units',
        compute='_compute_stock_quant_ids',
        compute_sudo=True,
        help='All internal on-hand serial stock lines for this vehicle variant.',
    )


    @api.model
    def _resolve_vehicle_type_model_by_code(self, code):
        """Internal helper to resolve vehicle type model by code."""
        if not code:
            return self.env['fleet.vehicle.type']
        return self.env['fleet.vehicle.type'].sudo().search([
            ('vehicle_type', '=', code),
        ], order='id asc', limit=1)

    @api.model
    def _default_vehicle_type_model_id(self):
        """Return default value for vehicle type model."""
        vtype = self.env.ref('automobile_sales.vehicle_type_car', raise_if_not_found=False)
        if vtype and vtype._name == 'fleet.vehicle.type':
            return vtype.id
        found = self._resolve_vehicle_type_model_by_code('car')
        return found.id if found else False

    @api.model
    def default_get(self, fields_list):
        """Populate default field values from context and related records."""
        vals = super().default_get(fields_list)
        if 'vehicle_type_model_id' in fields_list and not vals.get('vehicle_type_model_id'):
            default_id = self._default_vehicle_type_model_id()
            if default_id:
                vals['vehicle_type_model_id'] = default_id
        return vals

    @api.model
    def _backfill_vehicle_type_models(self):
        """Backfill vehicle_type_model_id and has_airbags safely via SQL during init."""
        cr = self.env.cr
        cr.execute("""
            SELECT 1 FROM information_schema.tables
            WHERE table_name = 'fleet_vehicle_type'
        """)
        if not cr.fetchone():
            return True
        cr.execute("""
            UPDATE fleet_vehicle_model AS m
               SET vehicle_type_model_id = vt.id,
                   has_airbags = COALESCE(vt.has_airbags, FALSE)
              FROM (
                  SELECT DISTINCT ON (vehicle_type) id, vehicle_type, has_airbags
                    FROM fleet_vehicle_type
                   ORDER BY vehicle_type, id ASC
              ) AS vt
             WHERE m.vehicle_type_model_id IS NULL
               AND vt.vehicle_type = COALESCE(m.vehicle_type, 'car')
        """)
        return True

    def init(self):
        """Handle init."""
        super().init()
        self._backfill_vehicle_type_models()

    @api.depends('product_id', 'product_variant_ids')
    def _compute_stock_quant_ids(self):
        """List all internal on-hand stock quants for this vehicle variant."""
        StockQuant = self.env['stock.quant'].sudo()
        for model in self:
            product = model.product_id or model.product_variant_ids[:1]
            if not product:
                model.stock_quant_ids = StockQuant
                continue
            model.stock_quant_ids = StockQuant.search([
                ('product_id', '=', product.id),
                ('location_id.usage', '=', 'internal'),
                ('quantity', '>', 0),
            ], order='location_id, lot_id, id')
    def _compute_child_model_count(self):
        """Compute child model count."""
        for model in self:
            model.child_model_count = len(model.child_model_ids)

    def _get_target_vehicle_stage_ids(self):
        """Return target vehicle stage."""
        stage_xmlids = (
            'automobile_sales.fleet_vehicle_state_showroom_stock',
            'fleet.fleet_vehicle_state_registered',
            'automobile_sales.fleet_vehicle_state_reserved',
            'automobile_sales.fleet_vehicle_state_demo',
        )
        ids = []
        for xmlid in stage_xmlids:
            stage = self.env.ref(xmlid, raise_if_not_found=False)
            if stage:
                ids.append(stage.id)
        return ids

    def _get_model_vehicles_domain(self, stage_ids=None):
        """Return model vehicles domain."""
        self.ensure_one()
        if stage_ids is None:
            stage_ids = self._get_target_vehicle_stage_ids()
        if self.parent_model:
            domain = [('model_id', '=', self.id)]
        else:
            domain = ['|', ('parent_model_id', '=', self.id), ('model_id.parent_model', '=', self.id)]
        if stage_ids:
            domain.append(('state_id', 'in', stage_ids))
        return domain

    def _compute_vehicle_count(self):
        """Compute vehicle count."""
        Vehicle = self.env['fleet.vehicle']
        stage_ids = self._get_target_vehicle_stage_ids()
        for model in self:
            model.vehicle_count = Vehicle.search_count(model._get_model_vehicles_domain(stage_ids))

    @api.depends('product_variant_ids', 'product_id')
    def _compute_product_variant_count(self):
        """Compute product variant count."""
        for model in self:
            count = len(model.product_variant_ids)
            model.product_variant_count = count or (1 if model.product_id else 0)

    @api.depends('parent_model', 'product_id', 'product_id.qty_available', 'product_variant_ids.qty_available')
    def _compute_qty_available(self):
        """Compute qty available."""
        for model in self:
            if not model.parent_model:
                model.qty_available = 0.0
                continue
            product = model.product_id or model.product_variant_ids[:1]
            if not product:
                model.qty_available = 0.0
                continue
            if model.company_id:
                product = product.with_company(model.company_id)
            model.qty_available = product.qty_available

    def _get_variant_fuel_color_name(self):
        """Return Brand / Parent Model + Variant Name + Year + (Fuel Type, Color) for CRM and product.product naming."""
        self.ensure_one()
        title_parts = []
        if self.parent_model:
            parent_label = (self.parent_model.display_name or self.parent_model.name or '').strip()
            if parent_label:
                title_parts.append(parent_label)
        if self.name:
            title_parts.append(self.name.strip())
        if self.model_year:
            title_parts.append(str(self.model_year).strip())
        base_name = ' '.join(part for part in title_parts if part)

        fuel_labels = dict(self._fields['default_fuel_type']._description_selection(self.env))
        details = []
        if self.default_fuel_type:
            details.append(fuel_labels.get(self.default_fuel_type, self.default_fuel_type))
        if self.color and self.color.strip():
            details.append(self.color.strip())
        if details:
            return f"{base_name} ({', '.join(details)})" if base_name else f"({', '.join(details)})"
        return base_name

    @api.depends(
        'name',
        'brand_id.name',
        'parent_model.name',
        'parent_model.brand_id.name',
        'model_year',
        'default_fuel_type',
        'color',
    )
    def _compute_display_name(self):
        """Compute display name."""
        for record in self:
            if not record.parent_model:
                name = record.name or ''
                if record.brand_id.name:
                    name = f'{record.brand_id.name} / {name}'
                record.display_name = name
                continue
            record.display_name = record._get_variant_fuel_color_name()

    @api.model
    def _search_display_name(self, operator, value):
        """Internal helper to search display name."""
        res = super()._search_display_name(operator, value)
        if res is NotImplemented:
            return NotImplemented
        return [
            '|', '|', '|',
            ('name', operator, value),
            ('brand_id.name', operator, value),
            ('parent_model.name', operator, value),
            ('color', operator, value),
        ]

    @api.depends('company_id')
    def _compute_currency_id(self):
        """Compute currency."""
        default_currency = self.env.company.currency_id
        for model in self:
            model.currency_id = model.company_id.currency_id or default_currency

    @api.onchange('parent_model')
    def _onchange_parent_model(self):
        """Update dependent fields when parent model changes."""
        for model in self:
            if model.parent_model:
                model.brand_id = model.parent_model.brand_id
                model.vehicle_type = model.parent_model.vehicle_type
                model.vehicle_type_model_id = model.parent_model.vehicle_type_model_id
                model.has_airbags = model.parent_model.has_airbags
                model.category_id = model.parent_model.category_id
                if model.category_id:
                    model.seats = model.category_id.seats
                    model.doors = model.category_id.doors
                else:
                    model.seats = model.parent_model.seats
                    model.doors = model.parent_model.doors

    @api.depends('has_airbags', 'vehicle_type_model_id', 'vehicle_type_model_id.has_airbags')
    def _compute_supports_airbags(self):
        """Compute supports airbags."""
        for model in self:
            vtype = model.vehicle_type_model_id
            model.supports_airbags = bool(vtype.has_airbags if vtype else model.has_airbags)

    @api.depends('airbag_type_ids', 'has_airbags', 'vehicle_type_model_id', 'vehicle_type_model_id.has_airbags')
    def _compute_airbag_count(self):
        """Compute airbag count."""
        for model in self:
            vtype = model.vehicle_type_model_id
            supports = bool(vtype.has_airbags if vtype else model.has_airbags)
            model.airbag_count = len(model.airbag_type_ids) if (supports and model.has_airbags) else 0

    @api.onchange('has_airbags', 'vehicle_type_model_id')
    def _onchange_airbag_options(self):
        """Update dependent fields when airbag options changes."""
        for model in self:
            if not model.supports_airbags:
                model.has_airbags = False
                model.airbag_type_ids = [Command.clear()]
            elif not model.has_airbags:
                model.airbag_type_ids = [Command.clear()]

    @api.onchange('vehicle_type_model_id')
    def _onchange_vehicle_type_model_id(self):
        """Update dependent fields when vehicle type model changes."""
        for model in self:
            if not model.vehicle_type_model_id:
                continue
            model.vehicle_type = model.vehicle_type_model_id.vehicle_type or 'other'
            model.has_airbags = model.vehicle_type_model_id.has_airbags
            if model.safety_feature_ids:
                model.safety_feature_ids = model.safety_feature_ids.filtered(
                    lambda f: model.vehicle_type_model_id in f.vehicle_type_ids
                )
            if (
                model.category_id
                and model.category_id.vehicle_type_ids
                and model.vehicle_type_model_id not in model.category_id.vehicle_type_ids
            ):
                model.category_id = False

    @api.constrains('vehicle_type_model_id', 'category_id')
    def _check_category_matches_vehicle_type(self):
        """Validate constraints on category matches vehicle type."""
        for model in self:
            if (
                model.vehicle_type_model_id
                and model.category_id
                and model.category_id.vehicle_type_ids
                and model.vehicle_type_model_id not in model.category_id.vehicle_type_ids
            ):
                raise ValidationError(_(
                    'Vehicle Category "%s" is not valid for Vehicle Type "%s".',
                    model.category_id.name,
                    model.vehicle_type_model_id.display_name,
                ))

    @api.constrains('vehicle_type_model_id', 'safety_feature_ids')
    def _check_features_match_vehicle_type(self):
        """Validate constraints on features match vehicle type."""
        for model in self:
            if not model.vehicle_type_model_id or not model.safety_feature_ids:
                continue
            invalid = model.safety_feature_ids.filtered(
                lambda f: model.vehicle_type_model_id not in f.vehicle_type_ids
            )
            if invalid:
                raise ValidationError(_(
                    'Features (%s) are not supported for vehicle type %s.',
                    ', '.join(invalid.mapped('name')),
                    model.vehicle_type_model_id.display_name,
                ))

    @api.onchange('category_id')
    def _onchange_category_id(self):
        """Update dependent fields when category changes."""
        for model in self:
            if model.category_id:
                model.seats = model.category_id.seats
                model.doors = model.category_id.doors
            else:
                model.seats = 0
                model.doors = 0

    @api.onchange('default_fuel_type')
    def _onchange_default_fuel_type(self):
        """Clear inapplicable capacity field when switching between electric and fuel types."""
        for model in self:
            if model.default_fuel_type == 'electric':
                model.fuel_capacity = 0.0
            else:
                model.battery_capacity = 0.0

    @api.onchange('customization_possible')
    def _onchange_customization_possible(self):
        """Update dependent fields when customization possible changes."""
        for model in self:
            if not model.customization_possible:
                model.possible_customization_ids = [Command.clear()]

    @api.constrains('parent_model')
    def _check_parent_model_hierarchy(self):
        """Validate constraints on parent model hierarchy."""
        for model in self:
            if not model.parent_model:
                continue
            if model.parent_model == model:
                raise ValidationError(_('A vehicle model cannot be its own Parent Model.'))
            if model.parent_model.parent_model:
                raise ValidationError(_(
                    'Parent Model "%s" is already a child model. Only top-level models can be selected as Parent Model.',
                    model.parent_model.display_name,
                ))
            if model.child_model_ids:
                raise ValidationError(_(
                    'Model "%s" already has child models and cannot be converted into a child model.',
                    model.display_name,
                ))

    @api.constrains('fuel_capacity', 'battery_capacity', 'airbag_count')
    def _check_non_negative_specs(self):
        """Validate constraints on non negative specs."""
        for model in self:
            if model.fuel_capacity < 0:
                raise ValidationError(_('Fuel Capacity cannot be negative.'))
            if model.battery_capacity < 0:
                raise ValidationError(_('Battery Capacity cannot be negative.'))
            if model.airbag_count < 0:
                raise ValidationError(_('Number of Airbags cannot be negative.'))

    @api.constrains('base_list_price', 'parent_model')
    def _check_base_list_price(self):
        """Ensure Child Vehicle Models have a Base Ex-Showroom Price strictly greater than 0."""
        for model in self:
            if model.parent_model and (model.base_list_price or 0.0) <= 0:
                raise ValidationError(_(
                    'Base Ex-Showroom Price must be greater than 0 for Child Model "%s".',
                    model.display_name or model.name,
                ))
            if not model.parent_model and (model.base_list_price or 0.0) < 0:
                raise ValidationError(_('Base Ex-Showroom Price cannot be negative.'))

    def _get_vehicle_product_name(self):
        """Return product name matching CRM naming: Parent Model + Variant Name + Year + (Fuel Type, Color)."""
        self.ensure_one()
        if self.parent_model:
            return self._get_variant_fuel_color_name()
        return self.display_name or self.name

    @api.model
    def _demo_seed_stock_quantities(self, model_ids):
        """Seed initial showroom warehouse stock quantities for demo vehicle models."""
        company = self.env.company
        vehicles = self.env['fleet.vehicle'].sudo().search([
            ('model_id', 'in', model_ids),
            ('vehicle_role', '=', 'showroom_stock'),
        ])
        for vehicle in vehicles:
            vehicle._receive_into_showroom_stock(company)
        return True

    @api.model
    def _demo_seed_vendor_prices(self, entries):
        """Seed demo product.supplierinfo vendor pricelist rows for demo Child Vehicle Models."""
        SupplierInfo = self.env['product.supplierinfo'].sudo()
        for model_id, partner_id, price, delay, min_qty in entries:
            model = self.sudo().browse(model_id)
            if not model.exists() or not model.parent_model:
                continue
            product = model._ensure_vehicle_product()
            if not product or not product.product_tmpl_id:
                continue
            existing = SupplierInfo.search([
                ('product_tmpl_id', '=', product.product_tmpl_id.id),
                ('partner_id', '=', partner_id),
            ], limit=1)
            vals = {
                'partner_id': partner_id,
                'product_tmpl_id': product.product_tmpl_id.id,
                'product_id': product.id,
                'price': price,
                'delay': delay,
                'min_qty': min_qty,
                'company_id': model.company_id.id or self.env.company.id,
            }
            if existing:
                existing.write(vals)
            else:
                SupplierInfo.create(vals)
        return True

    def _get_default_vehicle_product(self):
        """Return an active vehicle product.product for a child model, creating/linking one if missing."""
        self.ensure_one()
        if not self.parent_model:
            return self.env['product.product']
        if self.product_id and self.product_id.active:
            return self.product_id
        if self.product_variant_ids:
            product = self.product_variant_ids[:1]
            if not self.product_id or not self.product_id.active:
                self.sudo().with_context(skip_model_variant_sync=True).write({'product_id': product.id})
            return product
        return self.sudo()._ensure_vehicle_product()

    def _ensure_vehicle_product(self):
        """Ensure linked vehicle product.product exists and stays synced for Child Models only."""
        self.ensure_one()
        if not self.parent_model:
            return self.env['product.product']
        ProductProduct = self.env['product.product'].sudo().with_context(
            skip_fleet_flag_lock=True,
            allow_vehicle_product_create=True,
        )
        product = (
            (self.product_id if self.product_id.active else False)
            or ProductProduct.search([('fleet_model_id', '=', self.id)], limit=1)
        )
        target_name = self._get_vehicle_product_name()
        parent_id = self.parent_model.id if self.parent_model else False

        if not product:
            product = ProductProduct.create({
                'name': target_name,
                'type': 'consu',
                'is_storable': True,
                'tracking': 'serial',
                'track_by_chassis_engine': True,
                'store_by': 'serial_engine',
                'is_vehicle': True,
                'is_vehicle_accessory': False,
                'sale_ok': True,
                'purchase_ok': True,
                'list_price': self.base_list_price or 0.0,
                'fleet_model_id': self.id,
                'parent_fleet_model_id': parent_id,
                'company_id': False,
            })
        else:
            updates = {}
            if product.name != target_name:
                updates['name'] = target_name
            if not product.is_vehicle:
                updates['is_vehicle'] = True
            if product.is_vehicle_accessory:
                updates['is_vehicle_accessory'] = False
            if product.type != 'consu':
                updates['type'] = 'consu'
            if not product.is_storable:
                updates['is_storable'] = True
            if product.tracking != 'serial':
                updates['tracking'] = 'serial'
            if product.store_by != 'serial_engine':
                updates['store_by'] = 'serial_engine'
            if product.fleet_model_id != self:
                updates['fleet_model_id'] = self.id
            if product.parent_fleet_model_id.id != parent_id:
                updates['parent_fleet_model_id'] = parent_id
            if self.base_list_price > 0 and product.list_price != self.base_list_price:
                updates['list_price'] = self.base_list_price
            if updates:
                product.with_context(
                    skip_fleet_flag_lock=True,
                    allow_vehicle_product_create=True,
                ).write(updates)

        if self.product_id != product:
            self.sudo().with_context(skip_model_variant_sync=True).write({'product_id': product.id})
        return product

    def _sync_model_variants(self, sync_removals=False):
        """Ensure each child vehicle model has a single synced product.product (never creating duplicates)."""
        for model in self.filtered('parent_model'):
            model._ensure_vehicle_product()
        return True

    def _sync_specs_to_vehicles(self, changed_model_fields):
        """Propagate updated model specification fields down to linked fleet.vehicle records."""
        sync_airbags = bool({'has_airbags', 'airbag_type_ids'} & set(changed_model_fields))
        spec_fields = [f for f in changed_model_fields if f in MODEL_SPEC_FIELD_MAP]
        if not spec_fields and not sync_airbags:
            return
        Vehicle = self.env['fleet.vehicle'].sudo()
        for model in self:
            vehicles = Vehicle.search([('model_id', '=', model.id)])
            if not vehicles:
                continue
            vehicle_vals = {
                MODEL_SPEC_FIELD_MAP[f]: model[f]
                for f in spec_fields
            }
            if 'has_airbags' in changed_model_fields:
                vehicle_vals['has_airbags'] = model.has_airbags
            if 'airbag_type_ids' in changed_model_fields:
                vehicle_vals['airbag_type_ids'] = [Command.set(model.airbag_type_ids.ids)]
            vehicles.with_context(skip_fleet_product_sync=True).write(vehicle_vals)

    @api.model_create_multi
    def create(self, vals_list):
        """Create records with automobile dealership defaults and validations."""
        VehicleType = self.env['fleet.vehicle.type']
        for vals in vals_list:
            if vals.get('parent_model'):
                parent = self.browse(vals['parent_model'])
                if parent.brand_id:
                    vals['brand_id'] = parent.brand_id.id
                if parent.vehicle_type:
                    vals['vehicle_type'] = parent.vehicle_type
                if parent.vehicle_type_model_id and not vals.get('vehicle_type_model_id'):
                    vals['vehicle_type_model_id'] = parent.vehicle_type_model_id.id
                if 'has_airbags' not in vals:
                    vals['has_airbags'] = parent.has_airbags
                vals['category_id'] = parent.category_id.id
            if vals.get('category_id'):
                category = self.env['fleet.vehicle.model.category'].browse(vals['category_id'])
                if category.exists():
                    if category.seats and not vals.get('seats'):
                        vals['seats'] = category.seats
                    if category.doors and not vals.get('doors'):
                        vals['doors'] = category.doors
            if vals.get('default_fuel_type') == 'electric':
                vals['fuel_capacity'] = 0.0
            elif 'default_fuel_type' in vals and vals.get('default_fuel_type') != 'electric':
                vals['battery_capacity'] = 0.0
            if vals.get('vehicle_type_model_id'):
                vtype = VehicleType.browse(vals['vehicle_type_model_id'])
                if vtype.exists():
                    vals['vehicle_type'] = vtype.vehicle_type or vals.get('vehicle_type') or 'other'
                    if 'has_airbags' not in vals:
                        vals['has_airbags'] = vtype.has_airbags
            elif vals.get('vehicle_type'):
                vtype = self._resolve_vehicle_type_model_by_code(vals['vehicle_type'])
                if vtype:
                    vals['vehicle_type_model_id'] = vtype.id
                    if 'has_airbags' not in vals:
                        vals['has_airbags'] = vtype.has_airbags
        models_rec = super().create(vals_list)
        for model in models_rec:
            if not model.supports_airbags and (model.has_airbags or model.airbag_type_ids):
                super(FleetVehicleModel, model).write({
                    'has_airbags': False,
                    'airbag_type_ids': [Command.clear()],
                })
            elif not model.has_airbags and model.airbag_type_ids:
                super(FleetVehicleModel, model).write({
                    'airbag_type_ids': [Command.clear()],
                })
        if not self.env.context.get('skip_model_variant_sync'):
            child_models = models_rec.filtered('parent_model')
            for model in child_models:
                model._ensure_vehicle_product()
            to_sync = child_models.filtered(lambda m: m.attribute_line_ids)
            if to_sync:
                to_sync._sync_model_variants(sync_removals=True)
        return models_rec

    def write(self, vals):
        """Update records while enforcing dealership workflow locks and syncs."""
        vals = dict(vals)
        if vals.get('parent_model'):
            parent = self.browse(vals['parent_model'])
            if parent.brand_id:
                vals['brand_id'] = parent.brand_id.id
            if parent.vehicle_type:
                vals['vehicle_type'] = parent.vehicle_type
            if parent.vehicle_type_model_id and 'vehicle_type_model_id' not in vals:
                vals['vehicle_type_model_id'] = parent.vehicle_type_model_id.id
            vals['category_id'] = parent.category_id.id
        if 'category_id' in vals:
            if vals['category_id']:
                category = self.env['fleet.vehicle.model.category'].browse(vals['category_id'])
                if category.exists():
                    vals['seats'] = category.seats
                    vals['doors'] = category.doors
            else:
                vals.setdefault('seats', 0)
                vals.setdefault('doors', 0)
        if 'default_fuel_type' in vals:
            if vals['default_fuel_type'] == 'electric':
                vals['fuel_capacity'] = 0.0
            else:
                vals['battery_capacity'] = 0.0
        if vals.get('vehicle_type_model_id'):
            vtype = self.env['fleet.vehicle.type'].browse(vals['vehicle_type_model_id'])
            if vtype.exists():
                vals.setdefault('vehicle_type', vtype.vehicle_type or 'other')
                vals.setdefault('has_airbags', vtype.has_airbags)
        res = super().write(vals)
        for model in self:
            if not model.supports_airbags and (model.has_airbags or model.airbag_type_ids):
                super(FleetVehicleModel, model).write({
                    'has_airbags': False,
                    'airbag_type_ids': [Command.clear()],
                })
            elif not model.has_airbags and model.airbag_type_ids:
                super(FleetVehicleModel, model).write({
                    'airbag_type_ids': [Command.clear()],
                })
        if not self.env.context.get('skip_model_variant_sync'):
            if {'brand_id', 'vehicle_type', 'vehicle_type_model_id', 'has_airbags', 'category_id'} & set(vals):
                for model in self.filtered(lambda m: not m.parent_model and m.child_model_ids):
                    child_updates = {}
                    if 'brand_id' in vals:
                        child_updates['brand_id'] = model.brand_id.id
                    if 'vehicle_type' in vals:
                        child_updates['vehicle_type'] = model.vehicle_type
                    if 'vehicle_type_model_id' in vals:
                        child_updates['vehicle_type_model_id'] = model.vehicle_type_model_id.id
                    if 'has_airbags' in vals:
                        child_updates['has_airbags'] = model.has_airbags
                    if 'category_id' in vals:
                        child_updates['category_id'] = model.category_id.id
                    if child_updates:
                        model.child_model_ids.with_context(skip_model_variant_sync=True).write(child_updates)
            child_models = self.filtered('parent_model')
            if 'attribute_line_ids' in vals and child_models:
                child_models._sync_model_variants(sync_removals=True)
            elif (CHILD_DISPLAY_INFO_FIELDS | {'base_list_price'}) & set(vals):
                for model in child_models:
                    model._ensure_vehicle_product()
                for parent in self.filtered(lambda m: not m.parent_model and m.child_model_ids):
                    for child in parent.child_model_ids:
                        child._ensure_vehicle_product()
        changed_spec_fields = set(vals) & (set(MODEL_SPEC_FIELD_MAP) | {'has_airbags', 'airbag_type_ids'})
        if changed_spec_fields:
            self._sync_specs_to_vehicles(changed_spec_fields)
        return res

    def action_model_vehicle(self):
        """Execute workflow action: model vehicle."""
        self.ensure_one()
        domain = self._get_model_vehicles_domain()
        return {
            'name': _('Vehicles'),
            'type': 'ir.actions.act_window',
            'res_model': 'fleet.vehicle',
            'view_mode': 'kanban,list,form',
            'domain': domain,
            'context': {
                'default_parent_model_id': self.parent_model.id if self.parent_model else self.id,
                'default_model_id': self.id if self.parent_model else False,
            },
        }

    def action_view_child_models(self):
        """Open window action for child models."""
        self.ensure_one()
        return {
            'name': _('Child Models'),
            'type': 'ir.actions.act_window',
            'res_model': 'fleet.vehicle.model',
            'view_mode': 'list,form',
            'domain': [('parent_model', '=', self.id)],
            'context': {
                'default_parent_model': self.id,
                'default_brand_id': self.brand_id.id,
                'default_vehicle_type': self.vehicle_type,
                'default_vehicle_type_model_id': self.vehicle_type_model_id.id,
                'default_has_airbags': self.has_airbags,
                'default_category_id': self.category_id.id,
            },
        }

    def action_view_product_quants(self):
        """Open window action for product quants."""
        self.ensure_one()
        product = self._ensure_vehicle_product()
        if not product:
            return False
        if self.env.user.has_group('stock.group_stock_user'):
            return product.action_open_quants()
        return self.action_view_product()

    def action_view_product(self):
        """Open window action for product."""
        self.ensure_one()
        product = self._ensure_vehicle_product()
        variants = self.product_variant_ids or product
        if not variants:
            return False
        if len(variants) == 1:
            return {
                'name': _('Vehicle Product'),
                'type': 'ir.actions.act_window',
                'res_model': 'product.product',
                'res_id': variants.id,
                'view_mode': 'form',
            }
        return {
            'name': _('Vehicle Products'),
            'type': 'ir.actions.act_window',
            'res_model': 'product.product',
            'view_mode': 'list,form',
            'domain': [('fleet_model_id', '=', self.id)],
        }

    @api.depends('purchase_order_ids')
    def _compute_purchase_order_count(self):
        for model in self:
            model.purchase_order_count = len(model.purchase_order_ids)

    def action_view_purchase_orders(self):
        """Open Purchase Orders created from this Child Vehicle Model."""
        self.ensure_one()
        orders = self.purchase_order_ids
        if len(orders) == 1:
            return {
                'name': _('Purchase Order'),
                'type': 'ir.actions.act_window',
                'res_model': 'purchase.order',
                'res_id': orders.id,
                'view_mode': 'form',
            }
        return {
            'name': _('Purchase Orders'),
            'type': 'ir.actions.act_window',
            'res_model': 'purchase.order',
            'view_mode': 'list,form',
            'domain': [('id', 'in', orders.ids)],
        }

    def action_create_purchase_order(self, supplierinfo=False):
        """Create a Draft Purchase Order (RFQ) for this Child Vehicle Model using its Product Vendor (product.supplierinfo)."""
        self.ensure_one()
        if not (
            self.env.su
            or self.env.user.has_group('automobile_sales.group_automobile_inventory_manager')
            or self.env.user.has_group('purchase.group_purchase_user')
            or self.env.user.has_group('automobile_sales.group_automobile_admin')
            or self.env.user.has_group('base.group_system')
        ):
            raise AccessError(_(
                'Only an Inventory Manager, Purchase User, or Dealership Administrator can create a Purchase Order.'
            ))
        if not self.parent_model:
            raise UserError(_('Purchase Orders can only be created from a Child Vehicle Model.'))

        company = self.company_id or self.env.company
        product = self._ensure_vehicle_product() or self.product_id or self._get_default_vehicle_product()
        if not product:
            raise UserError(_('No Vehicle Product is configured for Child Model %s.', self.display_name))

        sinfo = supplierinfo
        if not sinfo and product.seller_ids:
            sinfo = (
                product.seller_ids.filtered(lambda s: not s.company_id or s.company_id == company)[:1]
                or product.seller_ids[:1]
            )
        vendor = sinfo.partner_id if sinfo else (self.vendors[:1] or self.env['res.partner'])
        cost_price = sinfo.price if sinfo else 0.0
        qty = max(sinfo.min_qty or 1.0, 1.0) if sinfo else 1.0
        currency = sinfo.currency_id if (sinfo and sinfo.currency_id) else company.currency_id

        if not vendor:
            raise UserError(_(
                'Please add a Vendor in the "Vendors" tab of Child Model %s before creating a Purchase Order.',
                self.display_name,
            ))

        line_vals = {
            'product_id': product.id,
            'product_qty': qty,
            'name': product.display_name,
        }
        if cost_price > 0:
            line_vals['price_unit'] = cost_price

        po_vals = {
            'partner_id': vendor.id,
            'company_id': company.id,
            'currency_id': currency.id,
            'origin': self.display_name,
            'automobile_fleet_model_id': self.id,
            'order_line': [Command.create(line_vals)],
        }
        po = self.env['purchase.order'].with_company(company).create(po_vals)
        return {
            'name': _('Purchase Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'purchase.order',
            'res_id': po.id,
            'view_mode': 'form',
        }


class ProductSupplierinfo(models.Model):
    """Automobile dealership extensions for product.supplierinfo."""

    _inherit = 'product.supplierinfo'

    @api.constrains('price')
    def _check_non_negative_vehicle_supplier_price(self):
        for rec in self:
            is_vehicle = bool(
                (rec.product_id and rec.product_id.is_vehicle)
                or (rec.product_tmpl_id and any(rec.product_tmpl_id.sudo().product_variant_ids.mapped('is_vehicle')))
            )
            if is_vehicle and rec.price < 0:
                raise ValidationError(_('Vendor Purchase Price cannot be negative.'))

    def action_create_purchase_order(self):
        """Create a Purchase Order directly from a Vehicle Model's Vendors tab row."""
        self.ensure_one()
        Model = self.env['fleet.vehicle.model']
        fleet_model = False
        if self.env.context.get('fleet_model_id'):
            fleet_model = Model.browse(self.env.context['fleet_model_id']).exists()
        if not fleet_model and self.product_id and self.product_id.fleet_model_id:
            fleet_model = self.product_id.fleet_model_id
        if not fleet_model and self.product_tmpl_id:
            fleet_model = self.product_tmpl_id.sudo().product_variant_ids.mapped('fleet_model_id')[:1]
        if not fleet_model:
            raise UserError(_('No Child Vehicle Model is linked to this product vendor line.'))
        return fleet_model.action_create_purchase_order(supplierinfo=self)

    def _sync_fleet_model_vendors(self, templates=None):
        """Keep fleet.vehicle.model.vendors synchronized with product.supplierinfo partners."""
        templates = templates if templates is not None else self.mapped('product_tmpl_id')
        if not templates:
            return
        variants = templates.sudo().mapped('product_variant_ids').filtered('fleet_model_id')
        fleet_models = variants.mapped('fleet_model_id')
        for model in fleet_models.filtered(lambda m: m.exists()):
            tmpl = model.product_id.product_tmpl_id
            partner_ids = tmpl.sudo().seller_ids.mapped('partner_id').ids if tmpl else []
            model.sudo().with_context(skip_model_variant_sync=True).write({
                'vendors': [Command.set(partner_ids)],
            })

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._sync_fleet_model_vendors()
        return records

    def write(self, vals):
        old_templates = self.mapped('product_tmpl_id')
        res = super().write(vals)
        if {'partner_id', 'product_tmpl_id', 'product_id'} & set(vals):
            self._sync_fleet_model_vendors(templates=old_templates | self.mapped('product_tmpl_id'))
        return res

    def unlink(self):
        templates = self.mapped('product_tmpl_id')
        res = super().unlink()
        self._sync_fleet_model_vendors(templates=templates)
        return res
