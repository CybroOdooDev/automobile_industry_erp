# -*- coding: utf-8 -*-

from lxml import etree

from odoo import api, fields, models, _
from odoo.exceptions import AccessError


_REPAIR_SYSTEM_WRITE_FIELDS = frozenset({
    'message_main_attachment_id',
    'message_follower_ids',
    'message_ids',
    'activity_ids',
})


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
    automobile_allotment_id = fields.Many2one(
        'automobile.vehicle.allotment',
        string='Vehicle Allotment',
        copy=False,
        tracking=True,
        help='Vehicle allotment that triggered this customisation repair order.',
    )
    is_automobile_customisation = fields.Boolean(
        string='Vehicle Customisation Repair',
        default=False,
        copy=False,
        tracking=True,
        help='Indicates this Repair Order installs customer-selected vehicle customisation accessories before delivery.',
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Fleet Vehicle',
        copy=False,
        tracking=True,
        check_company=True,
        help='Exact Fleet Vehicle undergoing repair (automatically populated when PDI fails or HSRP plate fitment runs).',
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

    def _is_repair_inventory_manager(self):
        """Return True if the user is an Inventory Manager, Dealership Administrator, or System."""
        return bool(
            self.env.su
            or self.env.user.has_group('automobile_sales.group_automobile_inventory_manager')
            or self.env.user.has_group('automobile_sales.group_automobile_admin')
            or self.env.user.has_group('base.group_system')
        )

    def _check_repair_inventory_manager(self, action_label=None):
        """Restrict Repair Order creation, editing, deletion, and execution strictly to Inventory Managers."""
        if not self._is_repair_inventory_manager():
            raise AccessError(_(
                'Only the Inventory Manager can %s Repair Orders.',
                action_label or _('manage or execute'),
            ))

    @api.model
    def _restrict_repair_view_for_non_inventory_manager(self, arch):
        """Force read-only (no create/edit/delete) on Repair Order views for non-Inventory Managers."""
        if not arch or self._is_repair_inventory_manager():
            return arch
        doc = etree.fromstring(arch)
        if doc.tag in ('form', 'list', 'tree', 'kanban'):
            doc.set('create', '0')
            doc.set('edit', '0')
            doc.set('delete', '0')
        return etree.tostring(doc, encoding='unicode')

    @api.model
    def get_view(self, view_id=None, view_type='form', **options):
        """Enforce read-only Repair Order view attributes for non-Inventory Manager users."""
        res = super().get_view(view_id=view_id, view_type=view_type, **options)
        if res and res.get('arch') and view_type in ('form', 'list', 'kanban'):
            res['arch'] = self._restrict_repair_view_for_non_inventory_manager(res['arch'])
        return res

    @api.model
    def get_views(self, views, options=None):
        """Enforce read-only Repair Order view attributes across list/kanban/form for non-Inventory Managers."""
        res = super().get_views(views, options=options)
        if not self._is_repair_inventory_manager():
            for view_type in ('list', 'kanban', 'form'):
                view_info = res.get('views', {}).get(view_type)
                if view_info and view_info.get('arch'):
                    view_info['arch'] = self._restrict_repair_view_for_non_inventory_manager(view_info['arch'])
        return res

    @api.model_create_multi
    def create(self, vals_list):
        self._check_repair_inventory_manager(_('create'))
        records = super().create(vals_list)
        if not self.env.context.get('skip_repair_created_mail'):
            custom_repairs = records.filtered('is_automobile_customisation')
            other_repairs = records - custom_repairs
            if custom_repairs and not self.env.context.get('skip_customisation_mail'):
                custom_repairs.sudo()._send_inventory_manager_customisation_email()
            if other_repairs:
                other_repairs.sudo()._send_inventory_manager_repair_created_email()
        return records

    def write(self, vals):
        if not self.env.su:
            non_system_fields = set(vals) - _REPAIR_SYSTEM_WRITE_FIELDS
            if non_system_fields:
                self._check_repair_inventory_manager(_('modify'))
        return super().write(vals)

    def unlink(self):
        self._check_repair_inventory_manager(_('delete'))
        return super().unlink()

    def action_validate(self):
        self._check_repair_inventory_manager(_('confirm'))
        return super().action_validate()

    def action_repair_end(self):
        self._check_repair_inventory_manager(_('complete'))
        return super().action_repair_end()

    def action_assign(self):
        self._check_repair_inventory_manager(_('reserve parts for'))
        return super().action_assign()

    def action_unreserve(self):
        self._check_repair_inventory_manager(_('unreserve parts for'))
        return super().action_unreserve()

    def action_repair_cancel(self):
        self._check_repair_inventory_manager(_('cancel'))
        return super().action_repair_cancel()

    def action_repair_cancel_draft(self):
        self._check_repair_inventory_manager(_('reset to draft'))
        return super().action_repair_cancel_draft()

    def action_create_sale_order(self):
        self._check_repair_inventory_manager(_('create quotations from'))
        return super().action_create_sale_order()

    def action_create_invoice(self):
        self._check_repair_inventory_manager(_('create invoices from'))
        return super().action_create_invoice()

    def action_generate_serial(self):
        self._check_repair_inventory_manager(_('generate serials on'))
        return super().action_generate_serial()

    @api.model
    def _get_customisation_inventory_managers(self):
        """Return active Inventory Manager user(s) responsible for vehicle customisations."""
        inv_group = self.env.ref('automobile_sales.group_automobile_inventory_manager', raise_if_not_found=False)
        if inv_group:
            users = self.env['res.users'].sudo().search([
                ('active', '=', True),
                ('share', '=', False),
                ('all_group_ids', 'in', [inv_group.id]),
            ], order='id asc')
            dedicated = users.filtered(
                lambda u: not u._is_system() and not u.has_group('automobile_sales.group_automobile_admin')
            )
            if dedicated:
                return dedicated
            non_sys = users.filtered(lambda u: not u._is_system())
            if non_sys:
                return non_sys
            if users:
                return users
        admin_group = self.env.ref('automobile_sales.group_automobile_admin', raise_if_not_found=False)
        if admin_group:
            users = self.env['res.users'].sudo().search([
                ('active', '=', True),
                ('share', '=', False),
                ('all_group_ids', 'in', [admin_group.id]),
            ], order='id asc', limit=1)
            if users:
                return users
        return self.env.user

    def _get_repair_type_label(self):
        """Return a human-readable repair category label for Inventory Manager notifications."""
        self.ensure_one()
        rec_sudo = self.sudo()
        if rec_sudo.is_automobile_customisation:
            return _('Vehicle Customisation Repair')
        if rec_sudo.automobile_pdi_id:
            return _('Failed PDI Repair')
        if rec_sudo.automobile_license_plate_id:
            return _('HSRP License Plate Fitment Repair')
        return _('Repair Order')

    def _send_inventory_manager_repair_created_email(self):
        """Notify Inventory Manager(s) by email whenever a Repair Order is created."""
        template = self.env.ref(
            'automobile_sales.mail_template_repair_created_inventory_manager',
            raise_if_not_found=False,
        )
        if not template:
            return
        for rec in self:
            inv_managers = rec._get_customisation_inventory_managers()
            emailed_names = []
            for mgr in inv_managers:
                recipient_partner = mgr.partner_id
                target_email = mgr.email or recipient_partner.email
                if not target_email:
                    continue
                rec.company_id._send_automobile_mail(
                    template,
                    rec.id,
                    recipient_partner=recipient_partner if recipient_partner.email else None,
                    email_to=None if recipient_partner.email else target_email,
                    sender_user=self.env.user,
                    force_send=False,
                )
                emailed_names.append(mgr.name)
            if emailed_names:
                msg = _(
                    '%s %s created — notification email sent to Inventory Manager (%s).',
                    rec._get_repair_type_label(),
                    rec.name,
                    ', '.join(emailed_names),
                )
                rec.sudo().message_post(body=msg)
                if rec.sudo().automobile_pdi_id:
                    rec.sudo().automobile_pdi_id.message_post(body=msg)
                if rec.sudo().automobile_sale_order_id:
                    rec.sudo().automobile_sale_order_id.message_post(body=msg)

    def _send_inventory_manager_customisation_email(self):
        """Notify Inventory Manager(s) by email when a Vehicle Customisation Repair Order is created."""
        template = self.env.ref(
            'automobile_sales.mail_template_customisation_repair_inventory_manager',
            raise_if_not_found=False,
        )
        if not template:
            return
        for rec in self:
            if not rec.is_automobile_customisation:
                continue
            inv_managers = rec._get_customisation_inventory_managers()
            emailed_names = []
            for mgr in inv_managers:
                recipient_partner = mgr.partner_id
                target_email = mgr.email or recipient_partner.email
                if not target_email:
                    continue
                rec.company_id._send_automobile_mail(
                    template,
                    rec.id,
                    recipient_partner=recipient_partner if recipient_partner.email else None,
                    email_to=None if recipient_partner.email else target_email,
                    sender_user=self.env.user,
                    force_send=False,
                )
                emailed_names.append(mgr.name)
            if emailed_names:
                msg = _(
                    'Vehicle Customisation Repair Order %s notification email sent to Inventory Manager (%s).',
                    rec.name,
                    ', '.join(emailed_names),
                )
                rec.sudo().message_post(body=msg)
                if rec.sudo().automobile_sale_order_id:
                    rec.sudo().automobile_sale_order_id.message_post(body=msg)

    def _get_responsible_salesperson(self):
        """Return the Salesperson responsible for the linked Sales Order."""
        self.ensure_one()
        order = self.sudo().automobile_sale_order_id or self.sudo().sale_order_id
        if not order:
            return self.env['res.users']
        return order.user_id or (order.job_card_id.user_id if order.job_card_id else self.env['res.users'])

    def _send_salesperson_customisation_done_email(self):
        """Email the responsible Salesperson of the linked Sales Order when Customisation Repair is Done."""
        template = self.env.ref('automobile_sales.mail_template_customisation_done_salesperson', raise_if_not_found=False)
        for rec in self:
            if not rec.is_automobile_customisation:
                continue
            order = rec.sudo().automobile_sale_order_id or rec.sudo().sale_order_id
            if not order:
                continue
            salesperson = rec._get_responsible_salesperson()
            if not template or not salesperson:
                continue
            recipient_partner = salesperson.partner_id
            target_email = salesperson.email or recipient_partner.email
            if not target_email:
                continue
            rec.company_id._send_automobile_mail(
                template,
                rec.id,
                recipient_partner=recipient_partner if recipient_partner.email else None,
                email_to=None if recipient_partner.email else target_email,
                sender_user=self.env.user,
                force_send=False,
            )
            msg = _(
                'Customisation Repair Completed notification email sent to responsible Salesperson %s.',
                salesperson.name,
            )
            rec.sudo().message_post(body=msg)
            order.message_post(body=msg)

    def action_view_fleet_vehicle(self):
        """Open the Fleet Vehicle being repaired."""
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
        """Complete linked repairs and trigger follow-up PDI, HSRP affixation, or delivery readiness sync."""
        self._check_repair_inventory_manager(_('complete'))
        pdi_repairs = self.filtered(lambda r: bool(r.sudo().automobile_pdi_id))
        plate_repairs = self.filtered(lambda r: bool(r.sudo().automobile_license_plate_id))
        customisation_repairs = self.filtered('is_automobile_customisation')
        temporarily_unreserved = self.env['stock.picking']
        picking_vehicle_map = {}
        for repair in (pdi_repairs | plate_repairs | customisation_repairs):
            repair_sudo = repair.sudo()
            picking = (
                (repair_sudo.automobile_pdi_id.picking_id if repair_sudo.automobile_pdi_id else False)
                or repair_sudo.picking_id
                or (
                    repair_sudo.automobile_sale_order_id.picking_ids.filtered(
                        lambda p: p.picking_type_code == 'outgoing' and p.state not in ('done', 'cancel')
                    )[:1]
                    if repair_sudo.automobile_sale_order_id
                    else False
                )
            )
            if picking and picking.state == 'assigned':
                picking.sudo().do_unreserve()
                temporarily_unreserved |= picking
                if repair_sudo.fleet_vehicle_id:
                    picking_vehicle_map[picking.id] = repair_sudo.fleet_vehicle_id

        res = super().action_repair_done()

        for picking in temporarily_unreserved:
            picking.sudo().action_assign()
            vehicle = picking_vehicle_map.get(picking.id) or picking.sudo().fleet_vehicle_id
            if vehicle and picking.state not in ('done', 'cancel'):
                target_lot = picking.sudo()._resolve_lot_for_fleet_vehicle(vehicle)
                if target_lot:
                    veh_prod = vehicle.product_id or (picking.sudo().sale_id.vehicle_product_id if picking.sudo().sale_id else False)
                    veh_move = picking.sudo().move_ids.filtered(
                        lambda m: m.state not in ('done', 'cancel') and (
                            m.product_id == veh_prod or m.product_id.is_vehicle
                        )
                    )[:1]
                    if veh_move and target_lot.product_id == veh_move.product_id:
                        picking.sudo()._reserve_exact_lot_on_move(veh_move, target_lot)

        for repair in pdi_repairs.filtered(lambda r: r.state == 'done'):
            old_pdi = repair.sudo().automobile_pdi_id
            old_pdi._create_followup_pdi(
                reason='repair_completed',
                source_label=repair.name,
            )
        if not self.env.context.get('skip_plate_sync'):
            for repair in plate_repairs.filtered(lambda r: r.state == 'done'):
                plate = repair.sudo().automobile_license_plate_id
                if plate.state in ('ordered', 'received') and (
                    not plate.rto_id or plate.rto_state in ('registered', 'completed')
                ):
                    plate.with_context(skip_repair_sync=True).action_affix_plate()
        for repair in customisation_repairs.filtered(lambda r: r.state == 'done' and r.sudo().automobile_sale_order_id):
            repair_sudo = repair.sudo()
            order = repair_sudo.automobile_sale_order_id
            order.message_post(body=_(
                'Vehicle Customisation Repair Order %s completed for Fleet Vehicle %s (Chassis/VIN: %s).',
                repair_sudo.name,
                repair_sudo.fleet_vehicle_id.display_name if repair_sudo.fleet_vehicle_id else '-',
                repair_sudo.fleet_vin_sn or '-',
            ))
            repair_sudo._send_salesperson_customisation_done_email()
            order._sync_automobile_delivery_readiness()
        return res
