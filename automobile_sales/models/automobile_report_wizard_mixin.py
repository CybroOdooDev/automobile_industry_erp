# -*- coding: utf-8 -*-

from datetime import datetime, time
import io
import json
import re

import pytz

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import formatLang, json_default

try:
    from odoo.tools.misc import xlsxwriter
except ImportError:
    import xlsxwriter


class AutomobileReportWizardMixin(models.AbstractModel):
    """Shared base mixin for Dealership PDF & Excel reporting wizards using self.env.cr."""

    _name = 'automobile.report.wizard.mixin'
    _description = 'Automobile Report Wizard Mixin'

    date_from = fields.Date(string='Date From')
    date_to = fields.Date(string='Date To')
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        domain=lambda self: [('id', 'in', self.env.companies.ids)],
        help='Leave empty to include records from all currently allowed companies.',
    )

    _target_model_name = ''
    _report_title = 'Dealership Report'
    _report_xmlid = ''
    _report_file_prefix = 'dealership_report'

    @api.model
    def _get_existing_field_ids(
        self,
        table_sql,
        col_sql,
        extra_where=None,
        company_col='company_id',
        allow_false_company=False,
    ):
        """Return distinct non-null IDs from table_sql.col_sql scoped to allowed companies."""
        allowed_ids = tuple(self.env.companies.ids) or (0,)
        where_parts = [f'{col_sql} IS NOT NULL']
        params = []
        if company_col:
            if allow_false_company:
                where_parts.append(f'({company_col} IN %s OR {company_col} IS NULL)')
            else:
                where_parts.append(f'{company_col} IN %s')
            params.append(allowed_ids)
        if extra_where:
            where_parts.append(extra_where)
        query = f"SELECT DISTINCT {col_sql} FROM {table_sql} WHERE {' AND '.join(where_parts)}"
        self.env.cr.execute(query, params)
        return [row[0] for row in self.env.cr.fetchall() if row[0]]

    @api.model
    def _get_existing_record_domain(
        self,
        table_sql,
        col_sql,
        extra_where=None,
        company_col='company_id',
        allow_false_company=False,
        extra_domain=None,
    ):
        """Return a domain restricted to IDs that exist on at least one record in table_sql."""
        ids = self._get_existing_field_ids(
            table_sql,
            col_sql,
            extra_where=extra_where,
            company_col=company_col,
            allow_false_company=allow_false_company,
        )
        domain = [('id', 'in', ids)]
        if extra_domain:
            domain = list(extra_domain) + domain
        return domain

    @api.model
    def _get_group_user_domain(
        self,
        group_xmlid,
        table_sql=None,
        col_sql=None,
        extra_where=None,
        company_col='company_id',
        allow_false_company=False,
    ):
        """Return a res.users domain restricted to internal users in group_xmlid (and optionally existing in table_sql)."""
        group = self.env.ref(group_xmlid, raise_if_not_found=False)
        if group:
            domain = [('share', '=', False), ('all_group_ids', 'in', [group.id])]
        else:
            domain = [('share', '=', False)]
        if table_sql and col_sql:
            ids = self._get_existing_field_ids(
                table_sql,
                col_sql,
                extra_where=extra_where,
                company_col=company_col,
                allow_false_company=allow_false_company,
            )
            domain.append(('id', 'in', ids))
        return domain

    @api.constrains('date_from', 'date_to')
    def _check_date_range(self):
        """Ensure Date From is not after Date To."""
        for rec in self:
            if rec.date_from and rec.date_to and rec.date_from > rec.date_to:
                raise ValidationError(_('Date From (%s) cannot be later than Date To (%s).', rec.date_from, rec.date_to))

    def _validate_filters(self):
        """Internal helper to validate filters."""
        self.ensure_one()
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValidationError(_('Date From (%s) cannot be later than Date To (%s).', self.date_from, self.date_to))
        if self.company_id and self.company_id not in self.env.companies:
            raise AccessError(_('You do not have access to company %s.', self.company_id.display_name))

    def _date_bounds_utc(self):
        """Convert date_from / date_to from user timezone into UTC naive datetimes."""
        self.ensure_one()
        tz_name = self.env.user.tz or self.env.company.partner_id.tz or 'UTC'
        user_tz = pytz.timezone(tz_name)
        dt_from = False
        dt_to = False
        if self.date_from:
            local_start = user_tz.localize(datetime.combine(self.date_from, time.min))
            dt_from = local_start.astimezone(pytz.UTC).replace(tzinfo=None)
        if self.date_to:
            local_end = user_tz.localize(datetime.combine(self.date_to, time.max))
            dt_to = local_end.astimezone(pytz.UTC).replace(tzinfo=None)
        return dt_from, dt_to

    def _add_sql_date_filter(self, where_clauses, params, filters, col_sql, is_datetime=True, label='Date Range'):
        """Internal helper to add sql date filter."""
        if not self.date_from and not self.date_to:
            return
        if is_datetime:
            dt_from, dt_to = self._date_bounds_utc()
            if dt_from:
                where_clauses.append(f'{col_sql} >= %s')
                params.append(fields.Datetime.to_string(dt_from))
            if dt_to:
                where_clauses.append(f'{col_sql} <= %s')
                params.append(fields.Datetime.to_string(dt_to))
        else:
            if self.date_from:
                where_clauses.append(f'{col_sql} >= %s')
                params.append(self.date_from)
            if self.date_to:
                where_clauses.append(f'{col_sql} <= %s')
                params.append(self.date_to)
        if self.date_from and self.date_to:
            filters.append([_(label), f'{self.date_from} to {self.date_to}'])
        elif self.date_from:
            filters.append([_(label), _('From %s', self.date_from)])
        else:
            filters.append([_(label), _('Up to %s', self.date_to)])

    def _add_sql_company_filter(self, where_clauses, params, filters, col_sql, allow_false=False):
        """Internal helper to add sql company filter."""
        if self.company_id:
            where_clauses.append(f'{col_sql} = %s')
            params.append(self.company_id.id)
            filters.append([_('Company'), self.company_id.name])
            return
        allowed_ids = tuple(self.env.companies.ids) or (0,)
        if allow_false:
            where_clauses.append(f'({col_sql} IN %s OR {col_sql} IS NULL)')
            params.append(allowed_ids)
        else:
            where_clauses.append(f'{col_sql} IN %s')
            params.append(allowed_ids)

    @staticmethod
    def _variant_join_sql(pp_alias='pp'):
        """Return reusable SQL LEFT JOIN for product variant attribute values and extra price."""
        sql = f"""
            LEFT JOIN (
                SELECT pvc.product_product_id AS prod_id,
                       STRING_AGG(
                           COALESCE(pav.name->>%s, pav.name->>'en_US', ''),
                           ', ' ORDER BY ptav.id
                       ) AS attr_vals,
                       COALESCE(SUM(ptav.price_extra), 0.0) AS price_extra
                FROM product_variant_combination pvc
                JOIN product_template_attribute_value ptav ON ptav.id = pvc.product_template_attribute_value_id
                JOIN product_attribute_value pav ON pav.id = ptav.product_attribute_value_id
                GROUP BY pvc.product_product_id
            ) pv ON pv.prod_id = {pp_alias}.id
        """
        return sql

    def _sql_lang(self):
        """Internal helper to sql lang."""
        return self.env.lang or 'en_US'

    def _extract_text(self, value, default='-'):
        """Safely extract plain string from Odoo 20 jsonb translation dict or scalar."""
        if value in (None, False, ''):
            return default
        if isinstance(value, dict):
            lang = self._sql_lang()
            picked = value.get(lang) or value.get('en_US')
            if not picked:
                picked = next((v for v in value.values() if v), '')
            return str(picked) if picked else default
        return str(value)

    def _format_variant_label(self, tmpl_name, attr_vals):
        """Internal helper to format variant label."""
        base = self._extract_text(tmpl_name, default='')
        if not base:
            return '-'
        attrs = (attr_vals or '').strip()
        return f'{base} ({attrs})' if attrs else base

    @staticmethod
    def _format_model_label(brand_name, model_name):
        """Internal helper to format model label."""
        if not model_name:
            return '-'
        return f'{brand_name}/{model_name}' if brand_name else model_name

    def _selection_label(self, model_name, field_name, value):
        """Internal helper to selection label."""
        if not value:
            return '-'
        field = self.env[model_name]._fields.get(field_name)
        if not field or not hasattr(field, '_description_selection'):
            return str(value)
        mapping = dict(field._description_selection(self.env))
        return mapping.get(value, str(value))

    def _format_dt_local(self, value, with_time=False):
        """Internal helper to format dt local."""
        if not value:
            return None
        local_dt = fields.Datetime.context_timestamp(self, value)
        return local_dt.strftime('%Y-%m-%d %H:%M') if with_time else local_dt.strftime('%Y-%m-%d')

    def _format_monetary(self, amount, currency):
        """Internal helper to format monetary."""
        return formatLang(self.env, amount or 0.0, currency_obj=currency)

    def _convert_amount(self, amount, src_currency_id, target_currency, company_id=None):
        """Internal helper to convert amount."""
        val = amount or 0.0
        if not src_currency_id or not target_currency or src_currency_id == target_currency.id:
            return val
        src_currency = self.env['res.currency'].browse(src_currency_id)
        conv_company = (
            self.env['res.company'].browse(company_id)
            if company_id
            else (self.company_id or self.env.company)
        )
        return src_currency._convert(val, target_currency, conv_company, fields.Date.context_today(self))

    @staticmethod
    def _sanitize_filename_part(value):
        """Internal helper to sanitize filename part."""
        if not value:
            return ''
        cleaned = re.sub(r'[^A-Za-z0-9-]+', '_', str(value).strip())
        return cleaned.strip('_')

    def _get_specific_filename_parts(self):
        """Return specific filename parts."""
        return []

    def _get_filename_filter_parts(self):
        """Return filename filter parts."""
        parts = []
        if self.date_from:
            parts.append(self.date_from.strftime('%d%b%Y'))
        if self.date_to:
            parts.append(self.date_to.strftime('%d%b%Y'))
        vehicle_model = getattr(self, 'vehicle_model_id', False)
        vehicle_variant = getattr(self, 'vehicle_variant_id', False)
        if vehicle_model:
            parts.append(vehicle_model.name)
        if vehicle_variant:
            parts.append(vehicle_variant.name)
        parts.extend(self._get_specific_filename_parts())
        if self.company_id:
            parts.append(self.company_id.name)
        return parts

    def get_dynamic_report_filename(self):
        """Build sanitized filename: <model_prefix>_<ddMonYYYY_HHMM>[_<filter_tokens>]."""
        self.ensure_one()
        now_local = fields.Datetime.context_timestamp(self, fields.Datetime.now())
        ts_token = now_local.strftime('%d%b%Y_%H%M')
        parts = [self._report_file_prefix, ts_token]
        for raw_part in self._get_filename_filter_parts():
            cleaned = self._sanitize_filename_part(raw_part)
            if cleaned:
                parts.append(cleaned)
        return '_'.join(parts)

    def _get_sql_parts(self):
        """Return (select_sql, from_sql, where_clauses, params, order_sql, filters)."""
        raise NotImplementedError

    def _get_columns(self):
        """Return columns."""
        raise NotImplementedError

    def _build_rows_from_sql(self, sql_rows, currency):
        """Internal helper to build rows from sql."""
        raise NotImplementedError

    def _has_matching_records(self):
        """Internal helper to has matching records."""
        self.env[self._target_model_name].check_access('read')
        self.env.flush_all()
        _select_sql, from_sql, where_clauses, params, _order_sql, _filters = self._get_sql_parts()
        where_sql = ' AND '.join(where_clauses) if where_clauses else '1=1'
        check_sql = f"SELECT 1 {from_sql} WHERE {where_sql} LIMIT 1"
        self.env.cr.execute(check_sql, params)
        return bool(self.env.cr.fetchone())

    def _execute_sql_query(self):
        """Internal helper to execute sql query."""
        self.env[self._target_model_name].check_access('read')
        self.env.flush_all()
        select_sql, from_sql, where_clauses, params, order_sql, filters = self._get_sql_parts()
        where_sql = ' AND '.join(where_clauses) if where_clauses else '1=1'
        order_clause = f" ORDER BY {order_sql}" if order_sql else ''
        full_sql = f"{select_sql} {from_sql} WHERE {where_sql}{order_clause}"
        self.env.cr.execute(full_sql, params)
        return self.env.cr.dictfetchall(), filters

    def _prepare_report_data(self):
        """Prepare dictionary values for report data."""
        self._validate_filters()
        sql_rows, filters = self._execute_sql_query()
        if not sql_rows:
            raise UserError(_('No records found matching the selected filter criteria.'))

        company = self.company_id or self.env.company
        currency = company.currency_id
        columns = self._get_columns()
        raw_rows, display_rows, totals, summary_notes = self._build_rows_from_sql(sql_rows, currency)
        filter_summary = ' | '.join(f'{item[0]}: {item[1]}' for item in filters) if filters else _('All records')
        return {
            'wizard_id': self.id,
            'wizard_model': self._name,
            'report_title': _(self._report_title),
            'company_id': company.id,
            'company_name': company.name,
            'currency_symbol': currency.symbol or '$',
            'currency_position': currency.position or 'before',
            'generated_on': self._format_dt_local(fields.Datetime.now(), with_time=True),
            'filters': filters,
            'filter_summary': filter_summary,
            'columns': columns,
            'rows': raw_rows,
            'display_rows': display_rows,
            'totals': totals,
            'record_count': len(sql_rows),
            'summary_notes': summary_notes,
        }

    def action_print_pdf(self):
        """Validate filters & matching records, then launch QWeb PDF report action."""
        self.ensure_one()
        self._validate_filters()
        if not self._has_matching_records():
            raise UserError(_('No records found matching the selected filter criteria.'))
        return self.env.ref(self._report_xmlid).report_action(self)

    def action_print_xlsx(self):
        """Generate and download the Excel (.xlsx) report with dynamic filename."""
        self.ensure_one()
        data = self._prepare_report_data()
        return {
            'type': 'ir.actions.report',
            'report_type': 'xlsx',
            'close_on_report_download': False,
            'data': {
                'model': self._name,
                'options': json.dumps(data, default=json_default),
                'output_format': 'xlsx',
                'report_name': self.get_dynamic_report_filename(),
            },
        }

    @api.model
    def _currency_excel_format(self, symbol, position):
        """Internal helper to currency excel format."""
        escaped = (symbol or '$').replace('"', '\\"')
        if position == 'after':
            return f'#,##0.00 "{escaped}"'
        return f'"{escaped}"#,##0.00'

    @api.model
    def get_xlsx_report(self, data, response):
        """Build formatted Excel workbook with xlsxwriter and stream to response."""
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        title = data.get('report_title') or 'Report'
        sheet = workbook.add_worksheet(str(title)[:31])

        columns = data.get('columns') or []
        rows = data.get('rows') or []
        totals = data.get('totals') or {}
        filter_summary = data.get('filter_summary') or 'All records'
        company_name = data.get('company_name') or self.env.company.name
        generated_on = data.get('generated_on') or ''
        summary_notes = data.get('summary_notes') or []
        record_count = data.get('record_count', len(rows))
        num_cols = max(len(columns), 1)
        last_col = num_cols - 1

        title_fmt = workbook.add_format({
            'bold': True, 'font_size': 15, 'align': 'center', 'valign': 'vcenter',
            'bg_color': '#1F4E78', 'font_color': '#FFFFFF', 'border': 1,
        })
        meta_fmt = workbook.add_format({
            'italic': True, 'font_size': 10, 'align': 'left', 'valign': 'vcenter',
            'bg_color': '#F2F4F8', 'border': 1,
        })
        filter_fmt = workbook.add_format({
            'bold': False, 'font_size': 10, 'align': 'left', 'valign': 'vcenter',
            'bg_color': '#FFF8E7', 'border': 1, 'text_wrap': True,
        })
        header_fmt = workbook.add_format({
            'bold': True, 'font_size': 10, 'align': 'center', 'valign': 'vcenter',
            'bg_color': '#D9E1F2', 'font_color': '#1F4E78', 'border': 1, 'text_wrap': True,
        })
        text_fmt = workbook.add_format({'font_size': 10, 'border': 1, 'valign': 'vcenter'})
        center_fmt = workbook.add_format({'font_size': 10, 'border': 1, 'align': 'center', 'valign': 'vcenter'})
        int_fmt = workbook.add_format({'font_size': 10, 'border': 1, 'align': 'right', 'valign': 'vcenter', 'num_format': '#,##0'})
        float_fmt = workbook.add_format({'font_size': 10, 'border': 1, 'align': 'right', 'valign': 'vcenter', 'num_format': '#,##0.00'})
        date_fmt = workbook.add_format({'font_size': 10, 'border': 1, 'align': 'center', 'valign': 'vcenter', 'num_format': 'yyyy-mm-dd'})
        dt_fmt = workbook.add_format({'font_size': 10, 'border': 1, 'align': 'center', 'valign': 'vcenter', 'num_format': 'yyyy-mm-dd hh:mm'})
        curr_num_fmt = self._currency_excel_format(data.get('currency_symbol'), data.get('currency_position'))
        money_fmt = workbook.add_format({'font_size': 10, 'border': 1, 'align': 'right', 'valign': 'vcenter', 'num_format': curr_num_fmt})

        total_label_fmt = workbook.add_format({
            'bold': True, 'font_size': 10, 'align': 'left', 'valign': 'vcenter',
            'bg_color': '#E9ECEF', 'border': 1,
        })
        total_money_fmt = workbook.add_format({
            'bold': True, 'font_size': 10, 'align': 'right', 'valign': 'vcenter',
            'bg_color': '#E9ECEF', 'border': 1, 'num_format': curr_num_fmt,
        })
        total_float_fmt = workbook.add_format({
            'bold': True, 'font_size': 10, 'align': 'right', 'valign': 'vcenter',
            'bg_color': '#E9ECEF', 'border': 1, 'num_format': '#,##0.00',
        })
        total_int_fmt = workbook.add_format({
            'bold': True, 'font_size': 10, 'align': 'right', 'valign': 'vcenter',
            'bg_color': '#E9ECEF', 'border': 1, 'num_format': '#,##0',
        })

        sheet.set_row(0, 28)
        sheet.merge_range(0, 0, 0, last_col, title, title_fmt)
        sheet.set_row(1, 20)
        sheet.merge_range(1, 0, 1, last_col, f'Company: {company_name}   |   Generated: {generated_on}   |   Records: {record_count}', meta_fmt)
        sheet.set_row(2, 22)
        sheet.merge_range(2, 0, 2, last_col, f'Applied Filters: {filter_summary}', filter_fmt)

        header_row = 4
        sheet.set_row(header_row, 24)
        col_widths = [max(len(str(col.get('label', ''))) + 4, 12) for col in columns]
        for col_idx, col in enumerate(columns):
            sheet.write(header_row, col_idx, col.get('label', ''), header_fmt)

        data_row = header_row + 1
        for row in rows:
            for col_idx, value in enumerate(row):
                col_spec = columns[col_idx] if col_idx < len(columns) else {}
                col_type = col_spec.get('type', 'text')
                align = col_spec.get('align', 'left')
                if col_type == 'date' and value:
                    try:
                        parsed_date = datetime.strptime(str(value)[:10], '%Y-%m-%d')
                        sheet.write_datetime(data_row, col_idx, parsed_date, date_fmt)
                    except ValueError:
                        sheet.write(data_row, col_idx, str(value), center_fmt)
                elif col_type == 'datetime' and value:
                    try:
                        parsed_dt = datetime.strptime(str(value)[:16], '%Y-%m-%d %H:%M')
                        sheet.write_datetime(data_row, col_idx, parsed_dt, dt_fmt)
                    except ValueError:
                        sheet.write(data_row, col_idx, str(value), center_fmt)
                elif col_type == 'monetary':
                    sheet.write_number(data_row, col_idx, float(value or 0.0), money_fmt)
                elif col_type == 'float':
                    sheet.write_number(data_row, col_idx, float(value or 0.0), float_fmt)
                elif col_type == 'int':
                    sheet.write_number(data_row, col_idx, int(value or 0), int_fmt)
                else:
                    cell_txt = '-' if value in (None, False, '') else str(value)
                    fmt = center_fmt if align == 'center' else text_fmt
                    sheet.write(data_row, col_idx, cell_txt, fmt)
                display_len = len(str(value or '')) + 4
                if display_len > col_widths[col_idx]:
                    col_widths[col_idx] = min(display_len, 42)
            data_row += 1

        sheet.set_row(data_row, 22)
        for col_idx, col_spec in enumerate(columns):
            key = str(col_idx)
            col_type = col_spec.get('type', 'text')
            if col_idx == 0 and key not in totals:
                sheet.write(data_row, col_idx, f'Total ({record_count})', total_label_fmt)
            elif key in totals:
                raw_tot = totals[key].get('raw', 0.0)
                if col_type == 'monetary':
                    sheet.write_number(data_row, col_idx, float(raw_tot), total_money_fmt)
                elif col_type == 'float':
                    sheet.write_number(data_row, col_idx, float(raw_tot), total_float_fmt)
                elif col_type == 'int':
                    sheet.write_number(data_row, col_idx, int(raw_tot), total_int_fmt)
                else:
                    sheet.write(data_row, col_idx, str(totals[key].get('display', raw_tot)), total_label_fmt)
            else:
                sheet.write(data_row, col_idx, '', total_label_fmt)

        if summary_notes:
            note_row = data_row + 2
            summary_str = '   |   '.join(f'{lbl}: {val}' for lbl, val in summary_notes)
            sheet.merge_range(note_row, 0, note_row, last_col, summary_str, meta_fmt)

        for col_idx, width in enumerate(col_widths):
            sheet.set_column(col_idx, col_idx, width)

        workbook.close()
        output.seek(0)
        response.stream.write(output.read())
        output.close()


class AutomobileVehicleReportFilterMixin(models.AbstractModel):
    """Shared Vehicle Model & dependent Variant filter fields and SQL helper for dealership reports."""

    _name = 'automobile.vehicle.report.filter.mixin'
    _description = 'Automobile Vehicle Report Filter Mixin'

    vehicle_model_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Vehicle Model',
        domain=lambda self: self._get_vehicle_model_domain(),
        help='Filter report records by Parent Vehicle Model.',
    )
    vehicle_variant_id = fields.Many2one(
        'fleet.vehicle.model',
        string='Vehicle Variant',
        domain=lambda self: self._get_vehicle_variant_domain(),
        help='Filter report records by Vehicle Variant of the selected Vehicle Model.',
    )

    @api.model
    def _get_vehicle_filter_source(self):
        """Override in report wizards to return (from_sql, model_exprs, variant_exprs, extra_where, company_col, allow_false_company)."""
        return None

    @api.model
    def _query_existing_vehicle_ids(self, is_variant=False):
        """Return distinct existing parent model IDs (or child variant IDs) referenced by the report's target table."""
        source = self._get_vehicle_filter_source()
        if not source:
            return None
        from_sql, model_exprs, variant_exprs, extra_where, company_col, allow_false_company = source
        exprs = variant_exprs if is_variant else model_exprs
        if not exprs:
            return []
        allowed_ids = tuple(self.env.companies.ids) or (0,)
        base_where = []
        base_params = []
        if company_col:
            if allow_false_company:
                base_where.append(f'({company_col} IN %s OR {company_col} IS NULL)')
            else:
                base_where.append(f'{company_col} IN %s')
            base_params.append(allowed_ids)
        if extra_where:
            base_where.append(extra_where)
        unions = []
        params = []
        for expr in exprs:
            conds = [f'{expr} IS NOT NULL'] + base_where
            unions.append(f"SELECT {expr} AS mid FROM {from_sql} WHERE {' AND '.join(conds)}")
            params.extend(base_params)
        parent_check = 'm.parent_model IS NOT NULL' if is_variant else 'm.parent_model IS NULL'
        query = (
            f"SELECT DISTINCT m.id FROM ({' UNION '.join(unions)}) src "
            f"JOIN fleet_vehicle_model m ON m.id = src.mid WHERE {parent_check}"
        )
        self.env.cr.execute(query, params)
        return [row[0] for row in self.env.cr.fetchall() if row[0]]

    @api.model
    def _get_vehicle_model_domain(self):
        """Return domain restricting Vehicle Model dropdown to parent models that have records in this report."""
        ids = self._query_existing_vehicle_ids(is_variant=False)
        if ids is None:
            return [('parent_model', '=', False)]
        return [('parent_model', '=', False), ('id', 'in', ids)]

    @api.model
    def _get_vehicle_variant_domain(self):
        """Return string domain restricting Vehicle Variant dropdown to child variants of selected model with existing records."""
        ids = self._query_existing_vehicle_ids(is_variant=True)
        if ids is None:
            return "[('parent_model', '!=', False), ('parent_model', '=', vehicle_model_id)]"
        return f"[('parent_model', '!=', False), ('parent_model', '=', vehicle_model_id), ('id', 'in', {ids})]"

    @api.onchange('vehicle_model_id')
    def _onchange_vehicle_model_id(self):
        """Clear Vehicle Variant if it does not belong to the selected Vehicle Model."""
        for rec in self:
            if rec.vehicle_variant_id and rec.vehicle_variant_id.parent_model != rec.vehicle_model_id:
                rec.vehicle_variant_id = False

    def _add_sql_vehicle_filter(self, where_clauses, params, filters, model_cols, variant_cols):
        """Append SQL filters and summary labels for Vehicle Model and Vehicle Variant."""
        if self.vehicle_model_id and model_cols:
            model_cond = ' OR '.join(f'{col} = %s' for col in model_cols)
            where_clauses.append(f'({model_cond})')
            params.extend([self.vehicle_model_id.id] * len(model_cols))
            filters.append([_('Vehicle Model'), self.vehicle_model_id.display_name])
        if self.vehicle_variant_id and variant_cols:
            variant_cond = ' OR '.join(f'{col} = %s' for col in variant_cols)
            where_clauses.append(f'({variant_cond})')
            params.extend([self.vehicle_variant_id.id] * len(variant_cols))
            filters.append([_('Vehicle Variant'), self.vehicle_variant_id.display_name])
