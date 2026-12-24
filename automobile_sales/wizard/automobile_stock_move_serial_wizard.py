# -*- coding: utf-8 -*-

from odoo import Command, api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class AutomobileStockMoveSerialWizard(models.TransientModel):
    """Popup wizard for entering vendor Chassis No. & Engine No. on incoming serial_engine moves."""

    _name = 'automobile.stock.move.serial.wizard'
    _description = 'Incoming Chassis & Engine Details'

    move_id = fields.Many2one(
        'stock.move',
        string='Stock Move',
        required=True,
        ondelete='cascade',
    )
    picking_id = fields.Many2one(
        'stock.picking',
        related='move_id.picking_id',
        string='Receipt',
        readonly=True,
    )
    product_id = fields.Many2one(
        'product.product',
        related='move_id.product_id',
        string='Product',
        readonly=True,
    )
    demand_qty = fields.Float(
        related='move_id.product_uom_qty',
        string='Demand',
        readonly=True,
        help='Total units expected on this receipt line; each unit requires its own Chassis No. and Engine No. row.',
    )
    state = fields.Selection(
        related='move_id.state',
        readonly=True,
    )
    is_readonly = fields.Boolean(
        compute='_compute_is_readonly',
    )
    line_ids = fields.One2many(
        'automobile.stock.move.serial.wizard.line',
        'wizard_id',
        string='Unit Details',
        help='Enter one unique Chassis No. and Engine No. pair per physical unit being received.',
    )

    @api.depends('move_id.state')
    def _compute_is_readonly(self):
        for wiz in self:
            wiz.is_readonly = wiz.move_id.state in ('done', 'cancel')

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        move_id = res.get('move_id') or self.env.context.get('default_move_id')
        if move_id and 'line_ids' in fields_list:
            move = self.env['stock.move'].browse(move_id)
            if move.exists():
                move.picking_id._prepare_serial_engine_move_lines()
                existing_mls = move.move_line_ids
                target_count = max(len(existing_mls), int(round(move.quantity or move.product_uom_qty or 0.0)))
                lines = []
                for idx in range(target_count):
                    ml = existing_mls[idx] if idx < len(existing_mls) else False
                    lines.append(Command.create({
                        'sequence': (idx + 1) * 10,
                        'move_line_id': ml.id if ml else False,
                        'lot_id': ml.lot_id.id if ml and ml.lot_id else False,
                        'chassis_number': (ml.chassis_number or (ml.lot_id.chassis_number if ml.lot_id else '') or False) if ml else False,
                        'engine_number': (ml.engine_number or (ml.lot_id.engine_number if ml.lot_id else '') or False) if ml else False,
                        'quantity': 1.0,
                    }))
                res['line_ids'] = lines
        return res

    def action_confirm_serials(self):
        """Validate all lines are filled & unique, then save Chassis/Engine numbers back to move_line_ids."""
        self.ensure_one()
        move = self.move_id
        if self.is_readonly:
            return {'type': 'ir.actions.act_window_close'}
        if not move.product_id.is_serial_engine_tracked:
            raise UserError(_('This popup is only for products tracked by Unique Chassis & Engine No.'))

        StockLot = self.env['stock.lot'].sudo()
        StockMoveLine = self.env['stock.move.line']
        picking = move.picking_id
        company_id = picking.company_id.id if picking.company_id else self.env.company.id

        # Require every line in the popup to be filled before confirming
        seen_chassis = set()
        seen_engines = set()
        for idx, line in enumerate(self.line_ids, start=1):
            chassis = (line.chassis_number or (line.lot_id.chassis_number if line.lot_id else '') or '').strip()
            engine = (line.engine_number or (line.lot_id.engine_number if line.lot_id else '') or '').strip()
            if not chassis or not engine:
                raise ValidationError(_(
                    'Please fill both Chassis No. and Engine No. on row #%s before confirming.',
                    idx,
                ))
            dup_msg = line._check_inline_conflict(
                seen_chassis=seen_chassis,
                seen_engines=seen_engines,
                row_num=idx,
            )
            if dup_msg:
                raise ValidationError(dup_msg)
            seen_chassis.add(chassis.casefold())
            seen_engines.add(engine.casefold())
            StockLot._validate_serial_engine_pair(
                product=move.product_id,
                chassis_no=chassis,
                engine_no=engine,
                company_id=company_id,
                exclude_lot_id=line.lot_id.id if line.lot_id else False,
            )

        kept_mls = self.env['stock.move.line']
        for line in self.line_ids:
            chassis = (line.chassis_number or (line.lot_id.chassis_number if line.lot_id else '') or '').strip()
            engine = (line.engine_number or (line.lot_id.engine_number if line.lot_id else '') or '').strip()
            ml = line.move_line_id if line.move_line_id and line.move_line_id.move_id == move else False
            if ml:
                if not ml.lot_id:
                    ml.write({
                        'chassis_number': chassis,
                        'engine_number': engine,
                        'lot_name': StockLot._format_serial_engine_name(chassis, engine),
                        'quantity': 1.0,
                        'picked': True,
                    })
                kept_mls |= ml
            else:
                new_ml = StockMoveLine.create({
                    'move_id': move.id,
                    'picking_id': picking.id,
                    'product_id': move.product_id.id,
                    'uom_id': move.product_uom.id,
                    'location_id': move.location_id.id,
                    'location_dest_id': move.location_dest_id.id,
                    'chassis_number': chassis,
                    'engine_number': engine,
                    'lot_name': StockLot._format_serial_engine_name(chassis, engine),
                    'quantity': 1.0,
                    'picked': True,
                    'company_id': company_id,
                })
                kept_mls |= new_ml

        extra_mls = (move.move_line_ids - kept_mls).filtered(lambda l: not l.lot_id and l.state not in ('done', 'cancel'))
        if extra_mls:
            extra_mls.unlink()

        return {'type': 'ir.actions.act_window_close'}


class AutomobileStockMoveSerialWizardLine(models.TransientModel):
    """Per-unit row inside the incoming Chassis & Engine assignment popup."""

    _name = 'automobile.stock.move.serial.wizard.line'
    _description = 'Incoming Chassis & Engine Line'
    _order = 'sequence, id'

    sequence = fields.Integer(default=10)
    wizard_id = fields.Many2one(
        'automobile.stock.move.serial.wizard',
        required=True,
        ondelete='cascade',
    )
    product_id = fields.Many2one(
        'product.product',
        related='wizard_id.product_id',
        string='Product',
        readonly=True,
    )
    move_line_id = fields.Many2one(
        'stock.move.line',
        string='Move Line',
    )
    lot_id = fields.Many2one(
        'stock.lot',
        string='Serial Number',
        readonly=True,
        help='Generated or existing serial lot record created when the receipt is validated.',
    )
    chassis_number = fields.Char(
        string='Chassis No.',
        help="Enter the manufacturer's unique Chassis / VIN number for this unit; must not duplicate any existing unit.",
    )
    engine_number = fields.Char(
        string='Engine No.',
        help="Enter the manufacturer's unique Engine number for this unit; must not duplicate any existing unit.",
    )
    serial_preview = fields.Char(
        string='Serial Number (Preview)',
        compute='_compute_serial_preview',
        help='Read-only preview of the combined serial number ("Chassis No. / Engine No.") that will be assigned on validation.',
    )
    quantity = fields.Float(
        string='Quantity',
        default=1.0,
        readonly=True,
        help='Fixed at 1.0 unit per unique Chassis & Engine serial number.',
    )

    @api.depends('lot_id', 'lot_id.name', 'chassis_number', 'engine_number')
    def _compute_serial_preview(self):
        StockLot = self.env['stock.lot']
        for line in self:
            if line.lot_id:
                line.serial_preview = line.lot_id.name
            elif line.chassis_number and line.engine_number:
                line.serial_preview = StockLot._format_serial_engine_name(line.chassis_number, line.engine_number)
            else:
                line.serial_preview = False

    def _other_sibling_lines(self):
        self.ensure_one()
        return self.wizard_id.line_ids.filtered(
            lambda l: l != self and (not self._origin or l._origin != self._origin)
        )

    def _other_picking_lines(self):
        self.ensure_one()
        move = self.wizard_id.move_id
        picking = move.picking_id if move else False
        if not picking:
            return self.env['stock.move.line']
        return picking.move_line_ids.filtered(lambda ml: ml.move_id != move)

    def _check_inline_conflict(self, field_changed=None, seen_chassis=None, seen_engines=None, row_num=None):
        """Return conflict error message if Chassis No. or Engine No. duplicates popup, picking, or DB records."""
        self.ensure_one()
        chassis = (self.chassis_number or '').strip()
        engine = (self.engine_number or '').strip()
        row_prefix = _('Row #%s: ', row_num) if row_num else ''

        if chassis and engine and chassis.casefold() == engine.casefold():
            return _('%sChassis No. and Engine No. cannot be the same (%s).', row_prefix, chassis)

        if seen_chassis is not None and chassis and chassis.casefold() in seen_chassis:
            return _('%sDuplicate Chassis No. "%s" in popup.', row_prefix, chassis)
        if seen_engines is not None and engine and engine.casefold() in seen_engines:
            return _('%sDuplicate Engine No. "%s" in popup.', row_prefix, engine)
        if seen_engines is not None and chassis and chassis.casefold() in seen_engines:
            return _('%sChassis No. "%s" matches an Engine No. in another row.', row_prefix, chassis)
        if seen_chassis is not None and engine and engine.casefold() in seen_chassis:
            return _('%sEngine No. "%s" matches a Chassis No. in another row.', row_prefix, engine)

        if seen_chassis is None and seen_engines is None:
            for sib in self._other_sibling_lines():
                sib_c = (sib.chassis_number or '').strip()
                sib_e = (sib.engine_number or '').strip()
                if field_changed != 'engine' and chassis:
                    if sib_c and sib_c.casefold() == chassis.casefold():
                        return _('Duplicate Chassis No. "%s" already entered in another row of this popup.', chassis)
                    if sib_e and sib_e.casefold() == chassis.casefold():
                        return _('Chassis No. "%s" matches an Engine No. entered in another row of this popup.', chassis)
                if field_changed != 'chassis' and engine:
                    if sib_e and sib_e.casefold() == engine.casefold():
                        return _('Duplicate Engine No. "%s" already entered in another row of this popup.', engine)
                    if sib_c and sib_c.casefold() == engine.casefold():
                        return _('Engine No. "%s" matches a Chassis No. entered in another row of this popup.', engine)

        for other_ml in self._other_picking_lines():
            other_c = (other_ml.chassis_number or (other_ml.lot_id.chassis_number if other_ml.lot_id else '') or '').strip()
            other_e = (other_ml.engine_number or (other_ml.lot_id.engine_number if other_ml.lot_id else '') or '').strip()
            if field_changed != 'engine' and chassis:
                if other_c and other_c.casefold() == chassis.casefold():
                    return _('Chassis No. "%s" is already used on another line of receipt %s.', chassis, other_ml.picking_id.name)
                if other_e and other_e.casefold() == chassis.casefold():
                    return _('Chassis No. "%s" matches an Engine No. on another line of receipt %s.', chassis, other_ml.picking_id.name)
            if field_changed != 'chassis' and engine:
                if other_e and other_e.casefold() == engine.casefold():
                    return _('Engine No. "%s" is already used on another line of receipt %s.', engine, other_ml.picking_id.name)
                if other_c and other_c.casefold() == engine.casefold():
                    return _('Engine No. "%s" matches a Chassis No. on another line of receipt %s.', engine, other_ml.picking_id.name)

        StockLot = self.env['stock.lot'].sudo()
        move = self.wizard_id.move_id
        company_id = move.picking_id.company_id.id if move and move.picking_id and move.picking_id.company_id else self.env.company.id
        try:
            StockLot._validate_serial_engine_pair(
                product=move.product_id if move else self.product_id,
                chassis_no=chassis if field_changed != 'engine' else False,
                engine_no=engine if field_changed != 'chassis' else False,
                company_id=company_id,
                exclude_lot_id=self.lot_id.id if self.lot_id else False,
            )
        except ValidationError as exc:
            return str(exc)
        return False

    @api.onchange('chassis_number')
    def _onchange_chassis_number_validate(self):
        for line in self:
            if line.chassis_number:
                line.chassis_number = line.chassis_number.strip()
            msg = line._check_inline_conflict(field_changed='chassis')
            if msg:
                line.chassis_number = False
                return {'warning': {'title': _('Invalid / Duplicate Chassis No.'), 'message': msg}}

    @api.onchange('engine_number')
    def _onchange_engine_number_validate(self):
        for line in self:
            if line.engine_number:
                line.engine_number = line.engine_number.strip()
            msg = line._check_inline_conflict(field_changed='engine')
            if msg:
                line.engine_number = False
                return {'warning': {'title': _('Invalid / Duplicate Engine No.'), 'message': msg}}
