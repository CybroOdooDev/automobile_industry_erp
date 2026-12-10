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
})


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    fleet_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Interested Vehicle Model',
        tracking=True,
    )
    vehicle_product_id = fields.Many2one(
        'product.product',
        string='Selected Variant',
        domain="[('is_vehicle', '=', True),('fleet_model_id','=', fleet_model_id)]",
        tracking=True,
    )
    customer_budget = fields.Monetary(
        string='Customer Budget',
        currency_field='company_currency',
        tracking=True,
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
    )
    job_card_state = fields.Selection(
        related='job_card_id.state',
        string='Job Card Status',
    )

    def _compute_test_drive_count(self):
        for lead in self:
            lead.test_drive_count = len(lead.test_drive_ids)

    @api.onchange('fleet_model_id')
    def _onchange_fleet_model_id_variant(self):
        for lead in self:
            if lead.fleet_model_id:
                tmpl = lead.fleet_model_id.product_tmpl_id
                if tmpl and lead.vehicle_product_id.product_tmpl_id != tmpl:
                    variants = tmpl.product_variant_ids
                    lead.vehicle_product_id = variants[:1] if len(variants) == 1 else False
            else:
                lead.vehicle_product_id = False

    def _prepare_job_card_vals(self):
        self.ensure_one()
        return {
            'lead_id': self.id,
            'company_id': (self.company_id or self.env.company).id,
            'partner_id': self.partner_id.id if self.partner_id else False,
            'contact_name': self.contact_name,
            'email_from': self.email_from,
            'phone': self.phone,
            'user_id': self.user_id.id or self.env.uid,
            'team_id': self.team_id.id if self.team_id else False,
            'tag_ids': [Command.set(self.tag_ids.ids)] if self.tag_ids else [],
            'campaign_id': self.campaign_id.id if self.campaign_id else False,
            'medium_id': self.medium_id.id if self.medium_id else False,
            'source_id': self.source_id.id if self.source_id else False,
            'expected_revenue': self.expected_revenue,
            'lead_description': self.description,
            'fleet_model_id': self.fleet_model_id.id if self.fleet_model_id else False,
            'vehicle_product_id': self.vehicle_product_id.id if self.vehicle_product_id else False,
            'customer_budget': self.customer_budget,
        }

    def _create_job_card_if_needed(self):
        JobCard = self.env['automobile.job.card'].sudo()
        created = self.env['automobile.job.card']
        for lead in self.filtered(lambda l: not l.job_card_id):
            job_card = JobCard.create(lead._prepare_job_card_vals())
            lead.with_context(skip_won_lock=True).sudo().write({'job_card_id': job_card.id})
            lead.message_post(body=_('Job Card %s created automatically when opportunity was marked Won.', job_card.name))
            job_card.message_post(body=_('Job Card created from CRM Opportunity %s.', lead.name))
            created |= job_card
        return created

    def _update_revenues_from_so(self, order):
        return super(CrmLead, self.with_context(skip_won_lock=True))._update_revenues_from_so(order)

    @api.model_create_multi
    def create(self, vals_list):
        leads = super().create(vals_list)
        won_leads = leads.filtered(lambda l: l.type == 'opportunity' and l.stage_id.is_won and not l.job_card_id)
        if won_leads:
            won_leads._create_job_card_if_needed()
        return leads

    def write(self, vals):
        if not self.env.su and not self.env.context.get('skip_won_lock'):
            if set(vals) - _WON_LEAD_ALLOWED_WRITE_FIELDS:
                won_leads = self.filtered(lambda l: l.won_status == 'won')
                if won_leads:
                    raise UserError(_(
                        'Won inquiries are read-only and cannot be modified. Please manage further updates on the linked Job Card.'
                    ))
        previously_not_won = self.filtered(lambda l: not l.stage_id.is_won) if ('stage_id' in vals or 'probability' in vals) else self.env['crm.lead']
        res = super().write(vals)
        if previously_not_won:
            newly_won = previously_not_won.filtered(lambda l: l.type == 'opportunity' and l.stage_id.is_won and not l.job_card_id)
            if newly_won:
                newly_won._create_job_card_if_needed()
        return res

    def action_schedule_test_drive(self):
        self.ensure_one()
        if self.won_status == 'won':
            raise UserError(_('Won inquiries are read-only and cannot schedule new test drives.'))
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
        self.ensure_one()
        if self.won_status != 'won':
            raise UserError(_('Mark the opportunity as Won before creating a Job Card.'))
        self._create_job_card_if_needed()
        return self.action_view_job_card()

    def action_view_job_card(self):
        self.ensure_one()
        return {
            'name': _('Job Card'),
            'type': 'ir.actions.act_window',
            'res_model': 'automobile.job.card',
            'res_id': self.job_card_id.id,
            'view_mode': 'form',
        }

    def action_sale_quotations_new(self):
        raise UserError(_(
            'Quotations cannot be created directly from a Lead. Mark the opportunity as Won to generate a Job Card and create the Quotation from the Job Card.'
        ))
