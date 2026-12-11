# -*- coding: utf-8 -*-

from odoo import fields, models


class RepairOrder(models.Model):
    _inherit = 'repair.order'

    automobile_pdi_id = fields.Many2one(
        'automobile.pdi',
        string='Failed PDI Inspection',
        copy=False,
        tracking=True,
    )
    automobile_sale_order_id = fields.Many2one(
        'sale.order',
        string='Automobile Sales Order',
        copy=False,
        tracking=True,
    )

    def action_repair_done(self):
        pdi_repairs = self.filtered('automobile_pdi_id')
        temporarily_unreserved = self.env['stock.picking']
        for repair in pdi_repairs:
            picking = repair.automobile_pdi_id.picking_id or repair.picking_id
            if picking and picking.state == 'assigned':
                picking.sudo().do_unreserve()
                temporarily_unreserved |= picking

        res = super().action_repair_done()

        for picking in temporarily_unreserved:
            picking.sudo().action_assign()

        for repair in pdi_repairs.filtered(lambda r: r.state == 'done'):
            old_pdi = repair.automobile_pdi_id
            old_pdi.sudo()._create_followup_pdi(
                reason='repair_completed',
                source_label=repair.name,
            )
        return res
