# -*- coding: utf-8 -*-

from odoo import api, fields, models, _


class AutomobilePdiReportWizard(models.TransientModel):
    """Wizard for generating Pre-Delivery Inspection (PDI) PDF and Excel reports via SQL."""

    _name = 'automobile.pdi.report.wizard'
    _inherit = ['automobile.report.wizard.mixin', 'automobile.vehicle.report.filter.mixin']
    _description = 'PDI Report Wizard'

    _target_model_name = 'automobile.pdi'
    _report_title = 'Pre-Delivery Inspection (PDI) Report'
    _report_xmlid = 'automobile_sales.action_report_automobile_pdi'
    _report_file_prefix = 'pdi_report'

    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        domain=lambda self: self._get_existing_record_domain('automobile_pdi', 'partner_id'),
    )
    quality_user_id = fields.Many2one(
        'res.users',
        string='Assigned Inspection Employee',
        domain=lambda self: self._get_group_user_domain(
            'automobile_sales.group_quality_team',
            table_sql='automobile_pdi',
            col_sql='quality_user_id',
        ),
    )
    inspector_id = fields.Many2one(
        'res.users',
        string='Quality Inspector',
        domain=lambda self: self._get_group_user_domain(
            'automobile_sales.group_quality_inspector',
            table_sql='automobile_pdi',
            col_sql='inspector_id',
        ),
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('assigned', 'Assigned'),
            ('in_progress', 'In Progress'),
            ('submitted', 'Submitted to Quality Inspector'),
            ('passed', 'PDI Passed'),
            ('failed', 'PDI Failed'),
        ],
        string='PDI Status',
    )

    @api.model
    def _get_vehicle_filter_source(self):
        return (
            "automobile_pdi pdi "
            "LEFT JOIN sale_order so ON so.id = pdi.sale_order_id "
            "LEFT JOIN fleet_vehicle fv ON fv.id = pdi.fleet_vehicle_id "
            "LEFT JOIN product_product pp ON pp.id = pdi.vehicle_product_id "
            "LEFT JOIN fleet_vehicle_model fvm ON fvm.id = COALESCE(pdi.fleet_model_id, fv.model_id, so.fleet_model_id, pp.fleet_model_id)",
            ('so.parent_fleet_model_id', 'fv.parent_model_id', 'fvm.parent_model', 'fvm.id'),
            ('fvm.id', 'pp.fleet_model_id'),
            None,
            'pdi.company_id',
            False,
        )

    def _get_specific_filename_parts(self):
        """Return specific filename parts."""
        parts = []
        if self.partner_id:
            parts.append(self.partner_id.name)
        if self.quality_user_id:
            parts.append(self.quality_user_id.name)
        if self.inspector_id:
            parts.append(self.inspector_id.name)
        if self.state:
            parts.append(self.state)
        return parts

    def _get_sql_parts(self):
        """Return sql parts."""
        lang = self._sql_lang()
        select_sql = """
            SELECT
                pdi.id,
                pdi.name AS ref_name,
                COALESCE(pdi.inspection_date, pdi.create_date) AS insp_dt,
                so.name AS sale_order_name,
                p.name AS customer_name,
                pt.name AS tmpl_name,
                pv.attr_vals AS attr_vals,
                fv.name AS fleet_unit_name,
                emp_p.name AS employee_name,
                insp_p.name AS inspector_name,
                COALESCE(pdi.attempt_number, 1) AS attempt_number,
                pdi.state
        """
        from_sql = f"""
            FROM automobile_pdi pdi
            LEFT JOIN sale_order so ON so.id = pdi.sale_order_id
            LEFT JOIN res_partner p ON p.id = pdi.partner_id
            LEFT JOIN product_product pp ON pp.id = pdi.vehicle_product_id
            LEFT JOIN product_template pt ON pt.id = pp.product_tmpl_id
            {self._variant_join_sql('pp')}
            LEFT JOIN fleet_vehicle fv ON fv.id = pdi.fleet_vehicle_id
            LEFT JOIN fleet_vehicle_model fvm ON fvm.id = COALESCE(pdi.fleet_model_id, fv.model_id, so.fleet_model_id)
            LEFT JOIN res_users emp ON emp.id = pdi.quality_user_id
            LEFT JOIN res_partner emp_p ON emp_p.id = emp.partner_id
            LEFT JOIN res_users insp ON insp.id = pdi.inspector_id
            LEFT JOIN res_partner insp_p ON insp_p.id = insp.partner_id
        """
        params = [lang]
        where_clauses = []
        filters = []
        self._add_sql_date_filter(
            where_clauses,
            params,
            filters,
            'COALESCE(pdi.inspection_date, pdi.create_date)',
            is_datetime=True,
            label='Inspection Date',
        )
        if self.partner_id:
            where_clauses.append('pdi.partner_id = %s')
            params.append(self.partner_id.id)
            filters.append([_('Customer'), self.partner_id.display_name])
        if self.quality_user_id:
            where_clauses.append('pdi.quality_user_id = %s')
            params.append(self.quality_user_id.id)
            filters.append([_('Inspection Employee'), self.quality_user_id.name])
        if self.inspector_id:
            where_clauses.append('pdi.inspector_id = %s')
            params.append(self.inspector_id.id)
            filters.append([_('Quality Inspector'), self.inspector_id.name])
        if self.state:
            where_clauses.append('pdi.state = %s')
            params.append(self.state)
            filters.append([_('Status'), self._selection_label('automobile.pdi', 'state', self.state)])
        self._add_sql_vehicle_filter(
            where_clauses,
            params,
            filters,
            model_cols=('so.parent_fleet_model_id', 'fv.parent_model_id', 'fvm.parent_model', 'fvm.id'),
            variant_cols=('fvm.id', 'pp.fleet_model_id'),
        )
        self._add_sql_company_filter(where_clauses, params, filters, 'pdi.company_id')
        return select_sql, from_sql, where_clauses, params, 'COALESCE(pdi.inspection_date, pdi.create_date) DESC, pdi.id DESC', filters

    def _get_columns(self):
        """Return columns."""
        return [
            {'label': _('PDI Ref'), 'type': 'text', 'align': 'left'},
            {'label': _('Inspection Date'), 'type': 'date', 'align': 'center'},
            {'label': _('Sales Order'), 'type': 'text', 'align': 'left'},
            {'label': _('Customer'), 'type': 'text', 'align': 'left'},
            {'label': _('Vehicle Variant'), 'type': 'text', 'align': 'left'},
            {'label': _('Fleet Unit (VIN)'), 'type': 'text', 'align': 'left'},
            {'label': _('Inspection Employee'), 'type': 'text', 'align': 'left'},
            {'label': _('Quality Inspector'), 'type': 'text', 'align': 'left'},
            {'label': _('Attempt #'), 'type': 'int', 'align': 'right'},
            {'label': _('Status'), 'type': 'text', 'align': 'center'},
        ]

    def _build_rows_from_sql(self, sql_rows, currency):
        """Internal helper to build rows from sql."""
        raw_rows = []
        display_rows = []
        passed_count = 0
        failed_count = 0
        for row in sql_rows:
            state = row.get('state')
            if state == 'passed':
                passed_count += 1
            elif state == 'failed':
                failed_count += 1

            ref_name = row.get('ref_name') or '-'
            date_str = self._format_dt_local(row.get('insp_dt'), with_time=False)
            so_name = row.get('sale_order_name') or '-'
            customer = row.get('customer_name') or '-'
            variant = self._format_variant_label(row.get('tmpl_name'), row.get('attr_vals'))
            fleet_unit = row.get('fleet_unit_name') or '-'
            emp_name = row.get('employee_name') or '-'
            insp_name = row.get('inspector_name') or '-'
            attempt = int(row.get('attempt_number') or 1)
            state_lbl = self._selection_label('automobile.pdi', 'state', state)

            raw_rows.append([
                ref_name,
                date_str,
                so_name,
                customer,
                variant,
                fleet_unit,
                emp_name,
                insp_name,
                attempt,
                state_lbl,
            ])
            display_rows.append([
                ref_name,
                date_str or '-',
                so_name,
                customer,
                variant,
                fleet_unit,
                emp_name,
                insp_name,
                str(attempt),
                state_lbl,
            ])
        summary_notes = [
            (_('Total Inspections'), len(sql_rows)),
            (_('Passed'), passed_count),
            (_('Failed'), failed_count),
        ]
        return raw_rows, display_rows, {}, summary_notes
