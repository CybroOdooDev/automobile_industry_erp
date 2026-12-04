from odoo import fields, models


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    def _action_done(self, feedback=False, attachment_ids=None):
        lead_activities = self.filtered(lambda act: act.res_model == 'crm.lead' and act.res_id)

        messages = super()._action_done(feedback=feedback, attachment_ids=attachment_ids)
        if lead_activities:
            leads = self.env['crm.lead'].browse(lead_activities.mapped('res_id')).exists()
            now = fields.Datetime.now()
            for lead in leads:
                open_events = lead.calendar_event_ids.filtered(lambda event: event.state == 'new')
                if open_events:
                    open_events.write({'state': 'done'})

        return messages
