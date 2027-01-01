# -*- coding: utf-8 -*-

from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestSection5NegativeValidations(TransactionCase):
    """Automated verification for Section 5: Data that must be rejected."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.brand = cls.env['fleet.vehicle.model.brand'].create({'name': 'NegTestBrand'})
        cls.vtype_car = cls.env.ref('automobile_sales.vehicle_type_car')
        cls.vtype_bike = cls.env.ref('automobile_sales.vehicle_type_bike')
        cls.cat_xuv = cls.env.ref('automobile_sales.demo_category_xuv')

        cls.parent_model = cls.env['fleet.vehicle.model'].create({
            'name': 'NegParent',
            'brand_id': cls.brand.id,
            'vehicle_type': 'car',
            'vehicle_type_model_id': cls.vtype_car.id,
        })
        cls.child_model = cls.env['fleet.vehicle.model'].create({
            'name': 'NegVariant',
            'parent_model': cls.parent_model.id,
            'brand_id': cls.brand.id,
            'vehicle_type': 'car',
            'vehicle_type_model_id': cls.vtype_car.id,
            'category_id': cls.cat_xuv.id,
            'base_list_price': 1000000.0,
            'customization_possible': True,
        })
        cls.customer = cls.env['res.partner'].create({
            'name': 'Neg Customer',
            'email': 'neg@customer.example.com',
            'phone': '+91-9000011111',
            'street': '1 Test Rd',
            'city': 'Kochi',
        })
        cls.customer_other = cls.env['res.partner'].create({
            'name': 'Other Customer',
            'email': 'other@customer.example.com',
            'phone': '+91-9000022222',
        })
        cls.insurer = cls.env['res.partner'].create({
            'name': 'Neg Insurer',
            'is_company': True,
            'is_insurance_company': True,
        })
        cls.ins_partner = cls.env['automobile.vehicle.insurance'].create({
            'insurance_company_id': cls.insurer.id,
            'partnership_rate': 10.0,
        })
        cls.cov_comp = cls.env.ref('automobile_sales.insurance_coverage_comprehensive')
        cls.ins_line = cls.env['automobile.vehicle.insurance.line'].create({
            'insurance_id': cls.ins_partner.id,
            'vehicle_type_id': cls.vtype_car.id,
            'coverage_type_id': cls.cov_comp.id,
            'insurance_type': 'comprehensive',
            'min_years': '1',
            'rate_pct': 2.5,
        })

    def test_01_model_and_product_rejections(self):
        # Child price of 0 rejected
        with self.assertRaises(ValidationError):
            self.env['fleet.vehicle.model'].create({
                'name': 'ZeroPrice',
                'parent_model': self.parent_model.id,
                'brand_id': self.brand.id,
                'vehicle_type': 'car',
                'base_list_price': 0.0,
            })

        # Negative capacity rejected
        with self.assertRaises(ValidationError):
            self.env['fleet.vehicle.model'].create({
                'name': 'NegCap',
                'brand_id': self.brand.id,
                'vehicle_type': 'car',
                'fuel_capacity': -10.0,
            })

        # Parent loop rejected
        with self.assertRaises(ValidationError):
            self.parent_model.write({'parent_model': self.child_model.id})

        # Product both vehicle and accessory rejected
        with self.assertRaises(ValidationError):
            self.env['product.product'].with_context(allow_vehicle_product_create=True).create({
                'name': 'Bad Both Product',
                'type': 'consu',
                'is_vehicle': True,
                'is_vehicle_accessory': True,
            })

        # Second product on one child model rejected
        with self.assertRaises(ValidationError):
            self.env['product.product'].with_context(allow_vehicle_product_create=True).create({
                'name': 'Duplicate Vehicle Product',
                'type': 'consu',
                'is_storable': True,
                'tracking': 'serial',
                'is_vehicle': True,
                'fleet_model_id': self.child_model.id,
            })

    def test_02_serial_and_vehicle_rejections(self):
        product = self.child_model.product_id
        # Chassis equal to engine rejected
        with self.assertRaises(ValidationError):
            self.env['stock.lot'].create({
                'name': 'SAME123456',
                'product_id': product.id,
                'chassis_number': 'SAME123456',
                'engine_number': 'SAME123456',
            })

        self.env['stock.lot'].create({
            'name': 'CHASSIS001',
            'product_id': product.id,
            'chassis_number': 'CHASSIS001',
            'engine_number': 'ENGINE001',
        })
        # Duplicate chassis rejected
        with self.assertRaises(ValidationError):
            self.env['stock.lot'].create({
                'name': 'CHASSIS001-DUP',
                'product_id': product.id,
                'chassis_number': 'CHASSIS001',
                'engine_number': 'ENGINE002',
            })

    def test_03_job_card_and_trade_in_rejections(self):
        acc = self.env['product.product'].create({
            'name': 'Disallowed Spoiler',
            'type': 'consu',
            'is_vehicle_accessory': True,
            'list_price': 5000.0,
        })
        # Disallowed accessory on job card rejected
        jc = self.env['automobile.job.card'].create({
            'partner_id': self.customer.id,
            'parent_fleet_model_id': self.parent_model.id,
            'fleet_model_id': self.child_model.id,
        })
        with self.assertRaises(ValidationError):
            self.env['automobile.job.card.line'].create({
                'job_card_id': jc.id,
                'product_id': acc.id,
                'name': acc.name,
                'quantity': 1.0,
                'price_unit': 5000.0,
            })

        # Negative odometer on trade-in rejected
        with self.assertRaises(ValidationError):
            self.env['automobile.trade.in'].create({
                'partner_id': self.customer.id,
                'trade_in_brand': 'Honda',
                'trade_in_model': 'City',
                'vehicle_year': '2020',
                'registration_number': 'KL-07-XX-1111',
                'odometer_km': -50.0,
            })

        # Job card of another customer on trade-in rejected
        with self.assertRaises(ValidationError):
            self.env['automobile.trade.in'].create({
                'partner_id': self.customer_other.id,
                'job_card_id': jc.id,
                'trade_in_brand': 'Honda',
                'trade_in_model': 'City',
                'vehicle_year': '2020',
                'registration_number': 'KL-07-XX-2222',
            })

    def test_04_insurance_test_drive_and_fancy_rejections(self):
        # Insurance rate outside 0 to 100 rejected
        with self.assertRaises(ValidationError):
            self.env['automobile.vehicle.insurance.line'].create({
                'insurance_id': self.ins_partner.id,
                'vehicle_type_id': self.vtype_car.id,
                'coverage_type_id': self.cov_comp.id,
                'insurance_type': 'comprehensive',
                'min_years': '1',
                'rate_pct': 120.0,
            })

        # Policy for delivered vehicle (expiry before start) rejected
        delivered = self.env['fleet.vehicle'].create({
            'parent_model_id': self.parent_model.id,
            'model_id': self.child_model.id,
            'product_id': self.child_model.product_id.id,
            'vehicle_role': 'customer_sold',
            'state_id': self.env.ref('automobile_sales.fleet_vehicle_state_delivered').id,
            'customer_id': self.customer.id,
            'vin_sn': 'NEGDELIVERED001',
            'engine_number': 'NEGENG001',
            'license_plate': 'KL-07-NG-0001',
        })
        today = fields.Date.today()
        with self.assertRaises(ValidationError):
            self.env['automobile.insurance.policy'].create({
                'partner_id': self.customer.id,
                'fleet_vehicle_id': delivered.id,
                'insurance_company_id': self.insurer.id,
                'insurance_line_id': self.ins_line.id,
                'start_date': today,
                'expiry_date': today - timedelta(days=5),
            })

        # Test drive end before start rejected
        demo_car = self.env['fleet.vehicle'].create({
            'parent_model_id': self.parent_model.id,
            'model_id': self.child_model.id,
            'product_id': self.child_model.product_id.id,
            'vehicle_role': 'demo_test_drive',
            'state_id': self.env.ref('automobile_sales.fleet_vehicle_state_demo').id,
            'vin_sn': 'NEGDEMO001',
            'engine_number': 'NEGDEMOENG001',
            'license_plate': 'KL-07-TD-9991',
            'odometer': 500.0,
        })
        now = fields.Datetime.now()
        with self.assertRaises(ValidationError):
            self.env['automobile.test.drive'].create({
                'partner_id': self.customer.id,
                'fleet_vehicle_id': demo_car.id,
                'employee_id': self.env.user.id,
                'location': 'Showroom',
                'scheduled_start': now + timedelta(hours=2),
                'scheduled_end': now + timedelta(hours=1),
            })
