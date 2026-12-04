# -*- coding: utf-8 -*-

from odoo import fields, models


class ProjectTask(models.Model):
    _inherit = 'project.task'

    trade_in_id = fields.Many2one('automobile.trade.in', string='Trade-In Evaluation', ondelete='set null', copy=False)
    trade_in_status = fields.Selection(related='trade_in_id.status', string='Trade-In Status')

