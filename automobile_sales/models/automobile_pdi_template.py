# -*- coding: utf-8 -*-
from odoo import  fields, models

class AutomobilePdiTemplate(models.Model):
    """Standard PDI Checklist Item Template model."""

    _name = 'automobile.pdi.template'
    _description = 'Standard PDI Checklist Item Template'
    _order = 'sequence, id'

    sequence = fields.Integer(default=10, help='Sequence value recorded for this record.')
    name = fields.Char(string='Check Item', required=True, help='Check Item for this record.')
    active = fields.Boolean(default=True, help='Indicates whether active is enabled or active.')