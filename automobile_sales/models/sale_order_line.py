# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.tools import float_compare


COMMERCIAL_APPROVAL_FIELDS = (
    'product_id',
    'name',
    'product_uom_qty',
    'price_unit',
    'discount',
    'tax_ids',
)


AUTOMOBILE_LINE_TYPES = [
    ('vehicle', 'Vehicle (Ex-Showroom)'),
    ('road_tax', 'Road Tax'),
    ('insurance', 'Vehicle Insurance'),
    ('rto_charge', 'RTO Registration Charges'),
    ('fancy_number', 'Fancy / Choice Number Fee'),
    ('hsrp_plate', 'HSRP License Plate Charges'),
    ('test_drive_extra_km', 'Test Drive Extra KM Charge'),
    ('accessory', 'Accessory / Option'),
    ('trade_in', 'Trade-In Deduction'),
    ('discount', 'Global Discount'),
    ('other', 'Other'),
]

AUTOMOBILE_SECTION_KEYS = [
    ('vehicle', 'Vehicle'),
    ('service_fee', 'Service Fees'),
    ('customisation', 'Customisations'),
    ('discount', 'Discount'),
    ('trade_in', 'Trade-In'),
]


class SaleOrderLine(models.Model):
    """Automobile dealership extensions for sale.order.line."""

    _inherit = 'sale.order.line'

    automobile_line_type = fields.Selection(
        selection=AUTOMOBILE_LINE_TYPES,
        string='Automobile Line Type',
        default='other',
        help='Classifies the quotation line (Vehicle, Accessory, Road Tax, Insurance, RTO, Fancy Number, HSRP, Discount, Trade-In, or Test Drive Extra KM) for pricing and section rules.',
    )
    automobile_section_key = fields.Selection(
        selection=AUTOMOBILE_SECTION_KEYS,
        string='Automobile Section',
        copy=True,
        help='Groups order lines under standard dealership quotation sections.',
    )
    job_card_line_id = fields.Many2one(
        'automobile.job.card.line',
        string='Job Card Customisation Line',
        copy=False,
        ondelete='set null',
    )
    trade_in_id = fields.Many2one(
        'automobile.trade.in',
        string='Trade-In Record',
        copy=False,
        ondelete='set null',
    )
    test_drive_id = fields.Many2one(
        'automobile.test.drive',
        string='Test Drive Appointment',
        copy=False,
        ondelete='set null',
        help='Test Drive Appointment linked to this extra KM charge line.',
    )

    @api.onchange('product_id')
    def _onchange_product_id_auto_type(self):
        """Update dependent fields when product id auto type changes."""
        for line in self:
            if not line.product_id:
                continue
            company = line.company_id or line.order_id.company_id or self.env.company
            if line.product_id.is_vehicle:
                line.automobile_line_type = 'vehicle'
            elif line.product_id.is_vehicle_accessory:
                line.automobile_line_type = 'accessory'
            elif line.product_id == company._get_automobile_service_product('road_tax', create_if_missing=False):
                line.automobile_line_type = 'road_tax'
            elif line.product_id == company._get_automobile_service_product('insurance', create_if_missing=False):
                line.automobile_line_type = 'insurance'
            elif line.product_id == company._get_automobile_service_product('rto_charge', create_if_missing=False):
                line.automobile_line_type = 'rto_charge'
            elif line.product_id == company._get_automobile_service_product('fancy_number', create_if_missing=False):
                line.automobile_line_type = 'fancy_number'
            elif line.product_id == company._get_automobile_service_product('hsrp_plate', create_if_missing=False):
                line.automobile_line_type = 'hsrp_plate'
            elif line.product_id == company._get_automobile_service_product('test_drive_extra_km', create_if_missing=False):
                line.automobile_line_type = 'test_drive_extra_km'
            elif line.product_id == company._get_automobile_service_product('trade_in', create_if_missing=False):
                line.automobile_line_type = 'trade_in'
            elif company.sale_discount_product_id and line.product_id == company.sale_discount_product_id:
                line.automobile_line_type = 'discount'

    def _is_approval_tracked_line(self):
        """Internal helper to is approval tracked line."""
        self.ensure_one()
        return bool(
            not self.display_type
            and not getattr(self, 'is_downpayment', False)
            and self.order_id
            and self.order_id.is_automobile_order
            and self.order_id.state != 'cancel'
        )

    @api.model_create_multi
    def create(self, vals_list):
        """Create records with automobile dealership defaults and validations."""
        lines = super().create(vals_list)
        if not self.env.context.get('skip_line_approval_reset'):
            changes_by_order = {}
            for line in lines:
                if line._is_approval_tracked_line():
                    label = line.name or line.product_id.display_name or _('New Line')
                    changes_by_order.setdefault(line.order_id, []).append(
                        _('Added line: %s', label)
                    )
            for order, summaries in changes_by_order.items():
                order._trigger_order_change_reapproval(reason='; '.join(summaries))
        return lines

    def write(self, vals):
        """Update records while enforcing dealership workflow locks and syncs."""
        track = (
            not self.env.context.get('skip_line_approval_reset')
            and any(fname in vals for fname in COMMERCIAL_APPROVAL_FIELDS)
        )
        snapshots = {}
        if track:
            for line in self:
                if line._is_approval_tracked_line():
                    snapshots[line.id] = {
                        'order': line.order_id,
                        'label': line.name or line.product_id.display_name or _('Order Line'),
                        'product_id': line.product_id.id,
                        'product_name': line.product_id.display_name or '',
                        'name': (line.name or '').strip(),
                        'product_uom_qty': line.product_uom_qty,
                        'price_unit': line.price_unit,
                        'discount': line.discount,
                        'tax_ids': set(line.tax_ids.ids),
                    }
        res = super().write(vals)
        if snapshots:
            changes_by_order = {}
            for line in self:
                snap = snapshots.get(line.id)
                if not snap or not line._is_approval_tracked_line():
                    continue
                order = line.order_id
                currency = order.currency_id or order.company_id.currency_id
                diffs = []
                if 'product_id' in vals and line.product_id.id != snap['product_id']:
                    diffs.append(
                        _('Product %s -> %s', snap['product_name'] or '-', line.product_id.display_name or '-')
                    )
                if 'name' in vals and (line.name or '').strip() != snap['name']:
                    diffs.append(
                        _('Description %s -> %s', snap['name'] or '-', (line.name or '').strip() or '-')
                    )
                if 'product_uom_qty' in vals and float_compare(
                    line.product_uom_qty or 0.0,
                    snap['product_uom_qty'] or 0.0,
                    precision_digits=4,
                ) != 0:
                    diffs.append(
                        _('Qty %s -> %s', f'{snap["product_uom_qty"]:g}', f'{line.product_uom_qty:g}')
                    )
                if 'price_unit' in vals:
                    price_diff = (line.price_unit or 0.0) - (snap['price_unit'] or 0.0)
                    price_changed = (
                        not currency.is_zero(price_diff)
                        if currency
                        else float_compare(line.price_unit or 0.0, snap['price_unit'] or 0.0, precision_digits=2) != 0
                    )
                    if price_changed:
                        diffs.append(
                            _('Unit Price %s -> %s', f'{snap["price_unit"]:,.2f}', f'{line.price_unit:,.2f}')
                        )
                if 'discount' in vals and float_compare(
                    line.discount or 0.0,
                    snap['discount'] or 0.0,
                    precision_digits=2,
                ) != 0:
                    diffs.append(
                        _('Discount %s%% -> %s%%', f'{snap["discount"]:g}', f'{line.discount:g}')
                    )
                if 'tax_ids' in vals and set(line.tax_ids.ids) != snap['tax_ids']:
                    diffs.append(_('Taxes updated'))
                if diffs:
                    label = line.name or snap['label']
                    changes_by_order.setdefault(order, []).append(
                        _('Updated line "%s" (%s)', label, ', '.join(diffs))
                    )
            for order, summaries in changes_by_order.items():
                order._trigger_order_change_reapproval(reason='; '.join(summaries))
        return res

    def unlink(self):
        """Delete records after validating dealership deletion constraints."""
        changes_by_order = {}
        if not self.env.context.get('skip_line_approval_reset'):
            for line in self:
                if line._is_approval_tracked_line():
                    label = line.name or line.product_id.display_name or _('Order Line')
                    changes_by_order.setdefault(line.order_id, []).append(
                        _('Removed line: %s', label)
                    )
        res = super().unlink()
        for order, summaries in changes_by_order.items():
            if order.exists():
                order._trigger_order_change_reapproval(reason='; '.join(summaries))
        return res

    def _action_launch_stock_rule(self, *, previous_product_uom_qty=False):
        """Defer Delivery Order procurement for automobile orders until a Fleet Vehicle is allotted."""
        if not self.env.context.get('allow_automobile_delivery_procurement'):
            deferred = self.filtered(
                lambda l: l.order_id and l.order_id.is_automobile_order and not l.order_id.fleet_vehicle_id
            )
            proceed = self - deferred
            if not proceed:
                return True
            return super(SaleOrderLine, proceed)._action_launch_stock_rule(
                previous_product_uom_qty=previous_product_uom_qty,
            )
        return super()._action_launch_stock_rule(previous_product_uom_qty=previous_product_uom_qty)
