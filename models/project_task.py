# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


class ProjectTask(models.Model):
    _inherit = 'project.task'

    trade_in_id = fields.Many2one('automobile.trade.in', string='Trade-In Evaluation', ondelete='set null', copy=False)
    trade_in_sale_order_id = fields.Many2one('sale.order', related='trade_in_id.sale_order_id', string='Sales Order')
    trade_in_status = fields.Selection(related='trade_in_id.status', string='Trade-In Status')
    trade_in_assessed_value = fields.Monetary(
        related='trade_in_id.assessed_value',
        currency_field='trade_in_currency_id',
        readonly=False,
    )
    trade_in_currency_id = fields.Many2one(related='trade_in_id.currency_id')
    trade_in_attachment_ids = fields.Many2many(
        related='trade_in_id.attachment_ids',
        readonly=False,
        string='Trade-In Inspection Files',
    )

    def action_submit_trade_in_inspection(self):
        for task in self:
            if task.trade_in_id:
                task.trade_in_id.action_submit_inspection()
        return True
