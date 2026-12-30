# -*- coding: utf-8 -*-

from odoo import fields, models, _


class AutomobileTestDriveReportWizard(models.TransientModel):
    """Wizard for generating Test Drive Appointment PDF and Excel reports via SQL."""

    _name = 'automobile.test.drive.report.wizard'
    _inherit = ['automobile.report.wizard.mixin']
    _description = 'Test Drive Report Wizard'

    _target_model_name = 'automobile.test.drive'
    _report_title = 'Test Drive Report'
    _report_xmlid = 'automobile_sales.action_report_automobile_test_drive'
    _report_file_prefix = 'test_drive_report'

    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        domain=lambda self: self._get_existing_record_domain('automobile_test_drive', 'partner_id'),
        help='Filter test drives by Customer.',
    )
    employee_id = fields.Many2one(
        'res.users',
        string='Assigned Employee',
        domain=lambda self: self._get_existing_record_domain(
            'automobile_test_drive',
            'employee_id',
            extra_domain=[('share', '=', False)],
        ),
        help='Filter test drives by Assigned Employee.',
    )
    fleet_vehicle_id = fields.Many2one(
        'fleet.vehicle',
        string='Demo Vehicle',
        domain=lambda self: self._get_existing_record_domain(
            'automobile_test_drive',
            'fleet_vehicle_id',
            extra_domain=[('vehicle_role', '=', 'demo_test_drive')],
        ),
        help='Filter test drives by Demo / Test Drive Vehicle.',
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('scheduled', 'Scheduled'),
            ('done', 'Completed'),
            ('not_interested', 'Not Interested'),
            ('cancelled', 'Cancelled'),
        ],
        string='Status',
        help='Filter test drives by Status.',
    )
    customer_experience_rating = fields.Selection(
        selection=[
            ('excellent', 'Excellent'),
            ('good', 'Good'),
            ('average', 'Average'),
            ('poor', 'Poor'),
        ],
        string='Feedback',
        help='Filter test drives by Customer Experience Feedback rating.',
    )
    conversion_status = fields.Selection(
        selection=[
            ('pending', 'Awaiting Customer Response'),
            ('converted', 'Interested / Converted'),
            ('not_interested', 'Not Interested'),
        ],
        string='Conversion Status',
        help='Filter test drives by Lead Conversion Status.',
    )
    km_limit_filter = fields.Selection(
        selection=[
            ('exceeded', 'Limit Exceeded'),
            ('within', 'Within Limit'),
        ],
        string='Limit Exceeded',
        help='Filter test drives by whether the driven distance exceeded the KM limit (leave empty for all).',
    )

    def init(self):
        """Drop legacy hr.employee FK on transient wizard table when upgrading to res.users."""
        super().init()
        self.env.cr.execute("""
            SELECT c.conname
            FROM pg_constraint c
            JOIN pg_class t ON t.oid = c.conrelid
            JOIN pg_class rt ON rt.oid = c.confrelid
            JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = ANY(c.conkey)
            WHERE t.relname = %s
              AND a.attname = 'employee_id'
              AND rt.relname = 'hr_employee'
              AND c.contype = 'f'
        """, (self._table,))
        legacy_fks = [row[0] for row in self.env.cr.fetchall()]
        if legacy_fks:
            for fk_name in legacy_fks:
                self.env.cr.execute(
                    f'ALTER TABLE "{self._table}" DROP CONSTRAINT IF EXISTS "{fk_name}"'
                )
            self.env.cr.execute(f'UPDATE "{self._table}" SET employee_id = NULL')

    def _get_specific_filename_parts(self):
        """Return specific filename parts for active Test Drive filters."""
        parts = []
        if self.partner_id:
            parts.append(self.partner_id.name)
        if self.employee_id:
            parts.append(self.employee_id.name)
        if self.fleet_vehicle_id:
            parts.append(self.fleet_vehicle_id.license_plate or self.fleet_vehicle_id.name)
        if self.state:
            parts.append(self.state)
        if self.customer_experience_rating:
            parts.append(self.customer_experience_rating)
        if self.conversion_status:
            parts.append(self.conversion_status)
        if self.km_limit_filter:
            parts.append(self.km_limit_filter)
        return parts

    def _get_sql_parts(self):
        """Build parameterized SQL query and applied filter metadata for Test Drive records."""
        select_sql = """
            SELECT
                td.id,
                td.name AS ref_name,
                td.scheduled_start,
                p.name AS customer_name,
                emp_p.name AS employee_name,
                fv.name AS vehicle_name,
                COALESCE(td.driven_km, 0.0) AS driven_km,
                COALESCE(td.km_limit, 0.0) AS km_limit,
                COALESCE(td.km_limit_exceeded, FALSE) AS km_limit_exceeded,
                td.customer_experience_rating,
                td.conversion_status,
                td.state
        """
        from_sql = """
            FROM automobile_test_drive td
            LEFT JOIN res_partner p ON p.id = td.partner_id
            LEFT JOIN res_users emp ON emp.id = td.employee_id
            LEFT JOIN res_partner emp_p ON emp_p.id = emp.partner_id
            LEFT JOIN fleet_vehicle fv ON fv.id = td.fleet_vehicle_id
        """
        params = []
        where_clauses = []
        filters = []
        self._add_sql_date_filter(
            where_clauses,
            params,
            filters,
            'td.scheduled_start',
            is_datetime=True,
            label='Appointment Date',
        )
        if self.partner_id:
            where_clauses.append('td.partner_id = %s')
            params.append(self.partner_id.id)
            filters.append([_('Customer'), self.partner_id.display_name])
        if self.employee_id:
            where_clauses.append('td.employee_id = %s')
            params.append(self.employee_id.id)
            filters.append([_('Assigned Employee'), self.employee_id.name])
        if self.fleet_vehicle_id:
            where_clauses.append('td.fleet_vehicle_id = %s')
            params.append(self.fleet_vehicle_id.id)
            filters.append([_('Demo Vehicle'), self.fleet_vehicle_id.display_name])
        if self.state:
            where_clauses.append('td.state = %s')
            params.append(self.state)
            filters.append([_('Status'), self._selection_label('automobile.test.drive', 'state', self.state)])
        if self.customer_experience_rating:
            where_clauses.append('td.customer_experience_rating = %s')
            params.append(self.customer_experience_rating)
            filters.append([
                _('Feedback'),
                self._selection_label('automobile.test.drive', 'customer_experience_rating', self.customer_experience_rating),
            ])
        if self.conversion_status:
            where_clauses.append('td.conversion_status = %s')
            params.append(self.conversion_status)
            filters.append([
                _('Conversion Status'),
                self._selection_label('automobile.test.drive', 'conversion_status', self.conversion_status),
            ])
        if self.km_limit_filter == 'exceeded':
            where_clauses.append('td.km_limit_exceeded IS TRUE')
            filters.append([_('Limit Exceeded'), _('Limit Exceeded')])
        elif self.km_limit_filter == 'within':
            where_clauses.append('COALESCE(td.km_limit_exceeded, FALSE) IS FALSE')
            filters.append([_('Limit Exceeded'), _('Within Limit')])
        self._add_sql_company_filter(where_clauses, params, filters, 'td.company_id')
        return select_sql, from_sql, where_clauses, params, 'td.scheduled_start DESC, td.id DESC', filters

    def _get_columns(self):
        """Return Test Drive report column specifications."""
        return [
            {'label': _('Reference'), 'type': 'text', 'align': 'left'},
            {'label': _('Appointment Date'), 'type': 'datetime', 'align': 'center'},
            {'label': _('Customer'), 'type': 'text', 'align': 'left'},
            {'label': _('Assigned Employee'), 'type': 'text', 'align': 'left'},
            {'label': _('Demo Vehicle'), 'type': 'text', 'align': 'left'},
            {'label': _('Distance (km)'), 'type': 'float', 'align': 'right'},
            {'label': _('KM Limit (km)'), 'type': 'float', 'align': 'right'},
            {'label': _('Limit Exceeded'), 'type': 'text', 'align': 'center'},
            {'label': _('Feedback'), 'type': 'text', 'align': 'center'},
            {'label': _('Conversion Status'), 'type': 'text', 'align': 'center'},
            {'label': _('Status'), 'type': 'text', 'align': 'center'},
        ]

    def _build_rows_from_sql(self, sql_rows, currency):
        """Format SQL Test Drive rows, totals, and summary notes for PDF and Excel."""
        raw_rows = []
        display_rows = []
        tot_driven = 0.0
        done_count = 0
        converted_count = 0
        exceeded_count = 0

        for row in sql_rows:
            state = row.get('state')
            conversion = row.get('conversion_status')
            exceeded = bool(row.get('km_limit_exceeded'))
            driven_km = float(row.get('driven_km') or 0.0)
            km_limit = float(row.get('km_limit') or 0.0)

            tot_driven += driven_km
            if state == 'done':
                done_count += 1
            if conversion == 'converted':
                converted_count += 1
            if exceeded:
                exceeded_count += 1

            ref_name = row.get('ref_name') or '-'
            appt_str = self._format_dt_local(row.get('scheduled_start'), with_time=True)
            customer = row.get('customer_name') or '-'
            employee = row.get('employee_name') or '-'
            vehicle = row.get('vehicle_name') or '-'
            exceeded_lbl = _('Yes') if exceeded else _('No')
            feedback_lbl = self._selection_label(
                'automobile.test.drive', 'customer_experience_rating', row.get('customer_experience_rating')
            )
            conv_lbl = self._selection_label('automobile.test.drive', 'conversion_status', conversion)
            state_lbl = self._selection_label('automobile.test.drive', 'state', state)

            raw_rows.append([
                ref_name,
                appt_str,
                customer,
                employee,
                vehicle,
                driven_km,
                km_limit,
                exceeded_lbl,
                feedback_lbl,
                conv_lbl,
                state_lbl,
            ])
            display_rows.append([
                ref_name,
                appt_str or '-',
                customer,
                employee,
                vehicle,
                f'{driven_km:,.2f}',
                f'{km_limit:,.2f}',
                exceeded_lbl,
                feedback_lbl,
                conv_lbl,
                state_lbl,
            ])

        totals = {
            '5': {'raw': tot_driven, 'display': f'{tot_driven:,.2f}'},
        }
        summary_notes = [
            (_('Total Test Drives'), len(sql_rows)),
            (_('Completed'), done_count),
            (_('Converted'), converted_count),
            (_('Limit Exceeded'), exceeded_count),
        ]
        return raw_rows, display_rows, totals, summary_notes
