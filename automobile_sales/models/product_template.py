# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    is_vehicle = fields.Boolean(
        string='Is Automobile Vehicle',
        tracking=True,
        help='Enable for vehicle models sold in the dealership ERP.',
    )
    is_vehicle_accessory = fields.Boolean(
        string='Is Vehicle Accessory',
        tracking=True,
    )
    fleet_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Fleet Vehicle Model',
        copy=False,
        ondelete='set null',
        tracking=True,
    )
    fleet_vehicle_ids = fields.One2many(
        'fleet.vehicle',
        'product_tmpl_id',
        string='Fleet Vehicles',
    )
    fleet_vehicle_count = fields.Integer(
        string='Fleet Units',
        compute='_compute_fleet_vehicle_count',
    )

    def _compute_fleet_vehicle_count(self):
        for rec in self:
            rec.fleet_vehicle_count = len(rec.fleet_vehicle_ids)

    def action_view_fleet_vehicles(self):
        self.ensure_one()
        return {
            'name': _('Fleet Vehicles'),
            'type': 'ir.actions.act_window',
            'res_model': 'fleet.vehicle',
            'view_mode': 'kanban,list,form',
            'domain': [('product_tmpl_id', '=', self.id)],
            'context': {
                'default_model_id': self.fleet_model_id.id if self.fleet_model_id else False,
            },
        }

    @api.onchange('is_vehicle')
    def _onchange_is_vehicle(self):
        for rec in self:
            if rec.is_vehicle:
                rec.is_vehicle_accessory = False

    @api.onchange('is_vehicle_accessory')
    def _onchange_is_vehicle_accessory(self):
        for rec in self:
            if rec.is_vehicle_accessory:
                rec.is_vehicle = False

    @api.constrains('is_vehicle', 'is_vehicle_accessory', 'type')
    def _check_automobile_flags(self):
        for rec in self:
            if rec.is_vehicle and rec.is_vehicle_accessory:
                raise ValidationError(_('A product cannot be both a Vehicle and an Accessory.'))
            if (rec.is_vehicle or rec.is_vehicle_accessory) and rec.type != 'consu':
                raise ValidationError(_('Vehicle and Accessory flags require Product Type = Goods.'))


class ProductProduct(models.Model):
    _inherit = 'product.product'

    fleet_catalog_price = fields.Float(
        string='Fleet Variant Price',
        copy=False,
        help='Exact per-variant Ex-Showroom price synced from Fleet Vehicle (car_value).',
    )

    @api.depends('list_price', 'price_extra', 'fleet_catalog_price', 'product_tmpl_id.is_vehicle')
    def _compute_product_lst_price(self):
        super()._compute_product_lst_price()
        for product in self:
            if product.product_tmpl_id.is_vehicle and product.fleet_catalog_price > 0:
                product.lst_price = product.fleet_catalog_price
