# -*- coding: utf-8 -*-

import itertools

from odoo import Command, api, fields, models, _
from odoo.exceptions import ValidationError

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
    'power',
    'horsepower',
    'power_unit',
}

class FleetVehicleModelAttributeLine(models.Model):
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
        for line in self:
            line.value_ids = line.value_ids.filtered(lambda v: v.attribute_id == line.attribute_id)


class FleetVehicleModel(models.Model):
    _inherit = 'fleet.vehicle.model'

    brand_id = fields.Many2one(required=False)
    is_vehicle_type = fields.Boolean(
        string='Is Vehicle Type',
        default=False,
        tracking=True,
        help='Check to treat this record as a Vehicle Type definition rather than a commercial vehicle model.',
    )
    vehicle_type_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Vehicle Type',
        domain="[('is_vehicle_type', '=', True)]",
        tracking=True,
        help='Select the Vehicle Type managed under Vehicle Types.',
    )
    has_airbags = fields.Boolean(
        string='Supports Airbags',
        default=False,
        tracking=True,
        help='Enable if vehicles of this type or model support airbags.',
    )
    supports_airbags = fields.Boolean(
        string='Supports Airbags',
        compute='_compute_supports_airbags',
    )
    road_tax_rate = fields.Float(
        string='Road Tax Rate (%)',
        default=0.0,
        tracking=True,
        help='Percentage of Ex-Showroom Price applied as Road Tax on quotations for this vehicle type.',
    )
    parent_model = fields.Many2one(
        'fleet.vehicle.model',
        string='Parent Model',
        domain="[('parent_model', '=', False), ('is_vehicle_type', '=', False), ('id', '!=', id)]",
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
    )
    attribute_line_ids = fields.One2many(
        'fleet.vehicle.model.attribute.line',
        'model_id',
        string='Variant Attributes',
        copy=True,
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
    )
    frame_size = fields.Float(
        string='Frame Size',
        tracking=True,
    )
    fuel_capacity = fields.Float(
        string='Fuel Capacity (L)',
        tracking=True,
        help='Fuel tank capacity in liters (or battery capacity in kWh for electric vehicles).',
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


    @api.model
    def _resolve_vehicle_type_model_by_code(self, code):
        if not code:
            return self.env['fleet.vehicle.model']
        return self.sudo().search([
            ('is_vehicle_type', '=', True),
            ('vehicle_type', '=', code),
        ], order='id asc', limit=1)

    @api.model
    def _default_vehicle_type_model_id(self):
        if self.env.context.get('default_is_vehicle_type'):
            return False
        vtype = self.env.ref('automobile_sales.vehicle_type_car', raise_if_not_found=False)
        if vtype:
            return vtype.id
        found = self._resolve_vehicle_type_model_by_code('car')
        return found.id if found else False

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        if (
            'vehicle_type_model_id' in fields_list
            and not vals.get('vehicle_type_model_id')
            and not vals.get('is_vehicle_type')
            and not self.env.context.get('default_is_vehicle_type')
        ):
            default_id = self._default_vehicle_type_model_id()
            if default_id:
                vals['vehicle_type_model_id'] = default_id
        return vals

    @api.model
    def _backfill_vehicle_type_models(self):
        missing = self.sudo().search([
            ('is_vehicle_type', '=', False),
            ('vehicle_type_model_id', '=', False),
        ])
        for rec in missing:
            vtype = self._resolve_vehicle_type_model_by_code(rec.vehicle_type or 'car')
            if vtype:
                rec.with_context(skip_model_variant_sync=True).write({
                    'vehicle_type_model_id': vtype.id,
                    'has_airbags': vtype.has_airbags,
                })
        return True

    def init(self):
        self._backfill_vehicle_type_models()

    @api.depends('child_model_ids')
    def _compute_child_model_count(self):
        for model in self:
            model.child_model_count = len(model.child_model_ids.filtered(lambda m: not m.is_vehicle_type))

    def _get_target_vehicle_stage_ids(self):
        stage_xmlids = (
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
        Vehicle = self.env['fleet.vehicle']
        stage_ids = self._get_target_vehicle_stage_ids()
        for model in self:
            if model.is_vehicle_type:
                model.vehicle_count = 0
                continue
            model.vehicle_count = Vehicle.search_count(model._get_model_vehicles_domain(stage_ids))

    @api.depends('product_variant_ids', 'product_id')
    def _compute_product_variant_count(self):
        for model in self:
            count = len(model.product_variant_ids)
            model.product_variant_count = count or (1 if model.product_id else 0)

    def _get_variant_fuel_color_name(self):
        """Return Brand / Parent Model + Variant Name + Year + (Fuel Type, Color) for CRM and product.product naming."""
        self.ensure_one()
        if self.is_vehicle_type:
            return self.name or ''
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
        'is_vehicle_type',
        'brand_id.name',
        'parent_model.name',
        'parent_model.brand_id.name',
        'model_year',
        'default_fuel_type',
        'color',
    )
    def _compute_display_name(self):
        for record in self:
            if record.is_vehicle_type:
                record.display_name = record.name or ''
                continue
            if not record.parent_model:
                name = record.name or ''
                if record.brand_id.name:
                    name = f'{record.brand_id.name} / {name}'
                record.display_name = name
                continue
            record.display_name = record._get_variant_fuel_color_name()

    @api.model
    def _search_display_name(self, operator, value):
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
        default_currency = self.env.company.currency_id
        for model in self:
            model.currency_id = model.company_id.currency_id or default_currency

    @api.onchange('parent_model')
    def _onchange_parent_model(self):
        for model in self:
            if model.parent_model:
                model.brand_id = model.parent_model.brand_id
                model.vehicle_type = model.parent_model.vehicle_type
                model.vehicle_type_model_id = model.parent_model.vehicle_type_model_id
                model.has_airbags = model.parent_model.has_airbags
                model.category_id = model.parent_model.category_id

    @api.depends('is_vehicle_type', 'has_airbags', 'vehicle_type_model_id', 'vehicle_type_model_id.has_airbags')
    def _compute_supports_airbags(self):
        for model in self:
            if model.is_vehicle_type:
                model.supports_airbags = bool(model.has_airbags)
            else:
                vtype = model.vehicle_type_model_id
                model.supports_airbags = bool(vtype.has_airbags if vtype else model.has_airbags)

    @api.depends('is_vehicle_type', 'airbag_type_ids', 'has_airbags', 'vehicle_type_model_id', 'vehicle_type_model_id.has_airbags')
    def _compute_airbag_count(self):
        for model in self:
            if model.is_vehicle_type:
                model.airbag_count = 0
                continue
            vtype = model.vehicle_type_model_id
            supports = bool(vtype.has_airbags if vtype else model.has_airbags)
            model.airbag_count = len(model.airbag_type_ids) if (supports and model.has_airbags) else 0

    @api.onchange('has_airbags', 'vehicle_type_model_id')
    def _onchange_airbag_options(self):
        for model in self:
            if model.is_vehicle_type:
                continue
            if not model.supports_airbags:
                model.has_airbags = False
                model.airbag_type_ids = [Command.clear()]
            elif not model.has_airbags:
                model.airbag_type_ids = [Command.clear()]

    @api.onchange('vehicle_type_model_id')
    def _onchange_vehicle_type_model_id(self):
        for model in self:
            if model.is_vehicle_type or not model.vehicle_type_model_id:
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

    @api.constrains('road_tax_rate')
    def _check_road_tax_rate(self):
        for model in self:
            if model.road_tax_rate < 0.0:
                raise ValidationError(_('Road Tax Rate (%) cannot be negative.'))

    @api.constrains('is_vehicle_type', 'vehicle_type_model_id', 'category_id')
    def _check_category_matches_vehicle_type(self):
        for model in self:
            if (
                not model.is_vehicle_type
                and model.vehicle_type_model_id
                and model.category_id
                and model.category_id.vehicle_type_ids
                and model.vehicle_type_model_id not in model.category_id.vehicle_type_ids
            ):
                raise ValidationError(_(
                    'Vehicle Category "%s" is not valid for Vehicle Type "%s".',
                    model.category_id.name,
                    model.vehicle_type_model_id.display_name,
                ))

    @api.constrains('brand_id', 'is_vehicle_type')
    def _check_brand_required_for_models(self):
        for model in self:
            if not model.is_vehicle_type and not model.brand_id:
                raise ValidationError(_('Manufacturer is required for Vehicle Model %s.', model.name or ''))

    @api.constrains('is_vehicle_type', 'vehicle_type_model_id', 'safety_feature_ids')
    def _check_features_match_vehicle_type(self):
        for model in self:
            if model.is_vehicle_type or not model.vehicle_type_model_id or not model.safety_feature_ids:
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
        for model in self:
            if model.category_id:
                if model.category_id.seats:
                    model.seats = model.category_id.seats
                if model.category_id.doors:
                    model.doors = model.category_id.doors

    @api.onchange('customization_possible')
    def _onchange_customization_possible(self):
        for model in self:
            if not model.customization_possible:
                model.possible_customization_ids = [Command.clear()]

    @api.constrains('parent_model')
    def _check_parent_model_hierarchy(self):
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

    @api.constrains('fuel_capacity', 'airbag_count')
    def _check_non_negative_specs(self):
        for model in self:
            if model.fuel_capacity < 0:
                raise ValidationError(_('Fuel Capacity cannot be negative.'))
            if model.airbag_count < 0:
                raise ValidationError(_('Number of Airbags cannot be negative.'))

    def _get_vehicle_product_name(self):
        """Return product name matching CRM naming: Parent Model + Variant Name + Year + (Fuel Type, Color)."""
        self.ensure_one()
        if self.parent_model:
            return self._get_variant_fuel_color_name()
        return self.display_name or self.name

    def _get_default_vehicle_product(self):
        """Return an active vehicle product.product for a child model, creating/linking one if missing."""
        self.ensure_one()
        if self.is_vehicle_type or not self.parent_model:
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
        if self.is_vehicle_type or not self.parent_model:
            return self.env['product.product']
        ProductProduct = self.env['product.product'].sudo().with_context(skip_fleet_flag_lock=True)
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
            if product.fleet_model_id != self:
                updates['fleet_model_id'] = self.id
            if product.parent_fleet_model_id.id != parent_id:
                updates['parent_fleet_model_id'] = parent_id
            if self.base_list_price > 0 and product.list_price != self.base_list_price:
                updates['list_price'] = self.base_list_price
            if updates:
                product.with_context(skip_fleet_flag_lock=True).write(updates)

        if self.product_id != product:
            self.sudo().with_context(skip_model_variant_sync=True).write({'product_id': product.id})
        return product

    def _sync_model_variants(self, sync_removals=False):
        """Sync fleet.vehicle.model.attribute.line into product.product variants."""
        PTAL = self.env['product.template.attribute.line'].sudo()
        PTAV = self.env['product.template.attribute.value'].sudo()
        for model in self.filtered(lambda m: not m.is_vehicle_type and m.parent_model):
            base_product = model._ensure_vehicle_product()
            if not base_product:
                continue
            tmpl = base_product.product_tmpl_id
            parent_id = model.parent_model.id if model.parent_model else False
            desired = {}
            for line in model.attribute_line_ids.sorted('sequence'):
                if line.attribute_id and line.value_ids:
                    desired[line.attribute_id.id] = line.value_ids.ids

            for attr_id, val_ids in desired.items():
                ptal = PTAL.search([
                    ('product_tmpl_id', '=', tmpl.id),
                    ('attribute_id', '=', attr_id),
                ], limit=1)
                if ptal:
                    if set(ptal.value_ids.ids) != set(val_ids):
                        ptal.write({'value_ids': [Command.set(val_ids)]})
                else:
                    PTAL.create({
                        'product_tmpl_id': tmpl.id,
                        'attribute_id': attr_id,
                        'value_ids': [Command.set(val_ids)],
                    })

            if sync_removals:
                stale = tmpl.attribute_line_ids.filtered(lambda l: l.attribute_id.id not in desired)
                if stale:
                    stale.unlink()

            active_lines = tmpl.attribute_line_ids.filtered(
                lambda l: l.product_template_value_ids.filtered('ptav_active')
            )
            if active_lines:
                value_lists = [l.product_template_value_ids.filtered('ptav_active') for l in active_lines]
                for combo_tuple in itertools.product(*value_lists):
                    combination = PTAV.browse([ptav.id for ptav in combo_tuple])
                    variant = tmpl._get_variant_for_combination(combination)
                    if not variant or not variant.active:
                        tmpl._create_product_variant(combination)

            tmpl.invalidate_recordset(['product_variant_ids', 'product_variant_id'])
            if tmpl.product_variant_ids:
                tmpl.product_variant_ids.sudo().with_context(skip_fleet_flag_lock=True).write({
                    'is_vehicle': True,
                    'is_vehicle_accessory': False,
                    'fleet_model_id': model.id,
                    'parent_fleet_model_id': parent_id,
                })
            if tmpl.product_variant_id and model.product_id != tmpl.product_variant_id:
                model.sudo().with_context(skip_model_variant_sync=True).write({
                    'product_id': tmpl.product_variant_id.id,
                })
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
        for vals in vals_list:
            if vals.get('is_vehicle_type'):
                vals.setdefault('vehicle_type_model_id', False)
                continue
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
                if not vals.get('category_id') and parent.category_id:
                    vals['category_id'] = parent.category_id.id
            if vals.get('vehicle_type_model_id'):
                vtype = self.browse(vals['vehicle_type_model_id'])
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
        for model in models_rec.filtered(lambda m: not m.is_vehicle_type):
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
            child_models = models_rec.filtered(lambda m: not m.is_vehicle_type and m.parent_model)
            for model in child_models:
                model._ensure_vehicle_product()
            to_sync = child_models.filtered(lambda m: m.attribute_line_ids)
            if to_sync:
                to_sync._sync_model_variants(sync_removals=True)
        return models_rec

    def write(self, vals):
        vals = dict(vals)
        if vals.get('parent_model') and not vals.get('is_vehicle_type'):
            parent = self.browse(vals['parent_model'])
            if parent.brand_id:
                vals['brand_id'] = parent.brand_id.id
            if parent.vehicle_type:
                vals['vehicle_type'] = parent.vehicle_type
            if parent.vehicle_type_model_id and 'vehicle_type_model_id' not in vals:
                vals['vehicle_type_model_id'] = parent.vehicle_type_model_id.id
        if vals.get('vehicle_type_model_id'):
            vtype = self.browse(vals['vehicle_type_model_id'])
            if vtype.exists():
                vals.setdefault('vehicle_type', vtype.vehicle_type or 'other')
                vals.setdefault('has_airbags', vtype.has_airbags)
        res = super().write(vals)
        for model in self.filtered(lambda m: not m.is_vehicle_type):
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
            if {'brand_id', 'vehicle_type', 'vehicle_type_model_id', 'has_airbags'} & set(vals):
                for model in self.filtered(lambda m: not m.is_vehicle_type and not m.parent_model and m.child_model_ids):
                    child_updates = {}
                    if 'brand_id' in vals:
                        child_updates['brand_id'] = model.brand_id.id
                    if 'vehicle_type' in vals:
                        child_updates['vehicle_type'] = model.vehicle_type
                    if 'vehicle_type_model_id' in vals:
                        child_updates['vehicle_type_model_id'] = model.vehicle_type_model_id.id
                    if 'has_airbags' in vals:
                        child_updates['has_airbags'] = model.has_airbags
                    if child_updates:
                        model.child_model_ids.with_context(skip_model_variant_sync=True).write(child_updates)
            normal_models = self.filtered(lambda m: not m.is_vehicle_type)
            child_models = normal_models.filtered('parent_model')
            if 'attribute_line_ids' in vals and child_models:
                child_models._sync_model_variants(sync_removals=True)
            elif (CHILD_DISPLAY_INFO_FIELDS | {'base_list_price'}) & set(vals):
                for model in child_models:
                    model._ensure_vehicle_product()
                for parent in normal_models.filtered(lambda m: not m.parent_model and m.child_model_ids):
                    for child in parent.child_model_ids:
                        child._ensure_vehicle_product()
        changed_spec_fields = set(vals) & (set(MODEL_SPEC_FIELD_MAP) | {'has_airbags', 'airbag_type_ids'})
        if changed_spec_fields:
            self.filtered(lambda m: not m.is_vehicle_type)._sync_specs_to_vehicles(changed_spec_fields)
        return res

    def action_model_vehicle(self):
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
        self.ensure_one()
        return {
            'name': _('Child Models'),
            'type': 'ir.actions.act_window',
            'res_model': 'fleet.vehicle.model',
            'view_mode': 'list,form',
            'domain': [('parent_model', '=', self.id), ('is_vehicle_type', '=', False)],
            'context': {
                'default_parent_model': self.id,
                'default_brand_id': self.brand_id.id,
                'default_vehicle_type': self.vehicle_type,
                'default_vehicle_type_model_id': self.vehicle_type_model_id.id,
                'default_has_airbags': self.has_airbags,
                'default_category_id': self.category_id.id,
            },
        }

    def action_sync_product_variants(self):
        self._sync_model_variants(sync_removals=True)
        return True

    def action_view_product(self):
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
