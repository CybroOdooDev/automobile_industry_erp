# -*- coding: utf-8 -*-

from odoo import Command, api, fields, models, _
from odoo.exceptions import UserError


_WON_LEAD_ALLOWED_WRITE_FIELDS = frozenset({
    'job_card_id',
    'message_main_attachment_id',
    'message_follower_ids',
    'message_ids',
    'activity_ids',
    'order_ids',
    'test_drive_ids',
})


class CrmLead(models.Model):
    """Automobile dealership extensions for crm.lead."""

    _inherit = 'crm.lead'

    parent_fleet_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Interested Parent Model',
        domain="[('parent_model', '=', False)]",
        tracking=True,
        help='Select the broad vehicle model family the customer is enquiring about to filter Child Models.',
    )
    fleet_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Interested Child Model',
        domain="[('parent_model', '!=', False), ('parent_model', '=', parent_fleet_model_id)]",
        tracking=True,
        help='Select the specific model trim/generation under the Parent Model.',
    )
    vehicle_product_id = fields.Many2one(
        'product.product',
        string='Selected Variant',
        domain="[('is_vehicle', '=', True), ('fleet_model_id', '=', fleet_model_id)]",
        tracking=True,
        help='Exact sellable variant (color/trim) selected by the customer; used to populate the Job Card and expected revenue.',
    )
    vehicle_price = fields.Monetary(
        string='Variant Price',
        currency_field='company_currency',
        compute='_compute_vehicle_price',
        store=True,
        tracking=True,
        help='Ex-Showroom list price of the Selected Variant.',
    )
    customer_budget = fields.Monetary(
        string='Customer Budget',
        currency_field='company_currency',
        tracking=True,
        help="Customer's target budget for purchasing the vehicle, carried into the Job Card for discount/variant guidance.",
    )

    test_drive_ids = fields.One2many(
        'automobile.test.drive',
        'lead_id',
        string='Test Drive Appointments',
    )
    test_drive_count = fields.Integer(
        string='Test Drives',
        compute='_compute_test_drive_count',
    )

    job_card_id = fields.Many2one(
        'automobile.job.card',
        string='Job Card',
        copy=False,
        tracking=True,
        help='Dealership Job Card created from this inquiry to configure customisations, trade-in, insurance, and quotation pricing.',
    )
    job_card_state = fields.Selection(
        related='job_card_id.state',
        string='Job Card Status',
    )
    is_won_locked = fields.Boolean(
        string='Won Inquiry Locked',
        compute='_compute_is_won_locked',
        help='True once the inquiry is Won with an active Job Card or Sales Order, preventing further vehicle/customer edits on the lead.',
    )
    vehicle_stock_qty = fields.Float(
        string='Available Showroom Stock',
        compute='_compute_vehicle_stock_availability',
        compute_sudo=True,
        help='Unreserved on-hand showroom stock quantity for the selected Interested Vehicle Variant.',
    )
    is_vehicle_out_of_stock = fields.Boolean(
        string='Vehicle Out of Stock',
        compute='_compute_vehicle_stock_availability',
        compute_sudo=True,
        help='True when the selected Interested Vehicle Variant currently has no unreserved stock available.',
    )
    deadline_followup_email_sent = fields.Boolean(
        string='Overdue Deadline Email Sent',
        copy=False,
        readonly=True,
        help='True once the overdue Expected Closing Date follow-up email has been sent to the salesperson.',
    )

    @api.model
    def _build_automobile_lead_name(self, partner=False, partner_name='', contact_name='', parent_model=False, child_model=False):
        """Build '<Customer> - <Interested Vehicle Variant>' name for a CRM lead."""
        vehicle = child_model or parent_model
        vehicle_name = (vehicle.display_name or vehicle.name or '').strip() if vehicle else ''
        customer_name = (
            (partner.display_name if partner else '')
            or partner_name
            or contact_name
            or ''
        ).strip()
        if customer_name and vehicle_name:
            return f'{customer_name} - {vehicle_name}'
        if vehicle_name:
            return vehicle_name
        if partner and partner.name:
            return _("%s's opportunity") % partner.name
        return False

    @api.depends(
        'partner_id',
        'partner_id.name',
        'partner_name',
        'contact_name',
        'parent_fleet_model_id',
        'fleet_model_id',
    )
    def _compute_name(self):
        """Auto-generate lead name as '<Customer> - <Interested Vehicle Variant>'."""
        super()._compute_name()
        for lead in self:
            if lead.won_status == 'won' and lead.name:
                continue
            vehicle = lead.fleet_model_id or lead.parent_fleet_model_id
            if not vehicle:
                continue
            auto_name = self._build_automobile_lead_name(
                partner=lead.partner_id,
                partner_name=lead.partner_name,
                contact_name=lead.contact_name,
                parent_model=lead.parent_fleet_model_id,
                child_model=lead.fleet_model_id,
            )
            if auto_name:
                lead.name = auto_name

    def _check_vehicle_required_before_won(self):
        """Require Interested Vehicle and Interested Vehicle Variant before marking a lead as Won."""
        for lead in self:
            missing = []
            if not lead.parent_fleet_model_id:
                missing.append(_('Interested Vehicle'))
            if not lead.fleet_model_id:
                missing.append(_('Interested Vehicle Variant'))
            if missing:
                raise UserError(_(
                    'Please select %s on the Vehicle Inquiry tab before marking "%s" as Won.',
                    ' and '.join(missing),
                    lead.name or _('this opportunity'),
                ))

    def action_set_won(self):
        """Enforce Interested Vehicle and Interested Vehicle Variant before marking lead Won."""
        self._check_vehicle_required_before_won()
        return super().action_set_won()

    def action_set_lost(self, **additional_values):
        """Prevent Won opportunities from being marked as Lost."""
        if not self.env.su and not self.env.context.get('skip_won_lock'):
            won_leads = self.filtered(lambda l: l.won_status == 'won' or (l.stage_id and l.stage_id.is_won))
            if won_leads:
                raise UserError(_(
                    'Won opportunities cannot be moved back to another stage or marked as Lost.'
                ))
        return super().action_set_lost(**additional_values)

    def _compute_test_drive_count(self):
        """Compute test drive count."""
        for lead in self:
            lead.test_drive_count = len(lead.test_drive_ids)

    @api.depends('fleet_model_id', 'fleet_model_id.base_list_price')
    def _compute_vehicle_price(self):
        """Compute vehicle price."""
        for lead in self:
            lead.vehicle_price = lead.fleet_model_id.base_list_price if lead.fleet_model_id else 0.0

    @api.depends('won_status', 'stage_id', 'probability', 'active')
    def _compute_is_won_locked(self):
        """Compute is won locked."""
        for lead in self:
            lead.is_won_locked = bool(lead._origin and lead._origin.won_status == 'won')

    @api.onchange('parent_fleet_model_id')
    def _onchange_parent_fleet_model_id(self):
        """Update dependent fields when parent fleet model changes."""
        for lead in self:
            if lead.fleet_model_id and lead.fleet_model_id.parent_model != lead.parent_fleet_model_id:
                lead.fleet_model_id = False
                lead.vehicle_product_id = False

    def _get_interested_vehicle_stock_qty(self):
        """Return available unreserved showroom stock quantity for this lead's Interested Vehicle Variant."""
        self.ensure_one()
        if not self.fleet_model_id and not self.vehicle_product_id:
            return 0.0
        comp = self.company_id or self.env.company
        product = self.vehicle_product_id or (
            self.fleet_model_id.product_id or self.fleet_model_id.product_variant_ids[:1]
            if self.fleet_model_id
            else False
        )
        FleetVehicle = self.env['fleet.vehicle'].sudo()
        StockQuant = self.env['stock.quant'].sudo()
        showroom_state = self.env.ref('automobile_sales.fleet_vehicle_state_showroom_stock', raise_if_not_found=False)

        veh_domain = [
            ('active', '=', True),
            ('vehicle_role', '=', 'showroom_stock'),
            ('sale_order_id', '=', False),
            ('company_id', 'in', [comp.id, False]),
        ]
        if showroom_state:
            veh_domain.append(('state_id', '=', showroom_state.id))
        if self.fleet_model_id and product:
            veh_domain.extend(['|', ('product_id', '=', product.id), ('model_id', '=', self.fleet_model_id.id)])
        elif product:
            veh_domain.append(('product_id', '=', product.id))
        elif self.fleet_model_id:
            veh_domain.append(('model_id', '=', self.fleet_model_id.id))

        candidates = FleetVehicle.search(veh_domain)
        if candidates:
            failed_return_ids = set(
                self.env['automobile.pdi'].sudo().search([
                    ('state', '=', 'failed'),
                    ('failure_disposition', '=', 'vendor_return'),
                    ('fleet_vehicle_id', 'in', candidates.ids),
                ]).mapped('fleet_vehicle_id').ids
            )
            eligible_count = 0.0
            for veh in candidates:
                if veh.id in failed_return_ids:
                    continue
                if veh.lot_id and veh.product_id and veh.product_id.tracking in ('serial', 'lot'):
                    quants = StockQuant.search([
                        ('product_id', '=', veh.product_id.id),
                        ('lot_id', '=', veh.lot_id.id),
                        ('location_id.usage', '=', 'internal'),
                        ('company_id', 'in', [comp.id, False]),
                    ])
                    if sum(max(q.quantity - q.reserved_quantity, 0.0) for q in quants) < 1.0:
                        continue
                eligible_count += 1.0
            return eligible_count

        if product:
            unavailable_lot_ids = set(
                FleetVehicle.search([
                    ('product_id', '=', product.id),
                    ('lot_id', '!=', False),
                    '|',
                    ('sale_order_id', '!=', False),
                    ('vehicle_role', '!=', 'showroom_stock'),
                ]).mapped('lot_id').ids
            )
            failed_return_lot_ids = set(
                self.env['automobile.pdi'].sudo().search([
                    ('state', '=', 'failed'),
                    ('failure_disposition', '=', 'vendor_return'),
                    ('fleet_vehicle_id.product_id', '=', product.id),
                    ('fleet_vehicle_id.lot_id', '!=', False),
                ]).mapped('fleet_vehicle_id.lot_id').ids
            )
            blocked_lot_ids = unavailable_lot_ids | failed_return_lot_ids
            quant_domain = [
                ('product_id', '=', product.id),
                ('location_id.usage', '=', 'internal'),
                ('company_id', 'in', [comp.id, False]),
            ]
            if blocked_lot_ids:
                quant_domain.append(('lot_id', 'not in', list(blocked_lot_ids)))
            quants = StockQuant.search(quant_domain)
            return sum(max(q.quantity - q.reserved_quantity, 0.0) for q in quants)
        return 0.0

    @api.depends('fleet_model_id', 'vehicle_product_id', 'company_id')
    def _compute_vehicle_stock_availability(self):
        """Compute available stock quantity and out-of-stock warning flag for the selected vehicle variant."""
        for lead in self:
            if not lead.fleet_model_id:
                lead.vehicle_stock_qty = 0.0
                lead.is_vehicle_out_of_stock = False
                continue
            qty = lead._get_interested_vehicle_stock_qty()
            lead.vehicle_stock_qty = qty
            lead.is_vehicle_out_of_stock = qty < 1.0

    @api.onchange('fleet_model_id')
    def _onchange_fleet_model_id_variant(self):
        """Update dependent fields and stock warning flag when Interested Vehicle Variant changes."""
        for lead in self:
            if lead.fleet_model_id:
                if lead.fleet_model_id.parent_model:
                    lead.parent_fleet_model_id = lead.fleet_model_id.parent_model
                if lead.fleet_model_id.product_id:
                    lead.vehicle_product_id = lead.fleet_model_id.product_id
                else:
                    variants = lead.fleet_model_id.product_variant_ids
                    if lead.vehicle_product_id not in variants:
                        lead.vehicle_product_id = variants[:1] if len(variants) == 1 else False
                avail_qty = lead._get_interested_vehicle_stock_qty()
                lead.vehicle_stock_qty = avail_qty
                lead.is_vehicle_out_of_stock = avail_qty < 1.0
            else:
                lead.vehicle_product_id = False
                lead.vehicle_stock_qty = 0.0
                lead.is_vehicle_out_of_stock = False

    def _resolve_vehicle_product(self):
        """Internal helper to resolve vehicle product."""
        self.ensure_one()
        if self.vehicle_product_id and self.vehicle_product_id.active:
            if not self.fleet_model_id or self.vehicle_product_id.fleet_model_id == self.fleet_model_id:
                return self.vehicle_product_id
        if self.fleet_model_id:
            return self.fleet_model_id._get_default_vehicle_product()
        return self.env['product.product']

    def _prepare_job_card_vals(self):
        """Prepare dictionary values for job card vals."""
        self.ensure_one()
        parent_model = self.parent_fleet_model_id or (self.fleet_model_id.parent_model if self.fleet_model_id else False)
        vehicle_product = self._resolve_vehicle_product()
        return {
            'lead_id': self.id,
            'company_id': (self.company_id or self.env.company).id,
            'partner_id': self.partner_id.id if self.partner_id else False,
            'email_from': self.email_from,
            'phone': self.phone,
            'user_id': self.user_id.id or self.env.uid,
            'team_id': self.team_id.id if self.team_id else False,
            'tag_ids': [Command.set(self.tag_ids.ids)] if self.tag_ids else [],
            'parent_fleet_model_id': parent_model.id if parent_model else False,
            'fleet_model_id': self.fleet_model_id.id if self.fleet_model_id else False,
            'vehicle_product_id': vehicle_product.id if vehicle_product else False,
            'customer_budget': self.customer_budget,
        }

    def _create_job_card_if_needed(self):
        """Internal helper to create job card if needed."""
        JobCard = self.env['automobile.job.card'].sudo()
        created = self.env['automobile.job.card']
        for lead in self.filtered(lambda l: not l.job_card_id):
            job_card = JobCard.create(lead._prepare_job_card_vals())
            lead.with_context(skip_won_lock=True).sudo().write({'job_card_id': job_card.id})
            lead.message_post(body=_('Job Card %s created from opportunity.', job_card.name))
            job_card.message_post(body=_('Job Card created from CRM Opportunity %s.', lead.name))
            created |= job_card
        return created

    def _update_revenues_from_so(self, order):
        """Internal helper to update revenues from so."""
        return super(CrmLead, self.with_context(skip_won_lock=True))._update_revenues_from_so(order)

    @api.model_create_multi
    def create(self, vals_list):
        """Create records with automobile dealership defaults and validations."""
        Stage = self.env['crm.stage']
        Model = self.env['fleet.vehicle.model']
        Partner = self.env['res.partner']
        for vals in vals_list:
            if vals.get('fleet_model_id'):
                child = Model.browse(vals['fleet_model_id'])
                if not vals.get('parent_fleet_model_id') and child.parent_model:
                    vals['parent_fleet_model_id'] = child.parent_model.id
                if not vals.get('vehicle_product_id'):
                    product = child._get_default_vehicle_product()
                    if product:
                        vals['vehicle_product_id'] = product.id
            if not vals.get('name'):
                partner = Partner.browse(vals['partner_id']) if vals.get('partner_id') else Partner
                parent_m = Model.browse(vals['parent_fleet_model_id']) if vals.get('parent_fleet_model_id') else Model
                child_m = Model.browse(vals['fleet_model_id']) if vals.get('fleet_model_id') else Model
                auto_name = self._build_automobile_lead_name(
                    partner=partner,
                    partner_name=vals.get('partner_name') or '',
                    contact_name=vals.get('contact_name') or '',
                    parent_model=parent_m,
                    child_model=child_m,
                )
                if auto_name:
                    vals['name'] = auto_name
            if vals.get('stage_id') and Stage.browse(vals['stage_id']).is_won:
                vals.setdefault('active', True)
                vals['probability'] = 100
                vals['automated_probability'] = 100
        leads = super(CrmLead, self.with_context(skip_won_lock=True)).create(vals_list)
        won_created = leads.filtered(lambda l: l.stage_id and l.stage_id.is_won)
        if won_created:
            won_created._check_vehicle_required_before_won()
        return leads.with_env(self.env)

    def write(self, vals):
        """Update records while enforcing dealership workflow locks and syncs."""
        if not self.env.su and not self.env.context.get('skip_won_lock'):
            won_leads = self.filtered(lambda l: l.won_status == 'won' or (l.stage_id and l.stage_id.is_won))
            if won_leads:
                if 'stage_id' in vals and any(l.stage_id.id != vals['stage_id'] for l in won_leads):
                    raise UserError(_(
                        'Won opportunities cannot be moved back to another stage.'
                    ))
                checked_fields = set(vals) - _WON_LEAD_ALLOWED_WRITE_FIELDS
                if 'stage_id' in checked_fields and all(l.stage_id.id == vals['stage_id'] for l in won_leads):
                    checked_fields.discard('stage_id')
                if checked_fields:
                    raise UserError(_(
                        'Won inquiries are read-only and cannot be modified. Please manage further updates on the linked Job Card.'
                    ))
        vals = dict(vals)
        if 'date_deadline' in vals and 'deadline_followup_email_sent' not in vals:
            new_deadline = fields.Date.to_date(vals['date_deadline']) if vals['date_deadline'] else False
            if not new_deadline or new_deadline >= fields.Date.context_today(self):
                vals['deadline_followup_email_sent'] = False
        partial_product_leads = self.env['crm.lead']
        partial_product_id = False
        if 'fleet_model_id' in vals:
            if vals['fleet_model_id']:
                child = self.env['fleet.vehicle.model'].browse(vals['fleet_model_id'])
                if 'parent_fleet_model_id' not in vals and child.parent_model:
                    vals['parent_fleet_model_id'] = child.parent_model.id
                if 'vehicle_product_id' not in vals:
                    needs_product = self.filtered(
                        lambda l: not l.vehicle_product_id or l.vehicle_product_id.fleet_model_id.id != child.id
                    )
                    if needs_product:
                        product = child._get_default_vehicle_product()
                        if len(needs_product) == len(self):
                            vals['vehicle_product_id'] = product.id if product else False
                        else:
                            partial_product_leads = needs_product
                            partial_product_id = product.id if product else False
            elif 'vehicle_product_id' not in vals:
                vals['vehicle_product_id'] = False
        res = super().write(vals)
        if partial_product_leads:
            super(CrmLead, partial_product_leads).write({'vehicle_product_id': partial_product_id})
        if vals.get('stage_id') and self.env['crm.stage'].browse(vals['stage_id']).is_won:
            self._check_vehicle_required_before_won()
        return res

    def _get_responsible_salesperson(self):
        """Return the assigned salesperson (or creator) responsible for following up on this lead."""
        self.ensure_one()
        return self.user_id or self.create_uid or self.env['res.users']

    @api.model
    def _cron_notify_overdue_deadline_leads(self):
        """Daily cron: email salesperson to call the customer when Expected Closing Date passed and lead is still neither Won nor Lost."""
        today = fields.Date.context_today(self)
        template = self.env.ref(
            'automobile_sales.mail_template_crm_lead_overdue_deadline_salesperson',
            raise_if_not_found=False,
        )
        overdue_leads = self.sudo().search([
            ('active', '=', True),
            ('won_status', '=', 'pending'),
            ('date_deadline', '!=', False),
            ('date_deadline', '<', today),
            ('deadline_followup_email_sent', '=', False),
        ])
        for lead in overdue_leads:
            salesperson = lead._get_responsible_salesperson()
            if not salesperson:
                continue
            recipient_partner = salesperson.partner_id
            target_email = salesperson.email or (recipient_partner.email if recipient_partner else False)
            if not target_email:
                continue
            company = lead.company_id or self.env.company
            if template:
                company._send_automobile_mail(
                    template,
                    lead.id,
                    recipient_partner=recipient_partner if (recipient_partner and recipient_partner.email) else None,
                    email_to=None if (recipient_partner and recipient_partner.email) else target_email,
                    sender_user=salesperson,
                    force_send=False,
                )
            lead.sudo().with_context(skip_won_lock=True).write({
                'deadline_followup_email_sent': True,
            })
            lead.sudo().message_post(
                body=_(
                    'Expected Closing Date (%s) has passed and this opportunity is still neither Won nor Lost. '
                    'Follow-up email sent to salesperson %s to call the customer.',
                    fields.Date.to_string(lead.date_deadline),
                    salesperson.name,
                )
            )
        return True

    def action_schedule_test_drive(self):
        """Execute workflow action: schedule test drive."""
        self.ensure_one()
        return {
            'name': _('Schedule Test Drive Appointment'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.test.drive',
            'view_mode': 'form',
            'target': 'current',
            'context': {
                'default_lead_id': self.id,
                'default_partner_id': self.partner_id.id,
                'default_company_id': (self.company_id or self.env.company).id,
            },
        }

    def action_view_test_drives(self):
        """Open window action for test drives."""
        self.ensure_one()
        return {
            'name': _('Test Drive Appointments'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.test.drive',
            'view_mode': 'list,form',
            'domain': [('lead_id', '=', self.id)],
            'context': {
                'default_lead_id': self.id,
                'default_partner_id': self.partner_id.id,
            },
        }

    def action_create_job_card(self):
        """Execute workflow action: create job card."""
        self.ensure_one()
        if self.won_status != 'won':
            raise UserError(_('Mark the opportunity as Won before creating a Job Card.'))
        self._create_job_card_if_needed()
        return self.action_view_job_card()

    def action_view_job_card(self):
        """Open window action for job card."""
        self.ensure_one()
        return {
            'name': _('Job Card'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.job.card',
            'res_id': self.job_card_id.id,
            'view_mode': 'form',
        }

    def action_sale_quotations_new(self):
        """Execute workflow action: sale quotations new."""
        raise UserError(_(
            'Quotations cannot be created directly from a Lead. Mark the opportunity as Won, create a Job Card, and create the Quotation from the Job Card.'
        ))
