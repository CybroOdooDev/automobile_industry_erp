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
    airbag_count = fields.Integer(
        string='Airbags',
        tracking=True,
        help='Number of airbags equipped in this vehicle model (e.g. 2, 6, 7).',
    )
    safety_feature_ids = fields.Many2many(
        'automobile.safety.feature',
        'fleet_vehicle_model_safety_feature_rel',
        'model_id',
        'feature_id',
        string='Safety Features',
        tracking=True,
        help='Safety features installed on this vehicle model (e.g. Airbags, ABS, EBD, ESC, ADAS).',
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


    @api.depends('child_model_ids')
    def _compute_child_model_count(self):
        for model in self:
            model.child_model_count = len(model.child_model_ids)

    @api.depends('product_variant_ids', 'product_id')
    def _compute_product_variant_count(self):
        for model in self:
            count = len(model.product_variant_ids)
            model.product_variant_count = count or (1 if model.product_id else 0)

    @api.depends(
        'name',
        'brand_id.name',
        'parent_model.name',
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
    )
    def _compute_display_name(self):
        fuel_labels = dict(self._fields['default_fuel_type']._description_selection(self.env))
        trans_labels = dict(self._fields['transmission']._description_selection(self.env))
        drive_labels = dict(self._fields['drive_type']._description_selection(self.env))

        for record in self:
            if not record.parent_model:
                name = record.name or ''
                if record.brand_id.name:
                    name = f'{record.brand_id.name} / {name}'
                record.display_name = name
                continue

            parts = []
            if record.brand_id.name:
                parts.append(record.brand_id.name)
            if record.parent_model.name:
                parts.append(record.parent_model.name)
            if record.name:
                parts.append(record.name)
            base_name = ' / '.join(parts)

            info = []
            if record.model_year:
                info.append(str(record.model_year))
            if record.default_fuel_type:
                info.append(fuel_labels.get(record.default_fuel_type, record.default_fuel_type))
            if record.transmission:
                info.append(trans_labels.get(record.transmission, record.transmission))
            if record.drive_type:
                info.append(drive_labels.get(record.drive_type, record.drive_type))
            if record.color:
                info.append(record.color)
            if record.seats:
                info.append(f'{record.seats} Seats')
            if record.doors:
                info.append(f'{record.doors} Doors')
            if record.fuel_capacity:
                info.append(f'{record.fuel_capacity:g}L')
            if record.power_unit == 'horsepower' and record.horsepower:
                info.append(f'{record.horsepower:g} hp')
            elif record.power:
                info.append(f'{record.power:g} kW')

            record.display_name = f"{base_name} ({', '.join(info)})" if info else base_name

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
                model.category_id = model.parent_model.category_id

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
        """Return product name: 'Model Name - Parent Model' for child models, standard display name for parents."""
        self.ensure_one()
        if self.parent_model:
            parent_label = self.parent_model.display_name or self.parent_model.name
            return f'{self.name} - {parent_label}'
        return self.display_name or self.name

    def _get_default_vehicle_product(self):
        """Return an active vehicle product.product for this model, creating/linking one if missing."""
        self.ensure_one()
        if self.product_id and self.product_id.active:
            return self.product_id
        if self.product_variant_ids:
            product = self.product_variant_ids[:1]
            if not self.product_id or not self.product_id.active:
                self.sudo().with_context(skip_model_variant_sync=True).write({'product_id': product.id})
            return product
        return self.sudo()._ensure_vehicle_product()

    def _ensure_vehicle_product(self):
        """Ensure linked vehicle product.product exists and stays synced."""
        self.ensure_one()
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
        for model in self:
            base_product = model._ensure_vehicle_product()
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
        spec_fields = [f for f in changed_model_fields if f in MODEL_SPEC_FIELD_MAP]
        if not spec_fields:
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
            vehicles.with_context(skip_fleet_product_sync=True).write(vehicle_vals)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('parent_model'):
                parent = self.browse(vals['parent_model'])
                if parent.brand_id:
                    vals['brand_id'] = parent.brand_id.id
                if parent.vehicle_type:
                    vals['vehicle_type'] = parent.vehicle_type
                if not vals.get('category_id') and parent.category_id:
                    vals['category_id'] = parent.category_id.id
        models_rec = super().create(vals_list)
        if not self.env.context.get('skip_model_variant_sync'):
            for model in models_rec:
                model._ensure_vehicle_product()
            to_sync = models_rec.filtered(lambda m: m.attribute_line_ids)
            if to_sync:
                to_sync._sync_model_variants(sync_removals=True)
        return models_rec

    def write(self, vals):
        if vals.get('parent_model'):
            parent = self.browse(vals['parent_model'])
            vals = dict(vals)
            if parent.brand_id:
                vals['brand_id'] = parent.brand_id.id
            if parent.vehicle_type:
                vals['vehicle_type'] = parent.vehicle_type
        res = super().write(vals)
        if not self.env.context.get('skip_model_variant_sync'):
            if {'brand_id', 'vehicle_type'} & set(vals):
                for model in self.filtered(lambda m: not m.parent_model and m.child_model_ids):
                    child_updates = {}
                    if 'brand_id' in vals:
                        child_updates['brand_id'] = model.brand_id.id
                    if 'vehicle_type' in vals:
                        child_updates['vehicle_type'] = model.vehicle_type
                    if child_updates:
                        model.child_model_ids.with_context(skip_model_variant_sync=True).write(child_updates)
            if 'attribute_line_ids' in vals:
                self._sync_model_variants(sync_removals=True)
            elif (CHILD_DISPLAY_INFO_FIELDS | {'base_list_price'}) & set(vals):
                for model in self:
                    model._ensure_vehicle_product()
                    if not model.parent_model and model.child_model_ids:
                        for child in model.child_model_ids:
                            child._ensure_vehicle_product()
        changed_spec_fields = set(vals) & set(MODEL_SPEC_FIELD_MAP)
        if changed_spec_fields:
            self._sync_specs_to_vehicles(changed_spec_fields)
        return res

    def action_view_child_models(self):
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
