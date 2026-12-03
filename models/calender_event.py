from odoo import api, fields, models


class CalendarEvent(models.Model):
    _inherit = 'calendar.event'

    state = fields.Selection(
        selection=[
            ('new', 'New'),
            ('done', 'Done'),
        ],
        string='Status',
        default='new',
        required=True,
        copy=False,
    )

    @api.model_create_multi
    def create(self, vals_list):
        events = super().create(vals_list)

        for event, vals in zip(events, vals_list):
            lead = self._resolve_test_drive_lead(event, vals)
            if lead:
                lead_vals = {'test_drive_appointment_id': event.id}
                if event.start and not lead.test_drive_date:
                    lead_vals['test_drive_date'] = event.start
                lead.write(lead_vals)

        return events

    def _resolve_test_drive_lead(self, event, vals):
        lead_id = (
            vals.get('opportunity_id')
            or (vals.get('res_id') if vals.get('res_model') == 'crm.lead' else False)
            or self.env.context.get('default_opportunity_id')
            or (
                self.env.context.get('default_res_id')
                if self.env.context.get('default_res_model') == 'crm.lead'
                else False
            )
        )
        if not lead_id:
            return self.env['crm.lead']

        lead = self.env['crm.lead'].browse(lead_id).exists()
        return lead if lead and lead._is_in_appointment_stage() else self.env['crm.lead']