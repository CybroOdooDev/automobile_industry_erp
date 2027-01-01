# -*- coding: utf-8 -*-

from odoo import Command, api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError


_PDI_SYSTEM_WRITE_FIELDS = frozenset({
    'message_main_attachment_id',
    'message_follower_ids',
    'message_ids',
    'activity_ids',
})


class AutomobilePdi(models.Model):
    """Vehicle Pre-Delivery Inspection (PDI) model."""

    _name = 'automobile.pdi'
    _description = 'Vehicle Pre-Delivery Inspection (PDI)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(
        string='PDI Reference',
        required=True,
        copy=False,
        default=lambda self: _('New'),
        tracking=True,
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        default=lambda self: self.env.company,
        index=True,
        tracking=True,
    )
    sale_order_id = fields.Many2one(
        'sale.order',
        string='Sales Order',
        required=False,
        ondelete='cascade',
        domain="[('id', 'in', available_sale_order_ids)]",
        tracking=True,
        help='Confirmed automobile Sales Order requiring Pre-Delivery Inspection before vehicle handover.',
    )
    picking_id = fields.Many2one(
        'stock.picking',
        string='Delivery Order',
        copy=False,
        tracking=True,
        help='Outgoing delivery order whose validation is gated until this PDI passes.',
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        index=True,
        tracking=True,
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Vehicle Variant',
        domain="[('id', 'in', available_fleet_vehicle_ids)]",
        tracking=True,
        help='Specific physical Fleet Vehicle (VIN) undergoing this Pre-Delivery Inspection.',
    )
    vin_sn = fields.Char(
        related='fleet_vehicle_id.vin_sn',
        string='VIN Number',
        store=True,
        readonly=True,
    )
    fleet_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Vehicle Model',
        compute='_compute_fleet_model_id',
        store=True,
        readonly=False,
        tracking=True,
    )
    vehicle_product_id = fields.Many2one(
        'product.product',
        string='Vehicle Product',
        compute='_compute_vehicle_product_id',
        store=True,
        readonly=True,
    )
    available_fleet_vehicle_ids = fields.Many2many(
        'fleet.vehicle',
        string='Available Fleet Vehicles',
        compute='_compute_available_vehicle_options',
        compute_sudo=True,
    )
    available_sale_order_ids = fields.Many2many(
        'sale.order',
        string='Available Sales Orders',
        compute='_compute_available_vehicle_options',
        compute_sudo=True,
    )
    quality_user_id = fields.Many2one(
        'res.users',
        string='Assigned Inspection Employee',
        domain=lambda self: self._get_quality_team_domain(),
        tracking=True,
        help='Technician or quality team member assigned to perform the physical PDI checklist.',
    )
    inspector_id = fields.Many2one(
        'res.users',
        string='Quality Inspector',
        default=lambda self: self._resolve_default_inspector(),
        domain=lambda self: self._get_quality_inspector_domain(),
        tracking=True,
        help='Supervisor responsible for reviewing submitted checklists and approving, overriding, or failing the PDI.',
    )
    inspection_date = fields.Datetime(
        string='Inspection Date',
        default=fields.Datetime.now,
        tracking=True,
    )
    inspection_deadline = fields.Datetime(
        string='Inspection Deadline',
        copy=False,
        tracking=True,
        help='Target date and time by which the assigned employee must complete and submit the checklist.',
    )
    employee_notified = fields.Boolean(
        string='Inspection Employee Notified',
        copy=False,
        readonly=True,
        tracking=True,
    )
    deadline_reminder_sent = fields.Boolean(
        string='Overdue Deadline Reminder Sent',
        copy=False,
        readonly=True,
        tracking=True,
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('assigned','Assigned'),
            ('in_progress', 'In Progress'),
            ('submitted', 'Submitted to Quality Inspector'),
            ('passed', 'PDI Passed'),
            ('failed', 'PDI Failed'),
        ],
        string='PDI Status',
        default='draft',
        required=True,
        tracking=True,
    )
    line_ids = fields.One2many(
        'automobile.pdi.line',
        'pdi_id',
        string='Checklist Items',
    )
    notes = fields.Html(string='Inspection Notes', tracking=True)
    override_reason = fields.Text(
        string='Failed Check Override Reason',
        readonly=True,
        copy=False,
        tracking=True,
        help='Audit explanation recorded by the Quality Inspector when approving a PDI despite one or more failed checklist items.',
    )
    overridden_by_id = fields.Many2one(
        'res.users',
        string='Overridden By',
        readonly=True,
        copy=False,
        tracking=True,
    )
    override_date = fields.Datetime(
        string='Override Date & Time',
        readonly=True,
        copy=False,
        tracking=True,
    )
    attempt_number = fields.Integer(
        string='Attempt #',
        default=1,
        readonly=True,
        copy=False,
        tracking=True,
        help='Sequential PDI inspection attempt number for this vehicle (increments on Re-PDI after a failure).',
    )
    previous_pdi_ids = fields.Many2many(
        'automobile.pdi',
        'automobile_pdi_previous_rel',
        'pdi_id',
        'previous_pdi_id',
        string='Previous Failed PDIs',
        readonly=True,
        copy=False,
        tracking=True,
        groups='automobile_sales.group_quality_inspector,automobile_sales.group_automobile_admin,base.group_system',
    )
    followup_pdi_ids = fields.Many2many(
        'automobile.pdi',
        'automobile_pdi_previous_rel',
        'previous_pdi_id',
        'pdi_id',
        string='Re-PDI Attempts',
        readonly=True,
        copy=False,
        groups='automobile_sales.group_quality_inspector,automobile_sales.group_automobile_admin,base.group_system',
    )
    related_pdi_ids = fields.Many2many(
        'automobile.pdi',
        string='Related PDIs',
        compute='_compute_related_pdi_ids',
        groups='automobile_sales.group_quality_inspector,automobile_sales.group_automobile_admin,base.group_system',
        help='All parent and follow-up PDI records linked to this inspection.',
    )
    failure_disposition = fields.Selection(
        selection=[
            ('repair', 'Repair Vehicle'),
            ('vendor_return', 'Return Vehicle to Purchase Vendor'),
            ('re_pdi', 'Re-PDI Inspection'),
        ],
        string='Failure Disposition',
        readonly=True,
        copy=False,
        tracking=True,
        help='Action chosen when the PDI failed: Repair Vehicle (creates a Repair Order), Return Vehicle to Purchase Vendor (creates return & replacement PO), or Re-PDI Inspection.',
    )
    failure_reason = fields.Text(
        string='Failure / Return Reason',
        readonly=True,
        copy=False,
        tracking=True,
        help='Recorded reason explaining the PDI failure and chosen disposition.',
    )
    repair_order_id = fields.Many2one(
        'repair.order',
        string='Repair Order',
        readonly=True,
        copy=False,
        tracking=True,
        help='Repair order created to fix issues found during this PDI.',
    )
    return_picking_id = fields.Many2one(
        'stock.picking',
        string='Vendor Return Picking',
        readonly=True,
        copy=False,
        tracking=True,
        help='Active or latest return transfer created to send a defective vehicle back to the purchase vendor.',
    )
    return_picking_ids = fields.Many2many(
        'stock.picking',
        'automobile_pdi_return_picking_rel',
        'pdi_id',
        'picking_id',
        string='Vendor Return Pickings',
        readonly=True,
        copy=False,
        help='All vendor return transfers created from this failed PDI (including cancelled attempts).',
    )
    return_picking_count = fields.Integer(
        string='Vendor Return Count',
        compute='_compute_return_picking_status',
        compute_sudo=True,
    )
    can_create_vendor_return = fields.Boolean(
        string='Can Create Vendor Return',
        compute='_compute_return_picking_status',
        compute_sudo=True,
        help='True when PDI is Failed with Vendor Return disposition and has no ongoing or completed return transfer.',
    )
    replacement_po_id = fields.Many2one(
        'purchase.order',
        string='Replacement Purchase Order',
        readonly=True,
        copy=False,
        tracking=True,
        help='Replacement Purchase Order generated to procure a substitute unit after a vendor return.',
    )
    pdi_result_email_sent = fields.Boolean(
        string='PDI Result Email Sent',
        copy=False,
        tracking=True,
    )
    is_editable = fields.Boolean(compute='_compute_is_editable')
    is_inspector_user = fields.Boolean(compute='_compute_is_editable')
    all_lines_checked = fields.Boolean(
        compute='_compute_all_lines_checked',
        string='All Checklist Items Checked',
    )
    is_delivery_vehicle_in_stock = fields.Boolean(
        compute='_compute_is_delivery_vehicle_in_stock',
        string='Delivery Vehicles On Hand',
    )

    @api.model
    def _get_quality_inspector_domain(self):
        """Return quality inspector domain."""
        group = self.env.ref('automobile_sales.group_quality_inspector', raise_if_not_found=False)
        if group:
            return [('share', '=', False), ('all_group_ids', 'in', [group.id])]
        return [('share', '=', False)]

    @api.model
    def _get_quality_team_domain(self):
        """Return quality team domain."""
        group = self.env.ref('automobile_sales.group_quality_team', raise_if_not_found=False)
        if group:
            return [('share', '=', False), ('all_group_ids', 'in', [group.id])]
        return [('share', '=', False)]

    @api.model
    def _resolve_default_inspector(self):
        """Internal helper to resolve default inspector."""
        group = self.env.ref('automobile_sales.group_quality_inspector', raise_if_not_found=False)
        if group:
            direct_users = group.sudo().user_ids.filtered(lambda u: not u.share and u.active)
            if direct_users:
                return direct_users[:1]
            implied_users = self.env['res.users'].sudo().search([
                ('share', '=', False),
                ('active', '=', True),
                ('all_group_ids', 'in', [group.id]),
            ], limit=1)
            if implied_users:
                return implied_users
        raise UserError(_(
            'Please configure at least one active user with the Quality Inspector (PDI Manager) role before creating a PDI Checklist.'
        ))

    def init(self):
        """Handle init."""
        group = self.env.ref('automobile_sales.group_quality_inspector', raise_if_not_found=False)
        if group:
            fallback = (
                group.sudo().user_ids.filtered(lambda u: not u.share and u.active)[:1]
                or self.env['res.users'].sudo().search([
                    ('share', '=', False),
                    ('active', '=', True),
                    ('all_group_ids', 'in', [group.id]),
                ], limit=1)
            )
            if fallback:
                missing = self.sudo().search([('inspector_id', '=', False)])
                if missing:
                    missing.with_context(skip_state_lock=True).write({'inspector_id': fallback.id})
        missing_model = self.sudo().search([('fleet_model_id', '=', False)])
        for rec in missing_model:
            model = (
                rec.sale_order_id.fleet_model_id
                or rec.fleet_vehicle_id.model_id
                or rec.vehicle_product_id.fleet_model_id
            )
            if model:
                rec.with_context(skip_state_lock=True).write({'fleet_model_id': model.id})

    @api.constrains('inspector_id')
    def _check_inspector_role(self):
        """Validate constraints on inspector role."""
        group = self.env.ref('automobile_sales.group_quality_inspector', raise_if_not_found=False)
        for rec in self:
            if not rec.inspector_id:
                raise ValidationError(_('A Quality Inspector must be assigned on PDI %s.', rec.name))
            if group and not rec.inspector_id.sudo().has_group('automobile_sales.group_quality_inspector'):
                raise ValidationError(_(
                    'User %s must have the Quality Inspector (PDI Manager) role to be assigned as PDI Inspector.',
                    rec.inspector_id.display_name,
                ))

    def _compute_is_editable(self):
        """Compute is editable."""
        is_inspector = self.env.user.has_group('automobile_sales.group_quality_inspector')
        is_quality_team = self.env.user.has_group('automobile_sales.group_quality_team')
        for rec in self:
            rec.is_inspector_user = is_inspector
            if rec.state in ('assigned', 'passed', 'failed'):
                rec.is_editable = False
            elif rec.state == 'submitted':
                rec.is_editable = is_inspector
            elif rec.state == 'in_progress':
                rec.is_editable = is_inspector or rec.quality_user_id == self.env.user or is_quality_team
            else:
                rec.is_editable = is_inspector

    @api.depends('previous_pdi_ids', 'followup_pdi_ids')
    def _compute_related_pdi_ids(self):
        """Combine parent and follow-up PDI links for the Related PDIs tab."""
        for rec in self:
            rec.related_pdi_ids = rec.previous_pdi_ids | rec.followup_pdi_ids

    @api.depends('line_ids', 'line_ids.status')
    def _compute_all_lines_checked(self):
        """Compute whether every checklist item has been marked Passed or Failed."""
        for rec in self:
            rec.all_lines_checked = bool(rec.line_ids) and all(
                l.status in ('passed', 'failed') for l in rec.line_ids
            )

    @api.depends(
        'sale_order_id.fleet_model_id',
        'sale_order_id.vehicle_product_id.fleet_model_id',
        'fleet_vehicle_id.model_id',
        'fleet_vehicle_id.product_id.fleet_model_id',
    )
    def _compute_fleet_model_id(self):
        """Resolve the fleet.vehicle.model from the Sales Order or Fleet Vehicle."""
        for rec in self:
            rec.fleet_model_id = (
                rec.sale_order_id.fleet_model_id
                or rec.sale_order_id.vehicle_product_id.fleet_model_id
                or rec.fleet_vehicle_id.model_id
                or rec.fleet_vehicle_id.product_id.fleet_model_id
                or rec.fleet_model_id
                or False
            )

    @api.depends(
        'sale_order_id.vehicle_product_id',
        'sale_order_id.order_line.product_id',
        'fleet_model_id.product_id',
        'fleet_vehicle_id.product_id',
        'fleet_vehicle_id.model_id.product_id',
    )
    def _compute_vehicle_product_id(self):
        """Resolve the vehicle product variant from the Sales Order, Vehicle Model, or Fleet Vehicle."""
        for rec in self:
            vehicle_line = rec.sale_order_id.order_line.filtered(
                lambda l: l.automobile_line_type == 'vehicle' or l.product_id.is_vehicle
            )[:1]
            rec.vehicle_product_id = (
                rec.sale_order_id.vehicle_product_id
                or vehicle_line.product_id
                or rec.fleet_vehicle_id.product_id
                or rec.fleet_vehicle_id.model_id.product_id
                or rec.fleet_model_id.product_id
                or False
            )

    @api.depends(
        'sale_order_id',
        'sale_order_id.is_delivery_vehicle_in_stock',
        'fleet_vehicle_id',
        'fleet_vehicle_id.vehicle_role',
        'fleet_vehicle_id.product_id',
        'fleet_model_id',
        'fleet_model_id.product_id',
        'vehicle_product_id',
        'company_id',
    )
    def _compute_is_delivery_vehicle_in_stock(self):
        """Determine whether the vehicle for this PDI is available on hand."""
        StockQuant = self.env['stock.quant'].sudo()
        for rec in self:
            if rec.sale_order_id:
                rec.is_delivery_vehicle_in_stock = rec.sale_order_id.is_delivery_vehicle_in_stock
                continue
            if rec.fleet_vehicle_id and rec.fleet_vehicle_id.vehicle_role == 'customer_sold':
                rec.is_delivery_vehicle_in_stock = True
                continue
            product = rec.vehicle_product_id or rec.fleet_vehicle_id.product_id or rec.fleet_model_id.product_id
            if not product:
                rec.is_delivery_vehicle_in_stock = False
                continue
            comp = rec.company_id or self.env.company
            quants = StockQuant.search([
                ('product_id', '=', product.id),
                ('company_id', '=', comp.id),
                ('location_id.usage', '=', 'internal'),
            ])
            available = sum(max(q.quantity - q.reserved_quantity, 0.0) for q in quants)
            rec.is_delivery_vehicle_in_stock = available >= 1.0

    @api.depends('company_id', 'partner_id', 'fleet_vehicle_id', 'sale_order_id')
    def _compute_available_vehicle_options(self):
        """Compute filtered Fleet Vehicles (Vehicle Variant) and Sales Orders for UI creation."""
        FleetVehicle = self.env['fleet.vehicle']
        SaleOrder = self.env['sale.order']
        for rec in self:
            comp = rec.company_id or self.env.company
            so_domain = [
                ('is_automobile_order', '=', True),
                ('state', '=', 'sale'),
                ('company_id', '=', comp.id),
            ]
            if rec.partner_id:
                so_domain.append(('partner_id', '=', rec.partner_id.id))
            orders = SaleOrder.search(so_domain)
            if rec.fleet_vehicle_id:
                fv = rec.fleet_vehicle_id
                orders = orders.filtered(
                    lambda o: o.fleet_vehicle_id == fv
                    or o == fv.sale_order_id
                    or (not o.fleet_vehicle_id and (
                        (fv.model_id and o.fleet_model_id == fv.model_id)
                        or (fv.product_id and o.vehicle_product_id == fv.product_id)
                    ))
                )
                if fv.sale_order_id:
                    orders = orders | fv.sale_order_id
            rec.available_sale_order_ids = orders

            if rec.sale_order_id:
                order = rec.sale_order_id
                vehicles = order.fleet_vehicle_id | FleetVehicle.search([('sale_order_id', '=', order.id)])
                if not vehicles and (order.fleet_model_id or order.vehicle_product_id):
                    fv_domain = [
                        ('vehicle_role', 'in', ('showroom_stock', 'customer_sold')),
                        ('company_id', 'in', [comp.id, False]),
                    ]
                    if order.fleet_model_id:
                        fv_domain.append(('model_id', '=', order.fleet_model_id.id))
                    else:
                        fv_domain.append(('product_id', '=', order.vehicle_product_id.id))
                    vehicles = FleetVehicle.search(fv_domain)
                rec.available_fleet_vehicle_ids = vehicles
            elif rec.partner_id:
                rec.available_fleet_vehicle_ids = FleetVehicle.search([
                    ('vehicle_role', '!=', 'vendor_returned'),
                    ('company_id', 'in', [comp.id, False]),
                    '|',
                    ('customer_id', '=', rec.partner_id.id),
                    ('sale_order_id.partner_id', '=', rec.partner_id.id),
                ])
            else:
                rec.available_fleet_vehicle_ids = FleetVehicle.search([
                    ('vehicle_role', 'not in', ('catalog_spec', 'vendor_returned')),
                    ('company_id', 'in', [comp.id, False]),
                ])

    def _find_active_duplicate_pdi(self):
        """Return an active (non-passed/non-failed) PDI for the same vehicle or sales order if one exists."""
        self.ensure_one()
        Pdi = self.env['automobile.pdi'].sudo()
        if self.fleet_vehicle_id:
            domain = [
                ('fleet_vehicle_id', '=', self.fleet_vehicle_id.id),
                ('state', 'not in', ('passed', 'failed')),
            ]
            if self.id and isinstance(self.id, int):
                domain.append(('id', '!=', self.id))
            return Pdi.search(domain, limit=1)
        if self.sale_order_id:
            domain = [
                ('sale_order_id', '=', self.sale_order_id.id),
                ('state', 'not in', ('passed', 'failed')),
            ]
            if self.id and isinstance(self.id, int):
                domain.append(('id', '!=', self.id))
            return Pdi.search(domain, limit=1)
        return Pdi

    def _duplicate_warning_payload(self):
        """Return an onchange warning dict if the selected vehicle already has an active PDI."""
        self.ensure_one()
        dup = self._find_active_duplicate_pdi()
        if dup:
            state_label = dict(self._fields['state']._description_selection(self.env)).get(dup.state, dup.state)
            target_label = (
                self.fleet_vehicle_id.display_name
                if self.fleet_vehicle_id
                else self.sale_order_id.display_name
            )
            return {
                'warning': {
                    'title': _('Duplicate Active PDI'),
                    'message': _(
                        'An active PDI record (%s) already exists for %s (Status: %s). '
                        'Please complete or fail the existing PDI before creating a new one.',
                        dup.name,
                        target_label,
                        state_label,
                    ),
                }
            }
        return {}

    @api.onchange('company_id')
    def _onchange_company_id(self):
        """Reset dependent customer/order selections if company changes manually."""
        for rec in self:
            if rec.sale_order_id and rec.sale_order_id.company_id != rec.company_id:
                rec.sale_order_id = False
                rec.partner_id = False
                rec.fleet_model_id = False
                rec.fleet_vehicle_id = False
                rec.picking_id = False

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        """Filter vehicle variants (fleet.vehicle) for the customer and clear mismatched selections."""
        for rec in self:
            if rec.sale_order_id and rec.sale_order_id.partner_id != rec.partner_id:
                rec.sale_order_id = False
                rec.picking_id = False
            if not rec.partner_id:
                rec.fleet_vehicle_id = False
                rec.sale_order_id = False
                rec.picking_id = False
                continue
            if rec.fleet_vehicle_id and rec.fleet_vehicle_id._origin.id not in rec.available_fleet_vehicle_ids._origin.ids:
                rec.fleet_vehicle_id = False

    @api.onchange('fleet_vehicle_id')
    def _onchange_fleet_vehicle_id(self):
        """Auto-fill related customer, company, model, and sales order when Vehicle Variant (fleet.vehicle) is selected."""
        for rec in self:
            vehicle = rec.fleet_vehicle_id
            if not vehicle:
                continue
            owner = vehicle.customer_id or vehicle.sale_order_id.partner_id
            model = vehicle.model_id or vehicle.product_id.fleet_model_id
            if vehicle.company_id:
                rec.company_id = vehicle.company_id
            if owner:
                rec.partner_id = owner
            if model:
                rec.fleet_model_id = model
            if vehicle.sale_order_id:
                rec.sale_order_id = vehicle.sale_order_id
                out_pick = vehicle.sale_order_id.picking_ids.filtered(
                    lambda p: p.picking_type_code == 'outgoing' and p.state != 'cancel'
                )[:1]
                rec.picking_id = out_pick
            return rec._duplicate_warning_payload()

    @api.onchange('sale_order_id')
    def _onchange_sale_order_id(self):
        """Auto-fill company, customer, vehicle variant, and VIN from the chosen Sales Order."""
        for rec in self:
            order = rec.sale_order_id
            if not order:
                continue
            rec.company_id = order.company_id
            rec.partner_id = order.partner_id
            vehicle_line = order.order_line.filtered(
                lambda l: l.automobile_line_type == 'vehicle' or l.product_id.is_vehicle
            )[:1]
            rec.fleet_model_id = (
                order.fleet_model_id
                or order.vehicle_product_id.fleet_model_id
                or vehicle_line.product_id.fleet_model_id
                or False
            )
            if order.fleet_vehicle_id:
                rec.fleet_vehicle_id = order.fleet_vehicle_id
            elif rec.available_fleet_vehicle_ids:
                rec.fleet_vehicle_id = rec.available_fleet_vehicle_ids._origin[:1]
            else:
                rec.fleet_vehicle_id = False
            out_pick = order.picking_ids.filtered(
                lambda p: p.picking_type_code == 'outgoing' and p.state != 'cancel'
            )[:1]
            rec.picking_id = out_pick
            return rec._duplicate_warning_payload()

    @api.constrains('sale_order_id', 'partner_id', 'fleet_model_id', 'vehicle_product_id', 'fleet_vehicle_id')
    def _check_vehicle_or_order_present(self):
        """Ensure every PDI references a Sales Order or a Customer Vehicle."""
        for rec in self:
            if (
                not rec.sale_order_id
                and not rec.fleet_vehicle_id
                and not (rec.partner_id and (rec.fleet_model_id or rec.vehicle_product_id))
            ):
                raise ValidationError(_(
                    'Please select a Sales Order or a Customer with a Vehicle Variant / Fleet Vehicle (VIN) for PDI %s.',
                    rec.name,
                ))

    @api.constrains('fleet_vehicle_id', 'sale_order_id', 'state')
    def _check_no_duplicate_active_pdi(self):
        """Prevent creating or keeping multiple active (non-passed/non-failed) PDIs for the same vehicle."""
        for rec in self:
            if rec.state in ('passed', 'failed'):
                continue
            dup = rec._find_active_duplicate_pdi()
            if dup:
                state_label = dict(self._fields['state']._description_selection(self.env)).get(dup.state, dup.state)
                target_label = (
                    rec.fleet_vehicle_id.display_name
                    if rec.fleet_vehicle_id
                    else rec.sale_order_id.display_name
                )
                raise ValidationError(_(
                    'Duplicate PDI not allowed: an active PDI (%s) already exists for %s (Status: %s).',
                    dup.name,
                    target_label,
                    state_label,
                ))

    def _notify_inspector_new_pdi(self):
        """Notify Quality Inspector via email + To-Do activity to assign an inspection employee."""
        template = self.env.ref('automobile_sales.mail_template_pdi_inspector_new', raise_if_not_found=False)
        for rec in self:
            inspector = rec.inspector_id
            if not inspector:
                continue
            target_email = inspector.email or inspector.partner_id.email
            if template and target_email:
                rec.company_id._send_automobile_mail(
                    template,
                    rec.id,
                    recipient_partner=inspector.partner_id if inspector.partner_id.email else None,
                    email_to=None if inspector.partner_id.email else target_email,
                    sender_user=self.env.user,
                    force_send=False,
                )
            prev_names = ', '.join(rec.sudo().previous_pdi_ids.mapped('name'))
            recreated_txt = (
                _('Recreated PDI Checklist %s (Attempt #%s following failed %s)', rec.name, rec.attempt_number, prev_names)
                if prev_names
                else _('New PDI Checklist %s', rec.name)
            )
            rec.sudo().activity_schedule(
                act_type_xmlid='mail.mail_activity_data_todo',
                date_deadline=fields.Date.context_today(rec),
                summary=_('Assign Inspection Employee for PDI %s', rec.name),
                note=_(
                    '%s (%s) created for Sales Order %s. Please assign an inspection employee and deadline, then click Assign & Notify Employee.',
                    recreated_txt,
                    rec.vehicle_product_id.display_name or '-',
                    rec.sale_order_id.name or '-',
                ),
                user_id=inspector.id,
            )
            rec.sudo().message_post(body=_(
                '%s created. Quality Inspector %s notified to assign an inspection employee.',
                recreated_txt,
                inspector.name,
            ))

    def _notify_assigned_quality_employee(self):
        """Notify assigned Quality Employee via email and To-Do activity with deadline."""
        template = self.env.ref('automobile_sales.mail_template_pdi_employee_assigned', raise_if_not_found=False)
        for rec in self:
            employee = rec.quality_user_id
            if not employee:
                continue
            target_email = employee.email or employee.partner_id.email
            if template and target_email:
                rec.company_id._send_automobile_mail(
                    template,
                    rec.id,
                    recipient_partner=employee.partner_id if employee.partner_id.email else None,
                    email_to=None if employee.partner_id.email else target_email,
                    sender_user=rec.inspector_id or self.env.user,
                    force_send=False,
                )
            deadline_date = rec.inspection_deadline.date() if rec.inspection_deadline else fields.Date.context_today(rec)
            rec.sudo().activity_schedule(
                act_type_xmlid='mail.mail_activity_data_todo',
                date_deadline=deadline_date,
                summary=_('Perform PDI Inspection for %s before %s', rec.name, deadline_date),
                note=_(
                    'Quality Inspector %s assigned you PDI Checklist %s (%s) for Sales Order %s. Please inspect and submit before %s.',
                    rec.inspector_id.name or '-',
                    rec.name,
                    rec.vehicle_product_id.display_name or '-',
                    rec.sale_order_id.name or '-',
                    rec.inspection_deadline or deadline_date,
                ),
                user_id=employee.id,
            )
            rec.sudo().message_post(body=_(
                'Quality Inspector %s assigned PDI %s to %s (Deadline: %s) and sent email notification.',
                rec.inspector_id.name or self.env.user.name,
                rec.name,
                employee.name,
                rec.inspection_deadline or '-',
            ))

    @api.model_create_multi
    def create(self, vals_list):
        """Create records with automobile dealership defaults and validations."""
        Templates = self.env['automobile.pdi.template'].sudo().search([('active', '=', True)])
        SaleOrder = self.env['sale.order'].sudo()
        FleetVehicle = self.env['fleet.vehicle'].sudo()
        default_inspector_id = False
        for vals in vals_list:
            if vals.get('sale_order_id'):
                order = SaleOrder.browse(vals['sale_order_id'])
                if order.exists():
                    vals.setdefault('company_id', order.company_id.id)
                    if not vals.get('partner_id') and order.partner_id:
                        vals['partner_id'] = order.partner_id.id
                    if not vals.get('fleet_model_id'):
                        vehicle_line = order.order_line.filtered(
                            lambda l: l.automobile_line_type == 'vehicle' or l.product_id.is_vehicle
                        )[:1]
                        model = (
                            order.fleet_model_id
                            or order.vehicle_product_id.fleet_model_id
                            or vehicle_line.product_id.fleet_model_id
                        )
                        if model:
                            vals['fleet_model_id'] = model.id
                    if not vals.get('fleet_vehicle_id') and order.fleet_vehicle_id:
                        vals['fleet_vehicle_id'] = order.fleet_vehicle_id.id
                    if not vals.get('picking_id'):
                        out_pick = order.picking_ids.filtered(
                            lambda p: p.picking_type_code == 'outgoing' and p.state != 'cancel'
                        )[:1]
                        if out_pick:
                            vals['picking_id'] = out_pick.id
            if vals.get('fleet_vehicle_id'):
                vehicle = FleetVehicle.browse(vals['fleet_vehicle_id'])
                if vehicle.exists():
                    if not vals.get('company_id') and vehicle.company_id:
                        vals['company_id'] = vehicle.company_id.id
                    if not vals.get('partner_id'):
                        owner = vehicle.customer_id or vehicle.sale_order_id.partner_id
                        if owner:
                            vals['partner_id'] = owner.id
                    if not vals.get('fleet_model_id'):
                        model = vehicle.model_id or vehicle.product_id.fleet_model_id
                        if model:
                            vals['fleet_model_id'] = model.id
                    if not vals.get('sale_order_id') and vehicle.sale_order_id:
                        vals['sale_order_id'] = vehicle.sale_order_id.id
            if vals.get('vehicle_product_id') and not vals.get('fleet_model_id'):
                prod = self.env['product.product'].sudo().browse(vals['vehicle_product_id'])
                if prod.exists() and prod.fleet_model_id:
                    vals['fleet_model_id'] = prod.fleet_model_id.id
            vals.pop('vehicle_product_id', None)
            if not vals.get('previous_pdi_ids'):
                prior_domain = []
                if vals.get('fleet_vehicle_id'):
                    prior_domain = [('fleet_vehicle_id', '=', vals['fleet_vehicle_id'])]
                elif vals.get('sale_order_id'):
                    prior_domain = [('sale_order_id', '=', vals['sale_order_id'])]
                if prior_domain:
                    prior_pdis = self.env['automobile.pdi'].sudo().search(prior_domain)
                    if prior_pdis:
                        vals['previous_pdi_ids'] = [Command.set(prior_pdis.ids)]
                        if not vals.get('attempt_number'):
                            vals['attempt_number'] = max(prior_pdis.mapped('attempt_number') or [1]) + 1
            if not vals.get('name') or vals.get('name') == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('automobile.pdi') or _('New')
            if not vals.get('inspector_id'):
                if not default_inspector_id:
                    default_inspector_id = self._resolve_default_inspector().id
                vals['inspector_id'] = default_inspector_id
            if not vals.get('line_ids') and Templates:
                vals['line_ids'] = [
                    Command.create({'sequence': t.sequence, 'name': t.name, 'status': 'pending'})
                    for t in Templates
                ]
            if vals.get('inspection_deadline'):
                self._validate_future_inspection_deadline(vals['inspection_deadline'])
        records = super().create(vals_list)
        is_inspector_direct_create = (
            not self.env.su
            and self.env.user.has_group('automobile_sales.group_quality_inspector')
        )
        if not self.env.context.get('skip_inspector_new_notify') and not is_inspector_direct_create:
            records.filtered(lambda r: r.state == 'draft')._notify_inspector_new_pdi()
        return records

    def write(self, vals):
        """Update records while enforcing dealership workflow locks and syncs."""
        if not self.env.context.get('skip_state_lock') and not self.env.su:
            non_system_fields = set(vals) - _PDI_SYSTEM_WRITE_FIELDS
            if non_system_fields:
                if self.filtered(lambda p: p.state in ('passed', 'failed')):
                    raise AccessError(_(
                        'Completed or Failed PDI inspection records are preserved for audit and cannot be modified.'
                    ))
                assigned_locked = self.filtered(lambda p: p.state == 'assigned')
                if assigned_locked:
                    raise AccessError(_(
                        'PDI %s is in Assigned state and cannot be modified until inspection starts.',
                        ', '.join(assigned_locked.mapped('name')),
                    ))
            if not self.env.user.has_group('automobile_sales.group_quality_inspector'):
                if 'quality_user_id' in vals or 'inspection_deadline' in vals:
                    raise AccessError(_(
                        'Only a Quality Inspector can assign the Inspection Employee or deadline on PDI %s.',
                        ', '.join(self.mapped('name')),
                    ))
                locked = self.filtered(lambda p: p.state == 'submitted')
                if locked:
                    raise AccessError(_(
                        'PDI %s is locked after submission. Only a Quality Inspector can edit it (all edits are tracked).',
                        ', '.join(locked.mapped('name')),
                    ))
            if 'quality_user_id' in vals or 'inspection_deadline' in vals:
                notified_locked = self.filtered('employee_notified')
                if notified_locked:
                    raise UserError(_(
                        'Inspection Employee and Deadline are locked on %s once assigned and notified. '
                        'Create a Re-PDI attempt if reassignment is required.',
                        ', '.join(notified_locked.mapped('name')),
                    ))
                if vals.get('inspection_deadline'):
                    self._validate_future_inspection_deadline(vals['inspection_deadline'])
        check_rel_links = ('previous_pdi_ids' in vals or 'followup_pdi_ids' in vals) and not self.env.su
        old_prev = {rec.id: set(rec.sudo().previous_pdi_ids.ids) for rec in self} if check_rel_links else {}
        old_follow = {rec.id: set(rec.sudo().followup_pdi_ids.ids) for rec in self} if check_rel_links else {}
        old_employees = {rec.id: rec.quality_user_id for rec in self} if 'quality_user_id' in vals else {}
        res = super().write(vals)
        if check_rel_links:
            for rec in self:
                if (
                    not old_prev[rec.id].issubset(set(rec.sudo().previous_pdi_ids.ids))
                    or not old_follow[rec.id].issubset(set(rec.sudo().followup_pdi_ids.ids))
                ):
                    raise UserError(_('Related PDI links cannot be unlinked from PDI %s.', rec.name))
        if 'quality_user_id' in vals and not self.env.context.get('skip_state_lock'):
            changed = self.filtered(lambda r: r.quality_user_id != old_employees.get(r.id))
            if changed:
                changed.with_context(skip_state_lock=True).write({'employee_notified': False})
        return res

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        """Enforce deletion rule: draft only."""
        if any(rec.state != 'draft' for rec in self):
            raise UserError(_('PDI records cannot be deleted when not in Draft state.'))

    def _check_delivery_vehicles_in_stock(self):
        """Validate constraints on delivery vehicles in stock."""
        for rec in self:
            if not rec.is_delivery_vehicle_in_stock:
                target_label = (
                    rec.sale_order_id.name
                    or rec.fleet_vehicle_id.display_name
                    or rec.vehicle_product_id.display_name
                    or '-'
                )
                raise UserError(_(
                    'All vehicles in the Delivery Order for %s must have on-hand stock before starting or submitting PDI %s.',
                    target_label,
                    rec.name,
                ))

    @api.onchange('inspection_deadline')
    def _onchange_inspection_deadline(self):
        """Warn when Inspection Deadline is set in the past."""
        if (
            self.inspection_deadline
            and self.inspection_deadline <= fields.Datetime.now()
            and not self.env.user.has_group('base.group_system')
        ):
            return {
                'warning': {
                    'title': _('Invalid Inspection Deadline'),
                    'message': _('Inspection Deadline cannot be in the past. Please choose a future date and time.'),
                }
            }

    def _validate_future_inspection_deadline(self, deadline):
        """Ensure Inspection Deadline is in the future for non-system users."""
        if (
            deadline
            and not self.env.su
            and not self.env.context.get('skip_state_lock')
            and not self.env.user.has_group('base.group_system')
        ):
            if fields.Datetime.to_datetime(deadline) <= fields.Datetime.now():
                raise ValidationError(_('Inspection Deadline must be in the future.'))

    @api.model
    def _cron_check_overdue_pdi_deadlines(self):
        """Schedule follow-up call activities and chatter reminders for overdue PDIs."""
        now = fields.Datetime.now()
        overdue_pdis = self.sudo().search([
            ('state', 'in', ('assigned', 'in_progress')),
            ('inspection_deadline', '!=', False),
            ('inspection_deadline', '<', now),
            ('deadline_reminder_sent', '=', False),
        ])
        for rec in overdue_pdis:
            inspector = rec.inspector_id or rec._resolve_default_inspector()
            if inspector:
                rec.sudo().activity_schedule(
                    act_type_xmlid='mail.mail_activity_data_call',
                    date_deadline=fields.Date.context_today(rec),
                    summary=_('Overdue PDI Follow-up: %s', rec.name),
                    note=_(
                        'PDI %s passed its inspection deadline (%s) without submission. '
                        'Please follow up with %s.',
                        rec.name,
                        rec.inspection_deadline,
                        rec.quality_user_id.display_name or '-',
                    ),
                    user_id=inspector.id,
                )
            rec.sudo().message_post(body=_(
                'Overdue PDI reminder: Inspection deadline (%s) passed without submission. '
                'Follow-up Call activity scheduled for Quality Inspector %s.',
                rec.inspection_deadline,
                inspector.display_name if inspector else '-',
            ))
            rec.with_context(skip_state_lock=True).sudo().write({'deadline_reminder_sent': True})
        return True

    def action_assign_quality_employee(self):
        """Execute workflow action: assign quality employee."""
        if not self.env.user.has_group('automobile_sales.group_quality_inspector'):
            raise AccessError(_('Only a Quality Inspector can assign and notify an Inspection Employee.'))
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('Inspection Employee can only be assigned when PDI %s is in Draft state.', rec.name))
            if not rec.quality_user_id:
                raise UserError(_('Please select an Assigned Inspection Employee on PDI %s before notifying.', rec.name))
            if not rec.inspection_deadline:
                raise UserError(_('Please set an Inspection Deadline before assigning & notifying the employee on PDI %s.', rec.name))
            rec._validate_future_inspection_deadline(rec.inspection_deadline)
            rec.sudo().activity_feedback(['mail.mail_activity_data_todo'])
            rec.with_context(skip_state_lock=True).write({
                'state': 'assigned',
                'employee_notified': True,
            })
            rec._notify_assigned_quality_employee()
        return True

    def action_start_inspection(self):
        """Execute workflow action: start inspection."""
        if not self.env.user.has_group('automobile_sales.group_quality_team'):
            raise AccessError(_('Only Quality Team members can start PDI inspection.'))
        self._check_delivery_vehicles_in_stock()
        for rec in self:
            if rec.state != 'assigned':
                raise UserError(_('PDI %s can only be started when in Assigned state.', rec.name))
            if not rec.quality_user_id:
                raise UserError(_(
                    'Quality Inspector (%s) must assign an Inspection Employee before starting PDI %s.',
                    rec.inspector_id.name or '-',
                    rec.name,
                ))
            if not rec.employee_notified:
                raise UserError(_(
                    'Quality Inspector (%s) must click "Assign & Notify Employee" before starting PDI %s.',
                    rec.inspector_id.name or '-',
                    rec.name,
                ))
            if rec.quality_user_id != self.env.user and not self.env.user.has_group('automobile_sales.group_quality_inspector'):
                raise AccessError(_(
                    'Only the assigned Inspection Employee (%s) or a Quality Inspector can start PDI %s.',
                    rec.quality_user_id.display_name,
                    rec.name,
                ))
            rec.with_context(skip_state_lock=True).write({'state': 'in_progress'})
            rec.sudo().activity_feedback(['mail.mail_activity_data_todo'])
        return True

    def action_submit_pdi(self):
        """Execute workflow action: submit pdi."""
        if not self.env.user.has_group('automobile_sales.group_quality_team'):
            raise AccessError(_('Only Quality Team members can submit PDI checklists.'))
        self._check_delivery_vehicles_in_stock()
        for rec in self:
            if rec.state != 'in_progress':
                raise UserError(_('Only In Progress PDI checks can be submitted.'))
            if not rec.quality_user_id:
                raise UserError(_(
                    'Quality Inspector (%s) must assign an Inspection Employee before submitting PDI %s.',
                    rec.inspector_id.name or '-',
                    rec.name,
                ))
            if not rec.employee_notified:
                raise UserError(_(
                    'Quality Inspector (%s) must click "Assign & Notify Employee" before submitting PDI %s.',
                    rec.inspector_id.name or '-',
                    rec.name,
                ))
            if rec.quality_user_id != self.env.user and not self.env.user.has_group('automobile_sales.group_quality_inspector'):
                raise AccessError(_(
                    'Only the assigned Inspection Employee (%s) or a Quality Inspector can submit PDI %s.',
                    rec.quality_user_id.display_name,
                    rec.name,
                ))
            if not rec.line_ids:
                raise UserError(_('Cannot submit PDI %s without checklist items.', rec.name))
            incomplete_lines = rec.line_ids.filtered(lambda l: l.status not in ('passed', 'failed'))
            if incomplete_lines:
                raise ValidationError(_(
                    'Every checklist item must be marked Passed or Failed before submitting %s. Pending: %s',
                    rec.name,
                    ', '.join(incomplete_lines.mapped('name')),
                ))
            lines_with_photo = rec.line_ids.filtered('photo')
            if len(lines_with_photo) < len(rec.line_ids):
                raise ValidationError(_('Please ensure all checklist item have attach inspection photo'))
            rec.with_context(skip_state_lock=True).write({
                'state': 'submitted',
            })
            rec.sudo().activity_feedback(['mail.mail_activity_data_call'])
            rec.message_post(body=_('PDI submitted by Quality Team (%s) for Quality Inspector review.', self.env.user.name))
        return True

    def _send_customer_pdi_result_email(self):
        """Send notification: send customer pdi result email."""
        template = self.env.ref('automobile_sales.mail_template_pdi_result_customer', raise_if_not_found=False)
        for rec in self:
            if template and rec.partner_id.email:
                rec.company_id._send_automobile_mail(
                    template,
                    rec.id,
                    recipient_partner=rec.partner_id,
                    sender_user=rec.inspector_id or rec.quality_user_id or self.env.user,
                    force_send=False,
                )
                rec.with_context(skip_state_lock=True).write({'pdi_result_email_sent': True})
                rec.message_post(body=_(
                    'PDI inspection result email sent to %s (%s).',
                    rec.partner_id.display_name,
                    rec.partner_id.email,
                ))

    def _finalize_pass_pdi(self, override_reason=False):
        """Internal helper to finalize pass pdi."""
        now = fields.Datetime.now()
        for rec in self:
            vals = {
                'state': 'passed',
                'inspector_id': self.env.user.id,
                'inspection_date': now,
            }
            if override_reason:
                vals.update({
                    'override_reason': override_reason,
                    'overridden_by_id': self.env.user.id,
                    'override_date': now,
                })
            rec.with_context(skip_state_lock=True).write(vals)
            if override_reason:
                rec.message_post(body=_(
                    'PDI marked PASSED (with override by Quality Inspector %s). Override Reason: %s',
                    self.env.user.name,
                    override_reason,
                ))
            else:
                rec.message_post(body=_('PDI marked PASSED by Quality Inspector %s.', self.env.user.name))
            rec._send_customer_pdi_result_email()
            rec._send_salesperson_pdi_passed_email()
            if rec.sale_order_id:
                passed_vehicle = rec.fleet_vehicle_id or rec.sale_order_id.fleet_vehicle_id
                rec.sale_order_id.sudo()._ensure_post_pdi_passed_records(
                    pdi=rec,
                    vehicle=passed_vehicle,
                    picking=rec.picking_id,
                )
                rec.sale_order_id.sudo().message_post(body=_(
                    'PDI Checklist (%s) marked PASSED for Fleet Vehicle %s.',
                    rec.name,
                    passed_vehicle.display_name if passed_vehicle else '-',
                ))
                rec.sale_order_id.sudo()._sync_automobile_delivery_readiness()

    def _get_responsible_salesperson(self):
        """Return the Salesperson responsible for the linked Sales Order."""
        self.ensure_one()
        order = self.sudo().sale_order_id
        if not order:
            return self.env['res.users']
        return order.user_id or (order.job_card_id.user_id if order.job_card_id else self.env['res.users'])

    @api.model
    def _get_sales_managers(self):
        """Return active internal users in the Sales Manager group."""
        group = self.env.ref('automobile_sales.group_automobile_sales_manager', raise_if_not_found=False)
        if not group:
            return self.env['res.users']
        return self.env['res.users'].sudo().search([
            ('active', '=', True),
            ('share', '=', False),
            ('all_group_ids', 'in', [group.id]),
        ])

    def _get_replacement_allotment(self):
        """Return the Replacement Vehicle Allotment record linked to this failed PDI (or open on its Sales Order)."""
        self.ensure_one()
        Allotment = self.env['automobile.vehicle.allotment'].sudo()
        allotment = Allotment.search([
            ('source_pdi_id', '=', self.id),
            ('state', '!=', 'cancelled'),
        ], order='id desc', limit=1)
        if not allotment and self.sale_order_id:
            allotment = self.sale_order_id.sudo().allotment_ids.filtered(
                lambda a: a.state in ('pending', 'waiting_stock')
            )[:1]
        return allotment

    def _send_inventory_manager_vendor_return_email(self, return_picking=False):
        """Send email notification to Inventory Manager(s) when a Failed PDI Vendor Return transfer is ready to process."""
        template = self.env.ref(
            'automobile_sales.mail_template_pdi_vendor_return_inventory_manager',
            raise_if_not_found=False,
        )
        Allotment = self.env['automobile.vehicle.allotment'].sudo()
        for rec in self:
            picking = return_picking or rec.return_picking_id
            inv_managers = Allotment._get_inventory_managers()
            emailed_names = []
            sent_emails = set()
            for inv_user in inv_managers:
                partner = inv_user.partner_id
                target_email = (partner.email or inv_user.email or '').strip()
                if not target_email or target_email.casefold() in sent_emails:
                    continue
                if template:
                    ctx = {
                        'pdi_recipient_name': inv_user.name,
                        'return_picking_id': picking.id if picking else False,
                        'return_picking_name': picking.name if picking else '',
                        'return_vendor_name': picking.partner_id.display_name if picking and picking.partner_id else '',
                    }
                    rec.company_id._send_automobile_mail(
                        template.with_context(**ctx),
                        rec.id,
                        recipient_partner=partner if partner.email else None,
                        email_to=None if partner.email else target_email,
                        sender_user=self.env.user,
                        force_send=False,
                    )
                    sent_emails.add(target_email.casefold())
                    emailed_names.append(inv_user.name)
            if emailed_names:
                msg = _(
                    'Vendor Return (%s) action notification email sent to Inventory Manager (%s).',
                    picking.name if picking else '-',
                    ', '.join(emailed_names),
                )
                rec.sudo().message_post(body=msg)
                if picking:
                    picking.sudo().message_post(body=msg)
                if rec.sale_order_id:
                    rec.sale_order_id.sudo().message_post(body=msg)

    def _notify_vendor_return_completed(self, return_picking=False, returned_vehicles=False):
        """Notify Salesperson, Sales Manager(s), and Inventory Manager(s) when a failed PDI vehicle is returned."""
        sales_template = self.env.ref('automobile_sales.mail_template_pdi_failed_returned_sales', raise_if_not_found=False)
        inv_template = self.env.ref('automobile_sales.mail_template_pdi_failed_returned_inventory', raise_if_not_found=False)
        Allotment = self.env['automobile.vehicle.allotment'].sudo()
        for rec in self:
            if rec.state != 'failed' or rec.failure_disposition != 'vendor_return':
                continue
            salesperson = rec._get_responsible_salesperson()
            sales_managers = rec._get_sales_managers()
            inv_managers = Allotment._get_inventory_managers()
            allotment = rec._get_replacement_allotment()
            if not allotment and rec.sale_order_id:
                allotment = rec.sale_order_id.sudo()._create_vehicle_allotment(
                    allotment_type='replacement',
                    source_pdi=rec,
                )

            notified_sales = []
            notified_inv = []
            sent_emails = set()

            # 1. Notify Inventory Manager(s) via email (explicitly instructing them to assign a new car)
            for inv_user in inv_managers:
                partner = inv_user.partner_id
                target_email = (partner.email or inv_user.email or '').strip()
                if not target_email or target_email.casefold() in sent_emails:
                    continue
                if inv_template:
                    rec.company_id._send_automobile_mail(
                        inv_template.with_context(pdi_recipient_name=inv_user.name),
                        rec.id,
                        recipient_partner=partner if partner.email else None,
                        email_to=None if partner.email else target_email,
                        sender_user=self.env.user,
                        force_send=False,
                    )
                    sent_emails.add(target_email.casefold())
                    notified_inv.append(inv_user.name)

            # 2. Schedule To-Do activity for Inventory Manager to assign a new car to the customer
            primary_inv = inv_managers[:1]
            if primary_inv:
                activity_target = allotment if allotment else rec
                veh_label = (
                    ', '.join(returned_vehicles.mapped('display_name'))
                    if returned_vehicles
                    else (rec.fleet_vehicle_id.display_name or rec.vehicle_product_id.display_name or '-')
                )
                ref_label = rec.sale_order_id.name if rec.sale_order_id else rec.name
                act_summary = _(
                    'Assign New Replacement Car for %s (%s) — Failed PDI %s Returned',
                    ref_label,
                    rec.partner_id.display_name or '-',
                    rec.name,
                )
                existing_act = self.env['mail.activity'].sudo().search([
                    ('res_model', '=', activity_target._name),
                    ('res_id', '=', activity_target.id),
                    ('user_id', '=', primary_inv.id),
                    ('summary', '=', act_summary),
                ], limit=1)
                if not existing_act:
                    activity_target.sudo().activity_schedule(
                        act_type_xmlid='mail.mail_activity_data_todo',
                        date_deadline=fields.Date.context_today(rec),
                        summary=act_summary,
                        note=_(
                            'Failed PDI vehicle %s has been returned to the vendor via %s. '
                            'Please assign / allot a new replacement car to customer %s (%s).',
                            veh_label,
                            return_picking.name if return_picking else (rec.return_picking_id.name or '-'),
                            rec.partner_id.display_name or '-',
                            allotment.name if allotment else ref_label,
                        ),
                        user_id=primary_inv.id,
                    )

            # 3. Notify Salesperson and Sales Manager(s) via email
            sales_recipients = (salesperson | sales_managers).filtered(lambda u: u.active and not u.share)
            for user_rec in sales_recipients:
                partner = user_rec.partner_id
                target_email = (partner.email or user_rec.email or '').strip()
                if not target_email or target_email.casefold() in sent_emails:
                    continue
                if sales_template:
                    rec.company_id._send_automobile_mail(
                        sales_template.with_context(pdi_recipient_name=user_rec.name),
                        rec.id,
                        recipient_partner=partner if partner.email else None,
                        email_to=None if partner.email else target_email,
                        sender_user=self.env.user,
                        force_send=False,
                    )
                    sent_emails.add(target_email.casefold())
                    notified_sales.append(user_rec.name)

            if notified_sales or notified_inv:
                parts = []
                if notified_sales:
                    parts.append(_('Salesperson / Sales Manager: %s', ', '.join(notified_sales)))
                if notified_inv:
                    parts.append(_('Inventory Manager (assign new car): %s', ', '.join(notified_inv)))
                note_msg = _(
                    'Failed PDI vehicle return notifications sent — %s.',
                    '; '.join(parts),
                )
                rec.sudo().message_post(body=note_msg)
                if rec.sale_order_id:
                    rec.sale_order_id.sudo().message_post(body=note_msg)

    def _send_sales_and_manager_email(self, template_xmlid, log_label, extra_context=None):
        """Send a deduplicated notification email to the responsible Salesperson and Sales Manager(s)."""
        template = self.env.ref(template_xmlid, raise_if_not_found=False)
        if not template:
            return
        extra_context = dict(extra_context or {})
        for rec in self:
            salesperson = rec._get_responsible_salesperson()
            sales_managers = rec._get_sales_managers()
            recipients = (salesperson | sales_managers).filtered(lambda u: u.active and not u.share)
            sent_emails = set()
            notified_names = []
            for user_rec in recipients:
                partner = user_rec.partner_id
                target_email = (partner.email or user_rec.email or '').strip()
                if not target_email or target_email.casefold() in sent_emails:
                    continue
                ctx = dict(extra_context, pdi_recipient_name=user_rec.name)
                rec.company_id._send_automobile_mail(
                    template.with_context(**ctx),
                    rec.id,
                    recipient_partner=partner if partner.email else None,
                    email_to=None if partner.email else target_email,
                    sender_user=self.env.user,
                    force_send=False,
                )
                sent_emails.add(target_email.casefold())
                notified_names.append(user_rec.name)
            if notified_names:
                msg = _(
                    '%s notification email sent to Salesperson / Sales Manager (%s).',
                    log_label,
                    ', '.join(notified_names),
                )
                rec.sudo().message_post(body=msg)
                if rec.sale_order_id:
                    rec.sale_order_id.sudo().message_post(body=msg)

    def _send_salesperson_pdi_passed_email(self):
        """Email the responsible Salesperson and Sales Manager(s) when PDI passes."""
        self._send_sales_and_manager_email(
            'automobile_sales.mail_template_pdi_passed_salesperson',
            _('PDI Passed'),
        )

    def _send_pdi_failed_repair_email(self):
        """Email the responsible Salesperson and Sales Manager(s) when a failed PDI vehicle is moved to Repair."""
        self._send_sales_and_manager_email(
            'automobile_sales.mail_template_pdi_failed_repair_sales',
            _('PDI Failed — Moved to Repair'),
        )

    def _send_pdi_repair_done_email(self, followup_pdi=False):
        """Email the responsible Salesperson and Sales Manager(s) when the failed PDI Repair Order is Done."""
        extra_ctx = {'followup_pdi_name': followup_pdi.name} if followup_pdi else {}
        self._send_sales_and_manager_email(
            'automobile_sales.mail_template_pdi_repair_done_sales',
            _('PDI Repair Completed'),
            extra_context=extra_ctx,
        )

    def action_pass_pdi(self):
        """Execute workflow action: pass pdi."""
        if not self.env.user.has_group('automobile_sales.group_quality_inspector'):
            raise AccessError(_('Only a Quality Inspector can mark PDI as Passed.'))
        if any(r.state != 'submitted' for r in self):
            raise UserError(_('Only Submitted PDI inspections can be marked Passed.'))
        failed_pdis = self.filtered(lambda r: r.line_ids.filtered(lambda l: l.status == 'failed'))
        if failed_pdis:
            if len(self) > 1:
                raise UserError(_(
                    'PDI %s has failed checklist item(s). Please open it individually to provide an override reason.',
                    ', '.join(failed_pdis.mapped('name')),
                ))
            return {
                'name': _('Override Failed PDI Checks'),
                'type': 'ir.actions.act_window',
                'res_model': 'automobile.pdi.override.wizard',
                'view_mode': 'form',
                'views': [(False, 'form')],
                'target': 'new',
                'context': {'default_pdi_id': self.id},
            }
        self._finalize_pass_pdi()
        return True

    def action_fail_pdi(self):
        """Execute workflow action: fail pdi."""
        if not self.env.user.has_group('automobile_sales.group_quality_inspector'):
            raise AccessError(_('Only a Quality Inspector can mark PDI as Failed.'))
        self.ensure_one()
        if self.state != 'submitted':
            raise UserError(_('Only Submitted PDI inspections can be marked Failed.'))
        return {
            'name': _('Failed PDI Disposition'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.pdi.fail.wizard',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {'default_pdi_id': self.id},
        }

    def _create_followup_pdi(
        self,
        reason='repair_completed',
        source_label='',
        re_pdi_user=False,
        re_pdi_deadline=False,
        auto_assign=False,
        picking=False,
        re_pdi_checklist_mode='all_items',
    ):
        """Internal helper to create followup pdi."""
        self.ensure_one()
        order = self.sale_order_id
        vehicle = order.sudo()._assign_or_create_fleet_unit() if order else self.fleet_vehicle_id
        target_picking = picking or self.picking_id
        prev_chain_ids = (self.sudo().previous_pdi_ids | self).ids
        create_ctx = {'skip_inspector_new_notify': True} if auto_assign else {}
        if re_pdi_checklist_mode == 'failed_only':
            source_lines = self.line_ids.filtered(lambda l: l.status == 'failed') or self.line_ids
        else:
            source_lines = self.line_ids
        create_vals = {
            'sale_order_id': order.id if order else False,
            'picking_id': target_picking.id if target_picking else False,
            'company_id': (order.company_id if order else self.company_id).id,
            'partner_id': (order.partner_id if order else self.partner_id).id or False,
            'fleet_model_id': (order.fleet_model_id if order else self.fleet_model_id).id or False,
            'fleet_vehicle_id': vehicle.id if vehicle else False,
            'previous_pdi_ids': [Command.set(prev_chain_ids)],
            'attempt_number': (self.attempt_number or 1) + 1,
            'inspector_id': (
                self.inspector_id.id
                if self.inspector_id and self.inspector_id.sudo().has_group('automobile_sales.group_quality_inspector')
                else self._resolve_default_inspector().id
            ),
            'quality_user_id': re_pdi_user.id if re_pdi_user else False,
            'inspection_deadline': re_pdi_deadline or False,
            'employee_notified': False,
        }
        if source_lines:
            create_vals['line_ids'] = [
                Command.create({'sequence': l.sequence, 'name': l.name, 'status': 'pending'})
                for l in source_lines
            ]
        new_pdi = self.env['automobile.pdi'].sudo().with_context(**create_ctx).create(create_vals)
        if order:
            order.sudo().write({'pdi_id': new_pdi.id})
        msg = _(
            'New PDI Inspection (%s — Attempt #%s) created (%s) following failed %s.',
            new_pdi.name,
            new_pdi.attempt_number,
            source_label or reason,
            self.name,
        )
        new_pdi.message_post(body=msg)
        if order:
            order.sudo().message_post(body=msg)
        if self.picking_id:
            self.picking_id.sudo().message_post(body=msg)
        if auto_assign and new_pdi.quality_user_id and new_pdi.inspection_deadline:
            new_pdi.with_user(self.env.user).action_assign_quality_employee()
        return new_pdi

    @api.depends(
        'state',
        'failure_disposition',
        'return_picking_id',
        'return_picking_id.state',
        'return_picking_ids',
        'return_picking_ids.state',
        'fleet_vehicle_id',
        'fleet_vehicle_id.vehicle_role',
    )
    def _compute_return_picking_status(self):
        """Compute vendor return count and whether a new vendor return can be created from this failed PDI."""
        for rec in self:
            all_returns = (rec.return_picking_ids | rec.return_picking_id).filtered(lambda p: p.exists())
            rec.return_picking_count = len(all_returns)
            has_active_or_done = any(pk.state != 'cancel' for pk in all_returns)
            already_returned = bool(
                rec.fleet_vehicle_id and rec.fleet_vehicle_id.vehicle_role == 'vendor_returned'
            )
            rec.can_create_vendor_return = bool(
                rec.state == 'failed'
                and rec.failure_disposition == 'vendor_return'
                and not has_active_or_done
                and not already_returned
            )

    def _find_vendor_source_for_product(self):
        """Find original purchase receipt & vendor matching the failed vehicle's exact Chassis/Engine/Lot first."""
        self.ensure_one()
        Picking = self.env['stock.picking'].sudo()
        MoveLine = self.env['stock.move.line'].sudo()
        failed_vehicle = self.fleet_vehicle_id or self.sale_order_id.fleet_vehicle_id
        so_picking = self.picking_id or self.sale_order_id.picking_ids.filtered(
            lambda pk: pk.picking_type_code == 'outgoing' and pk.state not in ('done', 'cancel')
        )[:1]
        target_lot = Picking._resolve_lot_for_fleet_vehicle(failed_vehicle) if failed_vehicle else self.env['stock.lot'].sudo()
        if not target_lot and so_picking:
            target_lot = so_picking.move_line_ids.filtered(lambda ml: ml.product_id.is_vehicle and ml.lot_id)[:1].lot_id
        chassis = (failed_vehicle.vin_sn or '').strip() if failed_vehicle else ''
        engine = (failed_vehicle.engine_number or '').strip() if failed_vehicle else ''

        if target_lot or chassis or engine:
            base_domain = [
                ('state', '=', 'done'),
                ('picking_id.picking_type_code', '=', 'incoming'),
                ('picking_id.location_id.usage', '=', 'supplier'),
            ]
            or_terms = []
            if target_lot:
                or_terms.append(('lot_id', '=', target_lot.id))
            if chassis:
                or_terms.append(('chassis_number', '=ilike', chassis))
                or_terms.append(('lot_id.chassis_number', '=ilike', chassis))
            if engine:
                or_terms.append(('engine_number', '=ilike', engine))
                or_terms.append(('lot_id.engine_number', '=ilike', engine))
            if or_terms:
                or_domain = ['|'] * (len(or_terms) - 1) + or_terms
                in_ml = MoveLine.search(base_domain + or_domain, order='date desc, id desc', limit=1)
                if in_ml and in_ml.picking_id:
                    picking = in_ml.picking_id
                    vendor = picking.partner_id or (picking.purchase_id.partner_id if picking.purchase_id else False)
                    return picking, vendor
        if self.vehicle_product_id:
            in_move = self.env['stock.move'].sudo().search([
                ('product_id', '=', self.vehicle_product_id.id),
                ('state', '=', 'done'),
                ('picking_id.picking_type_code', '=', 'incoming'),
                ('picking_id.location_id.usage', '=', 'supplier'),
            ], order='date desc, id desc', limit=1)
            if in_move and in_move.picking_id:
                picking = in_move.picking_id
                vendor = picking.partner_id or (picking.purchase_id.partner_id if picking.purchase_id else False)
                return picking, vendor
        return self.env['stock.picking'], self.env['res.partner']

    def _initiate_vendor_return_picking(self, source_picking, vendor, reason):
        """Create a supplier return picking strictly reserved to the exact failed Fleet Vehicle & stock serial."""
        self.ensure_one()
        Picking = self.env['stock.picking'].sudo()
        so_picking = self.picking_id or self.sale_order_id.picking_ids.filtered(
            lambda pk: pk.picking_type_code == 'outgoing' and pk.state not in ('done', 'cancel')
        )[:1]
        failed_vehicle = (
            self.fleet_vehicle_id
            or self.sale_order_id.fleet_vehicle_id
            or (so_picking.fleet_vehicle_id if so_picking else False)
        )
        # Resolve exact stock.lot BEFORE unreserving the delivery order so we can also read its reserved lot if needed
        target_lot = Picking._resolve_lot_for_fleet_vehicle(failed_vehicle) if failed_vehicle else self.env['stock.lot'].sudo()
        if not target_lot and so_picking:
            target_lot = so_picking.move_line_ids.filtered(lambda ml: ml.product_id.is_vehicle and ml.lot_id)[:1].lot_id
        if failed_vehicle and target_lot and not failed_vehicle.lot_id:
            failed_vehicle.sudo().with_context(skip_fleet_product_sync=True).write({'lot_id': target_lot.id})
        product = (
            (target_lot.product_id if target_lot else False)
            or self.vehicle_product_id
            or (failed_vehicle.product_id if failed_vehicle else False)
            or (so_picking.move_ids.filtered(lambda m: m.product_id.is_vehicle)[:1].product_id if so_picking else False)
            or (so_picking.move_ids[:1].product_id if so_picking else False)
        )

        if so_picking and so_picking.state in ('draft', 'confirmed', 'waiting', 'partially_available', 'assigned'):
            Picking._force_unreserve_moves(so_picking.move_ids)
            if so_picking.fleet_vehicle_id == failed_vehicle:
                so_picking.sudo().write({'fleet_vehicle_id': False})
        if target_lot:
            # Release target_lot from any open non-done stock move (including picked=True lines) so this exact vehicle can be reserved on the return
            Picking._release_lot_reservations(
                product or target_lot.product_id,
                target_lot,
                company_id=self.company_id.id if self.company_id else False,
            )
        if self.sale_order_id and self.sale_order_id.fleet_vehicle_id == failed_vehicle:
            self.sale_order_id.sudo().write({'fleet_vehicle_id': False})
        if failed_vehicle and failed_vehicle.sale_order_id == self.sale_order_id:
            fv_clear_vals = {
                'sale_order_id': False,
                'customer_id': False,
            }
            if self.sale_order_id and failed_vehicle.rto_id and failed_vehicle.rto_id == self.sale_order_id.rto_id:
                fv_clear_vals['rto_id'] = False
            if (
                self.sale_order_id
                and failed_vehicle.insurance_policy_id
                and failed_vehicle.insurance_policy_id == self.sale_order_id.insurance_policy_id
            ):
                fv_clear_vals['insurance_policy_id'] = False
            failed_vehicle.sudo().with_context(skip_fleet_product_sync=True).write(fv_clear_vals)

        return_picking = False
        if source_picking and source_picking.exists():
            return_picking = source_picking.sudo().with_context(
                pdi_return_vehicle_id=failed_vehicle.id if failed_vehicle else False,
                pdi_return_lot_id=target_lot.id if target_lot else False,
            )._create_return()
            veh_moves = return_picking.move_ids.filtered(lambda m: m.product_id == product)
            other_moves = return_picking.move_ids - veh_moves
            if other_moves:
                other_moves.unlink()
            ret_move = veh_moves[:1]
            if ret_move:
                Picking._force_unreserve_moves(ret_move)
                ret_move.write({'product_uom_qty': 1.0})
                return_picking.write({
                    'partner_id': vendor.id if vendor else return_picking.partner_id.id,
                    'origin': f'{source_picking.name} / {self.name}',
                    'note': reason,
                    'fleet_vehicle_id': failed_vehicle.id if failed_vehicle else return_picking.fleet_vehicle_id.id,
                })
                if return_picking.state == 'draft':
                    return_picking.action_confirm()
                if target_lot:
                    reserved = return_picking._reserve_exact_lot_on_move(ret_move, target_lot)
                    if not reserved:
                        raise UserError(_(
                            'Could not reserve the exact failed vehicle %s (Chassis/VIN: %s, Serial: %s) '
                            'on Vendor Return %s because it is not available in internal stock.',
                            failed_vehicle.display_name if failed_vehicle else product.display_name,
                            failed_vehicle.vin_sn if failed_vehicle else (target_lot.chassis_number or '-'),
                            target_lot.name,
                            return_picking.name,
                        ))
                elif not failed_vehicle:
                    return_picking.action_assign()
        else:
            warehouse = (
                so_picking.picking_type_id.warehouse_id
                if so_picking and so_picking.picking_type_id.warehouse_id
                else self.env['stock.warehouse'].sudo().search([('company_id', '=', self.company_id.id)], limit=1)
            )
            supplier_loc = self.env['stock.location'].sudo().search([('usage', '=', 'supplier')], limit=1)
            out_type = warehouse.out_type_id if warehouse else self.env['stock.picking.type'].sudo().search([
                ('company_id', '=', self.company_id.id),
                ('code', '=', 'outgoing'),
            ], limit=1)
            if warehouse and supplier_loc and out_type and product:
                return_picking = Picking.create({
                    'picking_type_id': out_type.id,
                    'location_id': warehouse.lot_stock_id.id,
                    'location_dest_id': supplier_loc.id,
                    'partner_id': vendor.id if vendor else False,
                    'origin': f'{self.name} (Vendor Return)',
                    'note': reason,
                    'company_id': self.company_id.id,
                    'fleet_vehicle_id': failed_vehicle.id if failed_vehicle else False,
                })
                ret_move = self.env['stock.move'].sudo().create({
                    'product_id': product.id,
                    'product_uom_qty': 1.0,
                    'uom_id': product.uom_id.id,
                    'picking_id': return_picking.id,
                    'location_id': warehouse.lot_stock_id.id,
                    'location_dest_id': supplier_loc.id,
                    'company_id': self.company_id.id,
                })
                return_picking.action_confirm()
                if target_lot:
                    reserved = return_picking._reserve_exact_lot_on_move(ret_move, target_lot)
                    if not reserved:
                        raise UserError(_(
                            'Could not reserve the exact failed vehicle %s (Chassis/VIN: %s, Serial: %s) '
                            'on Vendor Return %s because it is not available in internal stock.',
                            failed_vehicle.display_name if failed_vehicle else product.display_name,
                            failed_vehicle.vin_sn if failed_vehicle else (target_lot.chassis_number or '-'),
                            target_lot.name,
                            return_picking.name,
                        ))
                elif not failed_vehicle:
                    return_picking.action_assign()
        if return_picking:
            if failed_vehicle:
                return_picking.sudo().write({'fleet_vehicle_id': failed_vehicle.id})
            else:
                return_picking.sudo()._sync_return_fleet_vehicle_from_stock()
            inv_mgr = self.env['automobile.vehicle.allotment'].sudo()._get_inventory_managers()[:1]
            if inv_mgr:
                return_picking.sudo().activity_schedule(
                    act_type_xmlid='mail.mail_activity_data_todo',
                    date_deadline=fields.Date.context_today(self),
                    summary=_('Validate Vendor Return for Failed PDI %s (%s)', self.name, failed_vehicle.vin_sn if failed_vehicle else '-'),
                    note=_(
                        'Defective vehicle %s (Chassis/VIN: %s) failed PDI %s. Please validate Vendor Return %s to return it to supplier and automatically move it to the "Returned to Vendor" stage in Fleet Vehicles.',
                        failed_vehicle.display_name if failed_vehicle else (product.display_name if product else '-'),
                        failed_vehicle.vin_sn if failed_vehicle else '-',
                        self.name,
                        return_picking.name,
                    ),
                    user_id=inv_mgr.id,
                )
        return return_picking, so_picking

    def _has_other_stock_for_replacement(self, so_picking):
        """Internal helper to has other stock for replacement."""
        self.ensure_one()
        product = self.vehicle_product_id
        if not product:
            return False
        warehouse = (
            so_picking.picking_type_id.warehouse_id
            if so_picking and so_picking.picking_type_id.warehouse_id
            else self.env['stock.warehouse'].sudo().search([('company_id', '=', self.company_id.id)], limit=1)
        )
        stock_loc = warehouse.lot_stock_id if warehouse else False
        if not stock_loc:
            return False
        free_qty = self.env['stock.quant'].sudo()._get_available_quantity(product, stock_loc)
        return free_qty >= 1.0

    def _apply_failure_disposition(
        self,
        disposition,
        reason,
        repair_user=False,
        repair_notes='',
        source_picking=False,
        vendor=False,
        re_pdi_user=False,
        re_pdi_deadline=False,
        re_pdi_checklist_mode='all_items',
    ):
        """Internal helper to apply failure disposition."""
        self.ensure_one()
        if self.state != 'submitted':
            raise UserError(_('Only Submitted PDI inspections can be marked Failed.'))
        now = fields.Datetime.now()
        vals = {
            'state': 'failed',
            'inspector_id': self.env.user.id,
            'inspection_date': now,
            'failure_disposition': disposition,
            'failure_reason': reason,
        }
        if disposition == 'repair':
            RepairOrder = self.env['repair.order'].sudo()
            lot = RepairOrder._resolve_repair_lot(
                self.vehicle_product_id,
                fleet_vehicle=self.fleet_vehicle_id,
                picking=self.picking_id,
                company=self.company_id,
            )
            service_mgr = repair_user or RepairOrder._get_service_managers()[:1]
            repair = RepairOrder.with_company(self.company_id).create({
                'product_id': self.vehicle_product_id.id,
                'lot_id': lot.id if lot else False,
                'fleet_vehicle_id': self.fleet_vehicle_id.id if self.fleet_vehicle_id else False,
                'picking_id': self.picking_id.id if self.picking_id else False,
                'partner_id': self.partner_id.id if self.partner_id else False,
                'service_manager_id': service_mgr.id if service_mgr else False,
                'user_id': False,
                'internal_notes': f'{reason}\n{repair_notes}'.strip(),
                'automobile_pdi_id': self.id,
                'automobile_sale_order_id': self.sale_order_id.id if self.sale_order_id else False,
            })
            repair.action_validate()
            vals['repair_order_id'] = repair.id
            self.with_context(skip_state_lock=True).write(vals)
            self.message_post(body=_(
                'PDI marked FAILED by %s. Disposition: Repair Vehicle (%s sent to Service Manager %s to assign a Service Employee). Reason: %s',
                self.env.user.name,
                repair.name,
                service_mgr.name if service_mgr else '-',
                reason,
            ))
            self._send_pdi_failed_repair_email()
        elif disposition == 'vendor_return':
            if not source_picking or not vendor:
                auto_picking, auto_vendor = self._find_vendor_source_for_product()
                source_picking = source_picking or auto_picking
                vendor = vendor or auto_vendor
            return_picking, so_picking = self._initiate_vendor_return_picking(source_picking, vendor, reason)
            if return_picking:
                vals['return_picking_id'] = return_picking.id
                vals['return_picking_ids'] = [Command.link(return_picking.id)]

            self.with_context(skip_state_lock=True).write(vals)
            allotment = False
            if self.sale_order_id:
                allotment = self.sale_order_id.sudo()._create_vehicle_allotment(
                    allotment_type='replacement',
                    source_pdi=self,
                )

            has_stock = bool(allotment.is_in_stock) if allotment else self._has_other_stock_for_replacement(so_picking)
            if has_stock:
                self.message_post(body=_(
                    'PDI marked FAILED by %s. Disposition: Return to Vendor (%s). Replacement showroom stock is available — Vehicle Allotment %s created for the Inventory Manager to allot a replacement vehicle.',
                    self.env.user.name,
                    return_picking.name if return_picking else '-',
                    allotment.name if allotment else '-',
                ))
            else:
                if not vendor:
                    raise UserError(_('Please select the Purchase Vendor so a Replacement Purchase Order can be created.'))
                po = self.env['purchase.order'].sudo().with_company(self.company_id).create({
                    'partner_id': vendor.id,
                    'origin': f'{self.name} / {self.sale_order_id.name}' if self.sale_order_id else self.name,
                    'automobile_source_pdi_id': self.id,
                    'automobile_sale_order_id': self.sale_order_id.id if self.sale_order_id else False,
                    'automobile_allotment_id': allotment.id if allotment else False,
                    'order_line': [
                        Command.create({
                            'product_id': self.vehicle_product_id.id,
                            'product_qty': 1.0,
                            'name': _('%s (PDI Replacement for %s)', self.vehicle_product_id.display_name, self.name),
                        })
                    ],
                })
                self.with_context(skip_state_lock=True).write({'replacement_po_id': po.id})
                inv_mgr = self.env['automobile.vehicle.allotment'].sudo()._get_inventory_managers()[:1]
                if inv_mgr:
                    po.sudo().activity_schedule(
                        act_type_xmlid='mail.mail_activity_data_todo',
                        date_deadline=fields.Date.context_today(self),
                        summary=_('Process Replacement PO %s for Failed PDI %s', po.name, self.name),
                        note=_(
                            'Please confirm and receive Replacement Purchase Order %s for failed PDI %s, then allot the new Showroom Stock vehicle on Allotment %s.',
                            po.name,
                            self.name,
                            allotment.name if allotment else '-',
                        ),
                        user_id=inv_mgr.id,
                    )
                self.message_post(body=_(
                    'PDI marked FAILED by %s. Disposition: Return to Vendor (%s). Replacement Purchase Order %s and Allotment %s created for the Inventory Manager because no good showroom stock is available.',
                    self.env.user.name,
                    return_picking.name if return_picking else '-',
                    po.name,
                    allotment.name if allotment else '-',
                ))
            if return_picking:
                self.sudo()._send_inventory_manager_vendor_return_email(return_picking=return_picking)
        elif disposition == 're_pdi':
            self.with_context(skip_state_lock=True).write(vals)
            new_pdi = self._create_followup_pdi(
                reason='re_pdi',
                source_label=_('Re-PDI Requested (%s)', reason),
                re_pdi_user=re_pdi_user,
                re_pdi_deadline=re_pdi_deadline,
                auto_assign=bool(re_pdi_user and re_pdi_deadline),
                re_pdi_checklist_mode=re_pdi_checklist_mode,
            )
            self.message_post(body=_(
                'PDI marked FAILED by %s. Disposition: Re-PDI Inspection (%s created%s). Reason: %s',
                self.env.user.name,
                new_pdi.name,
                _(', assigned & notified employee: %s', re_pdi_user.name) if re_pdi_user else '',
                reason,
            ))
        else:
            raise UserError(_('Invalid PDI failure disposition "%s".', disposition))
        return True

    def action_view_sale_order(self):
        """Open window action for sale order."""
        self.ensure_one()
        return {
            'name': _('Sales Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'sale.order',
            'res_id': self.sale_order_id.id,
            'view_mode': 'form',
        }

    def action_view_picking(self):
        """Open window action for picking."""
        self.ensure_one()
        return {
            'name': _('Delivery Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'stock.picking',
            'res_id': self.picking_id.id,
            'view_mode': 'form',
        }

    def action_view_fleet_vehicle(self):
        """Open window action for fleet vehicle."""
        self.ensure_one()
        return {
            'name': _('Fleet Vehicle'),
            'type': 'ir.actions.act_window',
            'res_model': 'fleet.vehicle',
            'res_id': self.fleet_vehicle_id.id,
            'view_mode': 'form',
        }

    def action_view_repair_order(self):
        """Open the repair order linked to this failed PDI."""
        self.ensure_one()
        return {
            'name': _('Repair Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'repair.order',
            'res_id': self.repair_order_id.id,
            'view_mode': 'form',
        }

    def action_create_vendor_return(self):
        """Create a new Vendor Return transfer when a failed PDI has no ongoing or completed return (Inventory Manager only)."""
        self.ensure_one()
        user = self.env.user
        if not (
            self.env.su
            or user.has_group('automobile_sales.group_automobile_inventory_manager')
            or user.has_group('automobile_sales.group_automobile_admin')
            or user.has_group('base.group_system')
        ):
            raise AccessError(_(
                'Only an Inventory Manager or Dealership Administrator can create a Vendor Return.'
            ))
        if self.state != 'failed' or self.failure_disposition != 'vendor_return':
            raise UserError(_(
                'A Vendor Return can only be created when PDI %s is Failed with Disposition "Return Vehicle to Purchase Vendor".',
                self.name,
            ))
        all_returns = (self.sudo().return_picking_ids | self.sudo().return_picking_id).filtered(lambda p: p.exists())
        active_returns = all_returns.filtered(lambda p: p.state != 'cancel')
        if active_returns:
            raise UserError(_(
                'Cannot create a new Vendor Return because PDI %s already has an active or completed return transfer (%s).',
                self.name,
                ', '.join(active_returns.mapped('name')),
            ))
        if self.fleet_vehicle_id and self.fleet_vehicle_id.sudo().vehicle_role == 'vendor_returned':
            raise UserError(_(
                'Fleet Vehicle %s has already been returned to the vendor.',
                self.fleet_vehicle_id.display_name,
            ))

        source_picking, vendor = self._find_vendor_source_for_product()
        prev_return = all_returns.sorted('id', reverse=True)[:1]
        if prev_return:
            if not source_picking and prev_return.return_id and prev_return.return_id.exists():
                source_picking = prev_return.return_id
            if not vendor:
                vendor = (
                    prev_return.partner_id
                    or (prev_return.return_id.partner_id if prev_return.return_id else False)
                    or (self.replacement_po_id.partner_id if self.replacement_po_id else False)
                )
        reason = (self.failure_reason or '').strip() or _('Vendor Return for Failed PDI %s', self.name)
        return_picking, _so_picking = self._initiate_vendor_return_picking(source_picking, vendor, reason)
        if not return_picking:
            raise UserError(_(
                'Could not create a Vendor Return transfer for PDI %s. Please verify the vehicle product and warehouse configuration.',
                self.name,
            ))
        link_ids = list(set(all_returns.ids + [return_picking.id]))
        self.sudo().with_context(skip_state_lock=True).write({
            'return_picking_id': return_picking.id,
            'return_picking_ids': [Command.set(link_ids)],
        })
        msg = _(
            'New Vendor Return transfer %s created by %s for Failed PDI %s.',
            return_picking.name,
            self.env.user.name,
            self.name,
        )
        self.sudo().message_post(body=msg)
        if self.sale_order_id:
            self.sale_order_id.sudo().message_post(body=msg)
        self.sudo()._send_inventory_manager_vendor_return_email(return_picking=return_picking)
        return {
            'name': _('Vendor Return Transfer'),
            'type': 'ir.actions.act_window',
            'res_model': 'stock.picking',
            'res_id': return_picking.id,
            'view_mode': 'form',
        }

    def action_view_return_picking(self):
        """Open window action for vendor return picking(s)."""
        self.ensure_one()
        all_returns = (self.sudo().return_picking_ids | self.sudo().return_picking_id).filtered(lambda p: p.exists())
        if len(all_returns) > 1:
            return {
                'name': _('Vendor Return Transfers'),
                'type': 'ir.actions.act_window',
                'res_model': 'stock.picking',
                'view_mode': 'list,form',
                'domain': [('id', 'in', all_returns.ids)],
                'context': {'create': False},
            }
        target = all_returns[:1] or self.return_picking_id
        return {
            'name': _('Vendor Return Transfer'),
            'type': 'ir.actions.act_window',
            'res_model': 'stock.picking',
            'res_id': target.id,
            'view_mode': 'form',
        }

    def action_view_replacement_po(self):
        """Open window action for replacement po."""
        self.ensure_one()
        return {
            'name': _('Replacement Purchase Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'purchase.order',
            'res_id': self.replacement_po_id.id,
            'view_mode': 'form',
        }




class AutomobilePdiLine(models.Model):
    """Vehicle PDI Checklist Line model."""

    _name = 'automobile.pdi.line'
    _description = 'Vehicle PDI Checklist Line'
    _order = 'sequence, id'

    pdi_id = fields.Many2one(
        'automobile.pdi',
        string='PDI Record',
        required=True,
        ondelete='cascade',
    )
    company_id = fields.Many2one(related='pdi_id.company_id', store=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(string='Check Item', required=True)
    status = fields.Selection(
        selection=[
            ('pending', 'Pending'),
            ('passed', 'Passed'),
            ('failed', 'Failed'),
        ],
        default='pending',
        required=True,
        help='Mark each check item as Passed or Failed before submitting the PDI to the Quality Inspector.',
    )
    verified_by_id = fields.Many2one('res.users', string='Verified By', readonly=True)
    checked_date = fields.Datetime(string='Checked Date & Time', readonly=True)
    photo = fields.Binary(
        string='Photo',
        attachment=True,
        help='Upload photo evidence of the inspected item (especially recommended when marking an item Failed).',
    )
    photo_filename = fields.Char(string='Photo File Name')
    remarks = fields.Char(
        string='Remarks',
        help='Record observations, measurements, or defect details for this check item.',
    )

    def _check_parent_lock(self, records=None, vals=None):
        """Validate constraints on parent lock."""
        if self.env.context.get('skip_state_lock'):
            return
        recs = records if records is not None else self
        if any(l.pdi_id.state in ('passed', 'failed') for l in recs):
            raise AccessError(_('Completed or Failed PDI checklist items are preserved for audit and cannot be edited.'))
        if any(l.pdi_id.state == 'assigned' for l in recs):
            raise AccessError(_('Assigned PDI checklist items are locked until inspection starts.'))
        if any(l.pdi_id.state == 'submitted' for l in recs):
            if not self.env.user.has_group('automobile_sales.group_quality_inspector'):
                raise AccessError(_('PDI checklist items cannot be edited after submission. Only a Quality Inspector can modify them.'))
            if vals and 'status' in vals:
                raise AccessError(_('Checklist item statuses cannot be modified after submission.'))
        if vals and 'status' in vals and vals['status'] in ('passed', 'failed'):
            if any(l.pdi_id.state != 'in_progress' for l in recs):
                raise UserError(_('Checklist items can only be marked Passed or Failed after clicking Start Inspection.'))

    def write(self, vals):
        """Update records while enforcing dealership workflow locks and syncs."""
        self._check_parent_lock(vals=vals)
        vals = dict(vals)
        if 'status' in vals:
            if vals['status'] in ('passed', 'failed'):
                vals['verified_by_id'] = self.env.user.id
                vals['checked_date'] = fields.Datetime.now()
            else:
                vals['verified_by_id'] = False
                vals['checked_date'] = False
        res = super().write(vals)
        for line in self:
            if 'status' in vals or 'remarks' in vals:
                line.pdi_id.message_post(body=_(
                    'Checklist item "%s" updated: Status=%s, Checked By=%s, Date/Time=%s, Remarks=%s.',
                    line.name,
                    line.status,
                    line.verified_by_id.name or '-',
                    line.checked_date or '-',
                    line.remarks or '-',
                ))
        return res

    @api.model_create_multi
    def create(self, vals_list):
        """Create records with automobile dealership defaults and validations."""
        now = fields.Datetime.now()
        prepared = []
        for vals in vals_list:
            item = dict(vals)
            if item.get('status') in ('passed', 'failed'):
                item.setdefault('verified_by_id', self.env.user.id)
                item.setdefault('checked_date', now)
            prepared.append(item)
        lines = super().create(prepared)
        if not self.env.context.get('skip_state_lock'):
            if any(l.pdi_id.state in ('assigned', 'passed', 'failed') for l in lines):
                raise AccessError(_('Cannot add checklist lines when PDI is Assigned, Passed, or Failed.'))
            if not self.env.user.has_group('automobile_sales.group_quality_inspector'):
                if any(l.pdi_id.state == 'submitted' for l in lines):
                    raise AccessError(_('Cannot add checklist lines after PDI submission.'))
            if any(l.status in ('passed', 'failed') and l.pdi_id.state != 'in_progress' for l in lines):
                raise UserError(_('Checklist items can only be marked Passed or Failed after clicking Start Inspection.'))
        return lines

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        """Enforce deletion rule: draft only."""
        if any(l.pdi_id.state != 'draft' for l in self):
            raise UserError(_('Checklist lines cannot be deleted when PDI is not in Draft state.'))
