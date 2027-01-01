# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError


class StockLot(models.Model):
    """Automobile serial extensions storing unique Engine Number and vehicle link."""

    _inherit = 'stock.lot'

    chassis_number = fields.Char(
        string='Chassis No.',
        copy=False,
        index=True,
        tracking=True,
        help='Unique chassis number provided by the vendor for this serial unit.',
    )
    engine_number = fields.Char(
        string='Engine No.',
        copy=False,
        index=True,
        tracking=True,
        help='Unique engine number provided by the vendor for this serial unit.',
    )
    is_serial_engine_tracked = fields.Boolean(
        related='product_id.is_serial_engine_tracked',
        string='Tracked by Chassis & Engine No.',
        store=True,
        help='Indicates this serial number is formatted as "Chassis No. / Engine No." and enforces uniqueness across both numbers.',
    )
    is_vehicle_lot = fields.Boolean(
        related='product_id.is_vehicle',
        string='Is Vehicle Serial',
        store=True,
        help='Indicates this serial lot corresponds to a sellable dealership vehicle product.',
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Fleet Vehicle',
        compute='_compute_fleet_vehicle_id',
        help='Linked Fleet Vehicle record for this unit.',
    )

    @api.model
    def _format_serial_engine_name(self, chassis_no, engine_no):
        """Return the combined read-only Serial Number from Chassis No. and Engine No."""
        c = (chassis_no or '').strip()
        e = (engine_no or '').strip()
        if c and e:
            return f'{c} / {e}'
        return c or e or False

    @api.depends('product_id', 'chassis_number', 'engine_number')
    def _compute_name(self):
        se_lots = self.filtered(lambda l: l.product_id.is_serial_engine_tracked)
        other_lots = self - se_lots
        if other_lots:
            super(StockLot, other_lots)._compute_name()
        for lot in se_lots:
            if lot.chassis_number and lot.engine_number:
                lot.name = self._format_serial_engine_name(lot.chassis_number, lot.engine_number)
            else:
                lot.name = False

    @api.onchange('chassis_number', 'engine_number', 'product_id')
    def _onchange_serial_engine_parts(self):
        for lot in self:
            if lot.product_id.is_serial_engine_tracked:
                if lot.chassis_number and lot.engine_number:
                    lot.name = self._format_serial_engine_name(lot.chassis_number, lot.engine_number)
                else:
                    lot.name = False

    def _compute_fleet_vehicle_id(self):
        FleetVehicle = self.env['fleet.vehicle'].sudo()
        if not self.ids:
            for lot in self:
                lot.fleet_vehicle_id = False
            return
        vehicles_by_lot = FleetVehicle.search([('lot_id', 'in', self.ids)])
        lot_map = {v.lot_id.id: v for v in vehicles_by_lot if v.lot_id}
        missing_lots = [l for l in self if l.id not in lot_map and (l.chassis_number or l.name)]
        vin_map = {}
        if missing_lots:
            vins = [l.chassis_number or l.name for l in missing_lots]
            for v in FleetVehicle.search([('vin_sn', 'in', vins)]):
                if v.vin_sn and v.vin_sn not in vin_map:
                    vin_map[v.vin_sn] = v
        for lot in self:
            key = lot.chassis_number or lot.name
            lot.fleet_vehicle_id = lot_map.get(lot.id) or vin_map.get(key) or False

    @api.model
    def _validate_serial_engine_pair(self, product, chassis_no, engine_no, company_id=False, exclude_lot_id=False):
        """Ensure Chassis No. and Engine No. are unique and never identical."""
        chassis = (chassis_no or '').strip()
        engine = (engine_no or '').strip()
        if chassis and engine and chassis.casefold() == engine.casefold():
            raise ValidationError(_(
                'Chassis No. and Engine No. cannot be the same (%s).',
                chassis,
            ))

        StockLot = self.env['stock.lot'].sudo()
        FleetVehicle = self.env['fleet.vehicle'].sudo()
        company_ids = [company_id, False]
        is_se = bool(product and product.is_serial_engine_tracked)

        if engine:
            lot_eng_domain = [
                ('engine_number', '=', engine),
                ('company_id', 'in', company_ids),
            ]
            if exclude_lot_id:
                lot_eng_domain.append(('id', '!=', exclude_lot_id))
            dup_lot_eng = StockLot.search(lot_eng_domain, limit=1)
            if dup_lot_eng and (dup_lot_eng.chassis_number or dup_lot_eng.name) != chassis:
                raise ValidationError(_(
                    'Engine No. "%s" is already assigned to Serial "%s".',
                    engine,
                    dup_lot_eng.display_name,
                ))

            lot_ch_as_eng_domain = [
                ('is_serial_engine_tracked', '=', True),
                ('company_id', 'in', company_ids),
                '|', ('chassis_number', '=', engine), ('name', '=', engine),
            ]
            if exclude_lot_id:
                lot_ch_as_eng_domain.append(('id', '!=', exclude_lot_id))
            dup_lot_ch = StockLot.search(lot_ch_as_eng_domain, limit=1)
            if dup_lot_ch:
                raise ValidationError(_(
                    'Engine No. "%s" cannot match existing Chassis No. on %s.',
                    engine,
                    dup_lot_ch.display_name,
                ))

            dup_eng_veh = FleetVehicle.search([
                ('engine_number', '=', engine),
                ('company_id', 'in', company_ids),
                ('active', '=', True),
                ('vehicle_role', '!=', 'vendor_returned'),
            ], limit=1)
            if dup_eng_veh and dup_eng_veh.vin_sn != chassis:
                raise ValidationError(_(
                    'Engine No. "%s" already exists on vehicle %s.',
                    engine,
                    dup_eng_veh.display_name,
                ))

            dup_vin_veh_eng = FleetVehicle.search([
                ('vin_sn', '=', engine),
                ('company_id', 'in', company_ids),
                ('active', '=', True),
                ('vehicle_role', '!=', 'vendor_returned'),
            ], limit=1)
            if dup_vin_veh_eng:
                raise ValidationError(_(
                    'Engine No. "%s" matches an existing Chassis No. on vehicle %s.',
                    engine,
                    dup_vin_veh_eng.display_name,
                ))

        if chassis and is_se:
            lot_ch_domain = [
                ('is_serial_engine_tracked', '=', True),
                ('company_id', 'in', company_ids),
                '|', ('chassis_number', '=', chassis), ('name', '=', chassis),
            ]
            if exclude_lot_id:
                lot_ch_domain.append(('id', '!=', exclude_lot_id))
            dup_lot_ch_self = StockLot.search(lot_ch_domain, limit=1)
            if dup_lot_ch_self and (dup_lot_ch_self.engine_number or '') != engine:
                raise ValidationError(_(
                    'Chassis No. "%s" already exists on serial record %s.',
                    chassis,
                    dup_lot_ch_self.display_name,
                ))

            lot_eng_as_ch_domain = [
                ('engine_number', '=', chassis),
                ('company_id', 'in', company_ids),
            ]
            if exclude_lot_id:
                lot_eng_as_ch_domain.append(('id', '!=', exclude_lot_id))
            dup_lot_as_ch = StockLot.search(lot_eng_as_ch_domain, limit=1)
            if dup_lot_as_ch:
                raise ValidationError(_(
                    'Chassis No. "%s" cannot match existing Engine No. on %s.',
                    chassis,
                    dup_lot_as_ch.display_name,
                ))

            dup_vin_veh = FleetVehicle.search([
                ('vin_sn', '=', chassis),
                ('company_id', 'in', company_ids),
                ('active', '=', True),
                ('vehicle_role', '!=', 'vendor_returned'),
            ], limit=1)
            if dup_vin_veh and dup_vin_veh.engine_number and dup_vin_veh.engine_number != engine:
                raise ValidationError(_(
                    'Chassis No. "%s" already belongs to vehicle %s with Engine No. "%s".',
                    chassis,
                    dup_vin_veh.display_name,
                    dup_vin_veh.engine_number,
                ))

    @api.constrains('name', 'chassis_number', 'engine_number', 'product_id', 'company_id')
    def _check_unique_vehicle_engine_number(self):
        for lot in self:
            if not lot.is_serial_engine_tracked and not lot.engine_number and not lot.chassis_number:
                continue
            if lot.is_serial_engine_tracked:
                chassis = (lot.chassis_number or '').strip()
                engine = (lot.engine_number or '').strip()
                if not chassis or not engine:
                    raise ValidationError(_(
                        'Both Chassis No. and Engine No. are required for Serial "%s".',
                        lot.name or lot.product_id.display_name,
                    ))
                expected_name = self._format_serial_engine_name(chassis, engine)
                if lot.name != expected_name:
                    raise ValidationError(_(
                        'Serial Number for "%s" must equal the combination "%s".',
                        lot.product_id.display_name,
                        expected_name,
                    ))
            self._validate_serial_engine_pair(
                product=lot.product_id,
                chassis_no=lot.chassis_number,
                engine_no=lot.engine_number,
                company_id=lot.company_id.id if lot.company_id else False,
                exclude_lot_id=lot.id,
            )

    @api.model_create_multi
    def create(self, vals_list):
        Product = self.env['product.product']
        cleaned = []
        for vals in vals_list:
            v = dict(vals)
            for fname in ('name', 'chassis_number', 'engine_number'):
                if fname in v and isinstance(v[fname], str):
                    v[fname] = v[fname].strip() or False
            prod = Product.browse(v['product_id']) if v.get('product_id') else Product
            if prod and prod.is_serial_engine_tracked:
                chassis = (v.get('chassis_number') or '').strip()
                engine = (v.get('engine_number') or '').strip()
                if not chassis or not engine:
                    raise ValidationError(_(
                        'Both Chassis No. and Engine No. are required for "%s".',
                        prod.display_name,
                    ))
                v['name'] = self._format_serial_engine_name(chassis, engine)
            cleaned.append(v)
        return super().create(cleaned)

    def write(self, vals):
        vals = dict(vals)
        for fname in ('name', 'chassis_number', 'engine_number'):
            if fname in vals and isinstance(vals[fname], str):
                vals[fname] = vals[fname].strip() or False
        if any(k in vals for k in ('chassis_number', 'engine_number', 'name')):
            se_lots = self.filtered('is_serial_engine_tracked')
            other_lots = self - se_lots
            if other_lots:
                super(StockLot, other_lots).write(vals)
            for lot in se_lots:
                lot_vals = dict(vals)
                chassis = lot_vals.get('chassis_number', lot.chassis_number)
                engine = lot_vals.get('engine_number', lot.engine_number)
                if chassis and engine:
                    lot_vals['name'] = self._format_serial_engine_name(chassis, engine)
                super(StockLot, lot).write(lot_vals)
            return True
        return super().write(vals)


class StockMoveLine(models.Model):
    """Capture vendor Chassis No. & Engine No. on receipts and auto-form combined Serial Number."""

    _inherit = 'stock.move.line'

    is_serial_engine_tracked = fields.Boolean(
        related='product_id.is_serial_engine_tracked',
        string='Tracked by Chassis & Engine No.',
    )
    is_vehicle_product = fields.Boolean(
        related='product_id.is_vehicle',
        string='Is Vehicle',
    )
    chassis_number = fields.Char(
        string='Chassis No.',
        copy=False,
        index=True,
        help='Unique chassis number provided by the vendor before Serial Number creation.',
    )
    engine_number = fields.Char(
        string='Engine No.',
        copy=False,
        index=True,
        help='Unique engine number provided by the vendor before Serial Number creation.',
    )

    @api.onchange('lot_id')
    def _onchange_lot_id_engine_number(self):
        for line in self:
            if line.lot_id:
                if line.lot_id.chassis_number:
                    line.chassis_number = line.lot_id.chassis_number
                if line.lot_id.engine_number:
                    line.engine_number = line.lot_id.engine_number

    @api.onchange('chassis_number', 'engine_number', 'lot_id')
    def _onchange_serial_engine_parts(self):
        StockLot = self.env['stock.lot']
        for line in self:
            if line.is_serial_engine_tracked and not line.lot_id:
                if line.chassis_number and line.engine_number:
                    line.lot_name = StockLot._format_serial_engine_name(line.chassis_number, line.engine_number)
                else:
                    line.lot_name = False

    @api.constrains('product_id', 'chassis_number', 'engine_number', 'quantity')
    def _check_serial_engine_move_line(self):
        for line in self.filtered(lambda ml: ml.product_id.is_serial_engine_tracked):
            chassis_no = (line.chassis_number or (line.lot_id.chassis_number if line.lot_id else '') or '').strip()
            engine_no = (line.engine_number or (line.lot_id.engine_number if line.lot_id else '') or '').strip()
            if chassis_no and engine_no and chassis_no.casefold() == engine_no.casefold():
                raise ValidationError(_(
                    'Chassis No. and Engine No. cannot be the same (%s).',
                    chassis_no,
                ))
            if (chassis_no or engine_no) and line.quantity and line.product_id.uom_id.compare(line.quantity, 1.0) > 0:
                raise ValidationError(_(
                    'Quantity must be 1 for Chassis/Engine tracked product "%s".',
                    line.product_id.display_name,
                ))

    @api.model_create_multi
    def create(self, vals_list):
        Product = self.env['product.product']
        Move = self.env['stock.move']
        StockLot = self.env['stock.lot']
        prepared = []
        for raw_vals in vals_list:
            v = dict(raw_vals)
            for fname in ('chassis_number', 'engine_number', 'lot_name'):
                if fname in v and isinstance(v[fname], str):
                    v[fname] = v[fname].strip() or False
            prod = Product.browse(v['product_id']) if v.get('product_id') else (
                Move.browse(v['move_id']).product_id if v.get('move_id') else Product
            )
            if prod and prod.is_serial_engine_tracked:
                if v.get('lot_id'):
                    lot = StockLot.sudo().browse(v['lot_id'])
                    if lot.exists():
                        v['chassis_number'] = lot.chassis_number or False
                        v['engine_number'] = lot.engine_number or False
                elif v.get('chassis_number') and v.get('engine_number'):
                    v['lot_name'] = StockLot._format_serial_engine_name(v['chassis_number'], v['engine_number'])
            prepared.append(v)
        lines = super().create(prepared)
        return_pickings = lines.mapped('picking_id').filtered(
            lambda pk: pk.picking_type_code == 'outgoing' and pk.location_dest_id.usage == 'supplier'
        )
        if return_pickings:
            return_pickings.sudo()._sync_return_fleet_vehicle_from_stock()
        return lines

    def write(self, vals):
        vals = dict(vals)
        for fname in ('chassis_number', 'engine_number', 'lot_name'):
            if fname in vals and isinstance(vals[fname], str):
                vals[fname] = vals[fname].strip() or False
        StockLot = self.env['stock.lot']
        se_lines = self.filtered(lambda ml: ml.product_id.is_serial_engine_tracked)
        other_lines = self - se_lines
        res = True
        if other_lines:
            res = super(StockMoveLine, other_lines).write(vals)
        for line in se_lines:
            line_vals = dict(vals)
            effective_lot_id = line_vals.get('lot_id', line.lot_id.id)
            if effective_lot_id and line.lot_id and (
                ('chassis_number' in line_vals and (line_vals['chassis_number'] or False) != (line.lot_id.chassis_number or False))
                or ('engine_number' in line_vals and (line_vals['engine_number'] or False) != (line.lot_id.engine_number or False))
            ):
                raise ValidationError(_(
                    'Chassis No. and Engine No. are read-only once Serial Number "%s" is assigned.',
                    line.lot_id.name,
                ))
            if 'lot_id' in line_vals and line_vals['lot_id']:
                lot = StockLot.sudo().browse(line_vals['lot_id'])
                if lot.exists():
                    line_vals['chassis_number'] = lot.chassis_number or False
                    line_vals['engine_number'] = lot.engine_number or False
            elif not effective_lot_id:
                chassis = line_vals.get('chassis_number', line.chassis_number)
                engine = line_vals.get('engine_number', line.engine_number)
                if chassis and engine:
                    line_vals['lot_name'] = StockLot._format_serial_engine_name(chassis, engine)
                elif 'chassis_number' in line_vals or 'engine_number' in line_vals:
                    line_vals['lot_name'] = False
            res = super(StockMoveLine, line).write(line_vals)
        if any(k in vals for k in ('lot_id', 'chassis_number', 'quantity')):
            return_pickings = self.mapped('picking_id').filtered(
                lambda pk: pk.picking_type_code == 'outgoing' and pk.location_dest_id.usage == 'supplier'
            )
            if return_pickings:
                return_pickings.sudo()._sync_return_fleet_vehicle_from_stock()
        return res

    def _prepare_new_lot_vals(self):
        vals = super()._prepare_new_lot_vals()
        if self.product_id.is_serial_engine_tracked:
            chassis_no = (self.chassis_number or '').strip()
            engine_no = (self.engine_number or '').strip()
            vals['chassis_number'] = chassis_no or False
            vals['engine_number'] = engine_no or False
            if chassis_no and engine_no:
                vals['name'] = self.env['stock.lot']._format_serial_engine_name(chassis_no, engine_no)
        elif self.engine_number:
            vals['engine_number'] = self.engine_number.strip()
        return vals


class StockQuant(models.Model):
    """Store product, lot_id (Chassis / Engine), chassis_number, engine_number (qty=1) on quants."""

    _inherit = 'stock.quant'

    is_serial_engine_tracked = fields.Boolean(
        related='product_id.is_serial_engine_tracked',
        string='Tracked by Chassis & Engine No.',
        store=True,
    )
    chassis_number = fields.Char(
        string='Chassis No.',
        related='lot_id.chassis_number',
        store=True,
        readonly=False,
        index=True,
        help='Unique chassis/VIN number stored on this individual vehicle stock unit (quantity = 1).',
    )
    engine_number = fields.Char(
        string='Engine No.',
        related='lot_id.engine_number',
        store=True,
        readonly=False,
        index=True,
        help='Unique engine number stored on this individual vehicle stock unit.',
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Fleet Vehicle',
        compute='_compute_fleet_vehicle_info',
        help='Physical Fleet Vehicle record automatically created or linked to this chassis/engine serial unit.',
    )
    fleet_vehicle_state_id = fields.Many2one(
        'fleet.vehicle.state',
        string='Vehicle Stage',
        compute='_compute_fleet_vehicle_info',
        help='Current dealership lifecycle stage of the linked Fleet Vehicle.',
    )

    @api.model
    def _get_inventory_fields_create(self):
        fields_list = list(super()._get_inventory_fields_create())
        for fname in ('chassis_number', 'engine_number'):
            if fname not in fields_list:
                fields_list.append(fname)
        return fields_list

    @api.model
    def _get_inventory_fields_write(self):
        fields_list = list(super()._get_inventory_fields_write())
        for fname in ('chassis_number', 'engine_number'):
            if fname not in fields_list:
                fields_list.append(fname)
        return fields_list

    def _resolve_lot_from_chassis_engine(self, product, location, chassis_no=False, engine_no=False, lot=False):
        """Find/create stock.lot with combined Serial Number (Chassis / Engine) while enforcing uniqueness."""
        StockLot = self.env['stock.lot'].sudo()
        chassis = (chassis_no or (lot.chassis_number if lot else '') or '').strip()
        engine = (engine_no or (lot.engine_number if lot else '') or '').strip()
        company_id = (location.company_id.id if location and location.company_id else False) or self.env.company.id

        if product and product.is_serial_engine_tracked and (not location or location.usage != 'inventory'):
            if not chassis or not engine:
                raise ValidationError(_(
                    'Both Chassis No. and Engine No. are required for "%s".',
                    product.display_name,
                ))
            StockLot._validate_serial_engine_pair(
                product=product,
                chassis_no=chassis,
                engine_no=engine,
                company_id=company_id,
                exclude_lot_id=lot.id if lot else False,
            )

        if not lot and chassis and engine and product:
            serial_name = StockLot._format_serial_engine_name(chassis, engine)
            lot = StockLot.search([
                ('chassis_number', '=', chassis),
                ('product_id', '=', product.id),
                ('company_id', 'in', [company_id, False]),
            ], limit=1) or StockLot.search([
                ('name', '=', serial_name),
                ('product_id', '=', product.id),
                ('company_id', 'in', [company_id, False]),
            ], limit=1)
            if not lot:
                lot = StockLot.create({
                    'name': serial_name,
                    'chassis_number': chassis,
                    'engine_number': engine,
                    'product_id': product.id,
                    'company_id': company_id,
                })
        return lot

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        Product = self.env['product.product']
        Location = self.env['stock.location']
        StockLot = self.env['stock.lot'].sudo()
        for raw_vals in vals_list:
            vals = dict(raw_vals)
            chassis_in = vals.pop('chassis_number', False)
            engine_in = vals.pop('engine_number', False)
            product = Product.browse(vals.get('product_id')) if vals.get('product_id') else Product
            location = Location.browse(vals.get('location_id')) if vals.get('location_id') else Location
            lot = StockLot.browse(vals.get('lot_id')) if vals.get('lot_id') else StockLot

            if product and product.is_serial_engine_tracked and (not location or location.usage != 'inventory'):
                qty_val = vals.get(
                    'inventory_quantity_auto_apply',
                    vals.get('inventory_quantity', vals.get('quantity')),
                )
                has_identity = bool(lot or chassis_in or engine_in)
                if qty_val is not None and qty_val is not False and qty_val != 0:
                    if has_identity and product.uom_id.compare(abs(qty_val), 1.0) != 0:
                        raise ValidationError(_(
                            'Quantity must be 1 for Chassis/Engine tracked product "%s".',
                            product.display_name,
                        ))
                if not lot and (chassis_in or engine_in):
                    lot = self._resolve_lot_from_chassis_engine(
                        product=product,
                        location=location,
                        chassis_no=chassis_in,
                        engine_no=engine_in,
                    )
                    if lot:
                        vals['lot_id'] = lot.id
            prepared.append(vals)
        return super().create(prepared)

    def write(self, vals):
        vals = dict(vals)
        chassis_in = vals.pop('chassis_number', None)
        engine_in = vals.pop('engine_number', None)
        if any(k in vals for k in ('inventory_quantity', 'inventory_quantity_auto_apply', 'quantity')):
            qty_val = vals.get(
                'inventory_quantity_auto_apply',
                vals.get('inventory_quantity', vals.get('quantity')),
            )
            for quant in self.filtered(lambda q: q.is_serial_engine_tracked and q.location_id.usage != 'inventory'):
                has_identity = bool(quant.lot_id or chassis_in or engine_in or vals.get('lot_id'))
                if has_identity and qty_val not in (0, 0.0, False, None) and quant.product_id.uom_id.compare(abs(qty_val), 1.0) != 0:
                    raise ValidationError(_(
                        'Quantity must be 1 for Chassis/Engine tracked product "%s".',
                        quant.product_id.display_name,
                    ))
        if chassis_in is not None or engine_in is not None:
            for quant in self:
                if quant.lot_id and quant.is_serial_engine_tracked:
                    ch_changed = chassis_in is not None and (chassis_in or '').strip() != (quant.lot_id.chassis_number or '').strip()
                    eng_changed = engine_in is not None and (engine_in or '').strip() != (quant.lot_id.engine_number or '').strip()
                    if ch_changed or eng_changed:
                        raise ValidationError(_(
                            'Chassis No. and Engine No. are read-only once Serial Number "%s" is assigned.',
                            quant.lot_id.name,
                        ))
                elif quant.is_serial_engine_tracked and quant.location_id.usage != 'inventory':
                    lot = quant._resolve_lot_from_chassis_engine(
                        product=quant.product_id,
                        location=quant.location_id,
                        chassis_no=chassis_in,
                        engine_no=engine_in,
                    )
                    if lot:
                        super(StockQuant, quant.sudo().with_context(inventory_mode=False)).write({'lot_id': lot.id})
        if not vals:
            return True
        return super().write(vals)

    def check_quantity(self):
        super().check_quantity()
        for quant in self.filtered(lambda q: q.is_serial_engine_tracked and q.location_id.usage != 'inventory' and q.lot_id):
            if quant.quantity > 0:
                if quant.product_id.uom_id.compare(quant.quantity, 1.0) != 0:
                    raise ValidationError(_(
                        'Quantity must be 1 for Chassis/Engine tracked product "%s" (Serial: %s).',
                        quant.product_id.display_name,
                        quant.lot_id.name,
                    ))
                chassis_no = (quant.lot_id.chassis_number or '').strip()
                engine_no = (quant.lot_id.engine_number or '').strip()
                if not chassis_no or not engine_no:
                    raise ValidationError(_(
                        'Both Chassis No. and Engine No. are required for "%s" (Serial: %s).',
                        quant.product_id.display_name,
                        quant.lot_id.name,
                    ))
                if chassis_no.casefold() == engine_no.casefold():
                    raise ValidationError(_(
                        'Chassis No. and Engine No. cannot be the same (%s).',
                        chassis_no,
                    ))

    @api.constrains('product_id', 'lot_id', 'quantity', 'location_id', 'chassis_number', 'engine_number')
    def _check_serial_engine_quant_fields(self):
        for quant in self.filtered(
            lambda q: q.is_serial_engine_tracked and q.location_id.usage != 'inventory' and q.lot_id and q.quantity > 0
        ):
            chassis_no = (quant.chassis_number or quant.lot_id.chassis_number or '').strip()
            engine_no = (quant.engine_number or quant.lot_id.engine_number or '').strip()
            if not chassis_no or not engine_no:
                raise ValidationError(_(
                    'Stock quant for "%s" must have both Chassis No. and Engine No.',
                    quant.product_id.display_name,
                ))
            if chassis_no.casefold() == engine_no.casefold():
                raise ValidationError(_(
                    'Chassis No. and Engine No. cannot be the same (%s).',
                    chassis_no,
                ))
            if quant.product_id.uom_id.compare(quant.quantity, 1.0) != 0:
                raise ValidationError(_(
                    'Quantity must be 1 for Chassis/Engine tracked product "%s" (Serial: %s).',
                    quant.product_id.display_name,
                    quant.lot_id.name,
                ))

    def _compute_fleet_vehicle_info(self):
        FleetVehicle = self.env['fleet.vehicle'].sudo()
        lots = self.mapped('lot_id')
        lot_map = {}
        vin_map = {}
        if lots:
            for v in FleetVehicle.search([('lot_id', 'in', lots.ids)]):
                if v.lot_id and v.lot_id.id not in lot_map:
                    lot_map[v.lot_id.id] = v
            missing_chassis = [l.chassis_number or l.name for l in lots if (l.chassis_number or l.name) and l.id not in lot_map]
            if missing_chassis:
                for v in FleetVehicle.search([('vin_sn', 'in', missing_chassis)]):
                    if v.vin_sn and v.vin_sn not in vin_map:
                        vin_map[v.vin_sn] = v
        for quant in self:
            vehicle = False
            if quant.lot_id:
                key = quant.lot_id.chassis_number or quant.lot_id.name
                vehicle = lot_map.get(quant.lot_id.id) or vin_map.get(key) or False
            quant.fleet_vehicle_id = vehicle
            quant.fleet_vehicle_state_id = vehicle.state_id if vehicle else False

    def action_create_showroom_vehicle(self):
        """Create (if missing) and open the unregistered Showroom Stock Fleet Vehicle for this serial."""
        self.ensure_one()
        if not self.product_id or not self.product_id.is_vehicle:
            raise UserError(_('Showroom vehicles can only be created for vehicle products.'))
        if not self.lot_id:
            raise UserError(_('Please assign a unique Chassis / Serial No. before creating a Showroom Vehicle.'))
        vehicle = self.env['stock.picking'].sudo()._ensure_showroom_vehicle_for_lot(
            lot=self.lot_id,
            product=self.product_id,
            company=self.company_id or self.env.company,
            engine_number=self.engine_number,
        )
        return {
            'name': _('Showroom Stock Vehicle'),
            'type': 'ir.actions.act_window',
            'res_model': 'fleet.vehicle',
            'res_id': vehicle.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def _apply_inventory(self, date=None):
        """Block zeroing vehicle stock directly; auto-create/link Showroom Stock Fleet Vehicle when added."""
        if not self.env.context.get('allow_vehicle_stock_removal'):
            for quant in self.filtered(
                lambda q: q.product_id.is_vehicle
                and q.location_id.usage == 'internal'
                and q.quantity > 0.0
                and q.uom_id.compare(q.inventory_quantity, 0.0) <= 0
            ):
                vehicle = quant.fleet_vehicle_id
                if vehicle:
                    raise UserError(_(
                        'Cannot set stock quantity to 0 for vehicle "%s" (Serial: %s). '
                        'Please delete the Fleet Vehicle (%s) to remove it from stock.',
                        quant.product_id.display_name,
                        quant.lot_id.name if quant.lot_id else '-',
                        vehicle.display_name,
                    ))
                raise UserError(_(
                    'Cannot set stock quantity to 0 for vehicle "%s" (Serial: %s). '
                    'Please delete the Fleet Vehicle to remove it from stock.',
                    quant.product_id.display_name,
                    quant.lot_id.name if quant.lot_id else '-',
                ))
        added_vehicle_quants = self.filtered(
            lambda q: q.product_id.is_vehicle
            and q.location_id.usage == 'internal'
            and q.lot_id
            and q.uom_id.compare(q.inventory_quantity - q.quantity, 0.0) > 0
        )
        res = super()._apply_inventory(date=date)
        if added_vehicle_quants and not self.env.context.get('skip_auto_fleet_create'):
            Picking = self.env['stock.picking'].sudo()
            Allotment = self.env['automobile.vehicle.allotment'].sudo()
            created_vehicles = self.env['fleet.vehicle'].sudo()
            for quant in added_vehicle_quants.filtered(lambda q: q.quantity > 0 and q.lot_id):
                veh = Picking._ensure_showroom_vehicle_for_lot(
                    lot=quant.lot_id,
                    product=quant.product_id,
                    company=quant.company_id or self.env.company,
                    engine_number=quant.engine_number or quant.lot_id.engine_number,
                )
                if veh:
                    created_vehicles |= veh
            if created_vehicles:
                added_vehicle_quants.invalidate_recordset(['fleet_vehicle_id', 'fleet_vehicle_state_id'])
                Allotment._notify_waiting_allotments_on_stock_arrival(created_vehicles)
        return res


class StockMove(models.Model):
    """Automobile dealership extensions for stock.move."""

    _inherit = 'stock.move'

    def _compute_show_details_visible(self):
        """Ensure Details button stays visible for incoming serial/engine moves once confirmed."""
        super()._compute_show_details_visible()
        for move in self:
            if move.product_id.is_serial_engine_tracked and move.state != 'draft':
                move.show_details_visible = True

    def action_show_details(self):
        """Open dedicated Chassis & Engine assignment popup on incoming receipts."""
        self.ensure_one()
        if self.picking_code == 'incoming' and self.product_id.is_serial_engine_tracked:
            if self.picking_id:
                self.picking_id._prepare_serial_engine_move_lines()
            view = self.env.ref('automobile_sales.view_automobile_stock_move_serial_wizard_form')
            return {
                'name': _('Assign Chassis & Engine Numbers'),
                'type': 'ir.actions.act_window',
                'view_mode': 'form',
                'res_model': 'automobile.stock.move.serial.wizard',
                'views': [(view.id, 'form')],
                'view_id': view.id,
                'target': 'new',
                'context': dict(self.env.context, default_move_id=self.id),
            }
        return super().action_show_details()

    def _action_assign(self, force_qty=False):
        """Internal helper to action assign."""
        Pdi = self.env['automobile.pdi'].sudo()
        pdi_return_moves = self.env['stock.move']
        for move in self.filtered(
            lambda m: m.product_id.is_vehicle
            and m.picking_id
            and m.picking_id.picking_type_code == 'outgoing'
            and m.picking_id.location_dest_id.usage == 'supplier'
            and m.state not in ('done', 'cancel')
        ):
            linked_pdi = Pdi.search([
                '|',
                ('return_picking_id', '=', move.picking_id.id),
                ('return_picking_ids', 'in', [move.picking_id.id]),
            ], limit=1)
            if linked_pdi and linked_pdi.fleet_vehicle_id:
                pdi_return_moves |= move
                expected_veh = linked_pdi.fleet_vehicle_id
                expected_lot = move.picking_id.sudo()._resolve_lot_for_fleet_vehicle(expected_veh)
                if move.picking_id.fleet_vehicle_id != expected_veh:
                    move.picking_id.sudo().write({'fleet_vehicle_id': expected_veh.id})
                if expected_lot:
                    move.picking_id.sudo()._reserve_exact_lot_on_move(move, expected_lot)
        other_moves = self - pdi_return_moves
        res = True
        if other_moves:
            res = super(StockMove, other_moves)._action_assign(force_qty=force_qty)
            pickings = other_moves.mapped('picking_id').filtered(
                lambda p: p.picking_type_code == 'outgoing' and p.sale_id and p.sale_id.is_automobile_order
            )
            if pickings:
                pickings.sudo()._check_and_create_automobile_pdi()
        return res


class StockPicking(models.Model):
    """Automobile dealership extensions for stock.picking."""

    _inherit = 'stock.picking'

    is_automobile_delivery = fields.Boolean(
        compute='_compute_is_automobile_delivery',
        store=True,
    )
    is_vendor_vehicle_return = fields.Boolean(
        string='Is Vendor Vehicle Return',
        compute='_compute_is_vendor_vehicle_return',
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Fleet Vehicle',
        copy=False,
        tracking=True,
        check_company=True,
        help='Physical Showroom Stock Fleet Vehicle allotted to this Delivery Order or matched by Chassis No. on a Vendor Return.',
    )
    fleet_vin_sn = fields.Char(
        related='fleet_vehicle_id.vin_sn',
        string='Chassis / VIN No.',
        readonly=True,
    )
    fleet_engine_number = fields.Char(
        related='fleet_vehicle_id.engine_number',
        string='Engine No.',
        readonly=True,
    )
    is_vehicle_available = fields.Boolean(
        string='Vehicle Forecast Available',
        compute='_compute_is_vehicle_available',
        compute_sudo=True,
        help='Indicates whether the ordered vehicle variant has sufficient available stock to proceed with delivery.',
    )
    automobile_pdi_id = fields.Many2one(
        'automobile.pdi',
        related='sale_id.pdi_id',
        string='PDI Checklist',
    )
    automobile_rto_id = fields.Many2one(
        'automobile.rto.registration',
        related='sale_id.rto_id',
        string='RTO Registration',
    )
    automobile_insurance_policy_id = fields.Many2one(
        'automobile.insurance.policy',
        related='sale_id.insurance_policy_id',
        string='Insurance Policy',
        help='Active Insurance Policy linked to the Sales Order; must be Issued before validating delivery.',
    )
    pdi_state = fields.Selection(related='sale_id.pdi_state', string='PDI Status')
    pdi_inspector_id = fields.Many2one(
        'res.users',
        related='automobile_pdi_id.inspector_id',
        string='PDI Quality Inspector',
    )
    insurance_policy_state = fields.Selection(
        related='sale_id.insurance_policy_state',
        string='Insurance Status',
        help='Current status of the linked Insurance Policy (must be Issued to release delivery).',
    )
    is_customer_invoice_paid = fields.Boolean(
        related='sale_id.is_customer_invoice_paid',
        string='Customer Payment Completed',
        help='Indicates whether the customer has paid the full Sales Order amount, which is required before vehicle handover.',
    )
    rto_state = fields.Selection(related='sale_id.rto_state', string='RTO Status')
    rto_plate_state = fields.Selection(related='sale_id.rto_plate_state', string='License Plate Status')
    customisation_repair_id = fields.Many2one(
        'repair.order',
        related='sale_id.customisation_repair_id',
        string='Customisation Repair Order',
    )
    customisation_repair_state = fields.Selection(
        related='sale_id.customisation_repair_state',
        string='Customisation Repair Status',
        compute_sudo=True,
    )
    has_automobile_customisations = fields.Boolean(
        related='sale_id.has_automobile_customisations',
        string='Has Vehicle Customisations',
        compute_sudo=True,
    )
    can_process_delivery = fields.Boolean(
        string='Can Process Delivery',
        compute='_compute_can_process_delivery',
        help='True only when PDI is Passed, Insurance is Issued, RTO Registration is Registered/Completed, HSRP plates are Affixed, and customer payment is completed.',
    )
    can_see_validate_button = fields.Boolean(
        string='Can See Validate Button',
        compute='_compute_can_see_validate_button',
    )
    has_serial_engine_lines = fields.Boolean(
        string='Has Chassis & Engine Lines',
        compute='_compute_has_serial_engine_lines',
        help='True when this transfer includes products requiring individual Chassis No. and Engine No. entry per unit.',
    )

    @api.depends('move_ids.product_id.is_serial_engine_tracked')
    def _compute_has_serial_engine_lines(self):
        for picking in self:
            picking.has_serial_engine_lines = any(m.product_id.is_serial_engine_tracked for m in picking.move_ids)

    @api.depends('is_automobile_delivery', 'sale_id', 'sale_id.user_id')
    @api.depends_context('uid')
    def _compute_can_process_delivery(self):
        """Compute can process delivery."""
        for picking in self:
            if picking.is_automobile_delivery and picking.sale_id:
                picking.can_process_delivery = picking.sale_id._is_user_delivery_authorized()
            else:
                picking.can_process_delivery = True

    @api.model
    def _is_inventory_manager_user(self):
        """Return True if the current user is an Inventory Manager, Dealership Administrator, or System."""
        return bool(
            self.env.su
            or self.env.user.has_group('automobile_sales.group_automobile_inventory_manager')
            or self.env.user.has_group('automobile_sales.group_automobile_admin')
            or self.env.user.has_group('base.group_system')
        )

    @api.depends('is_automobile_delivery', 'is_vendor_vehicle_return', 'can_process_delivery')
    @api.depends_context('uid')
    def _compute_can_see_validate_button(self):
        """Show Validate button to Inventory Manager on vendor vehicle returns, delivery-authorized users on auto deliveries, and stock users on regular pickings."""
        is_stock_user = self.env.su or self.env.user.has_group('stock.group_stock_user')
        is_inv_mgr = self._is_inventory_manager_user()
        for picking in self:
            if picking.is_vendor_vehicle_return:
                picking.can_see_validate_button = bool(is_inv_mgr)
            elif picking.is_automobile_delivery:
                picking.can_see_validate_button = bool(picking.can_process_delivery)
            else:
                picking.can_see_validate_button = bool(is_stock_user)

    @api.depends('picking_type_code', 'sale_id.is_automobile_order')
    def _compute_is_automobile_delivery(self):
        """Compute is automobile delivery."""
        for picking in self:
            picking.is_automobile_delivery = bool(
                picking.picking_type_code == 'outgoing'
                and picking.sale_id
                and picking.sale_id.is_automobile_order
            )

    @api.depends('picking_type_code', 'location_dest_id.usage', 'move_ids.product_id.is_vehicle')
    def _compute_is_vendor_vehicle_return(self):
        """True when this picking returns a vehicle unit from internal stock back to a supplier."""
        for picking in self:
            picking.is_vendor_vehicle_return = bool(
                picking.picking_type_code == 'outgoing'
                and picking.location_dest_id.usage == 'supplier'
                and any(m.product_id.is_vehicle for m in picking.move_ids)
            )

    def _is_vehicle_forecast_available(self):
        """Internal helper to is vehicle forecast available."""
        self.ensure_one()
        is_auto = (
            self.picking_type_code == 'outgoing'
            and self.sale_id
            and self.sale_id.is_automobile_order
        )
        if not is_auto or self.state not in ('confirmed', 'waiting', 'assigned'):
            return False
        active_pdi = self.sale_id.sudo().pdi_id
        if (
            active_pdi
            and active_pdi.state == 'failed'
            and active_pdi.failure_disposition == 'vendor_return'
            and active_pdi.replacement_po_id
            and not active_pdi.replacement_po_id.picking_ids.filtered(
                lambda pk: pk.picking_type_code == 'incoming' and pk.state == 'done'
            )
        ):
            return False
        if self.state == 'assigned':
            return True
        return self.sale_id._is_delivery_vehicle_in_stock()

    @api.depends(
        'state', 'picking_type_code', 'sale_id.is_automobile_order',
        'sale_id.is_delivery_vehicle_in_stock',
        'move_ids.state', 'move_ids.product_uom_qty', 'move_ids.move_line_ids.quantity',
    )
    def _compute_is_vehicle_available(self):
        """Compute is vehicle available."""
        for picking in self:
            picking.is_vehicle_available = picking._is_vehicle_forecast_available()

    def _check_and_create_automobile_pdi(self):
        """Ensure PDI/Insurance/RTO are created only after Inventory Manager has allotted a Fleet Vehicle."""
        for picking in self:
            order = picking.sale_id
            if (
                not order
                or picking.picking_type_code != 'outgoing'
                or picking.state == 'cancel'
                or not order.is_automobile_order
                or not order.fleet_vehicle_id
            ):
                continue
            if picking.fleet_vehicle_id != order.fleet_vehicle_id:
                picking.sudo().write({'fleet_vehicle_id': order.fleet_vehicle_id.id})
            order.sudo()._ensure_pdi_and_rto_records(picking=picking)
        return True

    @api.model
    def _resolve_lot_for_fleet_vehicle(self, vehicle):
        """Find the exact stock.lot matching a Fleet Vehicle via lot_id, Chassis/VIN, or Engine No."""
        StockLot = self.env['stock.lot'].sudo()
        if not vehicle:
            return StockLot
        if vehicle.lot_id:
            return vehicle.lot_id
        chassis = (vehicle.vin_sn or '').strip()
        engine = (vehicle.engine_number or '').strip()
        if not chassis and not engine:
            return StockLot
        comp_id = vehicle.company_id.id if vehicle.company_id else self.env.company.id
        base_domain = [('company_id', 'in', [comp_id, False])]
        product_domain = [('product_id', '=', vehicle.product_id.id)] if vehicle.product_id else []
        if chassis:
            combined = StockLot._format_serial_engine_name(chassis, engine) if engine else False
            ch_domain = ['|', ('chassis_number', '=ilike', chassis), ('name', '=ilike', chassis)]
            if combined:
                ch_domain = ['|', ('name', '=ilike', combined)] + ch_domain
            if product_domain:
                lot = StockLot.search(product_domain + base_domain + ch_domain, limit=1)
                if lot:
                    return lot
            lot = StockLot.search(base_domain + ch_domain, limit=1)
            if lot:
                return lot
        if engine:
            eng_domain = [('engine_number', '=ilike', engine)]
            if product_domain:
                lot = StockLot.search(product_domain + base_domain + eng_domain, limit=1)
                if lot:
                    return lot
            lot = StockLot.search(base_domain + eng_domain, limit=1)
            if lot:
                return lot
        return StockLot

    @api.model
    def _find_fleet_vehicle_by_chassis(self, lot=False, chassis_number=False, product=False, company=False):
        """Find the Fleet Vehicle corresponding to a stock lot, chassis number, or engine number."""
        FleetVehicle = self.env['fleet.vehicle'].sudo()
        comp_id = (company.id if company else False) or self.env.company.id
        if lot:
            veh = FleetVehicle.search([('lot_id', '=', lot.id)], limit=1)
            if veh:
                return veh
        chassis = (chassis_number or (lot.chassis_number if lot else '') or (lot.name if lot else '') or '').strip()
        if chassis:
            domain = [
                ('vin_sn', '=ilike', chassis),
                ('company_id', 'in', [comp_id, False]),
            ]
            if product:
                veh = FleetVehicle.search([('product_id', '=', product.id)] + domain, limit=1)
                if veh:
                    return veh
            veh = FleetVehicle.search(domain, limit=1)
            if veh:
                return veh
        engine = (lot.engine_number if lot else '') or ''
        engine = engine.strip()
        if engine:
            domain = [
                ('engine_number', '=ilike', engine),
                ('company_id', 'in', [comp_id, False]),
            ]
            if product:
                veh = FleetVehicle.search([('product_id', '=', product.id)] + domain, limit=1)
                if veh:
                    return veh
            veh = FleetVehicle.search(domain, limit=1)
            if veh:
                return veh
        return FleetVehicle

    def _get_failed_pdi_return_target(self):
        """Return (linked_pdi, expected_vehicle, expected_lot) if this picking is a Failed PDI vendor return."""
        self.ensure_one()
        Pdi = self.env['automobile.pdi'].sudo()
        FleetVehicle = self.env['fleet.vehicle'].sudo()
        StockLot = self.env['stock.lot'].sudo()
        if self.picking_type_code != 'outgoing' or self.location_dest_id.usage != 'supplier':
            return Pdi, FleetVehicle, StockLot
        linked_pdi = Pdi.search([
            '|',
            ('return_picking_id', '=', self.id),
            ('return_picking_ids', 'in', [self.id]),
        ], limit=1)
        if not linked_pdi:
            return Pdi, FleetVehicle, StockLot
        expected_veh = linked_pdi.fleet_vehicle_id or self.fleet_vehicle_id
        expected_lot = self._resolve_lot_for_fleet_vehicle(expected_veh) if expected_veh else StockLot
        return linked_pdi, expected_veh, expected_lot

    @api.model
    def _force_unreserve_moves(self, moves):
        """Unreserve open stock moves even if they (or their move lines) were marked picked=True."""
        open_moves = moves.sudo().filtered(lambda m: m.state not in ('done', 'cancel'))
        if not open_moves:
            return
        picked_lines = open_moves.move_line_ids.filtered(lambda ml: ml.picked and ml.state not in ('done', 'cancel'))
        if picked_lines:
            picked_lines.write({'picked': False})
        picked_moves = open_moves.filtered('picked')
        if picked_moves:
            picked_moves.write({'picked': False})
        open_moves._do_unreserve()

    @api.model
    def _release_lot_reservations(self, product, target_lot, exclude_picking=False, company_id=False):
        """Release all open reservations (including picked=True lines) holding target_lot so it can be re-reserved."""
        if not target_lot:
            return
        MoveLine = self.env['stock.move.line'].sudo()
        domain = [
            ('lot_id', '=', target_lot.id),
            ('state', 'not in', ('done', 'cancel')),
        ]
        if exclude_picking:
            domain.append(('picking_id', '!=', exclude_picking.id))
        holding_lines = MoveLine.search(domain)
        if holding_lines:
            moves = holding_lines.mapped('move_id').filtered(lambda m: m.state not in ('done', 'cancel'))
            if moves:
                self._force_unreserve_moves(moves)
            remaining = holding_lines.exists().filtered(lambda ml: ml.state not in ('done', 'cancel'))
            if remaining:
                picked_rem = remaining.filtered('picked')
                if picked_rem:
                    picked_rem.write({'picked': False})
                remaining.unlink()
        self._reconcile_lot_quant_reservations(
            product or target_lot.product_id,
            target_lot,
            company_id=company_id,
        )

    @api.model
    def _reconcile_lot_quant_reservations(self, product, target_lot, company_id=False):
        """Reconcile stale reserved_quantity on internal quants for a specific lot against active move lines."""
        Quant = self.env['stock.quant'].sudo()
        MoveLine = self.env['stock.move.line'].sudo()
        if not product or not target_lot:
            return
        comp_ids = [company_id, False] if company_id else [self.env.company.id, False]
        quants = Quant.search([
            ('product_id', '=', product.id),
            ('lot_id', '=', target_lot.id),
            ('location_id.usage', '=', 'internal'),
            ('company_id', 'in', comp_ids),
        ])
        for quant in quants:
            active_mls = MoveLine.search([
                ('product_id', '=', product.id),
                ('lot_id', '=', target_lot.id),
                ('location_id', '=', quant.location_id.id),
                ('state', 'in', ['assigned', 'partially_available', 'waiting', 'confirmed']),
            ])
            actual_reserved = sum(active_mls.mapped('quantity_product_uom'))
            diff = actual_reserved - quant.reserved_quantity
            if product.uom_id.compare(diff, 0.0) != 0:
                Quant._update_reserved_quantity(
                    product,
                    quant.location_id,
                    diff,
                    lot_id=target_lot,
                    package_id=quant.package_id or None,
                    owner_id=quant.owner_id or None,
                )

    def _reserve_exact_lot_on_move(self, move, target_lot):
        """Reserve only target_lot (exact chassis/engine serial) on an outgoing stock.move."""
        self.ensure_one()
        if not move or not target_lot or move.state in ('done', 'cancel'):
            return False
        if target_lot.product_id != move.product_id:
            return False
        if (
            move.move_line_ids.mapped('lot_id') == target_lot
            and len(move.move_line_ids) == 1
            and move.product_id.uom_id.compare(move.move_line_ids.quantity, 1.0) == 0
        ):
            return True
        Quant = self.env['stock.quant'].sudo()
        # Unreserve this move first (clearing picked=True if set) so any reservation it already holds is released cleanly
        self._force_unreserve_moves(move)
        # Self-heal any stale/double reservation on this specific lot before gathering available quants
        self._reconcile_lot_quant_reservations(
            move.product_id,
            target_lot,
            company_id=self.company_id.id if self.company_id else False,
        )
        # Look for an available quant in move.location_id or its internal child locations
        avail_quants = Quant._gather(move.product_id, move.location_id, lot_id=target_lot).filtered(
            lambda q: (q.quantity - q.reserved_quantity) >= 1.0
        )
        if not avail_quants:
            # Fallback: locate the exact lot in any internal stock location of the company
            avail_quants = Quant.search([
                ('product_id', '=', move.product_id.id),
                ('lot_id', '=', target_lot.id),
                ('location_id.usage', '=', 'internal'),
                ('company_id', 'in', [self.company_id.id, False]),
            ]).filtered(lambda q: (q.quantity - q.reserved_quantity) >= 1.0)
        if not avail_quants:
            return False
        quant = avail_quants[:1]
        source_loc = quant.location_id
        if move.location_id != source_loc and not source_loc._child_of(move.location_id):
            move.sudo().write({'location_id': source_loc.id})
        # Note: Odoo's stock.move.line.create() automatically updates reserved_quantity on the quant,
        # so we must NOT call Quant._update_reserved_quantity() manually beforehand (which would double-reserve).
        # Keep picked=False (standard reservation) so Odoo's unreserve works cleanly if the vehicle is later returned.
        self.env['stock.move.line'].sudo().create({
            'move_id': move.id,
            'picking_id': self.id,
            'product_id': move.product_id.id,
            'uom_id': move.uom_id.id,
            'location_id': source_loc.id,
            'location_dest_id': move.location_dest_id.id,
            'lot_id': target_lot.id,
            'package_id': quant.package_id.id if quant.package_id else False,
            'owner_id': quant.owner_id.id if quant.owner_id else False,
            'chassis_number': target_lot.chassis_number,
            'engine_number': target_lot.engine_number,
            'quantity': 1.0,
            'picked': False,
            'company_id': self.company_id.id,
        })
        return True

    def _sync_return_fleet_vehicle_from_stock(self):
        """Match and auto-select fleet_vehicle_id on supplier return pickings using stock Chassis No."""
        for picking in self.filtered(
            lambda pk: pk.picking_type_code == 'outgoing'
            and pk.location_dest_id.usage == 'supplier'
            and pk.state not in ('done', 'cancel')
        ):
            linked_pdi, expected_veh, _expected_lot = picking._get_failed_pdi_return_target()
            if linked_pdi and expected_veh:
                # Never overwrite a Failed PDI return picking's pinned failed vehicle
                if picking.fleet_vehicle_id != expected_veh:
                    picking.sudo().write({'fleet_vehicle_id': expected_veh.id})
                continue
            veh_lines = picking.move_line_ids.filtered(lambda ml: ml.product_id.is_vehicle)
            matched = self.env['fleet.vehicle'].sudo()
            for line in veh_lines:
                veh = self._find_fleet_vehicle_by_chassis(
                    lot=line.lot_id,
                    chassis_number=line.chassis_number,
                    product=line.product_id,
                    company=picking.company_id,
                )
                if veh:
                    matched = veh
                    break
            if matched and picking.fleet_vehicle_id != matched:
                picking.sudo().write({'fleet_vehicle_id': matched.id})

    def _create_return(self):
        """Auto-match fleet vehicle by chassis number in stock when creating a supplier return picking."""
        new_picking = super()._create_return()
        if self.env.context.get('pdi_return_vehicle_id') or self.env.context.get('pdi_return_lot_id'):
            if self.env.context.get('pdi_return_vehicle_id'):
                new_picking.sudo().write({'fleet_vehicle_id': self.env.context['pdi_return_vehicle_id']})
            return new_picking
        if (
            self.picking_type_code == 'incoming'
            and new_picking.location_dest_id.usage == 'supplier'
            and any(m.product_id.is_vehicle for m in new_picking.move_ids)
        ):
            Quant = self.env['stock.quant'].sudo()
            Pdi = self.env['automobile.pdi'].sudo()
            # Find vehicle lots from the original incoming receipt that are still available in internal stock
            orig_veh_lines = self.move_line_ids.filtered(
                lambda ml: ml.product_id.is_vehicle and ml.lot_id and (ml.quantity or 0.0) > 0.0
            )
            in_stock_lots = []
            failed_pdi_lots = []
            for ml in orig_veh_lines:
                new_picking.sudo()._reconcile_lot_quant_reservations(
                    ml.product_id,
                    ml.lot_id,
                    company_id=new_picking.company_id.id if new_picking.company_id else False,
                )
                avail = sum(
                    max(q.quantity - q.reserved_quantity, 0.0)
                    for q in Quant._gather(ml.product_id, new_picking.location_id, lot_id=ml.lot_id)
                )
                if avail >= 1.0:
                    chassis = ml.chassis_number or ml.lot_id.chassis_number
                    matched_veh = new_picking._find_fleet_vehicle_by_chassis(
                        lot=ml.lot_id,
                        chassis_number=chassis,
                        product=ml.product_id,
                        company=new_picking.company_id,
                    )
                    entry = (ml.product_id, ml.lot_id, chassis, matched_veh)
                    in_stock_lots.append(entry)
                    if matched_veh and Pdi.search_count([
                        ('fleet_vehicle_id', '=', matched_veh.id),
                        ('state', '=', 'failed'),
                        ('failure_disposition', '=', 'vendor_return'),
                    ]):
                        failed_pdi_lots.append(entry)
            chosen_list = failed_pdi_lots or in_stock_lots
            if chosen_list:
                prod, lot, _chassis, matched_veh = chosen_list[0]
                if matched_veh:
                    new_picking.sudo().write({'fleet_vehicle_id': matched_veh.id})
                # Reserve exact chassis lot immediately if a Failed PDI vehicle was matched or only one unit is in stock
                if len(chosen_list) == 1:
                    ret_move = new_picking.move_ids.filtered(lambda m: m.product_id == prod)[:1]
                    if ret_move:
                        if ret_move.product_uom_qty <= 0:
                            ret_move.sudo().write({'product_uom_qty': 1.0})
                        new_picking.sudo().action_confirm()
                        new_picking.sudo()._reserve_exact_lot_on_move(ret_move, lot)
        return new_picking

    def _prepare_serial_engine_move_lines(self):
        """Ensure incoming serial_engine moves have 1 blank line per unit (qty=1) for vendor Chassis & Engine entry."""
        StockMoveLine = self.env['stock.move.line']
        for picking in self.filtered(lambda pk: pk.picking_type_code == 'incoming' and pk.state not in ('done', 'cancel')):
            for move in picking.move_ids.filtered(lambda m: m.product_id.is_serial_engine_tracked and m.state not in ('done', 'cancel')):
                target_count = int(round(move.product_uom_qty or 0.0))
                if target_count <= 0:
                    continue
                for existing_line in move.move_line_ids.filtered(lambda ml: (ml.quantity or 0.0) > 1.0):
                    extra = int(round(existing_line.quantity)) - 1
                    existing_line.write({'quantity': 1.0})
                    for _i in range(extra):
                        StockMoveLine.create({
                            'move_id': move.id,
                            'picking_id': picking.id,
                            'product_id': move.product_id.id,
                            'uom_id': move.product_uom.id,
                            'location_id': picking.location_id.id,
                            'location_dest_id': picking.location_dest_id.id,
                            'quantity': 1.0,
                            'picked': True,
                            'company_id': picking.company_id.id,
                        })
                current_count = len(move.move_line_ids)
                if current_count < target_count:
                    for _i in range(target_count - current_count):
                        StockMoveLine.create({
                            'move_id': move.id,
                            'picking_id': picking.id,
                            'product_id': move.product_id.id,
                            'uom_id': move.product_uom.id,
                            'location_id': picking.location_id.id,
                            'location_dest_id': picking.location_dest_id.id,
                            'quantity': 1.0,
                            'picked': True,
                            'company_id': picking.company_id.id,
                        })

    def _action_confirm(self):
        """Internal helper to action confirm."""
        res = super()._action_confirm()
        self._prepare_serial_engine_move_lines()
        self.sudo()._check_and_create_automobile_pdi()
        self.sudo()._sync_return_fleet_vehicle_from_stock()
        return res

    def action_assign(self):
        """Execute workflow action: assign (pin Failed PDI vendor returns strictly to the failed vehicle's lot)."""
        pdi_return_pickings = self.env['stock.picking']
        for picking in self.filtered(
            lambda pk: pk.picking_type_code == 'outgoing'
            and pk.location_dest_id.usage == 'supplier'
            and pk.state not in ('done', 'cancel')
        ):
            linked_pdi, expected_veh, expected_lot = picking._get_failed_pdi_return_target()
            if linked_pdi and expected_veh:
                pdi_return_pickings |= picking
                if picking.state == 'draft':
                    picking.with_context(skip_zero_demand_check=True).action_confirm()
                if picking.fleet_vehicle_id != expected_veh:
                    picking.sudo().write({'fleet_vehicle_id': expected_veh.id})
                veh_move = picking.move_ids.filtered(
                    lambda m: m.product_id.is_vehicle and m.state not in ('done', 'cancel')
                )[:1]
                if veh_move and expected_lot:
                    picking.sudo()._reserve_exact_lot_on_move(veh_move, expected_lot)
        other_pickings = self - pdi_return_pickings
        res = True
        if other_pickings:
            res = super(StockPicking, other_pickings).action_assign()
            other_pickings._prepare_serial_engine_move_lines()
            other_pickings.sudo()._check_and_create_automobile_pdi()
            other_pickings.sudo()._sync_return_fleet_vehicle_from_stock()
        return res

    def _ensure_showroom_vehicle_for_lot(self, lot, product, company=None, engine_number=False, vendor=False):
        """Find or create an unregistered Showroom Stock fleet.vehicle for a received combined serial lot."""
        FleetVehicle = self.env['fleet.vehicle'].sudo()
        chassis_no = (lot.chassis_number or '').strip() if lot else ''
        engine_no = (engine_number or (lot.engine_number if lot else '') or '').strip()
        company = company or (lot.company_id if lot and lot.company_id else False) or self.env.company
        showroom_state = self.env.ref('automobile_sales.fleet_vehicle_state_showroom_stock', raise_if_not_found=False)

        vendor_partner = vendor or False
        purchase_order = False
        if self and len(self) == 1:
            if hasattr(self, 'purchase_id') and self.purchase_id:
                purchase_order = self.purchase_id
            if not vendor_partner:
                vendor_partner = (
                    (purchase_order.partner_id if purchase_order else False)
                    or (self.partner_id if self.picking_type_code == 'incoming' else False)
                )
        if (not vendor_partner or not purchase_order) and lot:
            in_ml = self.env['stock.move.line'].sudo().search([
                ('lot_id', '=', lot.id),
                ('picking_id.picking_type_code', '=', 'incoming'),
                ('state', '=', 'done'),
            ], order='id desc', limit=1)
            if in_ml and in_ml.picking_id:
                if not purchase_order and in_ml.picking_id.purchase_id:
                    purchase_order = in_ml.picking_id.purchase_id
                if not vendor_partner:
                    vendor_partner = (
                        (in_ml.picking_id.purchase_id.partner_id if in_ml.picking_id.purchase_id else False)
                        or in_ml.picking_id.partner_id
                    )

        vehicle = FleetVehicle.browse()
        if lot:
            vehicle = FleetVehicle.search([('lot_id', '=', lot.id)], limit=1)
        if not vehicle and chassis_no:
            vehicle = FleetVehicle.search([
                ('vin_sn', '=', chassis_no),
                ('company_id', 'in', [company.id, False]),
            ], limit=1)
        if not vehicle and engine_no:
            vehicle = FleetVehicle.search([
                ('engine_number', '=', engine_no),
                ('company_id', 'in', [company.id, False]),
            ], limit=1)

        if vehicle:
            updates = {}
            if lot and not vehicle.lot_id:
                updates['lot_id'] = lot.id
            if product and not vehicle.product_id:
                updates['product_id'] = product.id
            if chassis_no and not vehicle.vin_sn:
                updates['vin_sn'] = chassis_no
            if engine_no and not vehicle.engine_number:
                updates['engine_number'] = engine_no
            if vendor_partner and not vehicle.vendor_id:
                updates['vendor_id'] = vendor_partner.id
            if purchase_order and not vehicle.purchase_order_id:
                updates['purchase_order_id'] = purchase_order.id
            if vehicle.vehicle_role == 'vendor_returned':
                # Re-received from vendor: move back into Showroom Stock
                updates['vehicle_role'] = 'showroom_stock'
                updates['return_picking_id'] = False
                if showroom_state:
                    updates['state_id'] = showroom_state.id
            if updates:
                vehicle.with_context(
                    skip_fleet_product_sync=True,
                    allow_fleet_stage_transition=True,
                ).write(updates)
            return vehicle

        model = product.fleet_model_id if product else False
        if not model and product:
            model = self.env['fleet.vehicle.model'].sudo().search([('product_id', '=', product.id)], limit=1)
        if not model:
            raise UserError(_(
                'Vehicle product "%s" is not linked to a Fleet Vehicle Model.',
                product.display_name if product else chassis_no,
            ))

        vals = {
            'model_id': model.id,
            'parent_model_id': model.parent_model.id if model.parent_model else False,
            'product_id': product.id,
            'vendor_id': vendor_partner.id if vendor_partner else False,
            'purchase_order_id': purchase_order.id if purchase_order else False,
            'lot_id': lot.id if lot else False,
            'vin_sn': chassis_no or False,
            'engine_number': engine_no or False,
            'license_plate': False,
            'vehicle_role': 'showroom_stock',
            'state_id': showroom_state.id if showroom_state else False,
            'company_id': company.id if company else False,
            'car_value': product.fleet_catalog_price or product.list_price or model.base_list_price or 0.0,
            'acquisition_date': fields.Date.context_today(self),
        }
        return FleetVehicle.with_context(
            skip_fleet_product_sync=True,
            skip_auto_stock_receive=True,
            allow_system_fleet_create=True,
            allow_fleet_stage_transition=True,
        ).create(vals)

    def _validate_incoming_vehicle_serials(self):
        """Require vendor Chassis No. & Engine No. (unique, not same, qty=1) and set combined Serial on incoming receipts."""
        StockLot = self.env['stock.lot'].sudo()
        for picking in self.filtered(lambda pk: pk.picking_type_code == 'incoming' and pk.state not in ('done', 'cancel')):
            tracked_moves = picking.move_ids.filtered(
                lambda m: m.product_id.is_serial_engine_tracked and (m.quantity or 0.0) > 0.0
            )
            tracked_lines = picking.move_line_ids.filtered(
                lambda ml: ml.product_id.is_serial_engine_tracked and (ml.quantity or 0.0) > 0.0
            )
            if tracked_moves and not tracked_lines:
                raise UserError(_(
                    'Please enter a unique Chassis No. and Engine No. for received unit(s) on %s.',
                    picking.name,
                ))
            seen_chassis = set()
            seen_engines = set()
            company_id = picking.company_id.id if picking.company_id else False
            for line in tracked_lines:
                if line.product_id.uom_id.compare(line.quantity, 1.0) != 0:
                    raise UserError(_(
                        'Each received unit of "%s" on %s must have quantity 1.',
                        line.product_id.display_name,
                        picking.name,
                    ))
                chassis_no = (line.chassis_number or (line.lot_id.chassis_number if line.lot_id else '') or '').strip()
                engine_no = (line.engine_number or (line.lot_id.engine_number if line.lot_id else '') or '').strip()
                if not chassis_no or not engine_no:
                    raise UserError(_(
                        'Both Chassis No. and Engine No. are required to receive "%s" on %s.',
                        line.product_id.display_name,
                        picking.name,
                    ))
                if chassis_no.casefold() == engine_no.casefold():
                    raise UserError(_(
                        'Chassis No. and Engine No. cannot be the same (%s) on %s.',
                        chassis_no,
                        picking.name,
                    ))
                if chassis_no.casefold() in seen_chassis:
                    raise UserError(_('Duplicate Chassis No. "%s" in receipt %s.', chassis_no, picking.name))
                if engine_no.casefold() in seen_engines:
                    raise UserError(_('Duplicate Engine No. "%s" in receipt %s.', engine_no, picking.name))

                seen_chassis.add(chassis_no.casefold())
                seen_engines.add(engine_no.casefold())

                StockLot._validate_serial_engine_pair(
                    product=line.product_id,
                    chassis_no=chassis_no,
                    engine_no=engine_no,
                    company_id=company_id,
                    exclude_lot_id=line.lot_id.id if line.lot_id else False,
                )
                if not line.lot_id:
                    combined = StockLot._format_serial_engine_name(chassis_no, engine_no)
                    updates = {}
                    if (line.chassis_number or '').strip() != chassis_no:
                        updates['chassis_number'] = chassis_no
                    if (line.engine_number or '').strip() != engine_no:
                        updates['engine_number'] = engine_no
                    if line.lot_name != combined:
                        updates['lot_name'] = combined
                    if updates:
                        line.write(updates)

    def _remove_returned_fleet_vehicles(self):
        """Move fleet.vehicle records returned to suppliers into the 'Returned to Vendor' stage (removed from stock)."""
        FleetVehicle = self.env['fleet.vehicle'].sudo()
        FleetState = self.env['fleet.vehicle.state'].sudo()
        Pdi = self.env['automobile.pdi'].sudo()
        SaleOrder = self.env['sale.order'].sudo()
        returned_state = self.env.ref('automobile_sales.fleet_vehicle_state_returned', raise_if_not_found=False)
        if not returned_state:
            returned_state = FleetState.search([('name', '=', 'Returned to Vendor')], limit=1)
        if not returned_state:
            returned_state = FleetState.create({
                'name': 'Returned to Vendor',
                'sequence': 10,
                'fold': True,
            })
        for picking in self.filtered(
            lambda pk: pk.picking_type_code == 'outgoing'
            and pk.location_dest_id.usage == 'supplier'
            and pk.state == 'done'
        ):
            returned_vehicles = FleetVehicle
            veh_lines = picking.move_line_ids.filtered(
                lambda ml: ml.product_id.is_vehicle and (ml.quantity or 0.0) > 0.0
            )
            for line in veh_lines:
                veh = picking._find_fleet_vehicle_by_chassis(
                    lot=line.lot_id,
                    chassis_number=line.chassis_number,
                    product=line.product_id,
                    company=picking.company_id,
                )
                if veh:
                    returned_vehicles |= veh
            if picking.fleet_vehicle_id and not returned_vehicles:
                returned_vehicles |= picking.fleet_vehicle_id
            if not returned_vehicles:
                continue

            linked_pdis = Pdi.search([
                '|',
                ('return_picking_id', '=', picking.id),
                ('return_picking_ids', 'in', [picking.id]),
            ])
            summaries = []
            for veh in returned_vehicles:
                summaries.append(
                    f'{veh.display_name} (Chassis/VIN: {veh.vin_sn or "-"}, Engine: {veh.engine_number or "-"})'
                )
                # Clear active order references if still pointing to this returned vehicle
                active_orders = SaleOrder.search([('fleet_vehicle_id', '=', veh.id)])
                if active_orders:
                    active_orders.write({'fleet_vehicle_id': False})

            if not picking.fleet_vehicle_id and returned_vehicles[:1]:
                picking.sudo().write({'fleet_vehicle_id': returned_vehicles[:1].id})

            # Transition returned vehicle(s) to Returned to Vendor stage (stock quant is already 0 in internal stock)
            returned_vehicles.sudo().with_context(
                skip_fleet_product_sync=True,
                allow_fleet_stage_transition=True,
            ).write({
                'vehicle_role': 'vendor_returned',
                'state_id': returned_state.id,
                'sale_order_id': False,
                'customer_id': False,
                'return_picking_id': picking.id,
            })

            audit_msg = _(
                'Vehicle(s) returned to vendor via %s and moved to "Returned to Vendor" stage in Fleet Vehicles '
                '(no longer in showroom stock): %s.',
                picking.name,
                ', '.join(summaries),
            )
            for veh in returned_vehicles:
                veh.sudo().message_post(body=audit_msg)
            picking.sudo().message_post(body=audit_msg)
            for pdi in linked_pdis:
                pdi.sudo().message_post(body=audit_msg)
                if pdi.sale_order_id:
                    pdi.sale_order_id.sudo().message_post(body=audit_msg)
                pdi.sudo()._notify_vendor_return_completed(
                    return_picking=picking,
                    returned_vehicles=returned_vehicles,
                )

    def _action_done(self):
        """Internal helper to action done."""
        res = super()._action_done()
        Allotment = self.env['automobile.vehicle.allotment'].sudo()
        for receipt in self.filtered(lambda pk: pk.picking_type_code == 'incoming' and pk.state == 'done'):
            created_vehicles = self.env['fleet.vehicle'].sudo()
            for line in receipt.move_line_ids.filtered(
                lambda ml: ml.product_id.is_serial_engine_tracked and ml.lot_id and (ml.quantity or 0.0) > 0.0
            ):
                chassis_no = (line.chassis_number or line.lot_id.chassis_number or '').strip()
                engine_no = (line.engine_number or line.lot_id.engine_number or '').strip()
                lot_updates = {}
                if chassis_no and line.lot_id.chassis_number != chassis_no:
                    lot_updates['chassis_number'] = chassis_no
                if engine_no and line.lot_id.engine_number != engine_no:
                    lot_updates['engine_number'] = engine_no
                if lot_updates:
                    line.lot_id.sudo().write(lot_updates)
                if line.product_id.is_vehicle:
                    receipt_vendor = (
                        (receipt.purchase_id.partner_id if receipt.purchase_id else False)
                        or receipt.partner_id
                    )
                    veh = receipt.sudo()._ensure_showroom_vehicle_for_lot(
                        lot=line.lot_id,
                        product=line.product_id,
                        company=receipt.company_id or self.env.company,
                        engine_number=engine_no,
                        vendor=receipt_vendor,
                    )
                    if veh:
                        created_vehicles |= veh
            if created_vehicles:
                Allotment._notify_waiting_allotments_on_stock_arrival(
                    created_vehicles,
                    purchase_order=receipt.purchase_id,
                )
        for receipt in self.filtered(
            lambda pk: pk.picking_type_code == 'incoming'
            and pk.state == 'done'
            and pk.purchase_id
            and pk.purchase_id.sudo().automobile_source_pdi_id
        ):
            po_sudo = receipt.purchase_id.sudo()
            old_pdi = po_sudo.automobile_source_pdi_id
            order = old_pdi.sale_order_id or po_sudo.automobile_sale_order_id
            if not order:
                continue
            # Ensure Inventory Manager has a pending replacement allotment to allot the received vehicle
            open_allot = order.allotment_ids.filtered(lambda a: a.state in ('pending', 'waiting_stock'))[:1]
            if not open_allot:
                order._create_vehicle_allotment(
                    allotment_type='replacement',
                    source_pdi=old_pdi,
                )
            else:
                open_allot.action_refresh_stock()
        for receipt in self.filtered(
            lambda pk: pk.picking_type_code == 'incoming'
            and pk.state == 'done'
            and pk.purchase_id
            and pk.purchase_id.sudo().automobile_license_plate_id
        ):
            po_sudo = receipt.purchase_id.sudo()
            plate = po_sudo.automobile_license_plate_id
            if plate.state == 'ordered':
                plate.with_context(skip_state_lock=True).write({'state': 'received'})
                plate._ensure_plate_fitment_repair_order()
                msg = _(
                    'HSRP plates received via incoming receipt %s (PO: %s).',
                    receipt.name,
                    po_sudo.name,
                )
                plate.message_post(body=msg)
                if plate.rto_id:
                    plate.rto_id.sudo().message_post(body=msg)
        # Remove returned Fleet Vehicle(s) when a supplier vehicle return transfer completes
        self.sudo()._remove_returned_fleet_vehicles()
        return res

    def action_create_pdi(self):
        """Execute workflow action: create pdi."""
        self.ensure_one()
        if not self.is_automobile_delivery:
            raise UserError(_('PDI Checklists only apply to automobile customer delivery orders.'))
        if self.sale_id.pdi_id and self.sale_id.rto_id:
            return self.action_open_pdi()
        self.sudo()._check_and_create_automobile_pdi()
        return self.action_open_pdi()

    def _validate_pdi_vendor_return_vehicle(self):
        """Ensure a Failed PDI vendor return picking returns the exact same vehicle that failed PDI."""
        for picking in self.filtered(
            lambda pk: pk.picking_type_code == 'outgoing'
            and pk.location_dest_id.usage == 'supplier'
            and pk.state not in ('done', 'cancel')
        ):
            linked_pdi, expected_veh, expected_lot = picking._get_failed_pdi_return_target()
            if not linked_pdi or not expected_veh:
                continue
            if picking.fleet_vehicle_id != expected_veh:
                picking.sudo().write({'fleet_vehicle_id': expected_veh.id})
            expected_chassis = (expected_veh.vin_sn or '').strip().upper()
            veh_move = picking.move_ids.filtered(
                lambda m: m.product_id.is_vehicle and m.state not in ('done', 'cancel')
            )[:1]
            veh_lines = picking.move_line_ids.filtered(lambda ml: ml.product_id.is_vehicle)
            # If no move line (or an unassigned line) is present yet, try reserving the exact failed lot right now
            # so super().button_validate() can NEVER auto-assign a different FIFO vehicle from stock.
            if expected_lot and veh_move and (
                not veh_lines or all(not ml.lot_id for ml in veh_lines)
            ):
                picking.sudo()._release_lot_reservations(
                    expected_lot.product_id,
                    expected_lot,
                    exclude_picking=picking,
                    company_id=picking.company_id.id if picking.company_id else False,
                )
                reserved = picking.sudo()._reserve_exact_lot_on_move(veh_move, expected_lot)
                if not reserved:
                    raise UserError(_(
                        'Cannot validate Vendor Return %s for Failed PDI %s because the exact failed vehicle %s '
                        '(Chassis/VIN: %s, Serial: %s) is not available in internal stock to return.',
                        picking.name,
                        linked_pdi.name,
                        expected_veh.display_name,
                        expected_veh.vin_sn or '-',
                        expected_lot.name,
                    ))
                veh_lines = picking.move_line_ids.filtered(lambda ml: ml.product_id.is_vehicle)

            if expected_lot and not veh_lines:
                raise UserError(_(
                    'Vendor Return %s is for Failed PDI %s and must return the exact failed vehicle %s '
                    '(Chassis/VIN: %s, Serial: %s).',
                    picking.name,
                    linked_pdi.name,
                    expected_veh.display_name,
                    expected_veh.vin_sn or '-',
                    expected_lot.name,
                ))
            for line in veh_lines:
                line_lot = line.lot_id
                line_chassis = (
                    (line.chassis_number or '')
                    or (line_lot.chassis_number if line_lot else '')
                    or (line_lot.name if line_lot else '')
                ).strip().upper()
                matches_lot = bool(expected_lot and line_lot and line_lot == expected_lot)
                matches_chassis = bool(expected_chassis and line_chassis and line_chassis == expected_chassis)
                if expected_lot and not matches_lot and not matches_chassis:
                    raise UserError(_(
                        'Vendor Return %s is for Failed PDI %s and must return the exact failed vehicle %s '
                        '(Chassis/VIN: %s), not "%s".',
                        picking.name,
                        linked_pdi.name,
                        expected_veh.display_name,
                        expected_veh.vin_sn or expected_lot.name,
                        line_lot.name if line_lot else (line.chassis_number or _('unassigned')),
                    ))
                if not expected_lot and expected_chassis and line_chassis and not matches_chassis:
                    raise UserError(_(
                        'Vendor Return %s is for Failed PDI %s and must return the exact failed vehicle %s '
                        '(Chassis/VIN: %s), not "%s".',
                        picking.name,
                        linked_pdi.name,
                        expected_veh.display_name,
                        expected_veh.vin_sn,
                        line_chassis,
                    ))

    def button_validate(self):
        """Handle button validate."""
        auto_pickings = self.filtered('is_automobile_delivery')
        other_pickings = self - auto_pickings
        for picking in auto_pickings:
            order = picking.sale_id
            order_sudo = order.sudo()
            order._check_delivery_permission()
            if order.needs_order_change_approval:
                raise UserError(_(
                    'Sales Order %s has pending Sales Manager / Customer revision approval and cannot be delivered yet.',
                    order.name,
                ))
            if not order_sudo.pdi_id or order_sudo.pdi_id.state != 'passed':
                raise UserError(_('PDI Checklist must be marked PASSED before delivering %s.', order.name))
            if not order_sudo.insurance_policy_id or order_sudo.insurance_policy_id.state != 'issued':
                raise UserError(_('Vehicle Insurance Policy must be marked ISSUED before delivering %s.', order.name))
            if not order_sudo.rto_id or order_sudo.rto_id.state != 'completed':
                raise UserError(_('RTO Registration must be marked COMPLETED before delivering %s.', order.name))
            if order_sudo.rto_id.plate_state != 'affixed':
                raise UserError(_('HSRP License Plate must be AFFIXED on the vehicle before delivering %s.', order.name))
            if order_sudo.rto_id.rc_state != 'digital_issued':
                raise UserError(_('Digital RC must be ISSUED in RC Book before delivering %s.', order.name))
            if order_sudo._get_customisation_order_lines():
                if not order_sudo.customisation_repair_id or order_sudo.customisation_repair_id.state != 'done':
                    raise UserError(_(
                        'Vehicle Customisation Repair Order (%s) must be completed (Done) before delivering %s.',
                        order_sudo.customisation_repair_id.name if order_sudo.customisation_repair_id else _('Pending'),
                        order.name,
                    ))
            order.invalidate_recordset(['is_customer_invoice_paid'])
            if not order.is_customer_invoice_paid:
                raise UserError(_(
                    'Sales Order %s must be fully paid by the customer before validating vehicle delivery.',
                    order.name,
                ))

        if other_pickings:
            vendor_returns = other_pickings.filtered('is_vendor_vehicle_return')
            if vendor_returns and not self._is_inventory_manager_user():
                raise AccessError(_(
                    'Only an Inventory Manager or Dealership Administrator can validate a Vendor Return transfer (%s).',
                    ', '.join(vendor_returns.mapped('name')),
                ))
            other_pickings._validate_pdi_vendor_return_vehicle()
            other_pickings._validate_incoming_vehicle_serials()
        res = True
        if auto_pickings:
            res = super(StockPicking, auto_pickings.sudo().with_context(skip_sms=True)).button_validate()
        if other_pickings:
            other_res = super(StockPicking, other_pickings).button_validate()
            if not auto_pickings:
                res = other_res

        delivered_state = self.env.ref('automobile_sales.fleet_vehicle_state_delivered', raise_if_not_found=False)
        for picking in auto_pickings.filtered(lambda p: p.state == 'done'):
            order = picking.sudo().sale_id
            vehicle = order.sudo()._assign_or_create_fleet_unit()
            if vehicle:
                vals = {
                    'customer_id': order.partner_id.id,
                    'driver_id': order.partner_id.id,
                    'vehicle_role': 'customer_sold',
                    'acquisition_date': fields.Date.context_today(picking),
                }
                if order.rto_id and order.rto_id.perm_reg_no and not vehicle.license_plate:
                    vals['license_plate'] = order.rto_id.perm_reg_no.strip()
                if delivered_state:
                    vals['state_id'] = delivered_state.id
                vehicle.sudo().with_context(
                    skip_fleet_product_sync=True,
                    allow_fleet_stage_transition=True,
                ).write(vals)
        return res

    @api.model
    def _strip_unauthorized_picking_buttons(self, arch_str):
        """Hide optional barcode/allocation smart buttons when user lacks target model access."""
        if not arch_str or self.env.su:
            return arch_str
        can_stock = self.env.user.has_group('stock.group_stock_user')
        can_batch = (
            'stock.picking.batch' in self.env
            and self.env['stock.picking.batch'].has_access('read')
        )
        if can_stock and can_batch:
            return arch_str
        from lxml import etree
        root = etree.fromstring(arch_str.encode('utf-8'))
        changed = False
        if root.tag == 'form':
            if not can_batch:
                for btn in root.xpath(".//button[@name='action_open_picking_client_action']"):
                    parent = btn.getparent()
                    if parent is not None:
                        parent.remove(btn)
                        changed = True
            if not can_stock:
                for btn in root.xpath(".//button[@name='action_view_allocation_report']"):
                    parent = btn.getparent()
                    if parent is not None:
                        parent.remove(btn)
                        changed = True
        return etree.tostring(root, encoding='unicode') if changed else arch_str

    @api.model
    def get_view(self, view_id=None, view_type='form', **options):
        res = super().get_view(view_id=view_id, view_type=view_type, **options)
        if view_type == 'form' and res and res.get('arch'):
            res['arch'] = self._strip_unauthorized_picking_buttons(res['arch'])
        return res

    @api.model
    def get_views(self, views, options=None):
        res = super().get_views(views, options=options)
        view_info = res.get('views', {}).get('form')
        if view_info and view_info.get('arch'):
            view_info['arch'] = self._strip_unauthorized_picking_buttons(view_info['arch'])
        return res

    def action_open_pdi(self):
        """Open window action for pdi."""
        self.ensure_one()
        if not self.sale_id:
            return False
        return self.sale_id.with_context(open_active_pdi_form=True).action_open_pdi()

    def action_open_rto(self):
        """Open window action for rto."""
        self.ensure_one()
        if not self.sale_id:
            return False
        return self.sale_id.action_open_rto()

    def action_open_insurance_policy(self):
        self.ensure_one()
        if not self.sale_id:
            return False
        return self.sale_id.with_context(open_active_policy_form=True).action_open_insurance_policy()

    def action_open_fleet_vehicle(self):
        """Open the allotted or returned Fleet Vehicle linked to this picking."""
        self.ensure_one()
        if not self.fleet_vehicle_id:
            return False
        return {
            'name': _('Fleet Vehicle'),
            'type': 'ir.actions.act_window',
            'res_model': 'fleet.vehicle',
            'res_id': self.fleet_vehicle_id.id,
            'view_mode': 'form',
        }
