# -*- coding: utf-8 -*-

from datetime import timedelta

from odoo import Command, fields
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestAutomobileDashboard(TransactionCase):
    """Test Dealership Overview dashboard metrics, filters, recommendations, drill-downs, and role visibility."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.today = fields.Date.context_today(cls)
        cls.now = fields.Datetime.now()

        def _make_user(login, group_xmlid):
            return cls.env['res.users'].with_context(no_reset_password=True).create({
                'name': login,
                'login': login,
                'email': f'{login}@example.com',
                'group_ids': [Command.set([cls.env.ref(f'automobile_sales.{group_xmlid}').id])],
            })

        cls.user_sales_1 = _make_user('dash_sales_1', 'group_automobile_salesperson')
        cls.user_sales_2 = _make_user('dash_sales_2', 'group_automobile_salesperson')
        cls.user_sales_mgr = _make_user('dash_sales_mgr', 'group_automobile_sales_manager')
        cls.user_trade_emp = _make_user('dash_trade_emp', 'group_trade_employee')
        cls.user_trade_insp = _make_user('dash_trade_insp', 'group_trade_in_inspector')
        cls.user_quality = _make_user('dash_quality', 'group_quality_team')
        cls.user_quality_insp = _make_user('dash_quality_insp', 'group_quality_inspector')
        cls.user_rto = _make_user('dash_rto', 'group_rto_registration')
        cls.user_fleet = _make_user('dash_fleet', 'group_automobile_inventory_manager')
        cls.user_admin = _make_user('dash_admin', 'group_automobile_admin')

        cls.customer = cls.env['res.partner'].create({'name': 'Dashboard Buyer', 'email': 'dbuyer@example.com'})
        cls.brand = cls.env['fleet.vehicle.model.brand'].create({'name': 'DashBrand'})
        cls.vtype_car = cls.env.ref('automobile_sales.vehicle_type_car')
        cls.cat_suv = cls.env['fleet.vehicle.model.category'].create({'name': 'Dash SUV'})
        cls.cat_sedan = cls.env['fleet.vehicle.model.category'].create({'name': 'Dash Sedan'})

        cls.parent_suv = cls.env['fleet.vehicle.model'].create({
            'name': 'DashCreta',
            'brand_id': cls.brand.id,
            'vehicle_type_model_id': cls.vtype_car.id,
            'category_id': cls.cat_suv.id,
        })
        cls.var_suv = cls.env['fleet.vehicle.model'].create({
            'name': 'DashCreta SX',
            'parent_model': cls.parent_suv.id,
            'category_id': cls.cat_suv.id,
            'base_list_price': 1500000.0,
        })
        cls.parent_sedan = cls.env['fleet.vehicle.model'].create({
            'name': 'DashVerna',
            'brand_id': cls.brand.id,
            'vehicle_type_model_id': cls.vtype_car.id,
            'category_id': cls.cat_sedan.id,
        })
        cls.var_sedan = cls.env['fleet.vehicle.model'].create({
            'name': 'DashVerna Turbo',
            'parent_model': cls.parent_sedan.id,
            'category_id': cls.cat_sedan.id,
            'base_list_price': 1200000.0,
        })

        # Showroom & Demo Fleet Units
        cls.stock_suv = cls.env['fleet.vehicle'].create({
            'model_id': cls.var_suv.id,
            'category_id': cls.cat_suv.id,
            'vehicle_role': 'showroom_stock',
            'company_id': cls.company.id,
        })
        cls.demo_sedan = cls.env['fleet.vehicle'].create({
            'model_id': cls.var_sedan.id,
            'category_id': cls.cat_sedan.id,
            'vehicle_role': 'demo_test_drive',
            'license_plate': 'KL-07-DSH-1',
            'odometer': 500.0,
            'company_id': cls.company.id,
        })

        # Enquiries + Job Cards + Test Drive (KM Limit Exceeded)
        cls.lead_1 = cls.env['crm.lead'].create({
            'name': 'Dash Lead 1',
            'partner_id': cls.customer.id,
            'user_id': cls.user_sales_1.id,
            'parent_fleet_model_id': cls.parent_suv.id,
            'fleet_model_id': cls.var_suv.id,
            'vehicle_product_id': cls.var_suv.product_id.id,
            'company_id': cls.company.id,
        })
        cls.lead_2 = cls.env['crm.lead'].create({
            'name': 'Dash Lead 2',
            'partner_id': cls.customer.id,
            'user_id': cls.user_sales_2.id,
            'parent_fleet_model_id': cls.parent_sedan.id,
            'fleet_model_id': cls.var_sedan.id,
            'vehicle_product_id': cls.var_sedan.product_id.id,
            'company_id': cls.company.id,
        })
        cls.emp_1 = cls.env['hr.employee'].create({
            'name': 'Dash Rep 1',
            'user_id': cls.user_sales_1.id,
            'company_id': cls.company.id,
        })
        cls.test_drive_exc = cls.env['automobile.test.drive'].create({
            'partner_id': cls.customer.id,
            'lead_id': cls.lead_1.id,
            'fleet_vehicle_id': cls.demo_sedan.id,
            'employee_id': cls.emp_1.id,
            'scheduled_start': cls.now,
            'scheduled_end': cls.now + timedelta(hours=1),
            'start_odometer': 500.0,
            'km_limit': 10.0,
            'end_odometer': 520.0,
            'state': 'done',
            'company_id': cls.company.id,
        })

        # Sales Orders: 1 confirmed + 1 pending manager approval
        cls.so_confirmed = cls.env['sale.order'].create({
            'partner_id': cls.customer.id,
            'user_id': cls.user_sales_1.id,
            'parent_fleet_model_id': cls.parent_suv.id,
            'fleet_model_id': cls.var_suv.id,
            'vehicle_product_id': cls.var_suv.product_id.id,
            'company_id': cls.company.id,
            'order_line': [
                Command.create({
                    'product_id': cls.var_suv.product_id.id,
                    'product_uom_qty': 1.0,
                    'price_unit': 1500000.0,
                }),
            ],
        })
        cls.so_confirmed.sudo().write({
            'manager_approval_state': 'approved',
            'customer_approval_state': 'accepted',
        })
        cls.so_confirmed.action_confirm()

        cls.so_pending = cls.env['sale.order'].create({
            'partner_id': cls.customer.id,
            'user_id': cls.user_sales_2.id,
            'parent_fleet_model_id': cls.parent_sedan.id,
            'fleet_model_id': cls.var_sedan.id,
            'vehicle_product_id': cls.var_sedan.product_id.id,
            'company_id': cls.company.id,
            'order_line': [
                Command.create({
                    'product_id': cls.var_sedan.product_id.id,
                    'product_uom_qty': 1.0,
                    'price_unit': 1200000.0,
                }),
            ],
        })
        cls.so_pending.sudo().write({'manager_approval_state': 'pending'})

        # Operational action queue items: Submitted Trade-In, Overdue PDI, Pending Insurance, RTO Road Tax + Plate + Expiring Fancy
        cls.trade_in_sub = cls.env['automobile.trade.in'].create({
            'partner_id': cls.customer.id,
            'trade_in_brand': 'Maruti',
            'trade_in_model': 'Swift',
            'vehicle_year': '2020',
            'registration_number': 'KL07TR1001',
            'odometer_km': 20000.0,
            'trade_employee_id': cls.user_trade_emp.id,
            'inspector_id': cls.user_trade_insp.id,
            'assessed_value': 450000.0,
            'state': 'submitted',
            'company_id': cls.company.id,
        })

        cls.pdi_overdue = cls.so_confirmed.pdi_id or cls.env['automobile.pdi'].with_context(skip_inspector_new_notify=True).create({
            'sale_order_id': cls.so_confirmed.id,
            'fleet_model_id': cls.var_suv.id,
            'quality_user_id': cls.user_quality.id,
            'inspector_id': cls.user_quality_insp.id,
            'inspection_deadline': cls.now - timedelta(days=1),
            'company_id': cls.company.id,
        })
        cls.pdi_overdue.sudo().with_context(skip_state_lock=True).write({
            'quality_user_id': cls.user_quality.id,
            'inspector_id': cls.user_quality_insp.id,
            'inspection_deadline': cls.now - timedelta(days=1),
            'state': 'submitted',
        })
        cls.so_confirmed.sudo().write({'pdi_id': cls.pdi_overdue.id})

        cls.ins_partner = cls.env['res.partner'].create({
            'name': 'Dash Insurer Partner',
            'is_company': True,
        })
        cls.ins_company = cls.env['automobile.vehicle.insurance'].create({
            'insurance_company_id': cls.ins_partner.id,
            'company_id': cls.company.id,
        })
        cls.ins_line = cls.env['automobile.vehicle.insurance.line'].create({
            'insurance_id': cls.ins_company.id,
            'vehicle_type_id': cls.vtype_car.id,
            'insurance_type': 'bumper_to_bumper',
            'rate_pct': 3.5,
        })
        cls.ins_policy = cls.so_confirmed.insurance_policy_id or cls.env['automobile.insurance.policy'].create({
            'sale_order_id': cls.so_confirmed.id,
            'partner_id': cls.customer.id,
            'insurance_line_id': cls.ins_line.id,
            'state': 'requested',
            'company_id': cls.company.id,
        })
        cls.ins_policy.sudo().with_context(skip_state_lock=True).write({'state': 'requested'})
        cls.so_confirmed.sudo().write({'insurance_policy_id': cls.ins_policy.id})

        cls.ins_policy_sp2 = cls.env['automobile.insurance.policy'].with_user(cls.user_sales_2).create({
            'sale_order_id': cls.so_pending.id,
            'partner_id': cls.customer.id,
            'insurance_line_id': cls.ins_line.id,
            'company_id': cls.company.id,
        })
        cls.ins_policy_sp2.sudo().with_context(skip_state_lock=True).write({'state': 'requested'})

        cls.rto = cls.so_confirmed.rto_id or cls.env['automobile.rto.registration'].create({
            'sale_order_id': cls.so_confirmed.id,
            'road_tax_payment_state': 'requested',
            'state': 'submitted',
            'company_id': cls.company.id,
        })
        cls.rto.sudo().with_context(skip_state_lock=True).write({
            'road_tax_payment_state': 'requested',
            'state': 'submitted',
        })
        cls.so_confirmed.sudo().write({'rto_id': cls.rto.id})
        cls.plate = cls.rto.license_plate_id or cls.env['automobile.license.plate'].create({
            'rto_id': cls.rto.id,
            'state': 'not_ordered',
            'company_id': cls.company.id,
        })
        cls.plate.sudo().with_context(skip_state_lock=True).write({'state': 'not_ordered'})
        cls.fancy = cls.rto.fancy_number_id or cls.env['automobile.fancy.number'].create({
            'rto_id': cls.rto.id,
            'fancy_requested_no': '0007',
            'fancy_allotment_expiry': cls.today + timedelta(days=2),
            'state': 'auction_pending',
        })
        cls.fancy.sudo().with_context(skip_state_lock=True).write({
            'fancy_allotment_expiry': cls.today + timedelta(days=2),
            'state': 'auction_pending',
        })

    def test_01_dashboard_admin_payload_recommendations_and_drilldowns(self):
        """Dealership Admin gets full KPIs, 6m trend, all charts (including PDI & Trade-In), and valid drill-downs."""
        Dash = self.env['automobile.dashboard'].with_user(self.user_admin)
        data = Dash.get_dashboard_data({'period': 'this_month'})

        self.assertTrue(data['role']['is_manager'])
        self.assertTrue(data['role']['is_admin'])
        kpi_map = {k['key']: k for k in data['kpis']}
        self.assertEqual(
            set(kpi_map.keys()),
            {'enquiries', 'test_drives', 'sales_orders', 'order_value', 'deliveries', 'pending_actions'},
        )
        self.assertGreaterEqual(int(kpi_map['enquiries']['value']), 2)
        self.assertGreaterEqual(int(kpi_map['sales_orders']['value']), 1)
        self.assertIn('KM exceeded', kpi_map['test_drives']['sub_text'])

        # Excluded items per user confirmation: no monthly sales targets or insurance expiry reminders
        raw_str = str(data)
        self.assertNotIn('monthly_target', raw_str)
        self.assertNotIn('insurance_expiry', raw_str)

        # Charts present and valid for Admin
        charts = data['charts']
        self.assertEqual(len(charts['orders_vs_deliveries']['labels']), 6)
        self.assertEqual(len(charts['sales_funnel']['labels']), 6)
        self.assertEqual(charts['quotation_stages']['center_label'], 'quotations')
        self.assertEqual(charts['pdi_status']['center_label'], 'pass rate')
        self.assertIn('Demo fleet', charts['stock_by_category']['labels'])
        self.assertTrue(charts['trade_in_by_state'])

        # Delivery readiness contains our active order with Salesperson, PDI, Insurance, RTO, Delivery, Payment
        readiness_map = {r['name']: r for r in data['delivery_readiness']}
        self.assertIn(self.so_confirmed.name, readiness_map)
        self.assertEqual(readiness_map[self.so_confirmed.name]['salesperson_name'], self.user_sales_1.name)
        self.assertTrue(readiness_map[self.so_confirmed.name]['pdi'])
        self.assertEqual(readiness_map[self.so_confirmed.name]['payment']['label'], 'Unpaid')

        # Action Queue contains recommended operational alerts
        queue_items = {q['item']: q for q in data['action_queue']}
        for expected_item in (
            'Quotation approvals',
            'Road tax payment approvals',
            'Requested insurance policies',
            'Trade-ins to review',
            'PDIs to pass or fail',
            'Overdue PDI inspections',
            'HSRP plates not ordered',
            'Fancy numbers expiring',
            'Test drives exceeding KM limit',
        ):
            self.assertIn(expected_item, queue_items)
            self.assertGreaterEqual(queue_items[expected_item]['count'], 1)
        self.assertGreaterEqual(queue_items['Requested insurance policies']['count'], 2)

        # Verify all drill-down domains execute cleanly without error
        for kpi in data['kpis']:
            act = kpi['action']
            self.assertIsInstance(self.env[act['res_model']].search_count(act['domain']), int)
        for q in data['action_queue']:
            act = q['action']
            self.assertIsInstance(self.env[act['res_model']].search_count(act['domain']), int)

    def test_02_dashboard_filters_period_salesperson_category_model_and_variant(self):
        """Filters for period, salesperson, category, fleet model, and variant narrow dashboard figures cleanly."""
        Dash = self.env['automobile.dashboard'].with_user(self.user_sales_mgr)

        # Salesperson filter isolates sales_1 vs sales_2
        d_sp1 = Dash.get_dashboard_data({'period': 'this_month', 'salesperson_id': self.user_sales_1.id})
        kpi_sp1 = {k['key']: k for k in d_sp1['kpis']}
        self.assertEqual(int(kpi_sp1['sales_orders']['value']), 1)

        # Category filter isolates Dash SUV stock (1 showroom_stock)
        d_suv = Dash.get_dashboard_data({'period': 'this_month', 'category_id': self.cat_suv.id})
        stock_suv = d_suv['charts']['stock_by_category']
        self.assertIn('Dash SUV', stock_suv['labels'])
        idx = stock_suv['labels'].index('Dash SUV')
        self.assertEqual(stock_suv['data'][idx], 1)

        # Fleet Model + Vehicle Variant extra filters for Sales Manager
        self.assertFalse(d_suv['filter_options']['vehicle_variants'])
        d_model = Dash.get_dashboard_data({'period': 'this_month', 'vehicle_model_id': self.parent_suv.id})
        model_opts = {m['id'] for m in d_model['filter_options']['fleet_models']}
        var_opts = {v['id'] for v in d_model['filter_options']['vehicle_variants']}
        self.assertIn(self.parent_suv.id, model_opts)
        self.assertIn(self.var_suv.id, var_opts)
        self.assertNotIn(self.var_sedan.id, var_opts)
        self.assertEqual(int({k['key']: k for k in d_model['kpis']}['enquiries']['value']), 1)
        self.assertEqual(int({k['key']: k for k in d_model['kpis']}['sales_orders']['value']), 1)

        d_var = Dash.get_dashboard_data({
            'period': 'this_month',
            'vehicle_model_id': self.parent_suv.id,
            'vehicle_variant_id': self.var_suv.id,
        })
        self.assertEqual(int({k['key']: k for k in d_var['kpis']}['sales_orders']['value']), 1)
        self.assertEqual(d_var['charts']['stock_by_category']['data'], [1])

        # Period = last_month excludes today's new orders while keeping active action_queue
        d_last = Dash.get_dashboard_data({'period': 'last_month', 'salesperson_id': self.user_sales_1.id})
        kpi_last = {k['key']: k for k in d_last['kpis']}
        self.assertEqual(int(kpi_last['sales_orders']['value']), 0)
        self.assertGreater(int(kpi_last['pending_actions']['value']), 0)

    def test_03_dashboard_role_based_visibility_no_sudo(self):
        """Strict role visibility: Salesperson (Sales+Deliveries+Own Ins), Sales Manager (no PDI/Trade), Ops isolated."""
        roles_and_users = [
            ('salesperson', self.user_sales_1),
            ('sales_mgr', self.user_sales_mgr),
            ('trade_emp', self.user_trade_emp),
            ('trade_insp', self.user_trade_insp),
            ('quality', self.user_quality),
            ('quality_insp', self.user_quality_insp),
            ('rto', self.user_rto),
            ('fleet', self.user_fleet),
            ('admin', self.user_admin),
        ]
        for role_tag, user in roles_and_users:
            payload = self.env['automobile.dashboard'].with_user(user).get_dashboard_data({'period': 'this_month'})
            charts = payload['charts']
            queue_map = {q['item']: q for q in payload['action_queue']}
            kpi_keys = {k['key'] for k in payload['kpis']}

            if role_tag == 'salesperson':
                self.assertTrue(payload['role']['salesperson_restricted'])
                self.assertFalse(payload['filter_options']['salespersons'])
                self.assertFalse(payload['filter_options']['fleet_models'])
                # Sees Sales, own Deliveries, and own Requested Insurance
                self.assertEqual(kpi_keys, {'enquiries', 'test_drives', 'sales_orders', 'order_value', 'deliveries', 'pending_actions'})
                self.assertTrue(charts['orders_vs_deliveries'])
                self.assertTrue(charts['sales_funnel'])
                self.assertTrue(charts['quotation_stages'])
                self.assertIn('Requested insurance policies', queue_map)
                self.assertEqual(queue_map['Requested insurance policies']['count'], 1)
                self.assertIn('Orders awaiting customer payment', queue_map)
                # Delivery readiness excludes PDI & RTO columns for Salesperson
                self.assertFalse(payload['role']['readiness_columns']['show_pdi'])
                self.assertFalse(payload['role']['readiness_columns']['show_rto'])
                self.assertTrue(payload['role']['readiness_columns']['show_insurance'])
                self.assertTrue(payload['role']['readiness_columns']['show_delivery'])
                # Must NOT see Insurance manager/RTO/PDI/Trade/Stock
                self.assertFalse(charts['pdi_status'])
                self.assertFalse(charts['rto_pipeline'])
                self.assertFalse(charts['stock_by_category'])
                self.assertFalse(charts['orders_by_salesperson'])
                self.assertFalse(charts['trade_in_by_state'])
                self.assertNotIn('Quotation approvals', queue_map)
            elif role_tag == 'sales_mgr':
                self.assertTrue(payload['role']['is_manager'])
                self.assertTrue(payload['filter_options']['fleet_models'])
                # Sees Sales, all Insurance, RTO, Stock graph, Deliveries
                self.assertTrue(charts['stock_by_category'])
                self.assertTrue(charts['rto_pipeline'])
                self.assertTrue(charts['orders_by_salesperson'])
                self.assertGreaterEqual(queue_map['Requested insurance policies']['count'], 2)
                self.assertIn('Quotation approvals', queue_map)
                # Must NOT see PDI or Trade-In
                self.assertFalse(charts['pdi_status'])
                self.assertFalse(charts['trade_in_by_state'])
                self.assertFalse(payload['role']['readiness_columns']['show_pdi'])
                self.assertNotIn('PDIs to pass or fail', queue_map)
                self.assertNotIn('Overdue PDI inspections', queue_map)
                self.assertNotIn('Trade-ins to review', queue_map)
            elif role_tag == 'trade_emp':
                self.assertTrue(charts['trade_in_by_state'])
                self.assertIn('Trade-ins pending inspection', queue_map)
                self.assertNotIn('Trade-ins to review', queue_map)
                self.assertEqual(kpi_keys, {'pending_actions'})
                self.assertFalse(charts['orders_vs_deliveries'])
                self.assertFalse(charts['pdi_status'])
            elif role_tag == 'trade_insp':
                self.assertTrue(charts['trade_in_by_state'])
                self.assertIn('Trade-ins to review', queue_map)
                self.assertEqual(kpi_keys, {'pending_actions'})
                self.assertFalse(charts['orders_vs_deliveries'])
            elif role_tag == 'quality':
                self.assertTrue(charts['pdi_status'])
                self.assertIn('Assigned PDIs to inspect', queue_map)
                self.assertIn('Overdue PDI inspections', queue_map)
                self.assertNotIn('PDIs to pass or fail', queue_map)
                self.assertEqual(kpi_keys, {'pending_actions'})
                self.assertFalse(charts['orders_vs_deliveries'])
            elif role_tag == 'quality_insp':
                self.assertTrue(charts['pdi_status'])
                self.assertIn('PDIs to pass or fail', queue_map)
                self.assertEqual(kpi_keys, {'pending_actions'})
                self.assertFalse(charts['orders_vs_deliveries'])
            elif role_tag == 'rto':
                self.assertTrue(charts['rto_pipeline'])
                self.assertIn('HSRP plates not ordered', queue_map)
                self.assertIn('RC books pending issue', queue_map)
                self.assertEqual(kpi_keys, {'pending_actions'})
                self.assertFalse(charts['orders_vs_deliveries'])
            elif role_tag == 'fleet':
                self.assertTrue(charts['stock_by_category'])
                self.assertEqual(kpi_keys, {'deliveries', 'pending_actions'})
                self.assertFalse(charts['orders_vs_deliveries'])
                self.assertFalse(charts['pdi_status'])

        # Verify client action and first menu item registration
        action = self.env.ref('automobile_sales.action_automobile_dashboard')
        self.assertEqual(action.tag, 'automobile_sales.dashboard')
        menu = self.env.ref('automobile_sales.menu_auto_dashboard')
        root = self.env.ref('automobile_sales.menu_automobile_sales_root')
        self.assertEqual(menu.parent_id, root)
        self.assertEqual(menu.sequence, 5)
