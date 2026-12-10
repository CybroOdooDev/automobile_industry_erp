# -*- coding: utf-8 -*-

from odoo import Command, api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class AutomobileSafetyFeature(models.Model):
    _name = 'automobile.safety.feature'
    _description = 'Vehicle Safety Feature'
    _order = 'name'

    name = fields.Char(string='Safety Feature', required=True, translate=True)
    color = fields.Integer(string='Color')

    _name_unique = models.Constraint(
        'unique(name)',
        'Safety Feature name must be unique.',
    )


class FleetVehicle(models.Model):
    _inherit = 'fleet.vehicle'

    customer_id = fields.Many2one(
        'res.partner',
        string='Customer',
        tracking=True,
        check_company=True,
        help='Customer associated with this vehicle.',
    )
    vehicle_role = fields.Selection(
        selection=[
            ('catalog_spec', 'Variant Specification (Pre-Order Catalog)'),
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
    airbag_count = fields.Integer(
        string='Airbags',
        related='model_id.airbag_count',
        store=True,
        readonly=True,
    )
    safety_feature_ids = fields.Many2many(
        'automobile.safety.feature',
        related='model_id.safety_feature_ids',
        string='Safety Features',
        readonly=True,
    )
    product_tmpl_id = fields.Many2one(
        'product.template',
        string='Vehicle Product Model',
        related='model_id.product_tmpl_id',
        store=True,
        readonly=True,
    )
    product_id = fields.Many2one(
        'product.product',
        string='Vehicle Product Variant',
        domain="[('is_vehicle', '=', True)]",
        copy=False,
        tracking=True,
        index=True,
    )
    lot_id = fields.Many2one(
        'stock.lot',
        string='VIN / Serial Lot',
        copy=False,
        tracking=True,
        check_company=True,
    )
    sale_order_id = fields.Many2one(
        'sale.order',
        string='Assigned Sales Order',
        copy=False,
        tracking=True,
        check_company=True,
    )
    trade_in_id = fields.Many2one(
        'automobile.trade.in',
        string='Trade-In Evaluation',
        copy=False,
        tracking=True,
    )
    stock_qty_available = fields.Float(
        string='Variant On Hand (Showroom)',
        compute='_compute_stock_qty_available',
    )

    @api.depends('model_id', 'category_id', 'category_id.seats')
    def _compute_seats(self):
        super()._compute_seats()
        for vehicle in self:
            if vehicle.category_id and vehicle.category_id.seats:
                vehicle.seats = vehicle.category_id.seats

    @api.depends('model_id', 'category_id', 'category_id.doors')
    def _compute_doors(self):
        super()._compute_doors()
        for vehicle in self:
            if vehicle.category_id and vehicle.category_id.doors:
                vehicle.doors = vehicle.category_id.doors

    @api.depends('model_id')
    def _compute_model_extra_specs(self):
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

    @api.constrains('vin_sn', 'product_id', 'company_id', 'active')
    def _check_unique_vin_per_product(self):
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
        self.ensure_one()
        company = self.company_id or self.env.company
        pairs = []

        def _get_attr(field_name, xmlid, default_name):
            attr = company[field_name] or self.env.ref(f'automobile_sales.{xmlid}', raise_if_not_found=False)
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
            pairs.append((_get_attr('automobile_fuel_attribute_id', 'attr_vehicle_fuel', 'Fuel Type'), fuel_labels.get(self.fuel_type, self.fuel_type)))
        if self.transmission:
            trans_labels = dict(self._fields['transmission']._description_selection(self.env))
            pairs.append((_get_attr('automobile_transmission_attribute_id', 'attr_vehicle_transmission', 'Transmission'), trans_labels.get(self.transmission, self.transmission)))
        if self.color and self.color.strip():
            pairs.append((_get_attr('automobile_color_attribute_id', 'attr_vehicle_color', 'Color'), self.color.strip()))
        return pairs

    def _sync_product_variant(self, preserve_explicit_product=False):
        """Resolve product.product variant on shared product.template and sync price/VIN lot."""
        AttrVal = self.env['product.attribute.value'].sudo()
        PTAL = self.env['product.template.attribute.line'].sudo()
        PTAV = self.env['product.template.attribute.value'].sudo()

        for vehicle in self:
            if not vehicle.model_id or vehicle.vehicle_role == 'internal_fleet':
                continue
            tmpl = vehicle.model_id._ensure_vehicle_product_template()

            if preserve_explicit_product and vehicle.product_id and vehicle.product_id.product_tmpl_id == tmpl:
                variant = vehicle.product_id
            else:
                pairs = vehicle._get_variant_attribute_pairs()
                if not pairs and vehicle.product_id and vehicle.product_id.product_tmpl_id == tmpl:
                    variant = vehicle.product_id
                elif not pairs and not tmpl.attribute_line_ids:
                    variant = tmpl.product_variant_ids[:1]
                else:
                    attr_to_val = {}
                    for attr, val_name in pairs:
                        val = AttrVal.search([
                            ('attribute_id', '=', attr.id),
                            ('name', '=ilike', val_name),
                        ], limit=1)
                        if not val:
                            val = AttrVal.create({'attribute_id': attr.id, 'name': val_name})
                        attr_to_val[attr] = val

                    for line in tmpl.attribute_line_ids:
                        if line.attribute_id not in attr_to_val:
                            std_val = AttrVal.search([
                                ('attribute_id', '=', line.attribute_id.id),
                                ('name', '=', _('Standard')),
                            ], limit=1)
                            if not std_val:
                                std_val = AttrVal.create({'attribute_id': line.attribute_id.id, 'name': _('Standard')})
                            attr_to_val[line.attribute_id] = std_val

                    for attr, val in attr_to_val.items():
                        line = PTAL.search([
                            ('product_tmpl_id', '=', tmpl.id),
                            ('attribute_id', '=', attr.id),
                        ], limit=1)
                        if line:
                            if val not in line.value_ids:
                                line.write({'value_ids': [Command.link(val.id)]})
                        else:
                            PTAL.create({
                                'product_tmpl_id': tmpl.id,
                                'attribute_id': attr.id,
                                'value_ids': [Command.link(val.id)],
                            })

                    ptav_ids = []
                    for attr, val in attr_to_val.items():
                        ptav = PTAV.search([
                            ('product_tmpl_id', '=', tmpl.id),
                            ('attribute_id', '=', attr.id),
                            ('product_attribute_value_id', '=', val.id),
                        ], limit=1)
                        if ptav:
                            ptav_ids.append(ptav.id)
                    combination = PTAV.browse(ptav_ids)
                    variant = tmpl._get_variant_for_combination(combination)
                    if not variant:
                        variant = tmpl._create_product_variant(combination)

            if variant:
                if vehicle.car_value > 0 and vehicle.vehicle_role in ('catalog_spec', 'showroom_stock', 'demo_test_drive'):
                    if tmpl.list_price <= 0:
                        tmpl.sudo().write({'list_price': vehicle.car_value})
                    if variant.fleet_catalog_price != vehicle.car_value:
                        variant.sudo().write({'fleet_catalog_price': vehicle.car_value})
                if vehicle.product_id != variant:
                    vehicle.with_context(skip_fleet_product_sync=True).write({'product_id': variant.id})
                if vehicle.vin_sn and vehicle.vehicle_role == 'showroom_stock':
                    vehicle._ensure_vin_lot()

    def _ensure_vin_lot(self):
        self.ensure_one()
        if not self.vin_sn or not self.product_id:
            return False
        Lot = self.env['stock.lot'].sudo()
        company = self.company_id or self.env.company
        lot = Lot.search([
            ('name', '=', self.vin_sn),
            ('product_id', '=', self.product_id.id),
            ('company_id', 'in', [company.id, False]),
        ], limit=1)
        if not lot:
            lot = Lot.create({
                'name': self.vin_sn,
                'product_id': self.product_id.id,
                'company_id': company.id,
            })
        if self.lot_id != lot:
            self.with_context(skip_fleet_product_sync=True).write({'lot_id': lot.id})
        if company.automobile_auto_create_fleet_stock and self.vehicle_role == 'showroom_stock':
            self._receive_lot_into_showroom_stock(lot, company)
        return lot

    def _receive_lot_into_showroom_stock(self, lot, company):
        self.ensure_one()
        Quant = self.env['stock.quant'].sudo()
        warehouse = self.env['stock.warehouse'].sudo().search([('company_id', '=', company.id)], limit=1)
        if not warehouse:
            return
        existing = Quant.search([
            ('product_id', '=', self.product_id.id),
            ('lot_id', '=', lot.id),
            ('quantity', '>', 0),
        ], limit=1)
        if not existing:
            Quant.with_context(inventory_mode=True).create({
                'product_id': self.product_id.id,
                'location_id': warehouse.lot_stock_id.id,
                'lot_id': lot.id,
                'inventory_quantity': 1.0,
            }).action_apply_inventory()

    @api.model
    def _normalize_fleet_vals(self, vals):
        if 'license_plate' in vals and isinstance(vals['license_plate'], str):
            vals['license_plate'] = vals['license_plate'].strip() or False
        if 'vin_sn' in vals and isinstance(vals['vin_sn'], str):
            vals['vin_sn'] = vals['vin_sn'].strip() or False
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        cleaned = [self._normalize_fleet_vals(dict(vals)) for vals in vals_list]
        vehicles = super().create(cleaned)
        if not self.env.context.get('skip_fleet_product_sync'):
            eligible_roles = ('catalog_spec', 'showroom_stock', 'demo_test_drive')
            for vehicle, vals in zip(vehicles, cleaned):
                if vehicle.model_id and vehicle.vehicle_role in eligible_roles:
                    vehicle._sync_product_variant(preserve_explicit_product=bool(vals.get('product_id')))
        return vehicles

    def write(self, vals):
        vals = self._normalize_fleet_vals(dict(vals))
        res = super().write(vals)
        if not self.env.context.get('skip_fleet_product_sync'):
            triggers = {'model_id', 'fuel_type', 'transmission', 'color', 'car_value', 'vin_sn', 'vehicle_role', 'product_id'}
            if triggers & set(vals):
                preserve = bool('product_id' in vals)
                self.filtered(
                    lambda v: v.model_id and v.vehicle_role in ('catalog_spec', 'showroom_stock', 'demo_test_drive')
                )._sync_product_variant(preserve_explicit_product=preserve)
        return res

    def action_sync_product_variant(self):
        for vehicle in self:
            if not vehicle.model_id:
                raise UserError(_('Please select a Vehicle Model before syncing its Product Variant.'))
            vehicle._sync_product_variant()
        return True

    def action_receive_into_stock(self):
        for vehicle in self:
            if vehicle.vehicle_role != 'showroom_stock':
                raise UserError(_('Only Showroom Stock vehicles can be received into inventory.'))
            if not vehicle.vin_sn:
                raise UserError(_('Please enter a VIN / Chassis Number before receiving %s into stock.', vehicle.display_name))
            vehicle._sync_product_variant()
            lot = vehicle._ensure_vin_lot()
            vehicle._receive_lot_into_showroom_stock(lot, vehicle.company_id or self.env.company)
        return True

    def action_view_product_variant(self):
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

    def action_view_sale_order(self):
        self.ensure_one()
        return {
            'name': _('Sales Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'sale.order',
            'res_id': self.sale_order_id.id,
            'view_mode': 'form',
        }
