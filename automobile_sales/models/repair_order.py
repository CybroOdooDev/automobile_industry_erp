# -*- coding: utf-8 -*-

from odoo import api, fields, models


class RepairOrder(models.Model):
    """Extend Repair Order to link failed PDIs and HSRP plate fitment jobs."""

    _inherit = 'repair.order'

    automobile_pdi_id = fields.Many2one(
        'automobile.pdi',
        string='Failed PDI Inspection',
        copy=False,
        tracking=True,
        help='Failed PDI inspection that triggered this repair order.',
    )
    automobile_license_plate_id = fields.Many2one(
        'automobile.license.plate',
        string='License Plate (HSRP)',
        copy=False,
        tracking=True,
        help='HSRP license plate record associated with this plate fitment repair.',
    )
    automobile_sale_order_id = fields.Many2one(
        'sale.order',
        string='Automobile Sales Order',
        copy=False,
        tracking=True,
        help='Dealership sales order linked to this vehicle repair.',
    )

    @api.model
    def _resolve_repair_lot(self, product, fleet_vehicle=False, picking=False, company=False):
        """Return or create the serial/lot record required for serial-tracked vehicle repairs."""
        Lot = self.env['stock.lot'].sudo()
        if not product or product.tracking not in ('lot', 'serial'):
            return Lot
        company = company or self.env.company
        if picking:
            lot = picking.move_line_ids.filtered(
                lambda ml: ml.product_id == product and ml.lot_id
            )[:1].lot_id
            if lot:
                return lot
        if fleet_vehicle and fleet_vehicle.lot_id and fleet_vehicle.lot_id.product_id == product:
            return fleet_vehicle.lot_id
        if fleet_vehicle and fleet_vehicle.vin_sn:
            lot = Lot.search([
                ('product_id', '=', product.id),
                '|',
                ('name', '=', fleet_vehicle.vin_sn),
                ('chassis_number', '=', fleet_vehicle.vin_sn),
                ('company_id', 'in', [company.id, False]),
            ], limit=1)
            if lot:
                return lot
        lot = Lot.search([
            ('product_id', '=', product.id),
            ('company_id', 'in', [company.id, False]),
        ], order='id desc', limit=1)
        if lot:
            return lot
        serial_name = (
            (fleet_vehicle.vin_sn if fleet_vehicle and fleet_vehicle.vin_sn else False)
            or self.env['ir.sequence'].sudo().next_by_code('stock.lot.serial')
            or f'VIN-{product.id}'
        )
        lot_vals = {
            'name': serial_name,
            'product_id': product.id,
            'company_id': company.id,
        }
        if product.is_serial_engine_tracked:
            engine_no = (
                (fleet_vehicle.engine_number if fleet_vehicle and fleet_vehicle.engine_number else False)
                or f'ENG-{serial_name}'
            )
            lot_vals['chassis_number'] = serial_name
            lot_vals['engine_number'] = engine_no
        return Lot.with_company(company).create(lot_vals)

    def action_repair_done(self):
        """Complete linked repairs and trigger follow-up PDI or HSRP affixation."""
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
        if not self.env.context.get('skip_plate_sync'):
            for repair in plate_repairs.filtered(lambda r: r.state == 'done'):
                plate = repair.automobile_license_plate_id
                if plate.state in ('ordered', 'received') and (
                    not plate.rto_id or plate.rto_state in ('registered', 'completed')
                ):
                    plate.sudo().with_context(skip_repair_sync=True).action_affix_plate()
        return res
