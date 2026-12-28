# -*- coding: utf-8 -*-

from datetime import timedelta
import json
import re

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase
from odoo.tools.safe_eval import safe_eval, time as safe_time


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
        evaluated_name = safe_eval(report_rec.print_report_name, {'object': wizard, 'time': safe_time})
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
            self.env['automobile.test.drive.report.wizard'].with_user(self.user_sales).create({})
        with self.assertRaises(AccessError):
            self.env['automobile.trade.in.report.wizard'].with_user(self.user_trade_emp).create({})
        with self.assertRaises(AccessError):
            self.env['automobile.pdi.report.wizard'].with_user(self.user_quality).create({})

        # Appropriate managers and admin succeed
        self.env['automobile.enquiry.report.wizard'].with_user(self.user_sales_mgr).create({})
        self.env['automobile.test.drive.report.wizard'].with_user(self.user_sales_mgr).create({})
        self.env['automobile.trade.in.report.wizard'].with_user(self.user_trade_insp).create({})
        self.env['automobile.pdi.report.wizard'].with_user(self.user_quality_insp).create({})
        self.env['automobile.sale.order.report.wizard'].with_user(self.user_admin).create({})
        self.env['automobile.test.drive.report.wizard'].with_user(self.user_admin).create({})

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

    def test_03_vehicle_model_and_variant_filters(self):
        """Test Vehicle Model & dependent Vehicle Variant filters on CRM, Sales Order, Job Card, and PDI reports."""
        Model = self.env['fleet.vehicle.model']
        parent_a = Model.create({
            'name': 'Fortuner',
            'brand_id': self.brand.id,
            'vehicle_type': 'car',
        })
        variant_a1 = Model.create({
            'name': 'Fortuner 4x2 AT',
            'parent_model': parent_a.id,
            'default_fuel_type': 'diesel',
            'transmission': 'automatic',
            'base_list_price': 3500000.0,
        })
        variant_a2 = Model.create({
            'name': 'Fortuner Legender',
            'parent_model': parent_a.id,
            'default_fuel_type': 'diesel',
            'transmission': 'automatic',
            'base_list_price': 4200000.0,
        })
        parent_b = Model.create({
            'name': 'Innova',
            'brand_id': self.brand.id,
            'vehicle_type': 'car',
        })
        variant_b1 = Model.create({
            'name': 'Innova Crysta GX',
            'parent_model': parent_b.id,
            'default_fuel_type': 'diesel',
            'transmission': 'manual',
            'base_list_price': 2100000.0,
        })
        parent_unmatched = Model.create({
            'name': 'Camry',
            'brand_id': self.brand.id,
            'vehicle_type': 'car',
        })

        for label, p_model, v_model in (
            ('A1', parent_a, variant_a1),
            ('A2', parent_a, variant_a2),
            ('B1', parent_b, variant_b1),
        ):
            lead = self.env['crm.lead'].create({
                'name': f'Vehicle Filter Lead {label}',
                'partner_id': self.customer.id,
                'user_id': self.user_sales.id,
                'stage_id': self.stage_new.id if self.stage_new else False,
                'parent_fleet_model_id': p_model.id,
                'fleet_model_id': v_model.id,
                'vehicle_product_id': v_model.product_id.id,
                'company_id': self.company.id,
            })
            self.env['automobile.job.card'].create({
                'lead_id': lead.id,
                'partner_id': self.customer.id,
                'user_id': self.user_sales.id,
                'parent_fleet_model_id': p_model.id,
                'fleet_model_id': v_model.id,
                'vehicle_product_id': v_model.product_id.id,
                'company_id': self.company.id,
            })
            so = self.env['sale.order'].create({
                'partner_id': self.customer.id,
                'user_id': self.user_sales.id,
                'parent_fleet_model_id': p_model.id,
                'fleet_model_id': v_model.id,
                'vehicle_product_id': v_model.product_id.id,
                'company_id': self.company.id,
                'order_line': [
                    Command.create({
                        'product_id': v_model.product_id.id,
                        'product_uom_qty': 1.0,
                        'price_unit': v_model.base_list_price,
                    }),
                ],
            })
            self.env['automobile.pdi'].with_context(skip_inspector_new_notify=True).create({
                'sale_order_id': so.id,
                'company_id': self.company.id,
                'inspector_id': self.user_quality_insp.id,
                'quality_user_id': self.user_quality.id,
            })

        # Trade-In report intentionally excludes the new Vehicle Model/Variant filter fields
        trade_arch = self.env['automobile.trade.in.report.wizard'].get_view(view_type='form')['arch']
        self.assertNotIn('name="vehicle_model_id"', trade_arch)
        self.assertNotIn('name="vehicle_variant_id"', trade_arch)

        target_reports = [
            ('automobile.enquiry.report.wizard', 'report.automobile_sales.report_automobile_enquiry', self.user_sales_mgr),
            ('automobile.sale.order.report.wizard', 'report.automobile_sales.report_automobile_sale_order', self.user_sales_mgr),
            ('automobile.job.card.report.wizard', 'report.automobile_sales.report_automobile_job_card', self.user_sales_mgr),
            ('automobile.pdi.report.wizard', 'report.automobile_sales.report_automobile_pdi', self.user_quality_insp),
        ]
        for wizard_model, parser_name, user in target_reports:
            Wizard = self.env[wizard_model].with_user(user)
            arch = Wizard.get_view(view_type='form')['arch']
            self.assertIn('name="vehicle_model_id"', arch)
            self.assertIn('name="vehicle_variant_id"', arch)
            self.assertIn('invisible="not vehicle_model_id"', arch)

            # Changing vehicle_model_id clears incompatible vehicle_variant_id
            wiz_onchange = Wizard.new({'vehicle_model_id': parent_a.id, 'vehicle_variant_id': variant_a1.id})
            wiz_onchange.vehicle_model_id = parent_b
            wiz_onchange._onchange_vehicle_model_id()
            self.assertFalse(wiz_onchange.vehicle_variant_id)

            # Filter by Vehicle Model only -> matches both variants A1 and A2, excludes B1
            wiz_model = Wizard.create({'vehicle_model_id': parent_a.id})
            model_data = wiz_model._prepare_report_data()
            self.assertEqual(model_data['record_count'], 2)
            self.assertIn('Vehicle Model:', model_data['filter_summary'])
            self.assertNotIn('Vehicle Variant:', model_data['filter_summary'])
            self._assert_pdf_and_xlsx_work(wiz_model, parser_name, expect_filter_token='Fortuner')

            # Filter by Vehicle Model + Variant -> narrows down to A1 only
            wiz_var = Wizard.create({
                'vehicle_model_id': parent_a.id,
                'vehicle_variant_id': variant_a1.id,
            })
            var_data = wiz_var._prepare_report_data()
            self.assertEqual(var_data['record_count'], 1)
            self.assertIn('Vehicle Model:', var_data['filter_summary'])
            self.assertIn('Vehicle Variant:', var_data['filter_summary'])
            self._assert_pdf_and_xlsx_work(wiz_var, parser_name, expect_filter_token='Fortuner_4x2_AT')

            # Unmatched model raises UserError
            wiz_none = Wizard.create({'vehicle_model_id': parent_unmatched.id})
            with self.assertRaises(UserError):
                wiz_none.action_print_pdf()
            with self.assertRaises(UserError):
                wiz_none.action_print_xlsx()

    def test_04_test_drive_report_filters(self):
        """Test Test Drive report filters: customer, employee, date, state, feedback, conversion, demo vehicle, km limit."""
        now = fields.Datetime.now()
        today = fields.Date.context_today(self)
        older_dt = now - timedelta(days=10)
        demo_v1 = self.env['fleet.vehicle'].create({
            'model_id': self.fleet_model.id,
            'vehicle_role': 'demo_test_drive',
            'license_plate': 'KL-07-DM-101',
            'odometer': 1000.0,
        })
        demo_v2 = self.env['fleet.vehicle'].create({
            'model_id': self.fleet_model.id,
            'vehicle_role': 'demo_test_drive',
            'license_plate': 'KL-07-DM-102',
            'odometer': 2000.0,
        })
        emp1 = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Test Drive Rep One',
            'login': 'td_rep_one',
            'email': 'td_rep_one@example.com',
            'company_id': self.company.id,
            'company_ids': [Command.set([self.company.id])],
        })
        emp2 = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Test Drive Rep Two',
            'login': 'td_rep_two',
            'email': 'td_rep_two@example.com',
            'company_id': self.company.id,
            'company_ids': [Command.set([self.company.id])],
        })

        td_model = self.env['automobile.test.drive'].sudo()
        td_1 = td_model.create({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': demo_v1.id,
            'employee_id': emp1.id,
            'scheduled_start': now,
            'scheduled_end': now + timedelta(hours=1),
            'start_odometer': 1000.0,
            'km_limit': 15.0,
            'end_odometer': 1025.0,  # 25 km -> limit exceeded
            'state': 'done',
            'customer_experience_rating': 'excellent',
            'conversion_status': 'converted',
            'company_id': self.company.id,
        })
        td_2 = td_model.create({
            'partner_id': self.other_customer.id,
            'fleet_vehicle_id': demo_v2.id,
            'employee_id': emp2.id,
            'scheduled_start': older_dt,
            'scheduled_end': older_dt + timedelta(hours=1),
            'start_odometer': 2000.0,
            'km_limit': 15.0,
            'end_odometer': 2008.0,  # 8 km -> within limit
            'state': 'scheduled',
            'customer_experience_rating': 'poor',
            'conversion_status': 'not_interested',
            'company_id': self.company.id,
        })
        self.assertTrue(td_1.km_limit_exceeded)
        self.assertFalse(td_2.km_limit_exceeded)

        Wizard = self.env['automobile.test.drive.report.wizard'].with_user(self.user_sales_mgr)
        parser_name = 'report.automobile_sales.report_automobile_test_drive'

        # Demo-vehicle-only domain enforced on fleet_vehicle_id field
        fleet_domain = Wizard._fields['fleet_vehicle_id']._description_domain(Wizard.env)
        self.assertIn(('vehicle_role', '=', 'demo_test_drive'), fleet_domain)
        wiz_arch = Wizard.get_view(view_type='form')['arch']
        for fname in (
            'partner_id',
            'employee_id',
            'date_from',
            'date_to',
            'state',
            'customer_experience_rating',
            'conversion_status',
            'fleet_vehicle_id',
            'km_limit_filter',
        ):
            self.assertIn(f'name="{fname}"', wiz_arch)

        # Unfiltered includes all test drives
        wiz_all = Wizard.create({})
        self._assert_pdf_and_xlsx_work(wiz_all, parser_name)

        # Individual and combined filters isolate td_1 cleanly
        wiz_exceeded = Wizard.create({'km_limit_filter': 'exceeded'})
        exc_data = wiz_exceeded._prepare_report_data()
        self.assertEqual(exc_data['record_count'], 1)
        self.assertEqual(exc_data['rows'][0][0], td_1.name)

        wiz_within = Wizard.create({'km_limit_filter': 'within', 'fleet_vehicle_id': demo_v2.id})
        within_data = wiz_within._prepare_report_data()
        self.assertEqual(within_data['record_count'], 1)
        self.assertEqual(within_data['rows'][0][0], td_2.name)

        wiz_full = Wizard.create({
            'date_from': today - timedelta(days=1),
            'date_to': today + timedelta(days=1),
            'partner_id': self.customer.id,
            'employee_id': emp1.id,
            'fleet_vehicle_id': demo_v1.id,
            'state': 'done',
            'customer_experience_rating': 'excellent',
            'conversion_status': 'converted',
            'km_limit_filter': 'exceeded',
            'company_id': self.company.id,
        })
        full_data = wiz_full._prepare_report_data()
        self.assertEqual(full_data['record_count'], 1)
        self.assertEqual(full_data['rows'][0][0], td_1.name)
        self._assert_pdf_and_xlsx_work(wiz_full, parser_name, expect_filter_token='excellent')

        # Unmatched combination raises UserError for PDF and Excel
        wiz_empty = Wizard.create({
            'fleet_vehicle_id': demo_v2.id,
            'km_limit_filter': 'exceeded',
        })
        with self.assertRaises(UserError):
            wiz_empty.action_print_pdf()
        with self.assertRaises(UserError):
            wiz_empty.action_print_xlsx()

    def test_09_inline_print_bindings_and_qweb_pdf_renders(self):
        """All Tier A models expose inline Print bindings and render valid QWeb reports."""
        emp = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Test Drive Rep',
            'login': 'td_rep_inline',
            'email': 'td_rep_inline@example.com',
            'company_id': self.company.id,
            'company_ids': [Command.set([self.company.id])],
        })
        demo_v = self.env['fleet.vehicle'].create({
            'model_id': self.fleet_model.id,
            'vehicle_role': 'demo_test_drive',
            'license_plate': 'KL-07-TD-9901',
            'company_id': self.company.id,
        })
        test_drive = self.env['automobile.test.drive'].create({
            'lead_id': self.lead.id,
            'partner_id': self.customer.id,
            'fleet_vehicle_id': demo_v.id,
            'employee_id': emp.id,
            'location': 'Showroom Yard',
            'scheduled_start': fields.Datetime.now(),
            'scheduled_end': fields.Datetime.now() + timedelta(hours=1),
            'company_id': self.company.id,
        })
        insurance = self.env['automobile.insurance.policy'].create({
            'partner_id': self.customer.id,
            'sale_order_id': self.sale_order.id,
            'company_id': self.company.id,
            'user_id': self.user_sales.id,
            'ex_showroom_price': 1850000.0,
            'customer_amount': 45000.0,
        })
        rto = self.env['automobile.rto.registration'].create({
            'sale_order_id': self.sale_order.id,
            'partner_id': self.customer.id,
            'company_id': self.company.id,
            'rto_office': 'Ernakulam RTO',
            'road_tax_amount': 120000.0,
        })
        fancy = self.env['automobile.fancy.number'].create({
            'rto_id': rto.id,
            'fancy_requested_no': 'KL07AA0007',
            'fancy_number_fee': 25000.0,
        })
        hsrp = self.env['automobile.license.plate'].create({
            'rto_id': rto.id,
            'plate_number': 'KL07AA0007',
            'hsrp_front_laser_code': 'HSRP0001F',
            'hsrp_rear_laser_code': 'HSRP0001R',
        })
        # Also test minimal PDI without partner_id and with Quality Team (non-inspector) user
        stock_v = self.env['fleet.vehicle'].create({
            'model_id': self.fleet_model.id,
            'vehicle_role': 'showroom_stock',
            'vin_sn': 'VIN-PDI-NOPARTNER-01',
            'company_id': self.company.id,
        })
        pdi_no_partner = self.env['automobile.pdi'].with_context(skip_inspector_new_notify=True).create({
            'company_id': self.company.id,
            'fleet_vehicle_id': stock_v.id,
            'inspector_id': self.user_quality_insp.id,
            'quality_user_id': self.user_quality.id,
        })

        # Seed a child vehicle model (variant) with vendor pricing and serial/chassis/engine stock
        child_model = self.env['fleet.vehicle.model'].create({
            'name': 'Hyryder V Hybrid',
            'brand_id': self.brand.id,
            'parent_model': self.fleet_model.id,
            'vehicle_type': 'car',
            'default_fuel_type': 'gasoline',
            'transmission': 'automatic',
            'base_list_price': 1850000.0,
        })
        child_product = child_model._ensure_vehicle_product()
        vendor = self.env['res.partner'].create({'name': 'Apex Motors OEM', 'is_company': True})
        self.env['fleet.vehicle.model.vendor'].create({
            'model_id': child_model.id,
            'partner_id': vendor.id,
            'cost_price': 1625000.0,
            'delay': 7,
            'company_id': self.company.id,
        })
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.company.id)], limit=1)
        lot = self.env['stock.lot'].create({
            'product_id': child_product.id,
            'chassis_number': 'CHS-PRINT-001',
            'engine_number': 'ENG-PRINT-001',
            'company_id': self.company.id,
        })
        self.env['stock.quant'].with_context(inventory_mode=True).create({
            'product_id': child_product.id,
            'location_id': warehouse.lot_stock_id.id,
            'lot_id': lot.id,
            'inventory_quantity': 1.0,
        }).action_apply_inventory()
        child_v = self.env['fleet.vehicle'].create({
            'parent_model_id': self.fleet_model.id,
            'model_id': child_model.id,
            'vehicle_role': 'showroom_stock',
            'vin_sn': 'CHS-PRINT-001',
            'engine_number': 'ENG-PRINT-001',
            'lot_id': lot.id,
            'company_id': self.company.id,
        })

        expected_reports = [
            ('automobile_sales.action_report_trade_in_evaluation', 'automobile.trade.in', self.trade_in, self.env.user),
            ('automobile_sales.action_report_job_card_document', 'automobile.job.card', self.job_card, self.user_sales),
            ('automobile_sales.action_report_test_drive_appointment', 'automobile.test.drive', test_drive, self.user_sales),
            ('automobile_sales.action_report_pdi_certificate', 'automobile.pdi', self.pdi, self.user_quality_insp),
            ('automobile_sales.action_report_pdi_certificate', 'automobile.pdi', pdi_no_partner, self.user_quality),
            ('automobile_sales.action_report_insurance_policy', 'automobile.insurance.policy', insurance, self.user_sales),
            ('automobile_sales.action_report_rto_registration', 'automobile.rto.registration', rto, self.user_sales_mgr),
            ('automobile_sales.action_report_fancy_number', 'automobile.fancy.number', fancy, self.user_sales_mgr),
            ('automobile_sales.action_report_license_plate', 'automobile.license.plate', hsrp, self.user_sales_mgr),
            ('automobile_sales.action_report_crm_lead_enquiry', 'crm.lead', self.lead, self.user_sales),
            ('automobile_sales.action_report_fleet_vehicle_dossier', 'fleet.vehicle', demo_v, self.user_sales),
            ('automobile_sales.action_report_fleet_vehicle_dossier', 'fleet.vehicle', stock_v, self.user_admin),
            ('automobile_sales.action_report_fleet_model_spec', 'fleet.vehicle.model', self.fleet_model, self.user_sales),
        ]

        Report = self.env['ir.actions.report']
        for xmlid, model_name, record, run_user in expected_reports:
            report = self.env.ref(xmlid)
            self.assertEqual(report.model, model_name)
            self.assertEqual(report.binding_model_id.model, model_name, f'{xmlid} must bind to {model_name}')
            self.assertEqual(report.binding_type, 'report')
            if report.print_report_name:
                evaluated_name = safe_eval(report.print_report_name, {'object': record, 'time': safe_time})
                self.assertTrue(evaluated_name)
            html_bytes, ext = Report.with_user(run_user)._render_qweb_html(report.report_name, record.ids)
            self.assertEqual(ext, 'html')
            expected_text = (
                (record.license_plate or record.vin_sn or record.name)
                if model_name == 'fleet.vehicle'
                else (record.name or '')
            )
            self.assertIn(expected_text.encode(), html_bytes, f'{xmlid} HTML missing record identifier')
            rendered_bytes, fmt = Report.with_user(run_user)._render_qweb_pdf(report.report_name, record.ids)
            self.assertIn(fmt, ('pdf', 'html'))
            self.assertTrue(rendered_bytes)
            if fmt == 'pdf':
                self.assertTrue(rendered_bytes.startswith(b'%PDF'), f'{xmlid} did not render valid PDF bytes')

        # Batch multi-record print check (as triggered from List view checkbox selection)
        pdi_report = self.env.ref('automobile_sales.action_report_pdi_certificate')
        batch_html, batch_ext = Report.with_user(self.user_quality_insp)._render_qweb_html(
            pdi_report.report_name,
            (self.pdi | pdi_no_partner).ids,
        )
        self.assertEqual(batch_ext, 'html')
        self.assertIn(self.pdi.name.encode(), batch_html)
        self.assertIn(pdi_no_partner.name.encode(), batch_html)

        # Verify Vendor, Purchase Price, Serial No., Chassis No., and Engine No. appear in Vehicle & Model inline prints
        for print_xmlid, target_rec in (
            ('automobile_sales.action_report_fleet_model_spec', child_model),
            ('automobile_sales.action_report_fleet_vehicle_dossier', child_v),
        ):
            rpt = self.env.ref(print_xmlid)
            rendered, _ext = Report.with_user(self.user_sales)._render_qweb_html(rpt.report_name, target_rec.ids)
            self.assertIn(b'Apex Motors OEM', rendered)
            self.assertIn(b'CHS-PRINT-001', rendered)
            self.assertIn(b'ENG-PRINT-001', rendered)
            self.assertIn(lot.name.encode(), rendered)
