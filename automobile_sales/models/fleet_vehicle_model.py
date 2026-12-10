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

    currency_id = fields.Many2one(
        'res.currency',
        string='Currency',
        compute='_compute_currency_id',
    )
    base_list_price = fields.Monetary(
        string='Base Ex-Showroom Price',
        currency_field='currency_id',
        tracking=True,
        help='Default sales price applied to the linked Product Template and new vehicle variants.',
    )
    product_tmpl_id = fields.Many2one(
        'product.template',
        string='Sales Product Template',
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
        related='product_tmpl_id.product_variant_ids',
        string='Vehicle Product Variants',
        readonly=False,
    )
    product_variant_count = fields.Integer(
        string='Variants',
        related='product_tmpl_id.product_variant_count',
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
    customization_details = fields.Text(
        string='Customization Notes / Options',
        tracking=True,
        help='Additional customisation options possible for this model (e.g. dual-tone roof, interior trim, alloy upgrades).',
    )

    @api.depends('company_id')
    def _compute_currency_id(self):
        default_currency = self.env.company.currency_id
        for model in self:
            model.currency_id = model.company_id.currency_id or default_currency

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
                model.customization_details = False

    @api.constrains('fuel_capacity', 'airbag_count')
    def _check_non_negative_specs(self):
        for model in self:
            if model.fuel_capacity < 0:
                raise ValidationError(_('Fuel Capacity cannot be negative.'))
            if model.airbag_count < 0:
                raise ValidationError(_('Number of Airbags cannot be negative.'))

    def _ensure_vehicle_product_template(self):
        """Return linked vehicle product.template or create one with serial lot tracking."""
        self.ensure_one()
        ProductTemplate = self.env['product.template'].sudo()
        tmpl = self.product_tmpl_id or ProductTemplate.search([('fleet_model_id', '=', self.id)], limit=1)
        if not tmpl:
            tmpl = ProductTemplate.create({
                'name': self.display_name or self.name,
                'type': 'consu',
                'is_storable': True,
                'tracking': 'serial',
                'is_vehicle': True,
                'sale_ok': True,
                'purchase_ok': True,
                'list_price': self.base_list_price or 0.0,
                'fleet_model_id': self.id,
                'company_id': False,
            })
        else:
            updates = {}
            if not tmpl.is_vehicle:
                updates['is_vehicle'] = True
            if tmpl.type != 'consu':
                updates['type'] = 'consu'
            if not tmpl.is_storable:
                updates['is_storable'] = True
            if tmpl.tracking != 'serial':
                updates['tracking'] = 'serial'
            if tmpl.fleet_model_id != self:
                updates['fleet_model_id'] = self.id
            if self.base_list_price > 0 and tmpl.list_price != self.base_list_price:
                updates['list_price'] = self.base_list_price
            if updates:
                tmpl.write(updates)
        if self.product_tmpl_id != tmpl:
            self.sudo().with_context(skip_model_variant_sync=True).write({'product_tmpl_id': tmpl.id})
        return tmpl

    def _sync_model_variants(self, sync_removals=False):
        """Sync fleet.vehicle.model.attribute.line into product.template & instantiate all variants."""
        PTAL = self.env['product.template.attribute.line'].sudo()
        PTAV = self.env['product.template.attribute.value'].sudo()
        for model in self:
            tmpl = model._ensure_vehicle_product_template()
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
        models_rec = super().create(vals_list)
        if not self.env.context.get('skip_model_variant_sync'):
            to_sync = models_rec.filtered(lambda m: m.attribute_line_ids or m.base_list_price > 0)
            if to_sync:
                to_sync._sync_model_variants(sync_removals=True)
        return models_rec

    def write(self, vals):
        res = super().write(vals)
        if not self.env.context.get('skip_model_variant_sync'):
            if 'attribute_line_ids' in vals:
                self._sync_model_variants(sync_removals=True)
            elif {'base_list_price', 'name', 'brand_id'} & set(vals):
                to_sync = self.filtered(lambda m: m.product_tmpl_id or m.attribute_line_ids or m.base_list_price > 0)
                if to_sync:
                    to_sync._sync_model_variants(sync_removals=False)
        changed_spec_fields = set(vals) & set(MODEL_SPEC_FIELD_MAP)
        if changed_spec_fields:
            self._sync_specs_to_vehicles(changed_spec_fields)
        return res

    def action_sync_product_variants(self):
        self._sync_model_variants(sync_removals=True)
        return True

    def action_view_product_template(self):
        self.ensure_one()
        tmpl = self._ensure_vehicle_product_template()
        return {
            'name': _('Vehicle Product & Variants'),
            'type': 'ir.actions.act_window',
            'res_model': 'product.template',
            'res_id': tmpl.id,
            'view_mode': 'form',
        }
