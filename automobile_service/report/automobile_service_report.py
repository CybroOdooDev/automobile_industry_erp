# -*- coding: utf-8 -*-

from odoo import api, fields, models, tools
from odoo.tools import clean_context


class AutomobileServiceReport(models.Model):
    """SQL view analysis model for Automobile Service Job Card lines (mirroring sale.report)."""

    _name = 'automobile.service.report'
    _description = 'Automobile Service Analysis Report'
    _auto = False
    _rec_name = 'date'
    _order = 'date desc'

    # Job Card dimensions
    job_card_id = fields.Many2one('automobile.service.job.card', string='Service Job Card', readonly=True)
    name = fields.Char(string='Job Card Reference', readonly=True)
    date = fields.Datetime(string='Received / Created Date', readonly=True)
    promised_delivery_date = fields.Datetime(string='Promised Delivery', readonly=True)
    actual_delivery_date = fields.Datetime(string='Delivered On', readonly=True)
    company_id = fields.Many2one('res.company', string='Company', readonly=True)
    currency_id = fields.Many2one('res.currency', string='Currency', readonly=True)
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('received', 'Received'),
            ('waiting_approval', 'Waiting Approval'),
            ('in_progress', 'In Progress'),
            ('quality_check', 'Quality Check'),
            ('ready', 'Ready'),
            ('delivered', 'Delivered'),
            ('cancelled', 'Cancelled'),
        ],
        string='Status',
        readonly=True,
    )
    request_mode = fields.Selection(
        selection=[
            ('service', 'Service (Service Plan)'),
            ('repair', 'Repair (Complaints)'),
        ],
        string='Request Category',
        readonly=True,
    )
    service_type = fields.Selection(
        selection=[
            ('periodic', 'Periodic Maintenance'),
            ('running_repair', 'Running Repair'),
            ('warranty', 'Warranty Service'),
            ('free_service', 'Free Service'),
            ('body_accident', 'Body & Accident'),
        ],
        string='Service Type',
        readonly=True,
    )
    service_plan_id = fields.Many2one('automobile.service.plan', string='Service Plan', readonly=True)
    is_rework = fields.Boolean(string='Rework Required', readonly=True)

    # Customer & Vehicle dimensions
    partner_id = fields.Many2one('res.partner', string='Customer', readonly=True)
    fleet_vehicle_id = fields.Many2one('fleet.vehicle', string='Vehicle', readonly=True)
    model_id = fields.Many2one('fleet.vehicle.model', string='Vehicle Model', readonly=True)
    brand_id = fields.Many2one('fleet.vehicle.model.brand', string='Vehicle Brand', readonly=True)

    # Staff dimensions
    advisor_id = fields.Many2one('res.users', string='Service Advisor', readonly=True)
    technician_id = fields.Many2one('res.users', string='Lead Technician', readonly=True)
    line_technician_id = fields.Many2one('hr.employee', string='Repair Employee', readonly=True)

    # Line dimensions
    line_name = fields.Char(string='Line Description', readonly=True)
    line_type = fields.Selection(
        selection=[
            ('complaint', 'Customer Complaint'),
            ('labour', 'Labour / Service'),
            ('part', 'Spare Part'),
        ],
        string='Line Type',
        readonly=True,
    )
    work_scope = fields.Selection(
        selection=[
            ('initial', 'Initial Estimate'),
            ('additional', 'Additional Work'),
        ],
        string='Work Scope',
        readonly=True,
    )
    charge_type = fields.Selection(
        selection=[
            ('customer', 'Customer Paid'),
            ('warranty', 'Warranty'),
            ('free_service', 'Free Service'),
            ('internal', 'Internal / Goodwill'),
        ],
        string='Billing Type',
        readonly=True,
    )
    customer_approval_state = fields.Selection(
        selection=[
            ('pending', 'Pending'),
            ('approved', 'Approved'),
            ('rejected', 'Rejected'),
        ],
        string='Customer Decision',
        readonly=True,
    )
    product_id = fields.Many2one('product.product', string='Product / Service', readonly=True)
    categ_id = fields.Many2one('product.category', string='Product Category', readonly=True)

    # Measures
    product_uom_qty = fields.Float(string='Quantity', readonly=True)
    price_unit = fields.Float(string='Unit Price', readonly=True, aggregator='avg')
    price_subtotal = fields.Monetary(string='Estimated Subtotal', currency_field='currency_id', readonly=True)
    approved_amount = fields.Monetary(string='Approved Amount', currency_field='currency_id', readonly=True)
    discount_amount = fields.Monetary(string='Discount Amount', currency_field='currency_id', readonly=True)
    planned_hours = fields.Float(string='Planned Hours', readonly=True)
    actual_hours = fields.Float(string='Actual Hours', readonly=True)
    turnaround_hours = fields.Float(string='Turnaround Hours', readonly=True, aggregator='avg')

    def _select(self):
        return """
            SELECT
                l.id AS id,
                jc.id AS job_card_id,
                jc.name AS name,
                COALESCE(jc.received_date, jc.create_date) AS date,
                jc.promised_delivery_date AS promised_delivery_date,
                jc.actual_delivery_date AS actual_delivery_date,
                jc.company_id AS company_id,
                comp.currency_id AS currency_id,
                jc.state AS state,
                jc.request_mode AS request_mode,
                jc.service_type AS service_type,
                jc.service_plan_id AS service_plan_id,
                jc.is_rework AS is_rework,
                jc.partner_id AS partner_id,
                jc.fleet_vehicle_id AS fleet_vehicle_id,
                fv.model_id AS model_id,
                fvm.brand_id AS brand_id,
                jc.advisor_id AS advisor_id,
                jc.technician_id AS technician_id,
                l.technician_id AS line_technician_id,
                l.name AS line_name,
                l.line_type AS line_type,
                l.work_scope AS work_scope,
                l.charge_type AS charge_type,
                l.customer_approval_state AS customer_approval_state,
                l.product_id AS product_id,
                pt.categ_id AS categ_id,
                l.product_uom_qty AS product_uom_qty,
                l.price_unit AS price_unit,
                COALESCE(l.price_subtotal, 0.0) AS price_subtotal,
                CASE
                    WHEN l.customer_approval_state = 'approved' THEN COALESCE(l.price_subtotal, 0.0)
                    ELSE 0.0
                END AS approved_amount,
                CASE
                    WHEN l.line_type != 'complaint' AND l.charge_type = 'customer'
                    THEN COALESCE(l.product_uom_qty, 0.0) * COALESCE(l.price_unit, 0.0) * COALESCE(l.discount, 0.0) / 100.0
                    ELSE 0.0
                END AS discount_amount,
                COALESCE(l.planned_hours, 0.0) AS planned_hours,
                COALESCE(l.actual_hours, 0.0) AS actual_hours,
                CASE
                    WHEN jc.actual_delivery_date IS NOT NULL AND jc.received_date IS NOT NULL
                    THEN EXTRACT(EPOCH FROM (jc.actual_delivery_date - jc.received_date)) / 3600.0
                    ELSE 0.0
                END AS turnaround_hours
        """

    def _from(self):
        return """
            FROM automobile_service_line l
            JOIN automobile_service_job_card jc ON jc.id = l.job_card_id
            JOIN res_company comp ON comp.id = jc.company_id
            LEFT JOIN fleet_vehicle fv ON fv.id = jc.fleet_vehicle_id
            LEFT JOIN fleet_vehicle_model fvm ON fvm.id = fv.model_id
            LEFT JOIN product_product pp ON pp.id = l.product_id
            LEFT JOIN product_template pt ON pt.id = pp.product_tmpl_id
        """

    def _where(self):
        return """
            WHERE l.line_type IN ('labour', 'part')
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
    def action_open_job_card(self):
        """Open the originating Service Job Card from a report row."""
        self.ensure_one()
        line = self.env['automobile.service.line'].browse(self.id)
        return line.job_card_id._get_records_action(context=clean_context(self.env.context))
