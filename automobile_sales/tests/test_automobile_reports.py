# -*- coding: utf-8 -*-

from datetime import timedelta
import json
import re
import time

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase
from odoo.tools.safe_eval import safe_eval


class _DummyResponseStream:
    def __init__(self):
        self.chunks = []

    def write(self, data):
        self.chunks.append(data)

    def getvalue(self):
        return b''.join(self.chunks)


class _DummyResponse:
    def __init__(self):
        self.stream = _DummyResponseStream()


@tagged('post_install', '-at_install')
class TestAutomobileReports(TransactionCase):
    """Test PDF & Excel reporting wizards, permissions, filters, and outputs."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.email = 'dealership@example.com'

        def _make_user(login, group_xmlid):
            return cls.env['res.users'].with_context(no_reset_password=True).create({
                'name': login,
                'login': login,
                'email': f'{login}@example.com',
                'group_ids': [Command.set([cls.env.ref(f'automobile_sales.{group_xmlid}').id])],
            })

        cls.user_sales = _make_user('rpt_sales', 'group_automobile_salesperson')
        cls.user_sales_mgr = _make_user('rpt_sales_mgr', 'group_automobile_sales_manager')
        cls.user_trade_emp = _make_user('rpt_trade_emp', 'group_trade_employee')
        cls.user_trade_insp = _make_user('rpt_trade_insp', 'group_trade_in_inspector')
        cls.user_quality = _make_user('rpt_quality', 'group_quality_team')
        cls.user_quality_insp = _make_user('rpt_quality_insp', 'group_quality_inspector')
        cls.user_admin = _make_user('rpt_admin', 'group_automobile_admin')

        cls.customer = cls.env['res.partner'].create({
            'name': 'Report Customer A',
            'email': 'customera@example.com',
        })
        cls.other_customer = cls.env['res.partner'].create({
            'name': 'Report Customer B (Unmatched)',
            'email': 'customerb@example.com',
        })

        cls.brand = cls.env['fleet.vehicle.model.brand'].create({'name': 'Toyota'})
        cls.fleet_model = cls.env['fleet.vehicle.model'].create({
            'name': 'Hyryder',
            'brand_id': cls.brand.id,
            'vehicle_type': 'car',
            'default_fuel_type': 'gasoline',
            'transmission': 'automatic',
        })
        cls.catalog_unit = cls.env['fleet.vehicle'].create({
            'model_id': cls.fleet_model.id,
            'vehicle_role': 'showroom_stock',
            'fuel_type': 'gasoline',
            'transmission': 'automatic',
            'car_value': 1850000.0,
        })
        cls.vehicle_product = cls.catalog_unit.product_id

        cls.stage_new = cls.env['crm.stage'].search([], limit=1)
        cls.lead = cls.env['crm.lead'].create({
            'name': 'Hyryder Inquiry A',
            'partner_id': cls.customer.id,
            'user_id': cls.user_sales.id,
            'stage_id': cls.stage_new.id if cls.stage_new else False,
            'fleet_model_id': cls.fleet_model.id,
            'vehicle_product_id': cls.vehicle_product.id,
            'customer_budget': 1900000.0,
            'expected_revenue': 1850000.0,
            'company_id': cls.company.id,
        })

        cls.job_card = cls.env['automobile.job.card'].create({
            'lead_id': cls.lead.id,
            'partner_id': cls.customer.id,
            'user_id': cls.user_sales.id,
            'fleet_model_id': cls.fleet_model.id,
            'vehicle_product_id': cls.vehicle_product.id,
            'company_id': cls.company.id,
        })

        cls.trade_in = cls.env['automobile.trade.in'].create({
            'job_card_id': cls.job_card.id,
            'partner_id': cls.customer.id,
            'trade_in_brand': 'Maruti',
            'trade_in_model': 'Baleno',
            'vehicle_year': '2021',
            'registration_number': 'KL01AB1234',
            'odometer_km': 25000.0,
            'trade_employee_id': cls.user_trade_emp.id,
            'inspector_id': cls.user_trade_insp.id,
            'expected_value': 550000.0,
            'assessed_value': 525000.0,
            'company_id': cls.company.id,
        })

        cls.sale_order = cls.env['sale.order'].create({
            'partner_id': cls.customer.id,
            'user_id': cls.user_sales.id,
            'fleet_model_id': cls.fleet_model.id,
            'vehicle_product_id': cls.vehicle_product.id,
            'company_id': cls.company.id,
            'order_line': [
                Command.create({
                    'product_id': cls.vehicle_product.id,
                    'product_uom_qty': 1.0,
                    'price_unit': 1850000.0,
                }),
            ],
        })

        cls.pdi = cls.env['automobile.pdi'].with_context(skip_inspector_new_notify=True).create({
            'sale_order_id': cls.sale_order.id,
            'company_id': cls.company.id,
            'inspector_id': cls.user_quality_insp.id,
            'quality_user_id': cls.user_quality.id,
        })

    def _assert_pdf_and_xlsx_work(self, wizard, parser_name, expect_filter_token=None):
        pdf_action = wizard.action_print_pdf()
        self.assertEqual(pdf_action.get('type'), 'ir.actions.report')
        self.assertFalse(pdf_action.get('data'), 'PDF action must omit data so /report/download evaluates print_report_name.')
        report_rec = self.env['ir.actions.report']._get_report_from_name(pdf_action['report_name'])
        self.assertTrue(report_rec.print_report_name)
        evaluated_name = safe_eval(report_rec.print_report_name, {'object': wizard, 'time': time})
        self.assertRegex(
            evaluated_name,
            rf'^{re.escape(wizard._report_file_prefix)}_\d{{2}}[A-Za-z]{{3}}\d{{4}}_\d{{4}}',
        )
        if expect_filter_token:
            self.assertIn(expect_filter_token, evaluated_name)

        values = self.env[parser_name]._get_report_values(wizard.ids, data=None)
        self.assertTrue(values.get('display_rows'))

        xlsx_action = wizard.action_print_xlsx()
        self.assertEqual(xlsx_action.get('type'), 'ir.actions.report')
        self.assertEqual(xlsx_action.get('report_type'), 'xlsx')
        self.assertEqual(xlsx_action['data']['report_name'], evaluated_name)
        options = json.loads(xlsx_action['data']['options'])
        resp = _DummyResponse()
        wizard.get_xlsx_report(options, resp)
        xlsx_bytes = resp.stream.getvalue()
        self.assertTrue(xlsx_bytes.startswith(b'PK'), 'Generated Excel file must be a valid OOXML archive.')

    def test_01_menu_and_wizard_access_control(self):
        """Only appropriate managers and administrators can access report wizards."""
        with self.assertRaises(AccessError):
            self.env['automobile.enquiry.report.wizard'].with_user(self.user_sales).create({})
        with self.assertRaises(AccessError):
            self.env['automobile.job.card.report.wizard'].with_user(self.user_sales).create({})
        with self.assertRaises(AccessError):
            self.env['automobile.sale.order.report.wizard'].with_user(self.user_sales).create({})
        with self.assertRaises(AccessError):
            self.env['automobile.trade.in.report.wizard'].with_user(self.user_trade_emp).create({})
        with self.assertRaises(AccessError):
            self.env['automobile.pdi.report.wizard'].with_user(self.user_quality).create({})

        # Appropriate managers and admin succeed
        self.env['automobile.enquiry.report.wizard'].with_user(self.user_sales_mgr).create({})
        self.env['automobile.trade.in.report.wizard'].with_user(self.user_trade_insp).create({})
        self.env['automobile.pdi.report.wizard'].with_user(self.user_quality_insp).create({})
        self.env['automobile.sale.order.report.wizard'].with_user(self.user_admin).create({})

    def test_02_all_five_reports_filters_empty_and_validation(self):
        """Test no filters, single filter, combined filters, date validation, and no-match errors across all 5 reports."""
        today = fields.Date.context_today(self)
        yesterday = today - timedelta(days=1)

        report_specs = [
            (
                'automobile.enquiry.report.wizard',
                'report.automobile_sales.report_automobile_enquiry',
                self.user_sales_mgr,
                {'partner_id': self.customer.id},
                {
                    'date_from': yesterday,
                    'date_to': today,
                    'partner_id': self.customer.id,
                    'user_id': self.user_sales.id,
                    'stage_id': self.stage_new.id if self.stage_new else False,
                    'company_id': self.company.id,
                },
            ),
            (
                'automobile.job.card.report.wizard',
                'report.automobile_sales.report_automobile_job_card',
                self.user_sales_mgr,
                {'partner_id': self.customer.id},
                {
                    'date_from': yesterday,
                    'date_to': today,
                    'partner_id': self.customer.id,
                    'user_id': self.user_sales.id,
                    'state': 'draft',
                    'company_id': self.company.id,
                },
            ),
            (
                'automobile.trade.in.report.wizard',
                'report.automobile_sales.report_automobile_trade_in',
                self.user_trade_insp,
                {'trade_in_brand': 'Maruti'},
                {
                    'date_from': yesterday,
                    'date_to': today,
                    'partner_id': self.customer.id,
                    'trade_in_brand': 'Maruti',
                    'trade_in_model': 'Baleno',
                    'trade_employee_id': self.user_trade_emp.id,
                    'inspector_id': self.user_trade_insp.id,
                    'state': 'draft',
                    'company_id': self.company.id,
                },
            ),
            (
                'automobile.pdi.report.wizard',
                'report.automobile_sales.report_automobile_pdi',
                self.user_quality_insp,
                {'partner_id': self.customer.id},
                {
                    'date_from': yesterday,
                    'date_to': today,
                    'partner_id': self.customer.id,
                    'quality_user_id': self.user_quality.id,
                    'inspector_id': self.user_quality_insp.id,
                    'state': 'draft',
                    'company_id': self.company.id,
                },
            ),
            (
                'automobile.sale.order.report.wizard',
                'report.automobile_sales.report_automobile_sale_order',
                self.user_sales_mgr,
                {'partner_id': self.customer.id},
                {
                    'date_from': yesterday,
                    'date_to': today,
                    'partner_id': self.customer.id,
                    'user_id': self.user_sales.id,
                    'state': 'draft',
                    'company_id': self.company.id,
                },
            ),
        ]

        for wizard_model, parser_name, user, one_filter, all_filters in report_specs:
            Wizard = self.env[wizard_model].with_user(user)

            # (a) No filters -> all records, filter_summary == 'All records'
            wiz_all = Wizard.create({})
            self.assertEqual(wiz_all._prepare_report_data()['filter_summary'], 'All records')
            self._assert_pdf_and_xlsx_work(wiz_all, parser_name)

            # (b) One filter
            wiz_one = Wizard.create(one_filter)
            expected_tok = 'Maruti' if wizard_model == 'automobile.trade.in.report.wizard' else 'Report_Customer_A'
            self._assert_pdf_and_xlsx_work(wiz_one, parser_name, expect_filter_token=expected_tok)

            # (c) All filters
            wiz_full = Wizard.create(all_filters)
            self._assert_pdf_and_xlsx_work(
                wiz_full,
                parser_name,
                expect_filter_token=yesterday.strftime('%d%b%Y'),
            )

            # Invalid date range check
            with self.assertRaises(ValidationError):
                Wizard.create({'date_from': today, 'date_to': yesterday})

            # (d) Non-matching filters -> clear UserError for both PDF and Excel
            wiz_empty = Wizard.create({'partner_id': self.other_customer.id})
            with self.assertRaises(UserError):
                wiz_empty.action_print_pdf()
            with self.assertRaises(UserError):
                wiz_empty.action_print_xlsx()
