# -*- coding: utf-8 -*-

from odoo import api, fields, models, _


class AutomobileJobCardReportWizard(models.TransientModel):
    """Wizard for generating Job Card PDF and Excel reports via SQL."""

    _name = 'automobile.job.card.report.wizard'
    _inherit = ['automobile.report.wizard.mixin', 'automobile.vehicle.report.filter.mixin']
    _description = 'Job Card Report Wizard'

    _target_model_name = 'automobile.job.card'
    _report_title = 'Job Card Report'
    _report_xmlid = 'automobile_sales.action_report_automobile_job_card'
    _report_file_prefix = 'job_card_report'

    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        domain=lambda self: self._get_existing_record_domain('automobile_job_card', 'partner_id'),
    )
    user_id = fields.Many2one(
        'res.users',
        string='Salesperson',
        domain=lambda self: self._get_group_user_domain(
            'automobile_sales.group_automobile_salesperson',
            table_sql='automobile_job_card',
            col_sql='user_id',
        ),
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('negotiation', 'Negotiation & Customisation'),
            ('quoted', 'Quotation Created'),
            ('done', 'Done'),
            ('cancelled', 'Cancelled'),
        ],
        string='Status',
    )

    @api.model
    def _get_vehicle_filter_source(self):
        return (
            "automobile_job_card jc "
            "LEFT JOIN fleet_vehicle_model fvm ON fvm.id = jc.fleet_model_id "
            "LEFT JOIN product_product pp ON pp.id = jc.vehicle_product_id "
            "LEFT JOIN fleet_vehicle_model fvm_p ON fvm_p.id = pp.fleet_model_id",
            ('jc.parent_fleet_model_id', 'fvm.parent_model', 'jc.fleet_model_id', 'fvm_p.parent_model'),
            ('jc.fleet_model_id', 'pp.fleet_model_id'),
            None,
            'jc.company_id',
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
                jc.id,
                jc.name AS ref_name,
                jc.create_date,
                p.name AS customer_name,
                up.name AS salesperson_name,
                fvmb.name AS brand_name,
                fvm.name AS model_name,
                pt.name AS tmpl_name,
                pv.attr_vals AS attr_vals,
                COALESCE(jcl.custom_total, 0.0) AS customisation_total,
                COALESCE(jc.discount_requested_pct, 0.0) AS discount_requested_pct,
                COALESCE(
                    NULLIF(COALESCE(pt.list_price, 0.0) + COALESCE(pv.price_extra, 0.0), 0.0),
                    fvm.base_list_price,
                    0.0
                ) AS vehicle_price,
                COALESCE(jc.has_trade_in, FALSE) AS has_trade_in,
                COALESCE(ti_agg.accepted_trade_in_total, 0.0) AS trade_in_credit,
                jc.state,
                jc.currency_id AS src_currency_id,
                jc.company_id
        """
        from_sql = f"""
            FROM automobile_job_card jc
            LEFT JOIN res_partner p ON p.id = jc.partner_id
            LEFT JOIN res_users u ON u.id = jc.user_id
            LEFT JOIN res_partner up ON up.id = u.partner_id
            LEFT JOIN fleet_vehicle_model fvm ON fvm.id = jc.fleet_model_id
            LEFT JOIN fleet_vehicle_model_brand fvmb ON fvmb.id = fvm.brand_id
            LEFT JOIN product_product pp ON pp.id = jc.vehicle_product_id
            LEFT JOIN product_template pt ON pt.id = pp.product_tmpl_id
            {self._variant_join_sql('pp')}
            LEFT JOIN (
                SELECT job_card_id, COALESCE(SUM(price_subtotal), 0.0) AS custom_total
                FROM automobile_job_card_line
                GROUP BY job_card_id
            ) jcl ON jcl.job_card_id = jc.id
            LEFT JOIN (
                SELECT
                    jc_ti.job_card_id,
                    COALESCE(SUM(t.assessed_value), 0.0) AS accepted_trade_in_total
                FROM (
                    SELECT rel.job_card_id, rel.trade_in_id
                    FROM automobile_job_card_trade_in_rel rel
                    UNION
                    SELECT id AS job_card_id, trade_in_id
                    FROM automobile_job_card
                    WHERE trade_in_id IS NOT NULL
                ) jc_ti
                JOIN automobile_trade_in t ON t.id = jc_ti.trade_in_id
                WHERE t.state IN ('customer_accepted', 'applied')
                GROUP BY jc_ti.job_card_id
            ) ti_agg ON ti_agg.job_card_id = jc.id
        """
        params = [lang]
        where_clauses = []
        filters = []
        self._add_sql_date_filter(where_clauses, params, filters, 'jc.create_date', is_datetime=True)
        if self.partner_id:
            where_clauses.append('jc.partner_id = %s')
            params.append(self.partner_id.id)
            filters.append([_('Customer'), self.partner_id.display_name])
        if self.user_id:
            where_clauses.append('jc.user_id = %s')
            params.append(self.user_id.id)
            filters.append([_('Salesperson / Employee'), self.user_id.name])
        if self.state:
            where_clauses.append('jc.state = %s')
            params.append(self.state)
            filters.append([_('Status'), self._selection_label('automobile.job.card', 'state', self.state)])
        self._add_sql_vehicle_filter(
            where_clauses,
            params,
            filters,
            model_cols=('jc.parent_fleet_model_id', 'fvm.parent_model', 'jc.fleet_model_id'),
            variant_cols=('jc.fleet_model_id', 'pp.fleet_model_id'),
        )
        self._add_sql_company_filter(where_clauses, params, filters, 'jc.company_id')
        return select_sql, from_sql, where_clauses, params, 'jc.create_date DESC, jc.id DESC', filters

    def _get_columns(self):
        """Return columns."""
        return [
            {'label': _('Job Card Ref'), 'type': 'text', 'align': 'left'},
            {'label': _('Date'), 'type': 'date', 'align': 'center'},
            {'label': _('Customer'), 'type': 'text', 'align': 'left'},
            {'label': _('Salesperson / Employee'), 'type': 'text', 'align': 'left'},
            {'label': _('Vehicle Model'), 'type': 'text', 'align': 'left'},
            {'label': _('Variant'), 'type': 'text', 'align': 'left'},
            {'label': _('Customisation Total'), 'type': 'monetary', 'align': 'right'},
            {'label': _('Discount (%)'), 'type': 'float', 'align': 'right'},
            {'label': _('Estimated Net Total'), 'type': 'monetary', 'align': 'right'},
            {'label': _('Status'), 'type': 'text', 'align': 'center'},
        ]

    def _build_rows_from_sql(self, sql_rows, currency):
        """Internal helper to build rows from sql."""
        raw_rows = []
        display_rows = []
        tot_custom = 0.0
        tot_net = 0.0
        for row in sql_rows:
            src_curr_id = row.get('src_currency_id') or currency.id
            comp_id = row.get('company_id')
            veh_price = row.get('vehicle_price') or 0.0
            raw_custom = row.get('customisation_total') or 0.0
            disc_pct = row.get('discount_requested_pct') or 0.0
            discounted = (veh_price + raw_custom) * (1.0 - disc_pct / 100.0)
            trade_in_credit = row.get('trade_in_credit') or 0.0
            raw_net = max(discounted - trade_in_credit, 0.0)

            custom = self._convert_amount(raw_custom, src_curr_id, currency, comp_id)
            net = self._convert_amount(raw_net, src_curr_id, currency, comp_id)
            tot_custom += custom
            tot_net += net

            ref_name = row.get('ref_name') or '-'
            date_str = self._format_dt_local(row.get('create_date'), with_time=False)
            customer = row.get('customer_name') or '-'
            user_name = row.get('salesperson_name') or '-'
            model_name = self._format_model_label(row.get('brand_name'), row.get('model_name'))
            variant_name = self._format_variant_label(row.get('tmpl_name'), row.get('attr_vals'))
            state_lbl = self._selection_label('automobile.job.card', 'state', row.get('state'))

            raw_rows.append([
                ref_name,
                date_str,
                customer,
                user_name,
                model_name,
                variant_name,
                custom,
                disc_pct,
                net,
                state_lbl,
            ])
            display_rows.append([
                ref_name,
                date_str or '-',
                customer,
                user_name,
                model_name,
                variant_name,
                self._format_monetary(custom, currency),
                f'{disc_pct:.2f}%',
                self._format_monetary(net, currency),
                state_lbl,
            ])
        totals = {
            '6': {'raw': tot_custom, 'display': self._format_monetary(tot_custom, currency)},
            '8': {'raw': tot_net, 'display': self._format_monetary(tot_net, currency)},
        }
        return raw_rows, display_rows, totals, []
