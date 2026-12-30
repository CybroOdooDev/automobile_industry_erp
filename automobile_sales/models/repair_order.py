# -*- coding: utf-8 -*-

from lxml import etree

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError


_REPAIR_SYSTEM_WRITE_FIELDS = frozenset({
    'message_main_attachment_id',
    'message_follower_ids',
    'message_ids',
    'activity_ids',
})


class RepairOrder(models.Model):
    """Extend Repair Order to link failed PDIs and HSRP plate fitment jobs."""

    _inherit = 'repair.order'

    @api.model
    def _get_service_manager_domain(self):
        """Return domain restricting users to the Service Manager group."""
        group = self.env.ref('automobile_sales.group_service_manager', raise_if_not_found=False)
        if group:
            return [('share', '=', False), ('all_group_ids', 'in', [group.id])]
        return [('share', '=', False)]

    @api.model
    def _get_service_employee_domain(self):
        """Return domain restricting assignable users to Service Employee, Service Manager, or Admin groups."""
        group_xmlids = (
            'automobile_sales.group_service_employee',
            'automobile_sales.group_service_manager',
            'automobile_sales.group_automobile_admin',
            'base.group_system',
        )
        group_ids = [
            group.id
            for xmlid in group_xmlids
            if (group := self.env.ref(xmlid, raise_if_not_found=False))
        ]
        if group_ids:
            return [('share', '=', False), ('all_group_ids', 'in', group_ids)]
        return [('share', '=', False)]

    @api.model
    def _is_assignable_service_user(self, user):
        """Return True if the user belongs to Service Employee, Service Manager, or Admin group."""
        if not user:
            return False
        user_sudo = user.sudo()
        return bool(
            user_sudo.has_group('automobile_sales.group_service_employee')
            or user_sudo.has_group('automobile_sales.group_service_manager')
            or user_sudo.has_group('automobile_sales.group_automobile_admin')
            or user_sudo.has_group('base.group_system')
        )

    user_id = fields.Many2one(
        'res.users',
        string='Assigned Service Employee',
        domain=lambda self: self._get_service_employee_domain(),
        default=False,
        tracking=True,
        check_company=True,
        help='Service Employee assigned by the Service Manager to execute and complete this repair.',
    )
    service_manager_id = fields.Many2one(
        'res.users',
        string='Service Manager',
        domain=lambda self: self._get_service_manager_domain(),
        default=lambda self: self._get_service_managers()[:1],
        tracking=True,
        check_company=True,
        help='Service Manager overseeing this repair order and assigning the Service Employee.',
    )
    employee_notified = fields.Boolean(
        string='Service Employee Notified',
        copy=False,
        readonly=True,
        tracking=True,
    )
    is_service_manager = fields.Boolean(
        string='Is Service Manager',
        compute='_compute_is_service_manager',
    )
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

    @api.constrains('user_id')
    def _check_service_employee_group(self):
        """Ensure Assigned Service Employee belongs to the Service Employee, Service Manager, or Admin group."""
        emp_group = self.env.ref('automobile_sales.group_service_employee', raise_if_not_found=False)
        if not emp_group:
            return
        for rec in self.filtered('user_id'):
            if not self._is_assignable_service_user(rec.user_id):
                raise ValidationError(_(
                    'User %s must belong to the Service Employee, Service Manager, or Admin group to be assigned on Repair Order %s.',
                    rec.user_id.display_name,
                    rec.name,
                ))

    @api.depends_context('uid')
    def _compute_is_service_manager(self):
        is_mgr = self._is_service_manager()
        for rec in self:
            rec.is_service_manager = is_mgr

    def _is_service_manager(self):
        """Return True if the user is a Service Manager, Dealership Administrator, or System."""
        return bool(
            self.env.su
            or self.env.user.has_group('automobile_sales.group_service_manager')
            or self.env.user.has_group('automobile_sales.group_automobile_admin')
            or self.env.user.has_group('base.group_system')
        )

    def _is_service_employee(self):
        """Return True if the user is a Service Employee, Service Manager, or Administrator."""
        return bool(
            self._is_service_manager()
            or self.env.user.has_group('automobile_sales.group_service_employee')
        )

    def _check_service_manager(self, action_label=None):
        """Restrict Repair Order management actions strictly to Service Managers."""
        if not self._is_service_manager():
            raise AccessError(_(
                'Only the Service Manager can %s Repair Orders.',
                action_label or _('manage'),
            ))

    def _check_service_execution(self, action_label=None):
        """Allow Service Managers on any repair, or Service Employees only on repairs assigned to them."""
        if self._is_service_manager():
            return
        if not self._is_service_employee():
            raise AccessError(_(
                'Only the Service Manager or assigned Service Employee can %s Repair Orders.',
                action_label or _('execute'),
            ))
        for rec in self:
            if rec.user_id != self.env.user:
                raise AccessError(_(
                    'You can only %s Repair Orders assigned to you by the Service Manager (%s).',
                    action_label or _('work on'),
                    rec.name,
                ))

    @api.model
    def _restrict_repair_view_for_role(self, arch):
        """Enforce view edit/create/delete rules: Service Manager = full, Service Employee = work only, others = read-only."""
        if not arch or self._is_service_manager():
            return arch
        doc = etree.fromstring(arch)
        if doc.tag in ('form', 'list', 'tree', 'kanban'):
            doc.set('create', '0')
            doc.set('delete', '0')
            if not self._is_service_employee():
                doc.set('edit', '0')
        return etree.tostring(doc, encoding='unicode')

    @api.model
    def get_view(self, view_id=None, view_type='form', **options):
        """Enforce Repair Order view attributes based on Service Manager / Service Employee role."""
        res = super().get_view(view_id=view_id, view_type=view_type, **options)
        if res and res.get('arch') and view_type in ('form', 'list', 'kanban'):
            res['arch'] = self._restrict_repair_view_for_role(res['arch'])
        return res

    @api.model
    def get_views(self, views, options=None):
        """Enforce Repair Order view attributes across list/kanban/form based on Service role."""
        res = super().get_views(views, options=options)
        if not self._is_service_manager():
            for view_type in ('list', 'kanban', 'form'):
                view_info = res.get('views', {}).get(view_type)
                if view_info and view_info.get('arch'):
                    view_info['arch'] = self._restrict_repair_view_for_role(view_info['arch'])
        return res

    @api.model_create_multi
    def create(self, vals_list):
        self._check_service_manager(_('create'))
        default_mgr = self._get_service_managers()[:1]
        prepared = []
        for raw_vals in vals_list:
            v = dict(raw_vals)
            if not v.get('service_manager_id') and default_mgr:
                v['service_manager_id'] = default_mgr.id
            prepared.append(v)
        records = super().create(prepared)
        if not self.env.context.get('skip_repair_created_mail'):
            custom_repairs = records.filtered('is_automobile_customisation')
            other_repairs = records - custom_repairs
            if custom_repairs and not self.env.context.get('skip_customisation_mail'):
                custom_repairs.sudo()._send_service_manager_customisation_email()
            if other_repairs:
                other_repairs.sudo()._send_service_manager_repair_created_email()
        assigned = records.filtered('user_id')
        if assigned and not self.env.context.get('skip_employee_assigned_mail'):
            assigned.sudo()._send_service_employee_assigned_email()
        return records

    def write(self, vals):
        if not self.env.su:
            non_system_fields = set(vals) - _REPAIR_SYSTEM_WRITE_FIELDS
            if non_system_fields:
                if {'user_id', 'service_manager_id'} & non_system_fields:
                    self._check_service_manager(_('assign or reassign'))
                else:
                    self._check_service_execution(_('modify'))
        old_users = {r.id: r.user_id for r in self} if 'user_id' in vals else {}
        vals = dict(vals)
        if 'user_id' in vals and not vals.get('user_id'):
            vals['employee_notified'] = False
        res = super().write(vals)
        if 'user_id' in vals and not self.env.context.get('skip_employee_assigned_mail'):
            reassigned = self.filtered(lambda r: r.user_id and r.user_id != old_users.get(r.id))
            if reassigned:
                reassigned.sudo()._send_service_employee_assigned_email()
        return res

    def unlink(self):
        self._check_service_manager(_('delete'))
        return super().unlink()

    def action_assign_service_employee(self):
        """Service Manager assigns the selected Service Employee and notifies them to start the repair."""
        self._check_service_manager(_('assign a Service Employee on'))
        for rec in self:
            if rec.state in ('done', 'cancel'):
                raise UserError(_('Cannot assign a Service Employee on a Done or Cancelled Repair Order (%s).', rec.name))
            if not rec.user_id:
                raise UserError(_('Please select an Assigned Service Employee on Repair Order %s first.', rec.name))
            if not self._is_assignable_service_user(rec.user_id):
                raise UserError(_(
                    'User %s must belong to the Service Employee, Service Manager, or Admin group to be assigned on Repair Order %s.',
                    rec.user_id.display_name,
                    rec.name,
                ))
            rec.sudo()._send_service_employee_assigned_email(force_notify=True)
        return True

    def action_validate(self):
        self._check_service_execution(_('confirm'))
        return super().action_validate()

    def action_repair_end(self):
        self._check_service_execution(_('complete'))
        return super().action_repair_end()

    def action_assign(self):
        self._check_service_execution(_('reserve parts for'))
        return super().action_assign()

    def action_unreserve(self):
        self._check_service_execution(_('unreserve parts for'))
        return super().action_unreserve()

    def action_repair_cancel(self):
        self._check_service_manager(_('cancel'))
        return super().action_repair_cancel()

    def action_repair_cancel_draft(self):
        self._check_service_manager(_('reset to draft'))
        return super().action_repair_cancel_draft()

    def action_create_sale_order(self):
        self._check_service_manager(_('create quotations from'))
        return super().action_create_sale_order()

    def action_create_invoice(self):
        self._check_service_manager(_('create invoices from'))
        return super().action_create_invoice()

    def action_generate_serial(self):
        self._check_service_manager(_('generate serials on'))
        return super().action_generate_serial()

    @api.model
    def _get_service_managers(self):
        """Return active Service Manager user(s) responsible for dealership repair orders."""
        svc_group = self.env.ref('automobile_sales.group_service_manager', raise_if_not_found=False)
        if svc_group:
            users = self.env['res.users'].sudo().search([
                ('active', '=', True),
                ('share', '=', False),
                ('all_group_ids', 'in', [svc_group.id]),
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

    @api.model
    def _get_customisation_inventory_managers(self):
        """Backwards-compatible alias returning Service Manager(s) (repair duties moved from Inventory Manager)."""
        return self._get_service_managers()

    def _get_repair_type_label(self):
        """Return a human-readable repair category label for Service Manager / Employee notifications."""
        self.ensure_one()
        rec_sudo = self.sudo()
        if rec_sudo.is_automobile_customisation:
            return _('Vehicle Customisation Repair')
        if rec_sudo.automobile_pdi_id:
            return _('Failed PDI Repair')
        if rec_sudo.automobile_license_plate_id:
            return _('HSRP License Plate Fitment Repair')
        return _('Repair Order')

    def _send_service_manager_repair_created_email(self):
        """Notify Service Manager(s) by email & To-Do activity whenever a Repair Order is created."""
        template = self.env.ref(
            'automobile_sales.mail_template_repair_created_inventory_manager',
            raise_if_not_found=False,
        )
        for rec in self:
            svc_managers = rec._get_service_managers()
            emailed_names = []
            for mgr in svc_managers:
                recipient_partner = mgr.partner_id
                target_email = mgr.email or recipient_partner.email
                if template and target_email:
                    rec.company_id._send_automobile_mail(
                        template.with_context(repair_recipient_name=mgr.name),
                        rec.id,
                        recipient_partner=recipient_partner if recipient_partner.email else None,
                        email_to=None if recipient_partner.email else target_email,
                        sender_user=self.env.user,
                        force_send=False,
                    )
                    emailed_names.append(mgr.name)
            primary_mgr = rec.service_manager_id or svc_managers[:1]
            if primary_mgr and not rec.user_id:
                rec.sudo().activity_schedule(
                    act_type_xmlid='mail.mail_activity_data_todo',
                    date_deadline=fields.Date.context_today(rec),
                    summary=_('Assign Service Employee to %s (%s)', rec._get_repair_type_label(), rec.name),
                    note=_(
                        'A new %s (%s) has been created for vehicle %s. Please assign a Service Employee to execute this repair.',
                        rec._get_repair_type_label(),
                        rec.name,
                        rec.fleet_vehicle_id.display_name or rec.product_id.display_name or '-',
                    ),
                    user_id=primary_mgr.id,
                )
            if emailed_names:
                msg = _(
                    '%s %s created — notification email sent to Service Manager (%s) to assign a Service Employee.',
                    rec._get_repair_type_label(),
                    rec.name,
                    ', '.join(emailed_names),
                )
                rec.sudo().message_post(body=msg)
                if rec.sudo().automobile_pdi_id:
                    rec.sudo().automobile_pdi_id.message_post(body=msg)
                if rec.sudo().automobile_sale_order_id:
                    rec.sudo().automobile_sale_order_id.message_post(body=msg)

    def _send_inventory_manager_repair_created_email(self):
        """Backwards-compatible alias forwarding to Service Manager notification."""
        return self._send_service_manager_repair_created_email()

    def _send_service_manager_customisation_email(self):
        """Notify Service Manager(s) by email & To-Do activity when a Vehicle Customisation Repair Order is created."""
        template = self.env.ref(
            'automobile_sales.mail_template_customisation_repair_inventory_manager',
            raise_if_not_found=False,
        )
        for rec in self:
            if not rec.is_automobile_customisation:
                continue
            svc_managers = rec._get_service_managers()
            emailed_names = []
            for mgr in svc_managers:
                recipient_partner = mgr.partner_id
                target_email = mgr.email or recipient_partner.email
                if template and target_email:
                    rec.company_id._send_automobile_mail(
                        template.with_context(repair_recipient_name=mgr.name),
                        rec.id,
                        recipient_partner=recipient_partner if recipient_partner.email else None,
                        email_to=None if recipient_partner.email else target_email,
                        sender_user=self.env.user,
                        force_send=False,
                    )
                    emailed_names.append(mgr.name)
            primary_mgr = rec.service_manager_id or svc_managers[:1]
            if primary_mgr and not rec.user_id:
                rec.sudo().activity_schedule(
                    act_type_xmlid='mail.mail_activity_data_todo',
                    date_deadline=fields.Date.context_today(rec),
                    summary=_('Assign Service Employee for Customisation Repair %s', rec.name),
                    note=_(
                        'Vehicle Customisation Repair Order %s created for %s. Please assign a Service Employee to install the customisations.',
                        rec.name,
                        rec.fleet_vehicle_id.display_name or rec.product_id.display_name or '-',
                    ),
                    user_id=primary_mgr.id,
                )
            if emailed_names:
                msg = _(
                    'Vehicle Customisation Repair Order %s notification email sent to Service Manager (%s) to assign a Service Employee.',
                    rec.name,
                    ', '.join(emailed_names),
                )
                rec.sudo().message_post(body=msg)
                if rec.sudo().automobile_sale_order_id:
                    rec.sudo().automobile_sale_order_id.message_post(body=msg)

    def _send_inventory_manager_customisation_email(self):
        """Backwards-compatible alias forwarding to Service Manager customisation notification."""
        return self._send_service_manager_customisation_email()

    def _send_service_employee_assigned_email(self, force_notify=False):
        """Notify the assigned Service Employee by email & To-Do activity when assigned by the Service Manager."""
        template = self.env.ref(
            'automobile_sales.mail_template_repair_assigned_service_employee',
            raise_if_not_found=False,
        )
        for rec in self:
            emp = rec.user_id
            if not emp:
                continue
            if rec.employee_notified and not force_notify:
                continue
            recipient_partner = emp.partner_id
            target_email = (recipient_partner.email or emp.email or '').strip()
            if template and target_email:
                rec.company_id._send_automobile_mail(
                    template.with_context(repair_recipient_name=emp.name),
                    rec.id,
                    recipient_partner=recipient_partner if recipient_partner.email else None,
                    email_to=None if recipient_partner.email else target_email,
                    sender_user=self.env.user,
                    force_send=False,
                )
            rec.sudo().with_context(skip_employee_assigned_mail=True).write({'employee_notified': True})
            rec.sudo().activity_schedule(
                act_type_xmlid='mail.mail_activity_data_todo',
                date_deadline=fields.Date.context_today(rec),
                summary=_('Execute %s %s (%s)', rec._get_repair_type_label(), rec.name, rec.fleet_vin_sn or rec.product_id.display_name or '-'),
                note=_(
                    'You have been assigned by Service Manager %s to complete %s %s for vehicle %s.',
                    (rec.service_manager_id or self.env.user).name,
                    rec._get_repair_type_label(),
                    rec.name,
                    rec.fleet_vehicle_id.display_name or rec.product_id.display_name or '-',
                ),
                user_id=emp.id,
            )
            msg = _(
                'Repair Order %s assigned to Service Employee %s by %s (notification sent).',
                rec.name,
                emp.name,
                self.env.user.name,
            )
            rec.sudo().message_post(body=msg)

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
        self._check_service_execution(_('complete'))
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
                picking.sudo()._force_unreserve_moves(picking.move_ids)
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
            new_pdi = old_pdi._create_followup_pdi(
                reason='repair_completed',
                source_label=repair.name,
            )
            old_pdi._send_pdi_repair_done_email(followup_pdi=new_pdi)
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
