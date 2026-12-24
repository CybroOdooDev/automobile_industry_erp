# -*- coding: utf-8 -*-

from odoo import api, fields, models


class AutomobileServicePlan(models.Model):
    """Configurable vehicle service plan containing reusable workshop job instruction lines."""

    _name = 'automobile.service.plan'
    _description = 'Automobile Service Plan'
    _order = 'name, id'

    name = fields.Char(
        string='Service Plan',
        required=True,
        translate=True,
        help='Name of the service package (e.g. Normal Service, Premium Service).',
    )
    code = fields.Char(
        string='Code',
        help='Short code identifying this service plan.',
    )
    active = fields.Boolean(
        default=True,
        help='Uncheck to archive this service plan without affecting existing records.',
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        default=lambda self: self.env.company,
        help='Leave empty to share this service plan across all companies.',
    )
    currency_id = fields.Many2one(
        'res.currency',
        compute='_compute_currency_id',
        string='Currency',
    )
    service_product_id = fields.Many2one(
        'product.product',
        string='Service Fee Product',
        domain="[('type', '=', 'service')]",
        help='Service product used to invoice the selected Service Plan fee on the Repair Order.',
    )
    base_fee = fields.Monetary(
        string='Service Plan Fee',
        currency_field='currency_id',
        default=0.0,
        help='Standard package service fee billed when this Service Plan is selected (0.00 for Free Service).',
    )
    description = fields.Text(
        string='Description',
        translate=True,
        help='Overview of what is included in this service plan.',
    )
    estimated_duration = fields.Float(
        string='Estimated Hours',
        compute='_compute_totals',
        help='Total planned hours summed from all service plan instruction lines.',
    )
    plan_price = fields.Monetary(
        string='Estimated Price',
        currency_field='currency_id',
        compute='_compute_totals',
        help='Estimated selling total summed from Service Plan Fee and priced line items.',
    )
    line_ids = fields.One2many(
        'automobile.service.plan.line',
        'plan_id',
        string='Service Instructions & Jobs',
        help='Instruction lines and service jobs performed when this plan is selected.',
    )

    @api.depends('company_id')
    def _compute_currency_id(self):
        default_currency = self.env.company.currency_id
        for plan in self:
            plan.currency_id = plan.company_id.currency_id or default_currency

    @api.depends('base_fee', 'line_ids.planned_hours', 'line_ids.quantity', 'line_ids.unit_price')
    def _compute_totals(self):
        for plan in self:
            plan.estimated_duration = sum(plan.line_ids.mapped('planned_hours'))
            plan.plan_price = (plan.base_fee or 0.0) + sum(l.quantity * l.unit_price for l in plan.line_ids)

    @api.model
    def _ensure_default_plan_fees(self):
        """Populate default fee products and fees on built-in service plans when unset."""
        fee_product = self.env.ref('automobile_service.product_service_fee_default', raise_if_not_found=False)
        defaults = {
            'automobile_service.automobile_service_plan_normal': 1500.0,
            'automobile_service.automobile_service_plan_premium': 3500.0,
        }
        for xmlid, fee in defaults.items():
            plan = self.env.ref(xmlid, raise_if_not_found=False)
            if not plan:
                continue
            vals = {}
            if not plan.service_product_id and fee_product:
                vals['service_product_id'] = fee_product.id
            if not plan.base_fee and not sum(l.quantity * l.unit_price for l in plan.line_ids):
                vals['base_fee'] = fee
            if vals:
                plan.write(vals)


class AutomobileServicePlanLine(models.Model):
    """Individual workshop job / instruction line inside an Automobile Service Plan."""

    _name = 'automobile.service.plan.line'
    _description = 'Automobile Service Plan Instruction Line'
    _order = 'sequence, id'

    plan_id = fields.Many2one(
        'automobile.service.plan',
        string='Service Plan',
        required=True,
        ondelete='cascade',
        index=True,
        help='Parent service plan that includes this job instruction.',
    )
    sequence = fields.Integer(
        default=10,
        help='Execution order of this service job instruction.',
    )
    name = fields.Char(
        string='Service Job / Instruction',
        required=True,
        translate=True,
        help='Name of the service task (e.g. Water Service, Oil Change, Underbody Wash, Check Brake Oil).',
    )
    instructions = fields.Text(
        string='Detailed Instructions',
        translate=True,
        help='Step-by-step guidance shown to the repair employee on the Repair Order.',
    )
    line_type = fields.Selection(
        selection=[
            ('labour', 'Labour / Service'),
            ('part', 'Spare Part'),
        ],
        string='Type',
        default='labour',
        required=True,
        help='Determines whether an optional linked product creates a service line or spare part move on the Repair Order.',
    )
    product_id = fields.Many2one(
        'product.product',
        string='Product / Service',
        help='Optional product or service linked for Repair Order billing and inventory consumption.',
    )
    quantity = fields.Float(
        string='Quantity',
        default=1.0,
        digits='Product Unit',
        help='Default quantity copied to the Service Job Card and Repair Order.',
    )
    unit_price = fields.Float(
        string='Unit Price',
        compute='_compute_unit_price',
        store=True,
        readonly=False,
        digits='Product Price',
        help='Default unit price derived from the linked Product / Service.',
    )
    planned_hours = fields.Float(
        string='Planned Hours',
        help='Estimated workshop hours needed for this instruction.',
    )

    @api.depends('product_id')
    def _compute_unit_price(self):
        for line in self:
            if line.product_id:
                line.unit_price = line.product_id.lst_price
            elif not line.unit_price:
                line.unit_price = 0.0
