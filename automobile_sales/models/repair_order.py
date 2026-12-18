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
    automobile_license_plate_id = fields.Many2one(
        'automobile.license.plate',
        string='License Plate (HSRP)',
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
        plate_repairs = self.filtered('automobile_license_plate_id')
        temporarily_unreserved = self.env['stock.picking']
        for repair in (pdi_repairs | plate_repairs):
            picking = (
                (repair.automobile_pdi_id.picking_id if repair.automobile_pdi_id else False)
                or repair.picking_id
                or (
                    repair.automobile_sale_order_id.picking_ids.filtered(
                        lambda p: p.picking_type_code == 'outgoing' and p.state not in ('done', 'cancel')
                    )[:1]
                    if repair.automobile_sale_order_id
                    else False
                )
            )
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
        for repair in plate_repairs.filtered(lambda r: r.state == 'done'):
            plate = repair.automobile_license_plate_id
            if plate.state in ('ordered', 'received') and plate.rto_state in ('registered', 'completed'):
                plate.sudo().action_affix_plate()
        return res
