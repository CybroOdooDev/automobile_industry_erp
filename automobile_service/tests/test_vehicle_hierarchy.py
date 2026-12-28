# -*- coding: utf-8 -*-

from odoo import Command, fields
from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestAutomobileVehicleHierarchy(TransactionCase):
    """Tests for Vehicle Lifecycle Hierarchy access control, dual filtering, and tree content."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        def _make_user(login, group_ref):
            return cls.env['res.users'].with_context(no_reset_password=True).create({
                'name': login,
                'login': login,
                'email': f'{login}@example.com',
                'group_ids': [Command.set([cls.env.ref(group_ref).id])],
            })

        cls.user_fleet = _make_user('vh_fleet', 'automobile_sales.group_automobile_inventory_manager')
        cls.user_admin = _make_user('vh_admin', 'automobile_sales.group_automobile_admin')
        cls.user_advisor = _make_user('vh_advisor', 'automobile_service.automobile_service_group_advisor')
        cls.user_tech = _make_user('vh_tech', 'automobile_service.automobile_service_group_technician')
        cls.user_sales = _make_user('vh_sales', 'automobile_sales.group_automobile_salesperson')

        cls.customer_a = cls.env['res.partner'].create({
            'name': 'Hierarchy Customer A',
            'email': 'cust.a@example.com',
            'phone': '+91-9000011111',
        })
        cls.customer_b = cls.env['res.partner'].create({
            'name': 'Hierarchy Customer B',
            'email': 'cust.b@example.com',
            'phone': '+91-9000022222',
        })

        cls.brand = cls.env['fleet.vehicle.model.brand'].create({'name': 'TestBrand'})
        cls.model = cls.env['fleet.vehicle.model'].create({
            'name': 'TestSedan',
            'brand_id': cls.brand.id,
        })

        cls.veh_a1 = cls.env['fleet.vehicle'].create({
            'model_id': cls.model.id,
            'vin_sn': 'VINVH000000000001',
            'license_plate': 'KL01VH0001',
            'driver_id': cls.customer_a.id,
        })
        cls.veh_a2 = cls.env['fleet.vehicle'].create({
            'model_id': cls.model.id,
            'vin_sn': 'VINVH000000000002',
            'license_plate': 'KL01VH0002',
            'driver_id': cls.customer_a.id,
        })
        cls.veh_b1 = cls.env['fleet.vehicle'].create({
            'model_id': cls.model.id,
            'vin_sn': 'VINVH000000000003',
            'license_plate': 'KL01VH0003',
            'driver_id': cls.customer_b.id,
        })

        cls.product = cls.env['product.product'].create({
            'name': 'TestSedan Variant',
            'type': 'consu',
            'list_price': 1000000.0,
        })

        cls.so_a1 = cls.env['sale.order'].create({
            'partner_id': cls.customer_a.id,
            'fleet_vehicle_id': cls.veh_a1.id,
            'order_line': [
                Command.create({
                    'product_id': cls.product.id,
                    'product_uom_qty': 1.0,
                    'price_unit': 1000000.0,
                }),
            ],
        })

        cls.insurer = cls.env['res.partner'].create({'name': 'Test Insurer Co'})
        cls.insurance_a1 = cls.env['automobile.insurance.policy'].create({
            'sale_order_id': cls.so_a1.id,
            'fleet_vehicle_id': cls.veh_a1.id,
            'partner_id': cls.customer_a.id,
            'insurance_company_id': cls.insurer.id,
            'policy_number': 'POL-VH-001',
            'start_date': fields.Date.today(),
        })

        cls.rto_a1 = cls.env['automobile.rto.registration'].create({
            'sale_order_id': cls.so_a1.id,
            'fleet_vehicle_id': cls.veh_a1.id,
            'partner_id': cls.customer_a.id,
            'rto_office': 'KL-01 Trivandrum',
            'perm_reg_no': 'KL01VH0001',
            'is_fancy_number': True,
        })
        cls.fancy_a1 = cls.rto_a1.fancy_number_id
        cls.fancy_a1.write({
            'fancy_requested_no': '0001',
            'fancy_number_fee': 25000.0,
            'state': 'requested',
        })

        cls.sjc_a1 = cls.env['automobile.service.job.card'].create({
            'partner_id': cls.customer_a.id,
            'fleet_vehicle_id': cls.veh_a1.id,
        })

    def test_01_access_control(self):
        Hierarchy = self.env['automobile.vehicle.hierarchy']
        # Allowed users
        for user in (self.user_fleet, self.user_admin):
            res = Hierarchy.with_user(user).search_customers('Hierarchy Customer A')
            self.assertTrue(res)

        # Blocked users
        for user in (self.user_advisor, self.user_tech, self.user_sales):
            with self.assertRaises(AccessError):
                Hierarchy.with_user(user).search_customers('Hierarchy')
            with self.assertRaises(AccessError):
                Hierarchy.with_user(user).search_vehicles('')
            with self.assertRaises(AccessError):
                Hierarchy.with_user(user).get_hierarchy_data(vehicle_id=self.veh_a1.id)

    def test_02_dual_filtering(self):
        Hierarchy = self.env['automobile.vehicle.hierarchy'].with_user(self.user_fleet)

        # 1. Vehicle search without customer returns all vehicles
        all_vehs = Hierarchy.search_vehicles('VINVH00000000000', partner_id=False)
        all_ids = {v['id'] for v in all_vehs}
        self.assertIn(self.veh_a1.id, all_ids)
        self.assertIn(self.veh_a2.id, all_ids)
        self.assertIn(self.veh_b1.id, all_ids)

        # 2. Vehicle search with Customer A returns only Customer A's 2 vehicles
        cust_a_vehs = Hierarchy.search_vehicles('', partner_id=self.customer_a.id)
        cust_a_ids = {v['id'] for v in cust_a_vehs}
        self.assertEqual(cust_a_ids, {self.veh_a1.id, self.veh_a2.id})

        # 3. Customer A selected without vehicle -> shows all 2 vehicle trees
        data_all = Hierarchy.get_hierarchy_data(partner_id=self.customer_a.id, vehicle_id=False)
        self.assertEqual(data_all['customer_node']['res_id'], self.customer_a.id)
        self.assertEqual({t['vehicle_id'] for t in data_all['trees']}, {self.veh_a1.id, self.veh_a2.id})

        # 4. Customer A + specific vehicle veh_a1 -> shows only veh_a1 tree
        data_one = Hierarchy.get_hierarchy_data(partner_id=self.customer_a.id, vehicle_id=self.veh_a1.id)
        self.assertEqual([t['vehicle_id'] for t in data_one['trees']], [self.veh_a1.id])

        # 5. Vehicle veh_b1 selected without customer -> resolves Customer B and veh_b1
        data_b = Hierarchy.get_hierarchy_data(partner_id=False, vehicle_id=self.veh_b1.id)
        self.assertEqual(data_b['customer_node']['res_id'], self.customer_b.id)
        self.assertEqual([t['vehicle_id'] for t in data_b['trees']], [self.veh_b1.id])

    def test_03_tree_nodes_and_clickable_records(self):
        Hierarchy = self.env['automobile.vehicle.hierarchy'].with_user(self.user_admin)
        data = Hierarchy.get_hierarchy_data(partner_id=self.customer_a.id, vehicle_id=self.veh_a1.id)
        tree = data['trees'][0]
        branches = {b['key']: b for b in tree['branches']}

        # Branch D: Sales Order, Insurance, RTO, Fancy Number
        d_nodes = branches['D']['nodes']
        d_models = {n['res_model']: n for n in d_nodes}
        self.assertIn('sale.order', d_models)
        self.assertIn('automobile.insurance.policy', d_models)
        self.assertIn('automobile.rto.registration', d_models)

        rto_node = d_models['automobile.rto.registration']
        rto_child_models = {c['res_model'] for c in rto_node['children']}
        self.assertIn('automobile.fancy.number', rto_child_models)

        # Branch E: Service Job Card
        e_models = {n['res_model'] for n in branches['E']['nodes']}
        self.assertIn('automobile.service.job.card', e_models)

        # Every node in D and E has res_model and res_id
        for branch in tree['branches']:
            for node in branch['nodes']:
                self.assertTrue(node['res_model'] and node['res_id'], f'Missing clickable record on {node}')
