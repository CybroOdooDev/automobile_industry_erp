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
                lead.write({
                    'test_drive_completed': True,
                    'test_drive_date': lead.test_drive_date or now,
                })
                if lead.test_drive_appointment_id:
                    lead.test_drive_appointment_id.state = 'done'

        return messages