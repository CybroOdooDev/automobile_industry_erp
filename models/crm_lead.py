# Part of Odoo. See LICENSE file for full copyright and licensing details.

from datetime import timedelta

from odoo import Command, api, fields, models, _
from odoo.exceptions import UserError


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    vehicle_template_id = fields.Many2one(
        'product.template',
        string='Interested Vehicle Model',
        domain="[('is_vehicle', '=', True)]",
        tracking=True,
    )
    vehicle_variant_id = fields.Many2one(
        'product.product',
        string='Selected Vehicle Variant',
        domain="[('product_tmpl_id', '=?', vehicle_template_id), ('is_vehicle', '=', True)]",
        tracking=True,
    )
    showroom_warehouse_id = fields.Many2one(
        'stock.warehouse',
        string='Preferred Showroom Warehouse',
        check_company=True,
    )
    test_drive_completed = fields.Boolean(string='Test Drive Completed', tracking=True)
    test_drive_date = fields.Datetime(string='Test Drive Date', tracking=True)
    test_drive_appointment_id = fields.Many2one(
        'calendar.event',
        string='Test Drive Appointment',
        copy=False,
    )

    has_trade_in = fields.Boolean(string='Has Trade-In Vehicle', tracking=True)
    trade_in_vehicle_info = fields.Char(string='Trade-In Vehicle (Make/Model/Year)')
    trade_in_expected_value = fields.Monetary(string='Expected Trade-In Value', currency_field='company_currency')
    trade_in_id = fields.Many2one('automobile.trade.in', string='Trade-In Record', copy=False)

    has_customization = fields.Boolean(string='Needs Vehicle Customization / Accessories', tracking=True)
    customization_notes = fields.Text(string='Customization Requirements')
    customization_product_ids = fields.Many2many(
        'product.product',
        'crm_lead_customization_product_rel',
        'lead_id',
        'product_id',
        string='Requested Accessories & Fittings',
        domain="[('is_vehicle_accessory', '=', True)]",
    )

    stagnation_notified = fields.Boolean(string='Stagnation Follow-up Scheduled', copy=False)
    followup_escalated = fields.Boolean(string='Urgent Follow-up Escalated', copy=False)

    @api.onchange('vehicle_template_id')
    def _onchange_vehicle_template_id(self):
        if self.vehicle_template_id and self.vehicle_variant_id.product_tmpl_id != self.vehicle_template_id:
            variants = self.vehicle_template_id.product_variant_ids
            self.vehicle_variant_id = variants[:1] if len(variants) == 1 else False

    def write(self, vals):
        if 'stage_id' in vals:
            vals.setdefault('stagnation_notified', False)
            vals.setdefault('followup_escalated', False)
        return super().write(vals)

    def _prepare_opportunity_quotation_context(self):
        ctx = super()._prepare_opportunity_quotation_context()
        if self.vehicle_variant_id:
            ctx['default_vehicle_product_id'] = self.vehicle_variant_id.id
        if self.showroom_warehouse_id:
            ctx['default_warehouse_id'] = self.showroom_warehouse_id.id
        if self.has_trade_in:
            ctx.update({
                'default_has_trade_in': True,
                'default_trade_in_id': self.trade_in_id.id if self.trade_in_id else False,
                'default_trade_in_vehicle_info': self.trade_in_vehicle_info,
            })
        if self.has_customization:
            ctx.update({
                'default_has_customization': True,
                'default_customization_notes': self.customization_notes,
                'default_customization_product_ids': [Command.set(self.customization_product_ids.ids)],
            })
        return ctx

    def _has_open_test_drive_appointment(self):
        self.ensure_one()
        domain = [('state', '=', 'new')]
        if self.partner_id:
            domain += [
                '|',
                ('id', '=', self.test_drive_appointment_id.id),
                '&',
                ('opportunity_id.partner_id', '=', self.partner_id.id),
                ('opportunity_id.test_drive_appointment_id.state', '=', 'new'),
            ]
        else:
            if not self.test_drive_appointment_id:
                return False
            domain.append(('id', '=', self.test_drive_appointment_id.id))

        return bool(self.env['calendar.event'].search_count(domain))

    def action_schedule_test_drive(self):
        self.ensure_one()
        if self._has_open_test_drive_appointment():
            raise UserError(_(
                'This customer already has an appointment in "New" status. '
                'Mark it as "Done" before creating a new appointment.'
            ))
        return {
            'name': _('Schedule Test Drive'),
            'type': 'ir.actions.act_window',
            'res_model': 'calendar.event',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_name': _('Test Drive: %s (%s)', self.vehicle_variant_id.display_name or self.name,
                                  self.partner_id.display_name or self.contact_name or ''),
                'default_opportunity_id': self.id,
                'default_res_id': self.id,
                'default_res_model': 'crm.lead',
                'default_partner_ids': [Command.set(self.partner_id.ids)] if self.partner_id else [],
                'default_user_id': self.user_id.id or self.env.uid,
            },
        }

    def action_create_trade_in_evaluation(self):
        self.ensure_one()
        if not self.trade_in_id:
            trade_in = self.env['automobile.trade.in'].create({
                'lead_id': self.id,
                'partner_id': self.partner_id.id,
                'company_id': (self.company_id or self.env.company).id,
                'vehicle_make_model': self.trade_in_vehicle_info or self.name,
                'expected_value': self.trade_in_expected_value,
            })
            trade_in.action_create_inspector_todo()
            self.write({'has_trade_in': True, 'trade_in_id': trade_in.id})
        return {
            'name': _('Trade-In Evaluation'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.trade.in',
            'res_id': self.trade_in_id.id,
            'view_mode': 'form',
        }

    def _get_crm_team_member_assignee(self):
        """Return responsible salesperson or fallback CRM team member for urgent follow-up."""
        self.ensure_one()
        if self.user_id and not self.user_id.share:
            return self.user_id
        if self.team_id:
            members = self.team_id.member_ids.filtered(lambda u: not u.share)
            if members:
                return members[:1]
            if self.team_id.user_id:
                return self.team_id.user_id
        return self.env.user

    def action_schedule_urgent_customer_followup(self):
        """Create an urgent customer follow-up activity assigned to the CRM team member."""
        todo_type = self.env.ref('mail.mail_activity_data_call', raise_if_not_found=False) or self.env.ref(
            'mail.mail_activity_data_todo')
        today = fields.Date.context_today(self)
        for lead in self:
            assignee = lead._get_crm_team_member_assignee()
            customer_label = lead.partner_id.display_name or lead.contact_name or lead.name
            phone = lead.phone or lead.partner_id.phone or '-'
            email = lead.email_from or lead.partner_id.email or '-'
            lead.activity_schedule(
                activity_type_id=todo_type.id,
                date_deadline=today,
                summary=_('[URGENT] Customer Follow-Up: %s', customer_label),
                note=_(
                    '<p><strong>Urgent Follow-Up Required</strong> (previous follow-up was skipped or overdue).</p>'
                    '<p>Customer: %s<br/>Phone: %s<br/>Email: %s<br/>Vehicle: %s</p>',
                    customer_label,
                    phone,
                    email,
                    lead.vehicle_variant_id.display_name or lead.vehicle_template_id.display_name or '-',
                ),
                user_id=assignee.id,
            )
            lead.followup_escalated = True
        return True

    @api.model
    def _cron_process_test_drive_stagnation(self):
        """Auto-schedule follow-up for stagnant test-drive leads; escalate skipped/overdue ones to urgent activity."""
        test_drive_stage = self.env.ref('automobile_sales.crm_stage_test_drive', raise_if_not_found=False)
        if not test_drive_stage:
            return
        todo_type = self.env.ref('mail.mail_activity_data_todo', raise_if_not_found=False)
        call_type = self.env.ref('mail.mail_activity_data_call', raise_if_not_found=False) or todo_type
        now = fields.Datetime.now()
        today = fields.Date.context_today(self)

        stagnant_leads = self.search([
            ('stage_id', '=', test_drive_stage.id),
            ('active', '=', True),
            ('won_status', '=', 'pending'),
        ])
        for lead in stagnant_leads:
            company = lead.company_id or self.env.company
            days = company.lead_followup_days or 3
            cutoff = now - timedelta(days=days)
            last_update = lead.date_last_stage_update or lead.create_date
            if not last_update or last_update > cutoff:
                continue

            open_activities = lead.activity_ids.filtered(lambda a: a.active)
            overdue_activities = open_activities.filtered(lambda a: a.date_deadline and a.date_deadline < today)

            # Case A: Follow-up was already scheduled earlier and is now skipped (deleted) or overdue -> Urgent Activity
            if lead.stagnation_notified and (not open_activities or overdue_activities) and not lead.followup_escalated:
                lead.action_schedule_urgent_customer_followup()
            # Case B: Lead stuck past N days with no activity yet -> Auto-create standard follow-up
            elif not lead.stagnation_notified and not open_activities:
                assignee = lead._get_crm_team_member_assignee()
                lead.activity_schedule(
                    activity_type_id=call_type.id,
                    date_deadline=today + timedelta(days=1),
                    summary=_('Follow up after Product Presentation / Test Drive'),
                    note=_('Lead has remained in %s for more than %s days. Please contact the customer.',
                           test_drive_stage.name, days),
                    user_id=assignee.id,
                )
                lead.stagnation_notified = True
