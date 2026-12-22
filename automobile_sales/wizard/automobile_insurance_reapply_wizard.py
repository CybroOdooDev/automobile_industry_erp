# -*- coding: utf-8 -*-

from odoo import Command, api, fields, models, _
from odoo.exceptions import UserError, ValidationError

from ..models.automobile_insurance import INSURANCE_DURATION_SELECTION


class AutomobileInsuranceReapplyWizard(models.TransientModel):
    """Re-Request Insurance with Same or New Insurer model."""

    _name = 'automobile.insurance.reapply.wizard'
    _description = 'Re-Request Insurance with Same or New Insurer'

    policy_id = fields.Many2one(
        'automobile.insurance.policy',
        string='Rejected Policy Request',
        required=True,
        readonly=True,
        ondelete='cascade',
        help='Rejected Policy Request linked to this record.',
    )
    sale_order_id = fields.Many2one(
        'sale.order',
        related='policy_id.sale_order_id',
        readonly=True,
        help='Sale order referenced from policy_id.sale_order_id.',
    )
    company_id = fields.Many2one(
        'res.company',
        related='policy_id.company_id',
        readonly=True,
        help='Company referenced from policy_id.company_id.',
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='policy_id.currency_id',
        readonly=True,
        help='Currency referenced from policy_id.currency_id.',
    )
    vehicle_type_model_id = fields.Many2one(
        'fleet.vehicle.type',
        related='policy_id.vehicle_type_model_id',
        readonly=True,
        help='Vehicle type model referenced from policy_id.vehicle_type_model_id.',
    )
    previous_insurance_company_id = fields.Many2one(
        'res.partner',
        related='policy_id.insurance_company_id',
        string='Previous Insurance Company',
        readonly=True,
        help='Previous Insurance Company referenced from policy_id.insurance_company_id.',
    )
    previous_rejection_reason = fields.Text(
        related='policy_id.rejection_reason',
        string='Rejection Reason',
        readonly=True,
        help='Rejection Reason referenced from policy_id.rejection_reason.',
    )
    reapply_mode = fields.Selection(
        selection=[
            ('same_company', 'Same Insurance Company (With Changes / Revised Plan)'),
            ('new_company', 'New Insurance Company / Plan'),
        ],
        string='Re-Request Option',
        required=True,
        default='same_company',
        help='Current selection for re-request option.',
    )
    insurance_company_id = fields.Many2one(
        'res.partner',
        string='Insurance Company',
        domain="[('is_insurance_company', '=', True)]",
        help='Insurance company for the re-requested policy.',
    )
    agent_id = fields.Many2one(
        'res.partner',
        string='Insurance Agent',
        domain="[('parent_id', '=?', insurance_company_id)]",
        help='Insurance agent for the re-requested policy.',
    )
    customer_insurance_years = fields.Selection(
        selection=INSURANCE_DURATION_SELECTION,
        string='Insurance Duration (Years)',
        required=True,
        default='1',
        help='Current selection for insurance duration (years).',
    )
    available_insurance_line_ids = fields.Many2many(
        'automobile.vehicle.insurance.line',
        compute='_compute_available_insurance_line_ids',
        help='Related available insurance line associated with this record.',
    )
    insurance_line_id = fields.Many2one(
        'automobile.vehicle.insurance.line',
        string='New Insurance Plan',
        required=True,
        domain="[('id', 'in', available_insurance_line_ids)]",
        help='New Insurance Plan linked to this record.',
    )
    ex_showroom_price = fields.Monetary(
        related='policy_id.ex_showroom_price',
        currency_field='currency_id',
        readonly=True,
        help='Ex showroom price referenced from policy_id.ex_showroom_price.',
    )
    rate_pct = fields.Float(
        related='insurance_line_id.rate_pct',
        string='Insurance Rate (%)',
        readonly=True,
        help='Insurance Rate (%) referenced from insurance_line_id.rate_pct.',
    )
    calculated_amount = fields.Monetary(
        string='Calculated Insurance Amount',
        currency_field='currency_id',
        compute='_compute_calculated_amount',
        help='Calculated Insurance Amount value recorded for this record.',
    )
    can_update_so_line = fields.Boolean(
        compute='_compute_can_update_so_line',
        help='Indicates whether can update so line is enabled or active.',
    )
    update_so_line = fields.Boolean(
        string='Update Sales Order Insurance Line',
        default=True,
        help='If enabled and the Sales Order has no active invoices, update the SO Insurance line price and policy name.',
    )
    changes_taken = fields.Text(
        string='Customer Call Notes & Changes Taken',
        required=True,
        help='Record customer discussion, updated KYC/vehicle details, or reason for selecting the new plan.',
    )

    @api.model
    def default_get(self, fields_list):
        """Populate default field values from context and related records."""
        vals = super().default_get(fields_list)
        policy_id = vals.get('policy_id') or self.env.context.get('default_policy_id')
        if policy_id:
            policy = self.env['automobile.insurance.policy'].browse(policy_id)
            if policy.exists():
                vals.setdefault('customer_insurance_years', policy.duration_years or '1')
                if (vals.get('reapply_mode') or 'same_company') == 'same_company':
                    if policy.insurance_company_id and not vals.get('insurance_company_id'):
                        vals['insurance_company_id'] = policy.insurance_company_id.id
                    if policy.agent_id and not vals.get('agent_id'):
                        vals['agent_id'] = policy.agent_id.id
        return vals

    @api.depends(
        'policy_id.company_id',
        'vehicle_type_model_id',
        'customer_insurance_years',
        'reapply_mode',
        'previous_insurance_company_id',
        'insurance_company_id',
    )
    def _compute_available_insurance_line_ids(self):
        """Compute available insurance line."""
        Line = self.env['automobile.vehicle.insurance.line']
        for wiz in self:
            comp_id = wiz.company_id._origin.id
            vtype_id = wiz.vehicle_type_model_id._origin.id
            prev_co_id = wiz.previous_insurance_company_id._origin.id
            sel_co_id = wiz.insurance_company_id._origin.id
            domain = [
                ('company_id', 'in', [comp_id, False]),
                ('insurance_id.active', '=', True),
            ]
            if vtype_id:
                domain.append(('vehicle_type_id', '=', vtype_id))
            if wiz.reapply_mode == 'same_company' and prev_co_id:
                domain.append(('insurance_company_id', '=', prev_co_id))
            elif wiz.reapply_mode == 'new_company':
                if sel_co_id and sel_co_id != prev_co_id:
                    domain.append(('insurance_company_id', '=', sel_co_id))
                elif prev_co_id:
                    domain.append(('insurance_company_id', '!=', prev_co_id))
            target_years = int(wiz.customer_insurance_years or 1)
            lines = Line.search(domain).filtered(lambda l: int(l.min_years or 1) <= target_years)
            wiz.available_insurance_line_ids = lines

    @api.depends('ex_showroom_price', 'insurance_line_id.rate_pct', 'customer_insurance_years', 'currency_id')
    def _compute_calculated_amount(self):
        """Compute calculated amount."""
        for wiz in self:
            if not wiz.insurance_line_id or not wiz.ex_showroom_price:
                wiz.calculated_amount = 0.0
                continue
            years = int(wiz.customer_insurance_years or 1)
            raw = wiz.ex_showroom_price * ((wiz.insurance_line_id.rate_pct or 0.0) / 100.0) * years
            wiz.calculated_amount = wiz.currency_id.round(raw) if wiz.currency_id else raw

    @api.depends('sale_order_id.order_line.qty_invoiced', 'sale_order_id.order_line.automobile_line_type')
    def _compute_can_update_so_line(self):
        """Compute can update so line."""
        for wiz in self:
            ins_lines = wiz.sale_order_id.order_line.filtered(
                lambda l: not l.display_type and l.automobile_line_type == 'insurance'
            )
            wiz.can_update_so_line = not any(l.qty_invoiced > 0 for l in ins_lines)

    @api.onchange('reapply_mode', 'customer_insurance_years')
    def _onchange_reapply_filters(self):
        """Update dependent fields when reapply filters changes."""
        for wiz in self:
            if wiz.reapply_mode == 'same_company':
                wiz.insurance_company_id = wiz.previous_insurance_company_id
                wiz.agent_id = wiz.policy_id.agent_id
            elif (
                wiz.reapply_mode == 'new_company'
                and wiz.insurance_company_id
                and wiz.insurance_company_id._origin == wiz.previous_insurance_company_id._origin
            ):
                wiz.insurance_company_id = False
                wiz.agent_id = False
            if wiz.insurance_line_id and wiz.insurance_line_id._origin not in wiz.available_insurance_line_ids._origin:
                wiz.insurance_line_id = False

    @api.onchange('insurance_company_id')
    def _onchange_insurance_company_id(self):
        """Reset agent and insurance plan when insurance company changes."""
        for wiz in self:
            if wiz.agent_id and wiz.insurance_company_id and wiz.agent_id.parent_id._origin != wiz.insurance_company_id._origin:
                wiz.agent_id = False
            if (
                wiz.insurance_line_id
                and wiz.insurance_company_id
                and wiz.insurance_line_id.insurance_company_id._origin != wiz.insurance_company_id._origin
            ):
                wiz.insurance_line_id = False

    @api.onchange('insurance_line_id')
    def _onchange_insurance_line_id(self):
        """Sync Insurance Company and Agent from the chosen Insurance Plan."""
        for wiz in self:
            if not wiz.insurance_line_id:
                continue
            wiz.insurance_company_id = wiz.insurance_line_id.insurance_company_id
            if wiz.insurance_line_id.agent_id:
                wiz.agent_id = wiz.insurance_line_id.agent_id
            elif wiz.agent_id and wiz.agent_id.parent_id._origin != wiz.insurance_line_id.insurance_company_id._origin:
                wiz.agent_id = False

    def action_confirm_reapply(self):
        """Execute workflow action: confirm reapply."""
        self.ensure_one()
        old_policy = self.policy_id
        if old_policy.state not in ('draft', 'requested', 'accepted', 'rejected'):
            raise UserError(_('Replacement request can only be submitted before the insurance policy is Issued or Cancelled.'))
        if old_policy.reapplied_policy_ids:
            raise UserError(_(
                'A follow-up insurance request (%s) has already been created for %s.',
                ', '.join(old_policy.reapplied_policy_ids.mapped('name')),
                old_policy.name,
            ))
        if self.insurance_line_id not in self.available_insurance_line_ids:
            raise ValidationError(_('The selected Insurance Plan does not match the chosen option, vehicle type, or duration.'))

        clean_notes = (self.changes_taken or '').strip()
        if not clean_notes:
            raise ValidationError(_('Please enter the customer call notes / changes taken before re-requesting.'))

        old_policy.sudo().activity_feedback(['mail.mail_activity_data_call'])
        old_updates = {'changes_taken': clean_notes}
        if old_policy.state != 'rejected':
            old_updates['state'] = 'cancelled'
        old_policy.sudo().write(old_updates)

        amount = self.calculated_amount if self.calculated_amount > 0 else old_policy.customer_amount
        ins_company = self.insurance_company_id or self.insurance_line_id.insurance_company_id
        agent = (
            self.agent_id
            or self.insurance_line_id.agent_id
            or (old_policy.agent_id if ins_company and old_policy.insurance_company_id == ins_company else False)
        )
        new_policy = self.env['automobile.insurance.policy'].sudo().create({
            'company_id': old_policy.company_id.id,
            'sale_order_id': old_policy.sale_order_id.id if old_policy.sale_order_id else False,
            'partner_id': old_policy.partner_id.id,
            'user_id': old_policy.user_id.id or self.env.uid,
            'fleet_vehicle_id': old_policy.fleet_vehicle_id.id if old_policy.fleet_vehicle_id else False,
            'ex_showroom_price': old_policy.ex_showroom_price,
            'insurance_company_id': ins_company.id if ins_company else False,
            'agent_id': agent.id if agent else False,
            'insurance_line_id': self.insurance_line_id.id,
            'duration_years': self.customer_insurance_years,
            'customer_amount': amount,
            'attempt_number': (old_policy.attempt_number or 1) + 1,
            'previous_policy_id': old_policy.id,
            'changes_taken': clean_notes,
        })

        if old_policy.sale_order_id:
            order = old_policy.sale_order_id.sudo()
            order.write({'insurance_policy_id': new_policy.id})
            order.message_post(
                body=_(
                    'Salesperson re-requested insurance (%s, Attempt #%s) with %s (%s). '
                    'Sales Order insurance line will be updated automatically once the new policy is Issued. Changes noted: %s',
                    new_policy.name,
                    new_policy.attempt_number,
                    new_policy.insurance_company_id.display_name or '-',
                    new_policy.insurance_line_id.name,
                    clean_notes,
                )
            )
        new_policy.action_send_to_agent()

        return {
            'name': _('Vehicle Insurance Policy'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.insurance.policy',
            'res_id': new_policy.id,
            'view_mode': 'form',
        }
