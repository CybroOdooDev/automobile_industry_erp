# -*- coding: utf-8 -*-

from odoo import api, fields, models, _


class AutomobileSaleOrderReportWizard(models.TransientModel):
    """Wizard for generating Sales Order PDF and Excel reports via SQL."""

    _name = 'automobile.sale.order.report.wizard'
    _inherit = ['automobile.report.wizard.mixin', 'automobile.vehicle.report.filter.mixin']
    _description = 'Sales Order Report Wizard'

    _target_model_name = 'sale.order'
    _report_title = 'Automobile Sales Order Report'
    _report_xmlid = 'automobile_sales.action_report_automobile_sale_order'
    _report_file_prefix = 'sale_order_report'

    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        domain=lambda self: self._get_existing_record_domain('sale_order', 'partner_id'),
    )
    user_id = fields.Many2one(
        'res.users',
        string='Salesperson',
        domain=lambda self: self._get_group_user_domain(
            'automobile_sales.group_automobile_salesperson',
            table_sql='sale_order',
            col_sql='user_id',
        ),
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Quotation'),
            ('sent', 'Quotation Sent'),
            ('sale', 'Sales Order'),
            ('cancel', 'Cancelled'),
        ],
        string='Status',
    )

    @api.model
    def _get_vehicle_filter_source(self):
        return (
            "sale_order so "
            "LEFT JOIN fleet_vehicle_model fvm ON fvm.id = so.fleet_model_id "
            "LEFT JOIN product_product pp ON pp.id = so.vehicle_product_id "
            "LEFT JOIN fleet_vehicle_model fvm_p ON fvm_p.id = pp.fleet_model_id",
            ('so.parent_fleet_model_id', 'fvm.parent_model', 'so.fleet_model_id', 'fvm_p.parent_model'),
            ('so.fleet_model_id', 'pp.fleet_model_id'),
            None,
            'so.company_id',
            False,
        )

    def _get_specific_filename_parts(self):
        """Return specific filename parts."""
        parts = []
        if self.partner_id:
            parts.append(self.partner_id.name)
        if self.user_id:
            parts.append(self.user_id.name)
        if self.state:
            parts.append(self.state)
        return parts

    def _get_sql_parts(self):
        """Return sql parts."""
        lang = self._sql_lang()
        select_sql = """
            SELECT
                so.id,
                so.name AS ref_name,
                so.date_order,
                p.name AS customer_name,
                up.name AS salesperson_name,
                fvmb.name AS brand_name,
                fvm.name AS model_name,
                pt.name AS tmpl_name,
                pv.attr_vals AS attr_vals,
                so.automobile_stage,
                so.state,
                COALESCE(so.amount_untaxed, 0.0) AS amount_untaxed,
                COALESCE(so.amount_tax, 0.0) AS amount_tax,
                COALESCE(so.amount_total, 0.0) AS amount_total,
                so.currency_id AS src_currency_id,
                so.company_id
        """
        from_sql = f"""
            FROM sale_order so
            LEFT JOIN res_partner p ON p.id = so.partner_id
            LEFT JOIN res_users u ON u.id = so.user_id
            LEFT JOIN res_partner up ON up.id = u.partner_id
            LEFT JOIN fleet_vehicle_model fvm ON fvm.id = so.fleet_model_id
            LEFT JOIN fleet_vehicle_model_brand fvmb ON fvmb.id = fvm.brand_id
            LEFT JOIN product_product pp ON pp.id = so.vehicle_product_id
            LEFT JOIN product_template pt ON pt.id = pp.product_tmpl_id
            {self._variant_join_sql('pp')}
        """
        params = [lang]
        where_clauses = []
        filters = []
        self._add_sql_date_filter(where_clauses, params, filters, 'so.date_order', is_datetime=True, label='Order Date')
        if self.partner_id:
            where_clauses.append('so.partner_id = %s')
            params.append(self.partner_id.id)
            filters.append([_('Customer'), self.partner_id.display_name])
        if self.user_id:
            where_clauses.append('so.user_id = %s')
            params.append(self.user_id.id)
            filters.append([_('Salesperson'), self.user_id.name])
        if self.state:
            where_clauses.append('so.state = %s')
            params.append(self.state)
            filters.append([_('Status'), self._selection_label('sale.order', 'state', self.state)])
        self._add_sql_vehicle_filter(
            where_clauses,
            params,
            filters,
            model_cols=('so.parent_fleet_model_id', 'fvm.parent_model', 'so.fleet_model_id'),
            variant_cols=('so.fleet_model_id', 'pp.fleet_model_id'),
        )
        self._add_sql_company_filter(where_clauses, params, filters, 'so.company_id')
        return select_sql, from_sql, where_clauses, params, 'so.date_order DESC, so.id DESC', filters

    def _get_columns(self):
        """Return columns."""
        return [
            {'label': _('Order Ref'), 'type': 'text', 'align': 'left'},
            {'label': _('Order Date'), 'type': 'date', 'align': 'center'},
            {'label': _('Customer'), 'type': 'text', 'align': 'left'},
            {'label': _('Salesperson'), 'type': 'text', 'align': 'left'},
            {'label': _('Vehicle Model'), 'type': 'text', 'align': 'left'},
            {'label': _('Vehicle Variant'), 'type': 'text', 'align': 'left'},
            {'label': _('Dealership Stage'), 'type': 'text', 'align': 'center'},
            {'label': _('Status'), 'type': 'text', 'align': 'center'},
            {'label': _('Untaxed'), 'type': 'monetary', 'align': 'right'},
            {'label': _('Taxes'), 'type': 'monetary', 'align': 'right'},
            {'label': _('Total'), 'type': 'monetary', 'align': 'right'},
        ]

    def _build_rows_from_sql(self, sql_rows, currency):
        """Internal helper to build rows from sql."""
        raw_rows = []
        display_rows = []
        tot_untaxed = 0.0
        tot_tax = 0.0
        tot_total = 0.0
        for row in sql_rows:
            src_curr_id = row.get('src_currency_id') or currency.id
            comp_id = row.get('company_id')
            untaxed = self._convert_amount(row.get('amount_untaxed'), src_curr_id, currency, comp_id)
            tax = self._convert_amount(row.get('amount_tax'), src_curr_id, currency, comp_id)
            total = self._convert_amount(row.get('amount_total'), src_curr_id, currency, comp_id)
            tot_untaxed += untaxed
            tot_tax += tax
            tot_total += total

            ref_name = row.get('ref_name') or '-'
            date_str = self._format_dt_local(row.get('date_order'), with_time=False)
            customer = row.get('customer_name') or '-'
            salesperson = row.get('salesperson_name') or '-'
            model_name = self._format_model_label(row.get('brand_name'), row.get('model_name'))
            variant_name = self._format_variant_label(row.get('tmpl_name'), row.get('attr_vals'))
            stage_lbl = self._selection_label('sale.order', 'automobile_stage', row.get('automobile_stage'))
            state_lbl = self._selection_label('sale.order', 'state', row.get('state'))

            raw_rows.append([
                ref_name,
                date_str,
                customer,
                salesperson,
                model_name,
                variant_name,
                stage_lbl,
                state_lbl,
                untaxed,
                tax,
                total,
            ])
            display_rows.append([
                ref_name,
                date_str or '-',
                customer,
                salesperson,
                model_name,
                variant_name,
                stage_lbl,
                state_lbl,
                self._format_monetary(untaxed, currency),
                self._format_monetary(tax, currency),
                self._format_monetary(total, currency),
            ])
        totals = {
            '8': {'raw': tot_untaxed, 'display': self._format_monetary(tot_untaxed, currency)},
            '9': {'raw': tot_tax, 'display': self._format_monetary(tot_tax, currency)},
            '10': {'raw': tot_total, 'display': self._format_monetary(tot_total, currency)},
        }
        return raw_rows, display_rows, totals, []
