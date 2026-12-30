# -*- coding: utf-8 -*-

from odoo import fields, models, _


class AutomobileTradeInReportWizard(models.TransientModel):
    """Wizard for generating Trade-In Evaluation PDF and Excel reports via SQL."""

    _name = 'automobile.trade.in.report.wizard'
    _inherit = ['automobile.report.wizard.mixin']
    _description = 'Trade-In Report Wizard'

    _target_model_name = 'automobile.trade.in'
    _report_title = 'Trade-In Evaluation Report'
    _report_xmlid = 'automobile_sales.action_report_automobile_trade_in'
    _report_file_prefix = 'trade_in_report'

    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        domain=lambda self: self._get_existing_record_domain('automobile_trade_in', 'partner_id'),
    )
    brand_id = fields.Many2one(
        'fleet.vehicle.model.brand',
        string='Manufacturer',
        domain=lambda self: self._get_existing_record_domain('automobile_trade_in', 'brand_id'),
    )
    trade_in_brand = fields.Char(string='Manufacturer Name')
    trade_in_model = fields.Char(string='Trade-In Model')
    trade_employee_id = fields.Many2one(
        'res.users',
        string='Appraiser (Trade Employee)',
        domain=lambda self: self._get_group_user_domain(
            'automobile_sales.group_trade_employee',
            table_sql='automobile_trade_in',
            col_sql='trade_employee_id',
        ),
    )
    inspector_id = fields.Many2one(
        'res.users',
        string='Trade-In Inspector',
        domain=lambda self: self._get_group_user_domain(
            'automobile_sales.group_trade_in_inspector',
            table_sql='automobile_trade_in',
            col_sql='inspector_id',
        ),
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('pending_inspection', 'Pending Employee Inspection'),
            ('submitted', 'Submitted for Inspector Review'),
            ('passed', 'Passed by Inspector (Awaiting Customer)'),
            ('rejected', 'Rejected by Inspector'),
            ('customer_accepted', 'Accepted by Customer'),
            ('customer_rejected', 'Rejected by Customer'),
            ('applied', 'Applied to Quotation'),
            ('cancelled', 'Cancelled'),
        ],
        string='Status',
    )

    def _get_specific_filename_parts(self):
        """Return specific filename parts."""
        parts = []
        if self.partner_id:
            parts.append(self.partner_id.name)
        if self.brand_id:
            parts.append(self.brand_id.name)
        elif self.trade_in_brand:
            parts.append(self.trade_in_brand)
        if self.trade_in_model:
            parts.append(self.trade_in_model)
        if self.trade_employee_id:
            parts.append(self.trade_employee_id.name)
        if self.inspector_id:
            parts.append(self.inspector_id.name)
        if self.state:
            parts.append(self.state)
        return parts

    def _get_sql_parts(self):
        """Return sql parts."""
        select_sql = """
            SELECT
                ti.id,
                ti.name AS ref_name,
                COALESCE(ti.inspection_datetime, ti.create_date) AS insp_dt,
                p.name AS customer_name,
                ti.trade_in_brand,
                ti.trade_in_model,
                ti.vehicle_year,
                ti.registration_number,
                COALESCE(ti.odometer_km, 0.0) AS odometer_km,
                emp_p.name AS employee_name,
                insp_p.name AS inspector_name,
                COALESCE(ti.expected_value, 0.0) AS expected_value,
                COALESCE(ti.assessed_value, 0.0) AS assessed_value,
                ti.state,
                ti.currency_id AS src_currency_id,
                ti.company_id
        """
        from_sql = """
            FROM automobile_trade_in ti
            LEFT JOIN res_partner p ON p.id = ti.partner_id
            LEFT JOIN res_users emp ON emp.id = ti.trade_employee_id
            LEFT JOIN res_partner emp_p ON emp_p.id = emp.partner_id
            LEFT JOIN res_users insp ON insp.id = ti.inspector_id
            LEFT JOIN res_partner insp_p ON insp_p.id = insp.partner_id
        """
        params = []
        where_clauses = []
        filters = []
        self._add_sql_date_filter(
            where_clauses,
            params,
            filters,
            'COALESCE(ti.inspection_datetime, ti.create_date)',
            is_datetime=True,
            label='Inspection Date',
        )
        if self.partner_id:
            where_clauses.append('ti.partner_id = %s')
            params.append(self.partner_id.id)
            filters.append([_('Customer'), self.partner_id.display_name])
        if self.brand_id:
            where_clauses.append('(ti.brand_id = %s OR ti.trade_in_brand ILIKE %s)')
            params.extend([self.brand_id.id, f'%{self.brand_id.name}%'])
            filters.append([_('Manufacturer'), self.brand_id.name])
        elif self.trade_in_brand:
            brand = self.trade_in_brand.strip()
            where_clauses.append('ti.trade_in_brand ILIKE %s')
            params.append(f'%{brand}%')
            filters.append([_('Manufacturer'), brand])
        if self.trade_in_model:
            model = self.trade_in_model.strip()
            where_clauses.append('ti.trade_in_model ILIKE %s')
            params.append(f'%{model}%')
            filters.append([_('Model'), model])
        if self.trade_employee_id:
            where_clauses.append('ti.trade_employee_id = %s')
            params.append(self.trade_employee_id.id)
            filters.append([_('Trade Employee'), self.trade_employee_id.name])
        if self.inspector_id:
            where_clauses.append('ti.inspector_id = %s')
            params.append(self.inspector_id.id)
            filters.append([_('Inspector'), self.inspector_id.name])
        if self.state:
            where_clauses.append('ti.state = %s')
            params.append(self.state)
            filters.append([_('Status'), self._selection_label('automobile.trade.in', 'state', self.state)])
        self._add_sql_company_filter(where_clauses, params, filters, 'ti.company_id')
        return select_sql, from_sql, where_clauses, params, 'COALESCE(ti.inspection_datetime, ti.create_date) DESC, ti.id DESC', filters

    def _get_columns(self):
        """Return columns."""
        return [
            {'label': _('Reference'), 'type': 'text', 'align': 'left'},
            {'label': _('Inspection Date'), 'type': 'date', 'align': 'center'},
            {'label': _('Customer'), 'type': 'text', 'align': 'left'},
            {'label': _('Trade-In Vehicle'), 'type': 'text', 'align': 'left'},
            {'label': _('Reg. No.'), 'type': 'text', 'align': 'center'},
            {'label': _('Odometer (km)'), 'type': 'float', 'align': 'right'},
            {'label': _('Trade Employee'), 'type': 'text', 'align': 'left'},
            {'label': _('Inspector'), 'type': 'text', 'align': 'left'},
            {'label': _('Expected Value'), 'type': 'monetary', 'align': 'right'},
            {'label': _('Assessed Value'), 'type': 'monetary', 'align': 'right'},
            {'label': _('Status'), 'type': 'text', 'align': 'center'},
        ]

    @staticmethod
    def _format_trade_vehicle(brand, model, year):
        """Internal helper to format trade vehicle."""
        name = ' '.join(part for part in (brand, model) if part)
        if year and name:
            return f'{name} ({year})'
        return name or year or '-'

    def _build_rows_from_sql(self, sql_rows, currency):
        """Internal helper to build rows from sql."""
        raw_rows = []
        display_rows = []
        tot_expected = 0.0
        tot_assessed = 0.0
        for row in sql_rows:
            src_curr_id = row.get('src_currency_id') or currency.id
            comp_id = row.get('company_id')
            expected = self._convert_amount(row.get('expected_value'), src_curr_id, currency, comp_id)
            assessed = self._convert_amount(row.get('assessed_value'), src_curr_id, currency, comp_id)
            tot_expected += expected
            tot_assessed += assessed

            ref_name = row.get('ref_name') or '-'
            date_str = self._format_dt_local(row.get('insp_dt'), with_time=False)
            customer = row.get('customer_name') or '-'
            vehicle = self._format_trade_vehicle(
                row.get('trade_in_brand'),
                row.get('trade_in_model'),
                row.get('vehicle_year'),
            )
            reg_no = row.get('registration_number') or '-'
            odo = row.get('odometer_km') or 0.0
            emp_name = row.get('employee_name') or '-'
            insp_name = row.get('inspector_name') or '-'
            state_lbl = self._selection_label('automobile.trade.in', 'state', row.get('state'))

            raw_rows.append([
                ref_name,
                date_str,
                customer,
                vehicle,
                reg_no,
                odo,
                emp_name,
                insp_name,
                expected,
                assessed,
                state_lbl,
            ])
            display_rows.append([
                ref_name,
                date_str or '-',
                customer,
                vehicle,
                reg_no,
                f'{odo:,.1f}',
                emp_name,
                insp_name,
                self._format_monetary(expected, currency),
                self._format_monetary(assessed, currency),
                state_lbl,
            ])
        totals = {
            '8': {'raw': tot_expected, 'display': self._format_monetary(tot_expected, currency)},
            '9': {'raw': tot_assessed, 'display': self._format_monetary(tot_assessed, currency)},
        }
        return raw_rows, display_rows, totals, []
