# -*- coding: utf-8 -*-

from odoo import api, fields, models, _


class AutomobileEnquiryReportWizard(models.TransientModel):
    """Wizard for generating Customer Enquiry PDF and Excel reports via SQL."""

    _name = 'automobile.enquiry.report.wizard'
    _inherit = ['automobile.report.wizard.mixin', 'automobile.vehicle.report.filter.mixin']
    _description = 'Customer Enquiry Report Wizard'

    _target_model_name = 'crm.lead'
    _report_title = 'Customer Enquiry Report'
    _report_xmlid = 'automobile_sales.action_report_automobile_enquiry'
    _report_file_prefix = 'customer_enquiry_report'

    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        domain=lambda self: self._get_existing_record_domain(
            'crm_lead', 'partner_id', extra_where='active IS TRUE', allow_false_company=True,
        ),
    )
    user_id = fields.Many2one(
        'res.users',
        string='Salesperson',
        domain=lambda self: self._get_group_user_domain(
            'automobile_sales.group_automobile_salesperson',
            table_sql='crm_lead',
            col_sql='user_id',
            extra_where='active IS TRUE',
            allow_false_company=True,
        ),
    )
    stage_id = fields.Many2one(
        'crm.stage',
        string='Stage',
        domain=lambda self: self._get_existing_record_domain(
            'crm_lead', 'stage_id', extra_where='active IS TRUE', allow_false_company=True,
        ),
    )

    @api.model
    def _get_vehicle_filter_source(self):
        return (
            "crm_lead l "
            "LEFT JOIN fleet_vehicle_model fvm ON fvm.id = l.fleet_model_id "
            "LEFT JOIN product_product pp ON pp.id = l.vehicle_product_id "
            "LEFT JOIN fleet_vehicle_model fvm_p ON fvm_p.id = pp.fleet_model_id",
            ('l.parent_fleet_model_id', 'fvm.parent_model', 'l.fleet_model_id', 'fvm_p.parent_model'),
            ('l.fleet_model_id', 'pp.fleet_model_id'),
            'l.active IS TRUE',
            'l.company_id',
            True,
        )

    def _get_specific_filename_parts(self):
        """Return specific filename parts."""
        parts = []
        if self.partner_id:
            parts.append(self.partner_id.name)
        if self.user_id:
            parts.append(self.user_id.name)
        if self.stage_id:
            parts.append(self.stage_id.name)
        return parts

    def _get_sql_parts(self):
        """Return sql parts."""
        lang = self._sql_lang()
        select_sql = """
            SELECT
                l.id,
                l.name AS enquiry_name,
                l.create_date,
                COALESCE(p.name, l.contact_name, l.partner_name) AS customer_name,
                up.name AS salesperson_name,
                fvmb.name AS brand_name,
                fvm.name AS model_name,
                pt.name AS tmpl_name,
                pv.attr_vals AS attr_vals,
                st.name AS stage_name,
                COALESCE(l.vehicle_price, 0.0) AS vehicle_price,
                COALESCE(l.customer_budget, 0.0) AS customer_budget,
                COALESCE(l.expected_revenue, 0.0) AS expected_revenue,
                comp.currency_id AS src_currency_id,
                l.company_id
        """
        from_sql = f"""
            FROM crm_lead l
            LEFT JOIN res_partner p ON p.id = l.partner_id
            LEFT JOIN res_users u ON u.id = l.user_id
            LEFT JOIN res_partner up ON up.id = u.partner_id
            LEFT JOIN crm_stage st ON st.id = l.stage_id
            LEFT JOIN fleet_vehicle_model fvm ON fvm.id = l.fleet_model_id
            LEFT JOIN fleet_vehicle_model_brand fvmb ON fvmb.id = fvm.brand_id
            LEFT JOIN product_product pp ON pp.id = l.vehicle_product_id
            LEFT JOIN product_template pt ON pt.id = pp.product_tmpl_id
            {self._variant_join_sql('pp')}
            LEFT JOIN res_company comp ON comp.id = l.company_id
        """
        params = [lang]
        where_clauses = ['l.active IS TRUE']
        filters = []
        self._add_sql_date_filter(where_clauses, params, filters, 'l.create_date', is_datetime=True)
        if self.partner_id:
            where_clauses.append('l.partner_id = %s')
            params.append(self.partner_id.id)
            filters.append([_('Customer'), self.partner_id.display_name])
        if self.user_id:
            where_clauses.append('l.user_id = %s')
            params.append(self.user_id.id)
            filters.append([_('Salesperson'), self.user_id.name])
        if self.stage_id:
            where_clauses.append('l.stage_id = %s')
            params.append(self.stage_id.id)
            filters.append([_('Stage'), self.stage_id.name])
        self._add_sql_vehicle_filter(
            where_clauses,
            params,
            filters,
            model_cols=('l.parent_fleet_model_id', 'fvm.parent_model', 'l.fleet_model_id'),
            variant_cols=('l.fleet_model_id', 'pp.fleet_model_id'),
        )
        self._add_sql_company_filter(where_clauses, params, filters, 'l.company_id', allow_false=True)
        return select_sql, from_sql, where_clauses, params, 'l.create_date DESC, l.id DESC', filters

    def _get_columns(self):
        """Return columns."""
        return [
            {'label': _('Enquiry'), 'type': 'text', 'align': 'left'},
            {'label': _('Date'), 'type': 'date', 'align': 'center'},
            {'label': _('Customer'), 'type': 'text', 'align': 'left'},
            {'label': _('Salesperson'), 'type': 'text', 'align': 'left'},
            {'label': _('Vehicle Model'), 'type': 'text', 'align': 'left'},
            {'label': _('Variant'), 'type': 'text', 'align': 'left'},
            {'label': _('Stage'), 'type': 'text', 'align': 'center'},
            {'label': _('Variant Price'), 'type': 'monetary', 'align': 'right'},
            {'label': _('Customer Budget'), 'type': 'monetary', 'align': 'right'},
            {'label': _('Expected Revenue'), 'type': 'monetary', 'align': 'right'},
        ]

    def _build_rows_from_sql(self, sql_rows, currency):
        """Internal helper to build rows from sql."""
        raw_rows = []
        display_rows = []
        tot_price = 0.0
        tot_budget = 0.0
        tot_expected = 0.0
        for row in sql_rows:
            src_curr_id = row.get('src_currency_id') or currency.id
            comp_id = row.get('company_id')
            price = self._convert_amount(row.get('vehicle_price'), src_curr_id, currency, comp_id)
            budget = self._convert_amount(row.get('customer_budget'), src_curr_id, currency, comp_id)
            expected = self._convert_amount(row.get('expected_revenue'), src_curr_id, currency, comp_id)
            tot_price += price
            tot_budget += budget
            tot_expected += expected

            date_str = self._format_dt_local(row.get('create_date'), with_time=False)
            customer = row.get('customer_name') or '-'
            salesperson = row.get('salesperson_name') or '-'
            model_name = self._format_model_label(row.get('brand_name'), row.get('model_name'))
            variant_name = self._format_variant_label(row.get('tmpl_name'), row.get('attr_vals'))
            stage_name = self._extract_text(row.get('stage_name'))
            enquiry_name = row.get('enquiry_name') or '-'

            raw_rows.append([
                enquiry_name,
                date_str,
                customer,
                salesperson,
                model_name,
                variant_name,
                stage_name,
                price,
                budget,
                expected,
            ])
            display_rows.append([
                enquiry_name,
                date_str or '-',
                customer,
                salesperson,
                model_name,
                variant_name,
                stage_name,
                self._format_monetary(price, currency),
                self._format_monetary(budget, currency),
                self._format_monetary(expected, currency),
            ])
        totals = {
            '7': {'raw': tot_price, 'display': self._format_monetary(tot_price, currency)},
            '8': {'raw': tot_budget, 'display': self._format_monetary(tot_budget, currency)},
            '9': {'raw': tot_expected, 'display': self._format_monetary(tot_expected, currency)},
        }
        return raw_rows, display_rows, totals, []
