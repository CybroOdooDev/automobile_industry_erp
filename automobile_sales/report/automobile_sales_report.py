# -*- coding: utf-8 -*-

from odoo import api, fields, models, tools
from odoo.tools import clean_context


class AutomobileSalesReport(models.Model):
    """SQL view analysis model for Dealership Vehicle Sales Orders (mirroring sale.report)."""

    _name = 'automobile.sales.report'
    _description = 'Automobile Vehicle Sales Analysis Report'
    _auto = False
    _rec_name = 'date'
    _order = 'date desc'

    # Order dimensions
    order_id = fields.Many2one('sale.order', string='Sales Order', readonly=True)
    name = fields.Char(string='Order Reference', readonly=True)
    date = fields.Datetime(string='Order Date', readonly=True)
    company_id = fields.Many2one('res.company', string='Company', readonly=True)
    currency_id = fields.Many2one('res.currency', string='Currency', readonly=True)
    state = fields.Selection(
        selection=[
            ('draft', 'Quotation'),
            ('sent', 'Quotation Sent'),
            ('sale', 'Sales Order'),
            ('cancel', 'Cancelled'),
        ],
        string='Order Status',
        readonly=True,
    )
    automobile_stage = fields.Selection(
        selection=[
            ('draft', 'Quotation'),
            ('pending_approval', 'Pending Manager Approval'),
            ('manager_rejected', 'Manager Rejected'),
            ('manager_approved', 'Manager Approved'),
            ('sent', 'Quotation Sent'),
            ('customer_rejected', 'Customer Rejected'),
            ('customer_accepted', 'Customer Accepted'),
            ('sale', 'Sales Order'),
            ('cancel', 'Cancelled'),
        ],
        string='Quotation Stage',
        readonly=True,
    )
    invoice_status = fields.Selection(
        selection=[
            ('upselling', 'Upselling Opportunity'),
            ('invoiced', 'Fully Invoiced'),
            ('to invoice', 'To Invoice'),
            ('no', 'Nothing to Invoice'),
        ],
        string='Invoice Status',
        readonly=True,
    )
    manager_approval_state = fields.Selection(
        selection=[
            ('not_required', 'Not Required'),
            ('pending', 'Pending Approval'),
            ('approved', 'Approved'),
            ('rejected', 'Rejected'),
        ],
        string='Manager Approval',
        readonly=True,
    )
    customer_approval_state = fields.Selection(
        selection=[
            ('pending', 'Pending'),
            ('accepted', 'Accepted'),
            ('rejected', 'Rejected'),
        ],
        string='Customer Decision',
        readonly=True,
    )
    allotment_state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('allocated', 'Allocated'),
            ('delivered', 'Delivered'),
            ('cancelled', 'Cancelled'),
        ],
        string='Allotment Status',
        readonly=True,
    )
    has_trade_in = fields.Boolean(string='Has Trade-In', readonly=True)

    # Vehicle & Dealership dimensions
    parent_fleet_model_id = fields.Many2one('fleet.vehicle.model', string='Parent Model', readonly=True)
    fleet_model_id = fields.Many2one('fleet.vehicle.model', string='Vehicle Variant / Model', readonly=True)
    fleet_vehicle_id = fields.Many2one('fleet.vehicle', string='Allotted Vehicle', readonly=True)
    vehicle_product_id = fields.Many2one('product.product', string='Vehicle Product', readonly=True)

    # Customer & Salesperson dimensions
    partner_id = fields.Many2one('res.partner', string='Customer', readonly=True)
    commercial_partner_id = fields.Many2one('res.partner', string='Customer Entity', readonly=True)
    country_id = fields.Many2one('res.country', string='Customer Country', readonly=True)
    state_id = fields.Many2one('res.country.state', string='Customer State', readonly=True)
    user_id = fields.Many2one('res.users', string='Salesperson', readonly=True)
    team_id = fields.Many2one('crm.team', string='Sales Team', readonly=True)

    # Line dimensions
    line_name = fields.Char(string='Order Line Description', readonly=True)
    product_id = fields.Many2one('product.product', string='Product', readonly=True)
    product_tmpl_id = fields.Many2one('product.template', string='Product Template', readonly=True)
    categ_id = fields.Many2one('product.category', string='Product Category', readonly=True)
    product_uom_id = fields.Many2one('uom.uom', string='Unit', readonly=True)

    # Measures
    product_uom_qty = fields.Float(string='Qty Ordered', readonly=True)
    qty_delivered = fields.Float(string='Qty Delivered', readonly=True)
    qty_invoiced = fields.Float(string='Qty Invoiced', readonly=True)
    price_unit = fields.Float(string='Unit Price', readonly=True, aggregator='avg')
    discount = fields.Float(string='Discount (%)', readonly=True, aggregator='avg')
    discount_amount = fields.Monetary(string='Discount Amount', currency_field='currency_id', readonly=True)
    price_subtotal = fields.Monetary(string='Untaxed Total', currency_field='currency_id', readonly=True)
    price_total = fields.Monetary(string='Total', currency_field='currency_id', readonly=True)
    insurance_amount = fields.Monetary(string='Insurance Amount', currency_field='currency_id', readonly=True, aggregator='avg')

    def _select(self):
        return """
            SELECT
                sol.id AS id,
                so.id AS order_id,
                so.name AS name,
                so.date_order AS date,
                so.company_id AS company_id,
                comp.currency_id AS currency_id,
                so.state AS state,
                so.automobile_stage AS automobile_stage,
                so.invoice_status AS invoice_status,
                so.manager_approval_state AS manager_approval_state,
                so.customer_approval_state AS customer_approval_state,
                so.allotment_state AS allotment_state,
                COALESCE(so.has_trade_in, FALSE) AS has_trade_in,
                so.parent_fleet_model_id AS parent_fleet_model_id,
                so.fleet_model_id AS fleet_model_id,
                so.fleet_vehicle_id AS fleet_vehicle_id,
                so.vehicle_product_id AS vehicle_product_id,
                so.partner_id AS partner_id,
                rp.commercial_partner_id AS commercial_partner_id,
                rp.country_id AS country_id,
                rp.state_id AS state_id,
                so.user_id AS user_id,
                so.team_id AS team_id,
                sol.name AS line_name,
                sol.product_id AS product_id,
                pp.product_tmpl_id AS product_tmpl_id,
                pt.categ_id AS categ_id,
                sol.product_uom_id AS product_uom_id,
                COALESCE(sol.product_uom_qty, 0.0) AS product_uom_qty,
                COALESCE(sol.qty_delivered, 0.0) AS qty_delivered,
                COALESCE(sol.qty_invoiced, 0.0) AS qty_invoiced,
                COALESCE(sol.price_unit, 0.0) AS price_unit,
                COALESCE(sol.discount, 0.0) AS discount,
                COALESCE(sol.price_unit, 0.0) * COALESCE(sol.product_uom_qty, 0.0) * COALESCE(sol.discount, 0.0) / 100.0 AS discount_amount,
                COALESCE(sol.price_subtotal, 0.0) AS price_subtotal,
                COALESCE(sol.price_total, 0.0) AS price_total,
                COALESCE(so.insurance_amount, 0.0) AS insurance_amount
        """

    def _from(self):
        return """
            FROM sale_order_line sol
            JOIN sale_order so ON so.id = sol.order_id
            JOIN res_company comp ON comp.id = so.company_id
            JOIN res_partner rp ON rp.id = so.partner_id
            LEFT JOIN product_product pp ON pp.id = sol.product_id
            LEFT JOIN product_template pt ON pt.id = pp.product_tmpl_id
        """

    def _where(self):
        return """
            WHERE so.is_automobile_order = TRUE
              AND sol.display_type IS NULL
        """

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute(f"""
            CREATE OR REPLACE VIEW {self._table} AS (
                {self._select()}
                {self._from()}
                {self._where()}
            )
        """)

    @api.readonly
    def action_open_order(self):
        """Open the originating Sales Order from a report row."""
        self.ensure_one()
        line = self.env['sale.order.line'].browse(self.id)
        return line.order_id._get_records_action(context=clean_context(self.env.context))
