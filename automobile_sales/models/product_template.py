# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class ProductTemplate(models.Model):
    """Automobile dealership extensions for product.template."""

    _inherit = 'product.template'

    def copy(self, default=None):
        """Handle copy."""
        if not self.env.context.get('allow_vehicle_product_create') and any(
            tmpl.sudo().product_variant_ids.filtered('is_vehicle') for tmpl in self
        ):
            raise UserError(_(
                'Vehicle products cannot be duplicated. Create a new Child Vehicle Model instead.'
            ))
        return super().copy(default=default)

    def write(self, vals):
        """Update records while enforcing dealership workflow locks and syncs."""
        if not self.env.context.get('skip_vehicle_serial_sync') and (
            ('store_by' in vals and vals['store_by'] != 'serial')
            or ('tracking' in vals and vals['tracking'] != 'serial')
            or ('is_storable' in vals and not vals['is_storable'])
        ):
            vehicle_tmpls = self.filtered(
                lambda t: any(t.sudo().product_variant_ids.mapped('is_vehicle'))
                and (vals.get('type') or t.type) == 'consu'
            )
            if vehicle_tmpls:
                forced_vals = dict(vals)
                forced_vals['is_storable'] = True
                forced_vals['tracking'] = 'serial'
                if 'store_by' in forced_vals:
                    forced_vals['store_by'] = 'serial'
                other_tmpls = self - vehicle_tmpls
                res = super(ProductTemplate, vehicle_tmpls.with_context(skip_vehicle_serial_sync=True)).write(forced_vals)
                if other_tmpls:
                    super(ProductTemplate, other_tmpls).write(vals)
                return res
        return super().write(vals)


class ProductProduct(models.Model):
    """Automobile dealership extensions for product.product."""

    _inherit = 'product.product'

    is_vehicle = fields.Boolean(
        string='Is Automobile Vehicle',
        tracking=True,
        help='Enable for vehicle models sold in the dealership ERP.',
    )
    is_vehicle_accessory = fields.Boolean(
        string='Is Vehicle Accessory',
        tracking=True,
        help='Indicates whether is vehicle accessory is enabled or active.',
    )
    parent_fleet_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Parent Vehicle Model',
        domain="[('parent_model', '=', False)]",
        copy=False,
        ondelete='set null',
        tracking=True,
        help='Parent Vehicle Model linked to this record.',
    )
    fleet_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Child Vehicle Model',
        domain="[('parent_model', '!=', False), ('parent_model', '=?', parent_fleet_model_id), '|', ('product_id', '=', False), ('product_id', '=', id)]",
        copy=False,
        ondelete='set null',
        tracking=True,
        help='Child Vehicle Model linked to this record.',
    )
    fleet_vehicle_ids = fields.One2many(
        'fleet.vehicle',
        'product_id',
        string='Fleet Vehicles',
        help='Related fleet vehicles associated with this record.',
    )
    fleet_vehicle_count = fields.Integer(
        string='Fleet Units',
        compute='_compute_fleet_vehicle_count',
        help='Fleet Units value recorded for this record.',
    )
    fleet_catalog_price = fields.Float(
        string='Fleet Variant Price',
        copy=False,
        help='Exact per-variant Ex-Showroom price synced from Fleet Vehicle (car_value).',
    )

    def _compute_fleet_vehicle_count(self):
        """Compute fleet vehicle count."""
        for rec in self:
            rec.fleet_vehicle_count = len(rec.fleet_vehicle_ids)

    def action_view_fleet_vehicles(self):
        """Open window action for fleet vehicles."""
        self.ensure_one()
        return {
            'name': _('Fleet Vehicles'),
            'type': 'ir.actions.act_window',
            'res_model': 'fleet.vehicle',
            'view_mode': 'kanban,list,form',
            'domain': [('product_id', '=', self.id)],
            'context': {
                'default_parent_model_id': self.parent_fleet_model_id.id if self.parent_fleet_model_id else False,
                'default_model_id': self.fleet_model_id.id if self.fleet_model_id else False,
                'default_product_id': self.id,
            },
        }

    @api.onchange('parent_fleet_model_id')
    def _onchange_parent_fleet_model_id(self):
        """Update dependent fields when parent fleet model changes."""
        for rec in self:
            if rec.fleet_model_id and rec.fleet_model_id.parent_model != rec.parent_fleet_model_id:
                rec.fleet_model_id = False

    @api.onchange('fleet_model_id')
    def _onchange_fleet_model_id(self):
        """Update dependent fields when fleet model changes."""
        for rec in self:
            if rec.fleet_model_id:
                if rec.fleet_model_id.parent_model:
                    rec.parent_fleet_model_id = rec.fleet_model_id.parent_model
                rec.is_vehicle = True
                rec.is_vehicle_accessory = False
                rec.is_storable = True
                rec.tracking = 'serial'
                rec.store_by = 'serial'

    @api.onchange('is_vehicle')
    def _onchange_is_vehicle(self):
        """Update dependent fields when is vehicle changes."""
        for rec in self:
            if rec.is_vehicle:
                rec.is_vehicle_accessory = False
                rec.is_storable = True
                rec.tracking = 'serial'
                rec.store_by = 'serial'

    @api.onchange('store_by', 'tracking', 'is_storable')
    def _onchange_vehicle_store_by(self):
        """Update dependent fields when vehicle store by changes."""
        for rec in self:
            if rec.is_vehicle:
                rec.is_storable = True
                rec.tracking = 'serial'
                rec.store_by = 'serial'

    @api.onchange('is_vehicle_accessory')
    def _onchange_is_vehicle_accessory(self):
        """Update dependent fields when is vehicle accessory changes."""
        for rec in self:
            if rec.is_vehicle_accessory:
                rec.is_vehicle = False

    def init(self):
        """Handle init."""
        vehicle_products = self.sudo().with_context(active_test=False).search([
            ('is_vehicle', '=', True),
            ('type', '=', 'consu'),
            '|', ('is_storable', '=', False), ('tracking', '!=', 'serial'),
        ])
        if vehicle_products:
            vehicle_products.mapped('product_tmpl_id').sudo().write({
                'is_storable': True,
                'tracking': 'serial',
            })

    @api.constrains('is_vehicle', 'is_vehicle_accessory', 'type', 'is_storable', 'tracking', 'parent_fleet_model_id', 'fleet_model_id', 'active')
    def _check_automobile_flags(self):
        """Validate constraints on automobile flags."""
        for rec in self:
            if rec.is_vehicle and rec.is_vehicle_accessory:
                raise ValidationError(_('A product cannot be both a Vehicle and an Accessory.'))
            if (rec.is_vehicle or rec.is_vehicle_accessory) and rec.type != 'consu':
                raise ValidationError(_('Vehicle and Accessory flags require Product Type = Goods.'))
            if rec.is_vehicle and (not rec.is_storable or rec.tracking != 'serial' or rec.store_by != 'serial'):
                raise ValidationError(_(
                    'Vehicle products must always be tracked by Unique Serial Number.'
                ))
            if rec.is_vehicle and rec.active:
                if not rec.parent_fleet_model_id or not rec.fleet_model_id:
                    raise ValidationError(_(
                        'Parent Vehicle Model and Child Vehicle Model are required when Is Automobile Vehicle is enabled.'
                    ))
                if rec.fleet_model_id.parent_model != rec.parent_fleet_model_id:
                    raise ValidationError(_(
                        'Child Vehicle Model "%s" does not belong to Parent Vehicle Model "%s".',
                        rec.fleet_model_id.display_name,
                        rec.parent_fleet_model_id.display_name,
                    ))

    @api.constrains('fleet_model_id', 'active')
    def _check_unique_product_per_child_model(self):
        """Validate constraints on unique product per child model."""
        for rec in self.filtered(lambda p: p.fleet_model_id and p.active):
            child_model = rec.fleet_model_id
            if not child_model.parent_model:
                raise ValidationError(_(
                    'Only a Child Vehicle Model can be linked to a vehicle product (%s is a Parent Model).',
                    child_model.display_name,
                ))
            existing = self.sudo().search([
                ('id', '!=', rec.id),
                ('fleet_model_id', '=', child_model.id),
                ('active', '=', True),
            ], limit=1)
            if existing:
                raise ValidationError(_(
                    'Child Vehicle Model "%s" already has a product (%s). '
                    'You cannot create a new product for this child vehicle.',
                    child_model.display_name,
                    existing.display_name,
                ))
            if child_model.product_id and child_model.product_id.active and child_model.product_id != rec:
                raise ValidationError(_(
                    'Child Vehicle Model "%s" already has a product (%s). '
                    'You cannot create a new product for this child vehicle.',
                    child_model.display_name,
                    child_model.product_id.display_name,
                ))

    def copy(self, default=None):
        """Handle copy."""
        if not self.env.context.get('allow_vehicle_product_create') and any(self.mapped('is_vehicle')):
            raise UserError(_(
                'Vehicle products cannot be duplicated. Create a new Child Vehicle Model instead.'
            ))
        return super().copy(default=default)

    @api.model_create_multi
    def create(self, vals_list):
        """Create records with automobile dealership defaults and validations."""
        if not self.env.context.get('allow_vehicle_product_create'):
            for vals in vals_list:
                if vals.get('is_vehicle') or vals.get('fleet_model_id') or vals.get('parent_fleet_model_id'):
                    raise UserError(_(
                        'Vehicle products cannot be created directly. '
                        'Please create a Child Vehicle Model instead.'
                    ))
        prepared = []
        FleetModel = self.env['fleet.vehicle.model'].sudo()
        for vals in vals_list:
            item = dict(vals)
            if item.get('fleet_model_id'):
                if 'is_vehicle' not in item:
                    item['is_vehicle'] = True
                if not item.get('parent_fleet_model_id'):
                    child = FleetModel.browse(item['fleet_model_id'])
                    if child.exists() and child.parent_model:
                        item['parent_fleet_model_id'] = child.parent_model.id
            if item.get('is_vehicle') and item.get('type', 'consu') == 'consu':
                item['is_storable'] = True
                item['tracking'] = 'serial'
                item['store_by'] = 'serial'
            prepared.append(item)
        products = super().create(prepared)
        for prod in products.filtered(lambda p: p.fleet_model_id and p.active and not p.fleet_model_id.product_id):
            prod.fleet_model_id.sudo().with_context(skip_model_variant_sync=True).write({'product_id': prod.id})
        return products

    def write(self, vals):
        """Update records while enforcing dealership workflow locks and syncs."""
        if not self.env.context.get('allow_vehicle_product_create'):
            if vals.get('is_vehicle') and any(not rec.is_vehicle for rec in self):
                raise UserError(_(
                    'Products cannot be converted into Vehicle Products directly. '
                    'Please create a Child Vehicle Model instead.'
                ))
            if 'fleet_model_id' in vals or 'parent_fleet_model_id' in vals:
                for rec in self:
                    if (
                        ('fleet_model_id' in vals and (vals['fleet_model_id'] or False) != (rec.fleet_model_id.id or False))
                        or ('parent_fleet_model_id' in vals and (vals['parent_fleet_model_id'] or False) != (rec.parent_fleet_model_id.id or False))
                    ):
                        raise UserError(_(
                            'Vehicle model links are managed automatically from the Child Vehicle Model and cannot be edited directly.'
                        ))
        if (
            not self.env.su
            and not self.env.context.get('skip_fleet_flag_lock')
            and ('is_vehicle' in vals or 'is_vehicle_accessory' in vals)
        ):
            for rec in self.filtered('fleet_model_id'):
                if ('is_vehicle' in vals and bool(vals['is_vehicle']) != bool(rec.is_vehicle)) or (
                    'is_vehicle_accessory' in vals and bool(vals['is_vehicle_accessory']) != bool(rec.is_vehicle_accessory)
                ):
                    raise ValidationError(_(
                        'Is Automobile Vehicle and Is Vehicle Accessory are read-only when a Vehicle Model is linked.'
                    ))
        vals = dict(vals)
        if vals.get('fleet_model_id'):
            if 'is_vehicle' not in vals:
                vals['is_vehicle'] = True
            if 'parent_fleet_model_id' not in vals:
                child = self.env['fleet.vehicle.model'].sudo().browse(vals['fleet_model_id'])
                if child.exists() and child.parent_model:
                    vals['parent_fleet_model_id'] = child.parent_model.id

        setting_vehicle_true = vals.get('is_vehicle') is True
        unsetting_vehicle = 'is_vehicle' in vals and not vals['is_vehicle']
        non_serial_tracking_write = (
            ('store_by' in vals and vals['store_by'] != 'serial')
            or ('tracking' in vals and vals['tracking'] != 'serial')
            or ('is_storable' in vals and not vals['is_storable'])
        )

        if not self.env.context.get('skip_vehicle_serial_sync') and setting_vehicle_true:
            consu_recs = self.filtered(lambda p: (vals.get('type') or p.type) == 'consu')
            other_recs = self - consu_recs
            if consu_recs:
                forced_vals = dict(vals)
                forced_vals['is_storable'] = True
                forced_vals['tracking'] = 'serial'
                forced_vals['store_by'] = 'serial'
                res = super(ProductProduct, consu_recs.with_context(skip_vehicle_serial_sync=True)).write(forced_vals)
                if other_recs:
                    super(ProductProduct, other_recs).write(vals)
            else:
                res = super().write(vals)
        elif not self.env.context.get('skip_vehicle_serial_sync') and not unsetting_vehicle and non_serial_tracking_write:
            vehicle_recs = self.filtered(lambda p: p.is_vehicle and (vals.get('type') or p.type) == 'consu')
            other_recs = self - vehicle_recs
            if vehicle_recs:
                forced_vals = dict(vals)
                forced_vals['is_storable'] = True
                forced_vals['tracking'] = 'serial'
                if 'store_by' in forced_vals:
                    forced_vals['store_by'] = 'serial'
                res = super(ProductProduct, vehicle_recs.with_context(skip_vehicle_serial_sync=True)).write(forced_vals)
                if other_recs:
                    super(ProductProduct, other_recs).write(vals)
            else:
                res = super().write(vals)
        else:
            res = super().write(vals)

        for prod in self.filtered(lambda p: p.fleet_model_id and p.active and not p.fleet_model_id.product_id):
            prod.fleet_model_id.sudo().with_context(skip_model_variant_sync=True).write({'product_id': prod.id})
        return res

    @api.depends('list_price', 'price_extra', 'fleet_catalog_price', 'is_vehicle')
    def _compute_product_lst_price(self):
        """Compute product lst price."""
        super()._compute_product_lst_price()
        for product in self:
            if product.is_vehicle and product.fleet_catalog_price > 0:
                product.lst_price = product.fleet_catalog_price
