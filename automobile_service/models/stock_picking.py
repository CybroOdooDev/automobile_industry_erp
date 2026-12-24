# -*- coding: utf-8 -*-

from odoo import fields, models


class StockPicking(models.Model):
    """Initialize brand-new vehicle free service schedules when automobile delivery completes."""

    _inherit = 'stock.picking'

    def button_validate(self):
        auto_deliveries = self.filtered('is_automobile_delivery')
        res = super().button_validate()
        today = fields.Date.context_today(self)
        for picking in auto_deliveries.filtered(lambda p: p.state == 'done'):
            vehicle = picking.sale_id.fleet_vehicle_id
            if vehicle:
                vehicle.sudo()._initialize_free_service_schedule(vehicle.acquisition_date or today)
        return res
