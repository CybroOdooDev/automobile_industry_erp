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
        readonly=True,
        copy=False,
        domain="[('type', '=', 'service')]",
        help='Service product automatically created for this Service Plan; its sale price mirrors Estimated Price.',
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
        help='Estimated selling price summed from all service plan line items (Quantity × Unit Price).',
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

    @api.depends('line_ids.planned_hours', 'line_ids.quantity', 'line_ids.unit_price')
    def _compute_totals(self):
        for plan in self:
            plan.estimated_duration = sum(plan.line_ids.mapped('planned_hours'))
            plan.plan_price = sum(l.quantity * l.unit_price for l in plan.line_ids)

    @api.model_create_multi
    def create(self, vals_list):
        plans = super().create(vals_list)
        plans._sync_service_product()
        return plans

    def write(self, vals):
        res = super().write(vals)
        if not self.env.context.get('automobile_service_skip_product_sync'):
            self._sync_service_product()
        return res

    def _sync_service_product(self):
        """Auto-create and synchronize the linked Service Fee Product and its Sale Price with Estimated Price."""
        Product = self.env['product.product'].sudo()
        for plan in self:
            price = plan.plan_price or 0.0
            if not plan.service_product_id:
                product = Product.create({
                    'name': plan.name,
                    'default_code': plan.code or False,
                    'type': 'service',
                    'is_vehicle': False,
                    'sale_ok': True,
                    'purchase_ok': False,
                    'list_price': price,
                    'company_id': plan.company_id.id if plan.company_id else False,
                })
                plan.with_context(automobile_service_skip_product_sync=True).write({
                    'service_product_id': product.id,
                })
            else:
                prod_vals = {}
                if plan.service_product_id.name != plan.name:
                    prod_vals['name'] = plan.name
                if (plan.service_product_id.default_code or False) != (plan.code or False):
                    prod_vals['default_code'] = plan.code or False
                if plan.service_product_id.list_price != price:
                    prod_vals['list_price'] = price
                if prod_vals:
                    plan.service_product_id.sudo().write(prod_vals)

    @api.model
    def _ensure_default_plan_fees(self):
        """Ensure built-in service plans have their linked service product and synced sale price."""
        for xmlid in (
            'automobile_service.automobile_service_plan_normal',
            'automobile_service.automobile_service_plan_premium',
        ):
            plan = self.env.ref(xmlid, raise_if_not_found=False)
            if plan:
                plan._sync_service_product()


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
        string='Service Job',
        required=True,
        translate=True,
        help='Name of the service task (e.g. Water Service, Oil Change, Underbody Wash, Check Brake Oil).',
    )
    instructions = fields.Text(
        string='Description',
        translate=True,
        help='Step-by-step description of the service job.',
    )
    product_id = fields.Many2one(
        'product.product',
        string='Product',
        domain="[('is_vehicle', '=', False)]",
        help='The product used to complete the service job',
    )
    quantity = fields.Float(
        string='Quantity',
        default=1.0,
        digits='Product Unit',
        help='Quantity of the product used to complete the service job.',
    )
    unit_price = fields.Float(
        string='Unit Price',
        compute='_compute_unit_price',
        store=True,
        readonly=False,
        digits='Product Price',
        help='Unit price computed from the selected product (editable).',
    )
    planned_hours = fields.Float(
        string='Hours',
        help='Estimated workshop hours needed for this service job.',
    )

    @api.depends('product_id')
    def _compute_unit_price(self):
        for line in self:
            if line.product_id:
                line.unit_price = line.product_id.lst_price
            elif not line.unit_price:
                line.unit_price = 0.0

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.mapped('plan_id')._sync_service_product()
        return lines

    def write(self, vals):
        res = super().write(vals)
        if any(k in vals for k in ('quantity', 'unit_price', 'product_id', 'plan_id')):
            self.mapped('plan_id')._sync_service_product()
        return res

    def unlink(self):
        plans = self.mapped('plan_id')
        res = super().unlink()
        plans._sync_service_product()
        return res
