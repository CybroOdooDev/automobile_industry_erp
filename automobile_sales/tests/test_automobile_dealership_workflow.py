# -*- coding: utf-8 -*-

import base64
from datetime import timedelta
import re

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tests.common import HttpCase, TransactionCase


@tagged('post_install', '-at_install')
class TestAutomobileDealershipWorkflow(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.test_drive_km_limit = 15.0

        def _make_user(login, group_xmlid):
            return cls.env['res.users'].with_context(no_reset_password=True).create({
                'name': login,
                'login': login,
                'email': f'{login}@example.com',
                'group_ids': [Command.set([cls.env.ref(f'automobile_sales.{group_xmlid}').id])],
            })

        cls.user_sales = _make_user('td_sales', 'group_automobile_salesperson')
        cls.user_sales_2 = _make_user('td_sales_2', 'group_automobile_salesperson')
        cls.user_sales_mgr = _make_user('td_sales_mgr', 'group_automobile_sales_manager')
        cls.user_admin = _make_user('td_auto_admin', 'group_automobile_admin')
        cls.user_trade_emp = _make_user('td_trade_emp', 'group_trade_employee')
        cls.user_trade_insp = _make_user('td_trade_insp', 'group_trade_in_inspector')
        cls.user_quality = _make_user('td_quality', 'group_quality_team')
        cls.user_quality_insp = _make_user('td_quality_insp', 'group_quality_inspector')
        cls.user_rto = _make_user('td_rto', 'group_rto_registration')
        cls.user_fleet = _make_user('td_fleet', 'group_automobile_inventory_manager')

        cls.employee_driver = cls.user_sales
        cls.customer = cls.env['res.partner'].create({
            'name': 'Dealership Customer',
            'email': 'buyer@customer.example.com',
            'phone': '+91-9999900000',
        })
        cls.brand = cls.env['fleet.vehicle.model.brand'].create({'name': 'Honda'})
        cls.model_city_parent = cls.env['fleet.vehicle.model'].create({
            'name': 'City',
            'brand_id': cls.brand.id,
            'vehicle_type': 'car',
        })
        cls.model_city = cls.env['fleet.vehicle.model'].create({
            'name': 'City',
            'parent_model': cls.model_city_parent.id,
            'brand_id': cls.brand.id,
            'vehicle_type': 'car',
            'default_fuel_type': 'gasoline',
            'transmission': 'automatic',
            'base_list_price': 1450000.0,
        })
        cls.demo_car = cls.env['fleet.vehicle'].create({
            'model_id': cls.model_city.id,
            'vehicle_role': 'demo_test_drive',
            'fuel_type': 'gasoline',
            'transmission': 'automatic',
            'color': 'Red',
            'license_plate': 'DEMO-9999',
            'odometer': 1000.0,
        })
        cls.accessory_mat = cls.env['product.product'].create({
            'name': '3D Floor Mats',
            'type': 'consu',
            'is_vehicle_accessory': True,
            'list_price': 6500.0,
        })

    def _ensure_order_insurance_line(self, order):
        if order.insurance_line_id:
            return order.insurance_line_id
        vtype_car = self.env.ref('automobile_sales.vehicle_type_car')
        ins_co = self.env['res.partner'].sudo().create({
            'name': 'Helper Insurer Co',
            'email': 'helper@insurer.example.com',
        })
        ins_partner = self.env['automobile.vehicle.insurance'].sudo().create({
            'insurance_company_id': ins_co.id,
            'line_ids': [Command.create({
                'vehicle_type_id': vtype_car.id,
                'insurance_type': 'comprehensive',
                'min_years': '1',
                'rate_pct': 2.0,
            })],
        })
        line = ins_partner.line_ids[:1]
        order.sudo().write({
            'insurance_line_id': line.id,
            'customer_insurance_years': '1',
        })
        return line

    def _create_and_pay_customer_invoice(self, order):
        invoices = order.sudo()._create_invoices()
        invoices.sudo().action_post()
        reg = self.env['account.payment.register'].with_context(
            active_model='account.move',
            active_ids=invoices.ids,
        ).sudo().create({})
        reg.action_create_payments()
        return invoices

    def _issue_order_insurance_policy(self, order, policy_number='POL-AUTO-001', pay_invoice=False):
        self._ensure_order_insurance_line(order)
        if not order.insurance_policy_id:
            order.sudo()._ensure_insurance_policy_request()
        policy = order.insurance_policy_id
        self.assertTrue(policy)
        if policy.state != 'issued':
            doc = self.env['ir.attachment'].sudo().create({
                'name': f'{policy_number}.pdf',
                'raw': b'%PDF-1.4\n% Issued Motor Policy',
                'mimetype': 'application/pdf',
                'res_model': 'automobile.insurance.policy',
                'res_id': policy.id,
            })
            policy.sudo().action_agent_accept_and_issue(
                policy_number=policy_number,
                attachment_ids=[doc.id],
            )
            if order.needs_order_change_approval:
                order.with_user(self.user_sales).action_request_manager_approval()
                order.with_user(self.user_sales_mgr).action_manager_approve()
                order.with_user(self.user_sales).action_customer_accept_quotation()
        if pay_invoice and not order.is_customer_invoice_paid:
            self._create_and_pay_customer_invoice(order)
        return policy

    def _create_rto_id_proof(self, rto=None, name='customer_id_proof.pdf'):
        return self.env['ir.attachment'].sudo().create({
            'name': name,
            'raw': b'%PDF-1.4\n% Customer ID Proof',
            'mimetype': 'application/pdf',
            'res_model': 'automobile.rto.registration',
            'res_id': rto.id if rto else 0,
        })

    def _advance_rto_payment_to_registration(self, rto, amount=45000.0):
        paid_pdf = base64.b64encode(b'%PDF-1.4\n% Road Tax Paid Receipt').decode()
        rto.with_user(self.user_rto).write({'road_tax_amount': amount})
        rto.with_user(self.user_rto).action_request_road_tax_payment()
        rto.with_user(self.user_sales_mgr).write({'road_tax_payment_ref': 'UTR-RTO-001'})
        rto.with_user(self.user_sales_mgr).action_approve_and_initiate_road_tax_payment()
        rto.with_user(self.user_rto).write({
            'road_tax_paid_receipt_pdf': paid_pdf,
            'road_tax_paid_receipt_filename': 'road_tax_paid.pdf',
        })
        rto.with_user(self.user_rto).action_move_to_registration()
        return rto

    def test_01_fleet_variants_and_per_variant_pricing(self):
        """Inventory Manager can create vehicle models/brands/categories & Fleet records with per-variant pricing."""
        brand_h = self.env['fleet.vehicle.model.brand'].with_user(self.user_fleet).create({'name': 'Hyundai'})
        cat_suv = self.env['fleet.vehicle.model.category'].with_user(self.user_fleet).create({'name': 'SUV'})
        creta_model = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'Creta',
            'brand_id': brand_h.id,
            'category_id': cat_suv.id,
            'vehicle_type': 'car',
            'default_fuel_type': 'gasoline',
            'transmission': 'automatic',
        })
        self.assertTrue(creta_model)
        self.assertFalse(creta_model.product_id)

        vx = self.env['fleet.vehicle'].with_user(self.user_fleet).create({
            'model_id': self.model_city.id,
            'vehicle_role': 'showroom_stock',
            'fuel_type': 'gasoline',
            'transmission': 'manual',
            'color': 'White',
            'car_value': 1200000.0,
        })
        zx = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'showroom_stock',
            'fuel_type': 'gasoline',
            'transmission': 'automatic',
            'color': 'Gray',
            'car_value': 1500000.0,
        })
        self.assertEqual(vx.product_tmpl_id, zx.product_tmpl_id)
        self.assertNotEqual(vx.product_id, zx.product_id)
        self.assertEqual(vx.product_id.lst_price, 1200000.0)
        self.assertEqual(zx.product_id.lst_price, 1500000.0)

        zx_vin = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'showroom_stock',
            'fuel_type': 'gasoline',
            'transmission': 'automatic',
            'color': 'Gray',
            'vin_sn': 'VIN-ZX-101',
        })
        self.assertEqual(zx_vin.product_id, zx.product_id)
        self.assertEqual(zx_vin.product_tmpl_id.tracking, 'none')

    def test_02_test_drive_odometer_limit_and_lock(self):
        """Test drive allows regular edits only in draft, end_odometer only in scheduled, syncs location to calendar event, and locks all fields in completed/cancelled."""
        td = self.env['automobile.test.drive'].with_user(self.user_sales).create({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': self.demo_car.id,
            'employee_id': self.employee_driver.id,
            'location': 'Main Showroom',
            'km_limit': 15.0,
        })
        with self.assertRaises(UserError):
            td.write({'end_odometer': 1010.0})
        with self.assertRaises(UserError):
            td.action_complete_test_drive()

        td.action_schedule()
        self.assertEqual(td.start_odometer, 1000.0)
        self.assertTrue(td.calendar_event_id)
        self.assertEqual(td.calendar_event_id.location, 'Main Showroom')
        self.assertEqual(td.action_view_calendar_event()['res_id'], td.calendar_event_id.id)
        scheduled_mails = self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.test.drive'),
            ('res_id', '=', td.id),
        ])
        self.assertGreaterEqual(len(scheduled_mails), 2)
        mail_subjects = ' '.join(scheduled_mails.mapped('subject'))
        self.assertIn('Your Test Drive Appointment Is Scheduled', mail_subjects)
        self.assertIn('Test Drive Assigned to You', mail_subjects)
        with self.assertRaises(UserError):
            td.unlink()
        with self.assertRaises(UserError):
            td.write({'km_limit': 50.0})
        with self.assertRaises(UserError):
            td.write({'location': 'Blocked while scheduled'})
        # Notes, Test Drive Experience, and Customer Experience Feedback remain editable in every state
        td.write({
            'notes': 'Editable while scheduled',
            'customer_experience_rating': 'good',
            'customer_feedback': 'Smooth drive so far',
        })
        self.assertEqual(td.notes, 'Editable while scheduled')
        self.assertEqual(td.customer_experience_rating, 'good')

        td.end_odometer = 1025.0
        td.action_complete_test_drive()
        self.assertEqual(td.driven_km, 25.0)
        self.assertTrue(td.km_limit_exceeded)
        self.assertTrue(td.km_limit_email_sent)
        self.assertEqual(self.demo_car.odometer, 1025.0)
        km_mail = self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.test.drive'),
            ('res_id', '=', td.id),
            ('email_to', 'ilike', self.user_sales_mgr.email),
        ], order='id desc', limit=1)
        self.assertTrue(km_mail)
        self.assertIn(td.name, km_mail.subject)
        self.assertIn(self.user_sales_mgr.email, km_mail.email_to or '')

        # Notes and feedback remain editable even after completion; core fields remain locked
        td.with_user(self.user_sales).write({
            'notes': 'Post-drive note',
            'customer_experience_rating': 'excellent',
            'customer_feedback': 'Loved the handling',
        })
        self.assertEqual(td.notes, 'Post-drive note')
        self.assertEqual(td.customer_experience_rating, 'excellent')
        self.assertEqual(td.customer_feedback, 'Loved the handling')
        with self.assertRaises(UserError):
            td.with_user(self.user_sales_mgr).write({'end_odometer': 1050.0})
        with self.assertRaises(UserError):
            td.with_user(self.user_sales_mgr).write({'location': 'Tamper Location'})

    def test_02b_demo_vehicle_extra_charge_per_km(self):
        """Demo test-drive vehicles configure extra charge per km, clear it when role changes, and test drives compute extra charge when KM limit is exceeded."""
        demo_vehicle = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'demo_test_drive',
            'odometer': 500.0,
            'test_drive_extra_charge_per_km': 25.0,
        })
        self.assertEqual(demo_vehicle.test_drive_extra_charge_per_km, 25.0)

        with self.assertRaises(ValidationError):
            demo_vehicle.write({'test_drive_extra_charge_per_km': -10.0})

        # Non-demo vehicles do not retain extra charge per km
        non_demo = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'showroom_stock',
            'test_drive_extra_charge_per_km': 30.0,
        })
        self.assertEqual(non_demo.test_drive_extra_charge_per_km, 0.0)

        # Within limit: extra_km and extra_charge_amount remain 0
        td_within = self.env['automobile.test.drive'].with_user(self.user_sales).create({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': demo_vehicle.id,
            'employee_id': self.employee_driver.id,
            'km_limit': 15.0,
        })
        self.assertEqual(td_within.extra_charge_per_km, 25.0)
        td_within.action_schedule()
        td_within.end_odometer = 510.0
        td_within.action_complete_test_drive()
        self.assertFalse(td_within.km_limit_exceeded)
        self.assertEqual(td_within.extra_km, 0.0)
        self.assertEqual(td_within.extra_charge_amount, 0.0)

        # Exceeded limit: extra_km = 10, extra_charge_amount = 10 * 25 = 250
        td_over = self.env['automobile.test.drive'].with_user(self.user_sales).create({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': demo_vehicle.id,
            'employee_id': self.employee_driver.id,
            'km_limit': 15.0,
        })
        self.assertEqual(td_over.extra_charge_per_km, 25.0)
        td_over.action_schedule()
        td_over.end_odometer = 535.0
        td_over.action_complete_test_drive()
        self.assertTrue(td_over.km_limit_exceeded)
        self.assertEqual(td_over.driven_km, 25.0)
        self.assertEqual(td_over.extra_km, 10.0)
        self.assertEqual(td_over.extra_charge_amount, 250.0)

        # Switching vehicle role away from demo_test_drive clears extra charge per km
        demo_vehicle.write({'vehicle_role': 'showroom_stock'})
        self.assertEqual(demo_vehicle.test_drive_extra_charge_per_km, 0.0)

    def test_02c_test_drive_extra_charge_direct_payment_and_quotation_flows(self):
        """Test direct payment inside test drive form (not interested & interested) and adding extra KM charge to Quotation."""
        demo_vehicle = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'demo_test_drive',
            'odometer': 200.0,
            'test_drive_extra_charge_per_km': 20.0,
        })
        # Ensure Cash/Bank journal & an Insurance Line exist for direct payment and quotation creation
        cash_journal = self.env['account.journal'].sudo().search([
            ('company_id', '=', self.company.id),
            ('type', 'in', ('cash', 'bank')),
        ], limit=1)
        self.assertTrue(cash_journal)
        vtype_car = self.env.ref('automobile_sales.vehicle_type_car')
        ins_co = self.env['res.partner'].sudo().create({
            'name': 'TD Test Insurer Co',
            'email': 'tdinsurer@example.com',
        })
        ins_partner = self.env['automobile.vehicle.insurance'].sudo().create({
            'insurance_company_id': ins_co.id,
            'line_ids': [Command.create({
                'vehicle_type_id': vtype_car.id,
                'insurance_type': 'comprehensive',
                'min_years': '1',
                'rate_pct': 2.0,
            })],
        })
        ins_line = ins_partner.line_ids[:1]

        # --- Flow 1: Not Interested -> Direct Payment on Test Drive form (no invoice) ---
        td_not_int = self.env['automobile.test.drive'].with_user(self.user_sales).create({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': demo_vehicle.id,
            'employee_id': self.employee_driver.id,
            'km_limit': 10.0,
        })
        td_not_int.action_schedule()
        td_not_int.end_odometer = 215.0  # 15 km driven -> 5 extra km * 20 = 100
        td_not_int.action_complete_test_drive()
        self.assertEqual(td_not_int.extra_km, 5.0)
        self.assertEqual(td_not_int.extra_charge_amount, 100.0)
        self.assertEqual(td_not_int.extra_charge_payment_state, 'unpaid')

        td_not_int.action_customer_not_interested(rating='average', feedback='Too pricey')
        self.assertEqual(td_not_int.state, 'not_interested')
        self.assertEqual(td_not_int.extra_charge_payment_state, 'unpaid')
        with self.assertRaises(UserError):
            td_not_int.action_add_extra_charge_to_quotation()

        # Staff can record journal/reference directly on form while unpaid, then pay directly
        td_not_int.write({
            'extra_charge_journal_id': cash_journal.id,
            'extra_charge_payment_ref': 'CASH-TD-001',
        })
        td_not_int.action_pay_extra_charge()
        self.assertEqual(td_not_int.extra_charge_payment_mode, 'direct_payment')
        self.assertEqual(td_not_int.extra_charge_payment_state, 'paid')
        self.assertTrue(td_not_int.extra_charge_payment_id)
        self.assertEqual(td_not_int.extra_charge_payment_id.payment_type, 'inbound')
        self.assertEqual(td_not_int.extra_charge_payment_id.partner_type, 'customer')
        self.assertEqual(td_not_int.extra_charge_payment_id.amount, 100.0)
        self.assertTrue(td_not_int.extra_charge_paid_date)
        self.assertEqual(td_not_int.action_view_extra_charge_payment()['res_id'], td_not_int.extra_charge_payment_id.id)
        with self.assertRaises(UserError):
            td_not_int.action_pay_extra_charge()

        # --- Flow 2: Interested -> Direct Payment (must NOT be double-charged on Quotation) ---
        lead_direct = self.env['crm.lead'].with_user(self.user_sales).create({
            'name': 'Lead Direct TD Payment',
            'type': 'opportunity',
            'partner_id': self.customer.id,
            'user_id': self.user_sales.id,
            'fleet_model_id': self.model_city.id,
            'vehicle_product_id': self.model_city.product_id.id,
        })
        td_direct = self.env['automobile.test.drive'].with_user(self.user_sales).create({
            'lead_id': lead_direct.id,
            'partner_id': self.customer.id,
            'fleet_vehicle_id': demo_vehicle.id,
            'employee_id': self.employee_driver.id,
            'km_limit': 10.0,
        })
        td_direct.action_schedule()
        td_direct.end_odometer = 233.0  # 18 km driven (215 -> 233) -> 8 extra km * 20 = 160
        td_direct.action_complete_test_drive()
        td_direct.action_customer_interested(rating='excellent', feedback='Loved it')
        self.assertEqual(td_direct.conversion_status, 'converted')
        self.assertTrue(td_direct.job_card_id)

        td_direct.action_pay_extra_charge()
        self.assertEqual(td_direct.extra_charge_payment_state, 'paid')
        with self.assertRaises(UserError):
            td_direct.action_add_extra_charge_to_quotation()

        jc_direct = td_direct.job_card_id
        jc_direct.with_user(self.user_sales).write({
            'insurance_line_id': ins_line.id,
            'customer_insurance_years': '1',
        })
        res_q_direct = jc_direct.with_user(self.user_sales).action_create_quotation()
        order_direct = self.env['sale.order'].browse(res_q_direct['res_id'])
        self.assertFalse(order_direct.order_line.filtered(lambda l: l.automobile_line_type == 'test_drive_extra_km'))

        # --- Flow 3: Interested -> Add to Quotation (before Quotation & onto existing Quotation) ---
        lead_quote = self.env['crm.lead'].with_user(self.user_sales).create({
            'name': 'Lead Quotation TD Charge',
            'type': 'opportunity',
            'partner_id': self.customer.id,
            'user_id': self.user_sales.id,
            'fleet_model_id': self.model_city.id,
            'vehicle_product_id': self.model_city.product_id.id,
        })
        td_q1 = self.env['automobile.test.drive'].with_user(self.user_sales).create({
            'lead_id': lead_quote.id,
            'partner_id': self.customer.id,
            'fleet_vehicle_id': demo_vehicle.id,
            'employee_id': self.employee_driver.id,
            'km_limit': 10.0,
        })
        td_q1.action_schedule()
        td_q1.end_odometer = 249.0  # 16 km driven (233 -> 249) -> 6 extra km * 20 = 120
        td_q1.action_complete_test_drive()
        td_q1.action_customer_interested(rating='good', feedback='Add extra km to quote')
        td_q1.action_add_extra_charge_to_quotation()
        self.assertEqual(td_q1.extra_charge_payment_mode, 'quotation')
        self.assertEqual(td_q1.extra_charge_payment_state, 'in_quotation')
        self.assertFalse(td_q1.extra_charge_sale_order_id)

        # Creating Quotation from Job Card automatically adds td_q1 extra charge line
        jc_quote = td_q1.job_card_id
        jc_quote.with_user(self.user_sales).write({
            'insurance_line_id': ins_line.id,
            'customer_insurance_years': '1',
        })
        res_q = jc_quote.with_user(self.user_sales).action_create_quotation()
        order_quote = self.env['sale.order'].browse(res_q['res_id'])
        td_lines = order_quote.order_line.filtered(lambda l: l.automobile_line_type == 'test_drive_extra_km')
        self.assertEqual(len(td_lines), 1)
        self.assertEqual(td_lines.test_drive_id, td_q1)
        self.assertEqual(td_lines.product_uom_qty, 6.0)
        self.assertEqual(td_lines.price_unit, 20.0)
        self.assertEqual(td_q1.extra_charge_sale_order_id, order_quote)
        self.assertEqual(td_q1.action_view_extra_charge_quotation()['res_id'], order_quote.id)
        with self.assertRaises(UserError):
            td_q1.action_pay_extra_charge()

        # Second test drive on same lead -> add directly onto already-existing draft Quotation
        td_q2 = self.env['automobile.test.drive'].with_user(self.user_sales).create({
            'lead_id': lead_quote.id,
            'partner_id': self.customer.id,
            'fleet_vehicle_id': demo_vehicle.id,
            'employee_id': self.employee_driver.id,
            'km_limit': 10.0,
        })
        td_q2.action_schedule()
        td_q2.end_odometer = 263.0  # 14 km driven (249 -> 263) -> 4 extra km * 20 = 80
        td_q2.action_complete_test_drive()
        td_q2.action_customer_interested(rating='excellent', feedback='Second drive')
        action_res = td_q2.action_add_extra_charge_to_quotation()
        self.assertEqual(action_res['res_model'], 'sale.order')
        self.assertEqual(action_res['res_id'], order_quote.id)
        self.assertEqual(td_q2.extra_charge_sale_order_id, order_quote)
        all_td_lines = order_quote.order_line.filtered(lambda l: l.automobile_line_type == 'test_drive_extra_km')
        self.assertEqual(len(all_td_lines), 2)
        self.assertEqual(sum(all_td_lines.mapped('price_subtotal')), 200.0)

        # --- Flow 4: Queued for Quotation -> paid directly BEFORE Quotation is created -> removed from Quotation queue ---
        lead_switch = self.env['crm.lead'].with_user(self.user_sales).create({
            'name': 'Lead Queued Then Paid Direct',
            'type': 'opportunity',
            'partner_id': self.customer.id,
            'user_id': self.user_sales.id,
            'fleet_model_id': self.model_city.id,
            'vehicle_product_id': self.model_city.product_id.id,
        })
        td_switch = self.env['automobile.test.drive'].with_user(self.user_sales).create({
            'lead_id': lead_switch.id,
            'partner_id': self.customer.id,
            'fleet_vehicle_id': demo_vehicle.id,
            'employee_id': self.employee_driver.id,
            'km_limit': 10.0,
        })
        td_switch.action_schedule()
        td_switch.end_odometer = 278.0  # 15 km driven (263 -> 278) -> 5 extra km * 20 = 100
        td_switch.action_complete_test_drive()
        td_switch.action_customer_interested(rating='good', feedback='Queue first then pay directly')
        td_switch.action_add_extra_charge_to_quotation()
        self.assertEqual(td_switch.extra_charge_payment_mode, 'quotation')
        self.assertEqual(td_switch.extra_charge_payment_state, 'in_quotation')
        self.assertFalse(td_switch.extra_charge_sale_order_id)
        # Still payable directly until a Quotation is actually created
        self.assertTrue(td_switch.can_pay_extra_charge_directly)

        td_switch.write({
            'extra_charge_journal_id': cash_journal.id,
            'extra_charge_payment_ref': 'UPI-SWITCH-001',
        })
        td_switch.action_pay_extra_charge()
        self.assertEqual(td_switch.extra_charge_payment_mode, 'direct_payment')
        self.assertEqual(td_switch.extra_charge_payment_state, 'paid')
        self.assertFalse(td_switch.can_pay_extra_charge_directly)
        self.assertTrue(td_switch.extra_charge_payment_id)

        # Creating Quotation afterwards must NOT include td_switch extra KM charge
        jc_switch = td_switch.job_card_id
        jc_switch.with_user(self.user_sales).write({
            'insurance_line_id': ins_line.id,
            'customer_insurance_years': '1',
        })
        res_q_switch = jc_switch.with_user(self.user_sales).action_create_quotation()
        order_switch = self.env['sale.order'].browse(res_q_switch['res_id'])
        self.assertFalse(order_switch.order_line.filtered(lambda l: l.automobile_line_type == 'test_drive_extra_km'))

    def test_02d_crm_lead_vehicle_required_before_won_and_auto_name(self):
        """CRM Lead requires Interested Vehicle & Variant before Won and auto-generates '<Customer> - <Variant Display Name>'."""
        acme = self.env['res.partner'].create({'name': 'Acme Corporation'})
        re_brand = self.env['fleet.vehicle.model.brand'].create({'name': 'Royal Enfield'})
        re_parent = self.env['fleet.vehicle.model'].create({
            'name': 'Classic 350',
            'brand_id': re_brand.id,
            'vehicle_type': 'bike',
        })
        re_variant = self.env['fleet.vehicle.model'].create({
            'name': 'Signals Marsh Grey',
            'parent_model': re_parent.id,
            'brand_id': re_brand.id,
            'vehicle_type': 'bike',
            'model_year': '2026',
            'default_fuel_type': 'gasoline',
            'color': 'Marsh Grey',
            'base_list_price': 215000.0,
        })

        # Lead without vehicle/variant cannot be marked Won (via action_set_won or stage_id change)
        lead = self.env['crm.lead'].with_user(self.user_sales).create({
            'type': 'opportunity',
            'partner_id': acme.id,
            'user_id': self.user_sales.id,
        })
        won_stage = self.env['crm.stage'].search([('is_won', '=', True)], limit=1)
        with self.assertRaises(UserError):
            lead.action_set_won()
        with self.assertRaises(UserError):
            lead.write({'stage_id': won_stage.id})

        # Setting only parent vehicle updates name, but still blocks Won until variant is chosen
        lead.write({'parent_fleet_model_id': re_parent.id})
        self.assertEqual(lead.name, 'Acme Corporation - Royal Enfield / Classic 350')
        with self.assertRaises(UserError):
            lead.action_set_won()

        # Setting Interested Vehicle Variant generates the exact formatted name and allows Won
        lead.write({'fleet_model_id': re_variant.id})
        self.assertEqual(
            lead.name,
            'Acme Corporation - Royal Enfield / Classic 350 Signals Marsh Grey 2026 (Gasoline, Marsh Grey)',
        )
        lead.action_set_won()
        self.assertEqual(lead.won_status, 'won')

    def test_02e_cascade_clear_dependent_fields_on_removal(self):
        """Clearing a source field clears dependent auto-populated fields across Trade-In, Insurance Policy, RTO, Fancy Number, License Plate, and RC Book."""
        # Setup customer vehicle, job card, insurance plan/policy, and RTO
        sold_veh = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'showroom_stock',
            'customer_id': self.customer.id,
            'vin_sn': 'VIN-CASCADE-001',
            'license_plate': 'KL-07-CC-1234',
            'car_value': 1200000.0,
        })
        vtype_car = self.env.ref('automobile_sales.vehicle_type_car')
        ins_co = self.env['res.partner'].sudo().create({
            'name': 'Cascade Insurer',
            'is_company': True,
            'email': 'cascade@insurer.example.com',
        })
        ins_agent = self.env['res.partner'].sudo().create({
            'name': 'Cascade Agent',
            'parent_id': ins_co.id,
            'email': 'agent@insurer.example.com',
        })
        ins_partner = self.env['automobile.vehicle.insurance'].sudo().create({
            'insurance_company_id': ins_co.id,
            'agent_id': ins_agent.id,
            'line_ids': [Command.create({
                'vehicle_type_id': vtype_car.id,
                'insurance_type': 'comprehensive',
                'min_years': '1',
                'rate_pct': 3.0,
            })],
        })
        ins_line = ins_partner.line_ids[:1]

        # 1. Trade-In: clearing brand_id clears trade_in_brand; clearing job_card_id clears auto-filled trade-in fields
        jc = self.env['automobile.job.card'].sudo().create({
            'partner_id': self.customer.id,
            'parent_fleet_model_id': self.model_city_parent.id,
            'fleet_model_id': self.model_city.id,
            'has_trade_in': True,
            'trade_in_brand_id': self.brand.id,
            'trade_in_brand': self.brand.name,
            'trade_in_model': 'Jazz',
            'trade_in_year': '2021',
            'trade_in_expected_value': 450000.0,
            'trade_in_inspection_location': 'Showroom Bay 2',
        })
        ti = self.env['automobile.trade.in'].new({'partner_id': self.customer.id, 'job_card_id': jc.id})
        ti._onchange_job_card_id()
        self.assertEqual(ti.brand_id, self.brand)
        self.assertEqual(ti.trade_in_brand, self.brand.name)
        self.assertEqual(ti.trade_in_model, 'Jazz')
        self.assertEqual(ti.expected_value, 450000.0)
        ti.job_card_id = False
        ti._onchange_job_card_id()
        self.assertFalse(ti.brand_id)
        self.assertFalse(ti.trade_in_brand)
        self.assertFalse(ti.trade_in_model)
        self.assertEqual(ti.expected_value, 0.0)
        self.assertFalse(ti.inspection_location)

        ti_saved = self.env['automobile.trade.in'].sudo().create({
            'partner_id': self.customer.id,
            'brand_id': self.brand.id,
            'trade_in_model': 'Jazz',
        })
        self.assertEqual(ti_saved.trade_in_brand, self.brand.name)
        ti_saved.write({'brand_id': False})
        self.assertFalse(ti_saved.trade_in_brand)

        # 2. Insurance Policy: clearing fleet_vehicle_id, insurance_company_id, insurance_line_id
        pol = self.env['automobile.insurance.policy'].new({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': sold_veh.id,
            'insurance_company_id': ins_co.id,
            'agent_id': ins_agent.id,
            'insurance_line_id': ins_line.id,
            'duration_years': '1',
        })
        pol._onchange_fleet_vehicle_id()
        pol._onchange_calculate_customer_amount()
        self.assertEqual(pol.fleet_model_id, self.model_city)
        self.assertGreater(pol.ex_showroom_price, 0.0)
        self.assertGreater(pol.customer_amount, 0.0)

        pol.insurance_company_id = False
        pol._onchange_insurance_company_id()
        self.assertFalse(pol.agent_id)
        self.assertFalse(pol.insurance_line_id)
        self.assertEqual(pol.customer_amount, 0.0)

        pol.fleet_vehicle_id = False
        pol._onchange_fleet_vehicle_id()
        self.assertFalse(pol.parent_fleet_model_id)
        self.assertFalse(pol.fleet_model_id)
        self.assertFalse(pol.vehicle_product_id)
        self.assertEqual(pol.ex_showroom_price, 0.0)

        # 3. RTO Registration: clearing fleet_vehicle_id & insurance_policy_id & partner_id
        issued_pol = self.env['automobile.insurance.policy'].sudo().create({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': sold_veh.id,
            'insurance_company_id': ins_co.id,
            'agent_id': ins_agent.id,
            'insurance_line_id': ins_line.id,
            'policy_number': 'POL-CASC-001',
            'state': 'issued',
        })
        rto_new = self.env['automobile.rto.registration'].new({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': sold_veh.id,
        })
        rto_new._onchange_fleet_vehicle_id()
        self.assertEqual(rto_new.insurance_policy_id, issued_pol)
        self.assertEqual(rto_new.insurance_company_id, ins_co)
        self.assertEqual(rto_new.insurance_policy_number, 'POL-CASC-001')

        rto_new.insurance_policy_id = False
        rto_new._onchange_insurance_policy_id()
        self.assertFalse(rto_new.insurance_company_id)
        self.assertFalse(rto_new.insurance_policy_number)

        rto_new.fleet_vehicle_id = False
        rto_new._onchange_fleet_vehicle_id()
        self.assertFalse(rto_new.vehicle_product_id)
        self.assertFalse(rto_new.fleet_model_id)
        self.assertFalse(rto_new.parent_fleet_model_id)

        # Saved RTO used to test Fancy Number, License Plate, and RC Book
        rto_saved = self.env['automobile.rto.registration'].sudo().create({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': sold_veh.id,
            'insurance_policy_id': issued_pol.id,
            'perm_reg_no': 'KL-07-CC-9999',
            'is_fancy_number': True,
            'fancy_requested_no': '0007',
            'fancy_number_fee': 15000.0,
        })

        # 4. Fancy Number: clearing rto_id clears fancy_requested_no and fancy_number_fee
        fn = self.env['automobile.fancy.number'].new({'rto_id': rto_saved.id})
        fn._onchange_rto_id()
        self.assertEqual(fn.fancy_requested_no, '0007')
        self.assertEqual(fn.fancy_number_fee, 15000.0)
        fn.rto_id = False
        fn._onchange_rto_id()
        self.assertFalse(fn.fancy_requested_no)
        self.assertEqual(fn.fancy_number_fee, 0.0)

        # 5. License Plate: clearing rto_id or fleet_vehicle_id clears derived fields
        lp = self.env['automobile.license.plate'].new({'rto_id': rto_saved.id})
        lp._onchange_rto_id()
        self.assertEqual(lp.partner_id, self.customer)
        self.assertEqual(lp.fleet_vehicle_id, sold_veh)
        self.assertEqual(lp.plate_number, 'KL-07-CC-9999')
        lp.rto_id = False
        lp._onchange_rto_id()
        self.assertFalse(lp.partner_id)
        self.assertFalse(lp.fleet_vehicle_id)
        self.assertFalse(lp.vehicle_product_id)
        self.assertFalse(lp.plate_number)
        self.assertFalse(lp.is_fancy_number)

        lp_manual = self.env['automobile.license.plate'].new({'fleet_vehicle_id': sold_veh.id})
        lp_manual._onchange_fleet_vehicle_id()
        self.assertEqual(lp_manual.partner_id, self.customer)
        self.assertEqual(lp_manual.plate_number, 'KL-07-CC-1234')
        lp_manual.fleet_vehicle_id = False
        lp_manual._onchange_fleet_vehicle_id()
        self.assertFalse(lp_manual.partner_id)
        self.assertFalse(lp_manual.vehicle_product_id)
        self.assertFalse(lp_manual.plate_number)

        # 6. Inline RC Book on RTO: clearing rc_digital_copy clears rc_digital_filename
        rto_saved.with_context(skip_state_lock=True).write({
            'rc_digital_copy': base64.b64encode(b'%PDF-1.4\n% RC cascade').decode(),
            'rc_digital_filename': 'rc_cascade.pdf',
        })
        self.assertEqual(rto_saved.rc_digital_filename, 'rc_cascade.pdf')
        rto_saved.with_context(skip_state_lock=True).write({'rc_digital_copy': False})
        self.assertFalse(rto_saved.rc_digital_filename)

    def test_02f_insurance_policy_all_non_delivered_vehicles_and_auto_partner(self):
        """Insurance Policy allows all fleet vehicles except Delivered, shows all when no customer is selected, and auto-fills customer from vehicle."""
        stock_veh = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'showroom_stock',
            'customer_id': self.customer.id,
            'vin_sn': 'VIN-INS-STK-001',
        })
        demo_veh = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'demo_test_drive',
            'vin_sn': 'VIN-INS-DEMO-001',
        })
        trade_in_veh = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'trade_in',
            'vin_sn': 'VIN-INS-TI-001',
        })
        internal_veh = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'internal_fleet',
            'vin_sn': 'VIN-INS-INT-001',
        })
        delivered_veh = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'customer_sold',
            'customer_id': self.customer.id,
            'vin_sn': 'VIN-INS-DEL-001',
        })

        # Without selecting customer: all non-delivered vehicles are available, delivered is excluded
        pol_no_partner = self.env['automobile.insurance.policy'].new({})
        pol_no_partner._compute_available_customer_vehicles()
        avail = pol_no_partner.available_fleet_vehicle_ids._origin
        self.assertIn(stock_veh, avail)
        self.assertIn(demo_veh, avail)
        self.assertIn(trade_in_veh, avail)
        self.assertIn(internal_veh, avail)
        self.assertNotIn(delivered_veh, avail)

        # Selecting a vehicle with a customer auto-populates partner_id
        pol_no_partner.fleet_vehicle_id = stock_veh
        pol_no_partner._onchange_fleet_vehicle_id()
        self.assertEqual(pol_no_partner.partner_id._origin, self.customer)

        # Creating policy on a delivered vehicle is blocked
        with self.assertRaises(ValidationError):
            self.env['automobile.insurance.policy'].create({
                'partner_id': self.customer.id,
                'fleet_vehicle_id': delivered_veh.id,
            })

        # Creating policy on non-delivered vehicle without passing partner_id auto-fills customer
        created_pol = self.env['automobile.insurance.policy'].create({
            'fleet_vehicle_id': stock_veh.id,
        })
        self.assertEqual(created_pol.partner_id, self.customer)

    def test_02g_rto_fleet_vehicle_eligibility_and_customer_sync(self):
        """RTO allows stock, demo, and internal vehicles without an active RTO; auto-fills customer from vehicle; filters strictly to customer's vehicles when customer is set."""
        other_customer = self.env['res.partner'].create({'name': 'Other RTO Customer'})
        stock_cust = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'showroom_stock',
            'customer_id': self.customer.id,
            'vin_sn': 'VIN-RTO-STK-001',
        })
        demo_unassigned = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'demo_test_drive',
            'vin_sn': 'VIN-RTO-DEMO-001',
        })
        internal_other = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'internal_fleet',
            'customer_id': other_customer.id,
            'vin_sn': 'VIN-RTO-INT-001',
        })
        trade_in_veh = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'trade_in',
            'customer_id': self.customer.id,
            'vin_sn': 'VIN-RTO-TI-001',
        })
        delivered_veh = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'customer_sold',
            'customer_id': self.customer.id,
            'vin_sn': 'VIN-RTO-DEL-001',
        })

        # No customer selected: shows stock, demo, internal without RTO; excludes trade-in & delivered
        rto_blank = self.env['automobile.rto.registration'].new({})
        rto_blank._compute_available_fleet_vehicle_ids()
        avail_all = rto_blank.available_fleet_vehicle_ids._origin
        self.assertIn(stock_cust, avail_all)
        self.assertIn(demo_unassigned, avail_all)
        self.assertIn(internal_other, avail_all)
        self.assertNotIn(trade_in_veh, avail_all)
        self.assertNotIn(delivered_veh, avail_all)

        # Selecting fleet vehicle auto-adds its customer
        rto_blank.fleet_vehicle_id = stock_cust
        rto_blank._onchange_fleet_vehicle_id()
        self.assertEqual(rto_blank.partner_id._origin, self.customer)

        # When customer is selected: only eligible vehicles belonging to that customer are shown
        rto_cust = self.env['automobile.rto.registration'].new({'partner_id': self.customer.id})
        rto_cust._compute_available_fleet_vehicle_ids()
        avail_cust = rto_cust.available_fleet_vehicle_ids._origin
        self.assertIn(stock_cust, avail_cust)
        self.assertNotIn(demo_unassigned, avail_cust)
        self.assertNotIn(internal_other, avail_cust)
        self.assertNotIn(trade_in_veh, avail_cust)
        self.assertNotIn(delivered_veh, avail_cust)

        # Creating RTO for trade-in or delivered vehicle is blocked
        with self.assertRaises(ValidationError):
            self.env['automobile.rto.registration'].sudo().create({'fleet_vehicle_id': trade_in_veh.id})
        with self.assertRaises(ValidationError):
            self.env['automobile.rto.registration'].sudo().create({'fleet_vehicle_id': delivered_veh.id})

        # Creating RTO without partner_id auto-fills customer, and hides the vehicle from future RTOs
        rto_created = self.env['automobile.rto.registration'].sudo().create({'fleet_vehicle_id': stock_cust.id})
        self.assertEqual(rto_created.partner_id, self.customer)

        rto_next = self.env['automobile.rto.registration'].new({})
        rto_next._compute_available_fleet_vehicle_ids()
        self.assertNotIn(stock_cust, rto_next.available_fleet_vehicle_ids._origin)
        with self.assertRaises(ValidationError):
            self.env['automobile.rto.registration'].sudo().create({'fleet_vehicle_id': stock_cust.id})

    def test_02h_rto_inline_rc_book_workflow(self):
        """RC Book lives directly inside RTO Registration as an editable page (no standalone automobile.rc.book model)."""
        self.assertNotIn('automobile.rc.book', self.env)
        Rto = self.env['automobile.rto.registration']
        rto_form_arch = Rto.with_user(self.user_rto).get_view(view_type='form')['arch']
        self.assertIn('name="rc_book_page"', rto_form_arch)
        self.assertIn('name="action_rc_digital_issued"', rto_form_arch)
        self.assertNotIn('action_open_rc_book', rto_form_arch)
        self.assertNotIn('rc_book_id', rto_form_arch)

        fleet_form_arch = self.env['fleet.vehicle'].get_view(view_type='form')['arch']
        self.assertIn('name="rto_rc_state"', fleet_form_arch)
        self.assertNotIn('rto_rc_book_id', fleet_form_arch)

        veh = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'showroom_stock',
            'customer_id': self.customer.id,
            'vin_sn': 'VIN-RC-INLINE-001',
            'engine_number': 'ENG-RC-INLINE-001',
        })
        rto = Rto.with_user(self.user_rto).create({
            'fleet_vehicle_id': veh.id,
            'vehicle_product_id': self.model_city.product_id.id,
            'rto_user_id': self.user_rto.id,
        })
        self.assertEqual(rto.partner_id, self.customer)
        self.assertEqual(rto.rc_state, 'pending')
        self.assertFalse(rto.with_user(self.user_rto).is_rc_editable)

        # Cannot issue Digital RC while in draft
        with self.assertRaises(UserError):
            rto.with_user(self.user_rto).action_rc_digital_issued()

        id_proof = self._create_rto_id_proof(rto, 'id_proof_rc_inline.pdf')
        insurer = self.env['res.partner'].create({'name': 'HDFC ERGO Inline'})
        rto.with_user(self.user_rto).write({
            'rto_office': 'Ernakulam RTO',
            'application_no': 'APP-RC-INLINE-01',
            'rto_application_pdf': base64.b64encode(b'%PDF-1.4\n% RTO App Inline').decode(),
            'rto_application_filename': 'rto_app_inline.pdf',
            'attachment_ids': [Command.link(id_proof.id)],
            'insurance_company_id': insurer.id,
            'insurance_policy_number': 'POL-RC-INLINE-01',
            'perm_reg_no': 'KL-07-RC-8888',
        })
        rto.with_user(self.user_rto).action_submit_rto()
        self._advance_rto_payment_to_registration(rto, amount=35000.0)
        rto.with_user(self.user_rto).action_mark_registered()

        # Mark Registered unlocks RC Book tab & defaults Issue Date / Valid Upto (RC Number is NOT auto-filled from plate)
        self.assertEqual(rto.state, 'registered')
        self.assertEqual(rto.rc_state, 'pending')
        self.assertFalse(rto.rc_number)
        self.assertTrue(rto.rc_issue_date)
        self.assertTrue(rto.rc_valid_upto and rto.rc_valid_upto > rto.rc_issue_date)
        self.assertTrue(rto.with_user(self.user_rto).is_rc_editable)
        self.assertEqual(veh.rto_rc_state, 'pending')
        self.assertFalse(veh.rto_rc_number)

        # Sales user cannot issue Digital RC
        with self.assertRaises(AccessError):
            rto.with_user(self.user_sales).action_rc_digital_issued()

        # RC validations: invalid dates, non-PDF, missing required RC fields
        with self.assertRaises(ValidationError):
            rto.with_user(self.user_rto).write({
                'rc_valid_upto': rto.rc_issue_date,
            })
        with self.assertRaises(ValidationError):
            rto.with_user(self.user_rto).write({
                'rc_digital_copy': base64.b64encode(b'not-a-pdf').decode(),
                'rc_digital_filename': 'rc_photo.jpg',
            })
        rto.with_user(self.user_rto).write({
            'rc_number': False,
            'rc_issue_date': False,
            'rc_valid_upto': False,
        })
        with self.assertRaises(ValidationError) as cm:
            rto.with_user(self.user_rto).action_rc_digital_issued()
        for label in ('RC Number', 'RC Issue Date', 'RC Valid Upto', 'RC Document (PDF)'):
            self.assertIn(label, str(cm.exception))

        # Completing RTO manually is blocked until Digital RC is issued
        with self.assertRaises(UserError):
            rto.with_user(self.user_rto).action_complete_rto()

        # Fill valid RC data & issue Digital RC directly on RTO -> auto-completes RTO even while plate is still not_ordered
        today_rc = fields.Date.context_today(rto)
        rto.with_user(self.user_rto).write({
            'rc_number': 'rc-kl07-8888',
            'rc_issue_date': today_rc,
            'rc_valid_upto': fields.Date.add(today_rc, years=15),
            'rc_digital_copy': base64.b64encode(b'%PDF-1.4\n% Digital RC Inline').decode(),
            'rc_digital_filename': 'RC-KL07-8888.pdf',
        })
        self.assertEqual(rto.plate_state, 'not_ordered')
        rto.with_user(self.user_rto).action_rc_digital_issued()
        self.assertEqual(rto.rc_state, 'digital_issued')
        self.assertEqual(rto.state, 'completed')
        self.assertEqual(rto.rc_number, 'RC-KL07-8888')
        self.assertEqual(veh.rto_rc_state, 'digital_issued')
        self.assertEqual(veh.rto_rc_number, 'RC-KL07-8888')
        self.assertFalse(rto.with_user(self.user_rto).is_rc_editable)
        self.assertTrue(rto.with_user(self.user_sales_mgr).is_rc_editable)

        # Post-issue lock for RTO member; Sales Manager can still update RC notes
        with self.assertRaises(AccessError):
            rto.with_user(self.user_rto).write({'rc_number': 'RC-TAMPER-99'})
        with self.assertRaises(AccessError):
            rto.with_user(self.user_rto).write({'rc_notes': 'Tamper'})
        rto.with_user(self.user_sales_mgr).write({'rc_notes': 'Verified by manager'})
        self.assertEqual(rto.rc_notes, 'Verified by manager')

        # License Plate (HSRP) workflow still runs cleanly after RTO is already Completed, and PO omits VIN
        hsrp_vendor = self.env['res.partner'].create({'name': 'HSRP Vendor Inline'})
        plate = rto.license_plate_id
        plate.with_user(self.user_rto).write({'hsrp_vendor_id': hsrp_vendor.id, 'hsrp_unit_cost': 1000.0})
        plate.with_user(self.user_rto).action_order_plate()
        po_line_desc = plate.hsrp_po_id.order_line[:1].name or ''
        self.assertIn('KL-07-RC-8888', po_line_desc)
        self.assertNotIn('VIN', po_line_desc)
        self.assertNotIn('VIN-RC-INLINE-001', po_line_desc)
        plate.with_user(self.user_rto).action_affix_plate()
        self.assertEqual(rto.plate_state, 'affixed')

    def test_02i_rc_auto_completes_rto_and_plate_only_gates_delivery(self):
        """Down payment allowed before Insurance; Final Invoice/Full Payment allowed once Insurance Issued (even before PDI/RTO); Delivery requires PDI, Insurance, RTO/RC, and HSRP Affixed."""
        self.company.automobile_hsrp_vendor_id = False
        # Verify updated views load cleanly
        so_arch = self.env['sale.order'].get_view(view_type='form')['arch']
        self.assertIn('Full Payment Complete — Operational Clearance Pending Before Delivery:', so_arch)
        pick_arch = self.env['stock.picking'].get_view(view_type='form')['arch']
        self.assertIn('name="rto_plate_state"', pick_arch)
        wiz_arch = self.env['sale.advance.payment.inv'].get_view(view_type='form')['arch']
        self.assertIn('Vehicle Insurance Policy is not issued yet.', wiz_arch)

        # Create Fleet Vehicle variant & receive into showroom stock
        vtype_car = self.env.ref('automobile_sales.vehicle_type_car')
        parent_pg = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'Civic PG',
            'brand_id': self.brand.id,
            'vehicle_type_model_id': vtype_car.id,
        })
        child_pg = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'ZX PG',
            'parent_model': parent_pg.id,
            'model_year': str(fields.Date.today().year),
            'default_fuel_type': 'gasoline',
            'color': 'White',
            'base_list_price': 1200000.0,
        })
        veh = self.env['fleet.vehicle'].with_user(self.user_fleet).create({
            'model_id': child_pg.id,
            'vehicle_role': 'showroom_stock',
            'color': 'White',
            'vin_sn': 'VIN-PLATE-GATE-01',
            'engine_number': 'ENG-PLATE-GATE-01',
        })
        veh._receive_into_showroom_stock(self.company)
        veh_product = veh.product_id or child_pg.product_id

        # Create & confirm automobile Sales Order
        ins_company = self.env['res.partner'].sudo().create({'name': 'Plate Gate Insurer', 'email': 'ins@example.com'})
        order = self.env['sale.order'].sudo().create({
            'partner_id': self.customer.id,
            'user_id': self.user_sales.id,
            'is_automobile_order': True,
            'parent_fleet_model_id': parent_pg.id,
            'fleet_model_id': child_pg.id,
            'vehicle_product_id': veh_product.id,
            'fleet_vehicle_id': veh.id,
            'order_line': [
                Command.create({
                    'product_id': veh_product.id,
                    'product_uom_qty': 1.0,
                    'price_unit': 1200000.0,
                    'automobile_line_type': 'vehicle',
                }),
            ],
        })
        order.with_user(self.user_sales).action_request_manager_approval()
        order.with_user(self.user_sales_mgr).action_manager_approve()
        order.sudo().write({'customer_approval_state': 'accepted'})
        order.sudo().action_confirm()
        picking = order.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing')[:1]
        self.assertTrue(picking)
        # Auto-created RTO gets fleet_vehicle_id from the Sale Order immediately
        self.assertEqual(order.rto_id.fleet_vehicle_id, veh)
        # New RTO form opened/initialized from Sale Order also auto-fills fleet_vehicle_id
        rto_preview = self.env['automobile.rto.registration'].new({'sale_order_id': order.id})
        rto_preview._compute_fleet_vehicle_id()
        self.assertEqual(rto_preview.fleet_vehicle_id._origin, veh)
        # Updating Sale Order's fleet_vehicle_id while RTO is Draft automatically syncs to RTO
        veh_alt = self.env['fleet.vehicle'].with_user(self.user_fleet).create({
            'model_id': child_pg.id,
            'vehicle_role': 'showroom_stock',
            'color': 'White',
            'vin_sn': 'VIN-PLATE-GATE-ALT',
            'engine_number': 'ENG-PLATE-GATE-ALT',
        })
        order.sudo().write({'fleet_vehicle_id': veh_alt.id})
        self.assertEqual(order.rto_id.fleet_vehicle_id, veh_alt)
        order.sudo().write({'fleet_vehicle_id': veh.id})
        self.assertEqual(order.rto_id.fleet_vehicle_id, veh)

        # 1. BEFORE Insurance is issued: partial Down Payment (20%) succeeds cleanly
        dp_wiz = self.env['sale.advance.payment.inv'].with_context(
            active_model='sale.order',
            active_ids=[order.id],
        ).sudo().create({
            'advance_payment_method': 'percentage',
            'amount': 20.0,
        })
        self.assertTrue(dp_wiz.automobile_clearance_pending)
        dp_wiz.create_invoices()
        dp_inv = order.invoice_ids.filtered(lambda m: m.move_type == 'out_invoice' and m.state == 'draft')[:1]
        self.assertTrue(dp_inv)
        dp_inv.sudo().action_post()
        dp_pay = self.env['account.payment.register'].with_context(
            active_model='account.move',
            active_ids=dp_inv.ids,
        ).sudo().create({})
        dp_pay.action_create_payments()

        # Remaining 80% via Down Payment (would reach 100%) and Regular (Final) invoice are blocked until Insurance is issued
        dp_100_wiz = self.env['sale.advance.payment.inv'].with_context(
            active_model='sale.order',
            active_ids=[order.id],
        ).sudo().create({
            'advance_payment_method': 'percentage',
            'amount': 80.0,
        })
        with self.assertRaises(UserError):
            dp_100_wiz.create_invoices()
        reg_wiz_blocked = self.env['sale.advance.payment.inv'].with_context(
            active_model='sale.order',
            active_ids=[order.id],
        ).sudo().create({
            'advance_payment_method': 'delivered',
            'deduct_down_payments': True,
        })
        with self.assertRaises(UserError):
            reg_wiz_blocked.create_invoices()

        # 2. Issue Insurance Policy while PDI and RTO are STILL INCOMPLETE!
        pdi = order.pdi_id
        rto = order.rto_id
        self.assertTrue(pdi and rto)
        self.assertNotEqual(pdi.state, 'passed')
        self.assertEqual(rto.state, 'draft')

        policy = self.env['automobile.insurance.policy'].sudo().create({
            'sale_order_id': order.id,
            'partner_id': self.customer.id,
            'fleet_vehicle_id': veh.id,
            'vehicle_product_id': child_pg.product_id.id,
            'insurance_company_id': ins_company.id,
            'policy_number': 'POL-PLATE-GATE-01',
            'state': 'issued',
        })
        order.sudo().write({'insurance_policy_id': policy.id})

        # Final Invoice & FULL PAYMENT now SUCCEED before PDI and RTO are finished!
        final_wiz = self.env['sale.advance.payment.inv'].with_context(
            active_model='sale.order',
            active_ids=[order.id],
        ).sudo().create({
            'advance_payment_method': 'delivered',
            'deduct_down_payments': True,
        })
        self.assertFalse(final_wiz.automobile_clearance_pending)
        final_wiz.create_invoices()
        final_inv = order.invoice_ids.filtered(lambda m: m.move_type == 'out_invoice' and m.state == 'draft')[:1]
        self.assertTrue(final_inv)
        final_inv.sudo().action_post()
        final_pay = self.env['account.payment.register'].with_context(
            active_model='account.move',
            active_ids=final_inv.ids,
        ).sudo().create({})
        final_pay.action_create_payments()
        self.assertIn(final_inv.payment_state, ('in_payment', 'paid'))
        self.assertTrue(order.is_customer_invoice_paid)
        self.assertFalse(order.is_operational_clearance_done)
        self.assertFalse(order.delivery_ready_email_sent)

        # Delivery is still blocked while PDI, RTO, and HSRP are pending
        picking.move_ids.write({'quantity': 1.0})
        with self.assertRaises(UserError):
            picking.with_user(self.user_sales).button_validate()

        # 3. Pass PDI
        pdi.sudo().with_context(skip_state_lock=True).write({'state': 'passed'})
        self.assertEqual(pdi.state, 'passed')

        # 4. Process RTO -> Mark Registered -> Issue Digital RC (auto-completes RTO before HSRP plate!)
        id_proof = self._create_rto_id_proof(rto, 'id_proof_plate_gate.pdf')
        rto.with_user(self.user_rto).write({
            'rto_user_id': self.user_rto.id,
            'rto_office': 'Ernakulam RTO',
            'application_no': 'APP-PG-01',
            'rto_application_pdf': base64.b64encode(b'%PDF-1.4\n% RTO PG').decode(),
            'rto_application_filename': 'rto_pg.pdf',
            'attachment_ids': [Command.link(id_proof.id)],
            'perm_reg_no': 'KL-07-PG-1001',
        })
        rto.with_user(self.user_rto).action_submit_rto()
        self._advance_rto_payment_to_registration(rto, amount=40000.0)
        rto.with_user(self.user_rto).action_mark_registered()
        self.assertFalse(rto.rc_number)
        rto.with_user(self.user_rto).write({
            'rc_number': 'RC-KL07-PG-1001',
            'rc_digital_copy': base64.b64encode(b'%PDF-1.4\n% Digital RC PG').decode(),
            'rc_digital_filename': 'rc_pg.pdf',
        })
        rto.with_user(self.user_rto).action_rc_digital_issued()
        self.assertEqual(rto.rc_state, 'digital_issued')
        self.assertEqual(rto.state, 'completed')
        self.assertEqual(rto.plate_state, 'not_ordered')
        self.assertFalse(order.delivery_ready_email_sent)

        # Delivery validation MUST still be blocked until HSRP plate is affixed!
        with self.assertRaises(UserError) as del_cm:
            picking.with_user(self.user_sales).button_validate()
        self.assertIn('HSRP License Plate must be AFFIXED', str(del_cm.exception))

        # 5. Complete HSRP License Plate process -> PO shows only reg no (no VIN), Delivery Ready email sends & Delivery succeeds!
        hsrp_vendor = self.env['res.partner'].sudo().create({'name': 'HSRP Vendor PG'})
        plate = rto.license_plate_id
        plate.with_user(self.user_rto).write({'hsrp_vendor_id': hsrp_vendor.id, 'hsrp_unit_cost': 1100.0})
        plate.with_user(self.user_rto).action_order_plate()
        po_desc = plate.hsrp_po_id.order_line[:1].name or ''
        self.assertIn('KL-07-PG-1001', po_desc)
        self.assertNotIn('VIN', po_desc)
        self.assertNotIn('VIN-PLATE-GATE-01', po_desc)
        plate.with_user(self.user_rto).action_affix_plate()
        self.assertEqual(plate.state, 'affixed')
        self.assertEqual(rto.plate_state, 'affixed')
        self.assertTrue(order.is_operational_clearance_done)
        self.assertTrue(order.delivery_ready_email_sent)

        picking.with_user(self.user_sales).button_validate()
        self.assertEqual(picking.state, 'done')

    def test_02j_license_plate_affix_and_repair_order_two_way_sync(self):
        """Clicking Affixed on Vehicle completes the linked Repair Order, and completing the Repair Order marks the License Plate Affixed."""
        hsrp_vendor = self.env['res.partner'].sudo().create({'name': 'HSRP Sync Vendor'})
        Plate = self.env['automobile.license.plate'].with_user(self.user_rto)

        # Direction 1: Clicking Affixed on Vehicle automatically finishes the linked Repair Order
        veh_1 = self.env['fleet.vehicle'].sudo().create({
            'model_id': self.model_city.id,
            'vehicle_role': 'showroom_stock',
            'customer_id': self.customer.id,
            'vin_sn': 'VIN-SYNC-AFFIX-01',
            'engine_number': 'ENG-SYNC-AFFIX-01',
        })
        plate_1 = Plate.create({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': veh_1.id,
            'vehicle_product_id': veh_1.product_id.id or self.model_city.product_id.id,
            'plate_number': 'KL-07-SY-1001',
            'hsrp_vendor_id': hsrp_vendor.id,
            'hsrp_unit_cost': 900.0,
        })
        plate_1.action_order_plate()
        plate_1.action_receive_plate()
        self.assertEqual(plate_1.state, 'received')
        self.assertTrue(plate_1.repair_order_id)
        self.assertEqual(plate_1.repair_order_id.state, 'confirmed')

        plate_1.action_affix_plate()
        self.assertEqual(plate_1.state, 'affixed')
        self.assertEqual(plate_1.repair_order_id.state, 'done')
        self.assertEqual(plate_1.repair_order_state, 'done')

        # Direction 2: Completing the Repair Order automatically marks the License Plate Affixed
        veh_2 = self.env['fleet.vehicle'].sudo().create({
            'model_id': self.model_city.id,
            'vehicle_role': 'showroom_stock',
            'customer_id': self.customer.id,
            'vin_sn': 'VIN-SYNC-AFFIX-02',
            'engine_number': 'ENG-SYNC-AFFIX-02',
        })
        plate_2 = Plate.create({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': veh_2.id,
            'vehicle_product_id': veh_2.product_id.id or self.model_city.product_id.id,
            'plate_number': 'KL-07-SY-1002',
            'hsrp_vendor_id': hsrp_vendor.id,
            'hsrp_unit_cost': 900.0,
        })
        plate_2.action_order_plate()
        plate_2.action_receive_plate()
        self.assertEqual(plate_2.state, 'received')
        self.assertTrue(plate_2.repair_order_id)
        self.assertEqual(plate_2.repair_order_id.state, 'confirmed')

        plate_2.repair_order_id.sudo().action_repair_end()
        self.assertEqual(plate_2.repair_order_id.state, 'done')
        self.assertEqual(plate_2.state, 'affixed')
        self.assertTrue(plate_2.plate_affixed_date)
        self.assertEqual(veh_2.license_plate, 'KL-07-SY-1002')

    def test_02k_vehicle_insurance_policy_delete_guard_and_smart_button(self):
        """Vehicle Insurance and its Plan lines cannot be deleted when used in Insurance Policies, and smart button lists all linked policies."""
        vtype_car = self.env.ref('automobile_sales.vehicle_type_car')
        ins_co = self.env['res.partner'].sudo().create({
            'name': 'Guard Test Insurer',
            'is_company': True,
            'is_insurance_company': True,
        })
        ins_arch = self.env['automobile.vehicle.insurance'].get_view(view_type='form')['arch']
        self.assertIn('name="action_view_insurance_policies"', ins_arch)
        self.assertIn('name="policy_count"', ins_arch)

        # Unused insurance and plan line can be deleted freely
        unused_ins = self.env['automobile.vehicle.insurance'].sudo().create({
            'insurance_company_id': ins_co.id,
            'branch_location': 'Unused Branch',
            'line_ids': [Command.create({
                'vehicle_type_id': vtype_car.id,
                'insurance_type': 'comprehensive',
                'min_years': '1',
                'rate_pct': 2.5,
            })],
        })
        self.assertEqual(unused_ins.policy_count, 0)
        unused_ins.unlink()

        # Insurance used by policies cannot be deleted (neither parent nor used plan line)
        used_ins = self.env['automobile.vehicle.insurance'].sudo().create({
            'insurance_company_id': ins_co.id,
            'branch_location': 'Kochi Branch',
            'line_ids': [
                Command.create({
                    'vehicle_type_id': vtype_car.id,
                    'insurance_type': 'comprehensive',
                    'min_years': '1',
                    'rate_pct': 2.0,
                }),
                Command.create({
                    'vehicle_type_id': vtype_car.id,
                    'insurance_type': 'third_party',
                    'min_years': '1',
                    'rate_pct': 1.0,
                }),
            ],
        })
        used_line = used_ins.line_ids[0]
        unused_line = used_ins.line_ids[1]

        veh = self.env['fleet.vehicle'].sudo().create({
            'model_id': self.model_city.id,
            'vehicle_role': 'showroom_stock',
            'customer_id': self.customer.id,
            'vin_sn': 'VIN-INS-GUARD-01',
        })
        pol_1 = self.env['automobile.insurance.policy'].sudo().create({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': veh.id,
            'vehicle_product_id': self.model_city.product_id.id,
            'insurance_line_id': used_line.id,
            'duration_years': '1',
        })
        self.assertEqual(used_ins.policy_count, 1)
        act_one = used_ins.action_view_insurance_policies()
        self.assertEqual(act_one['res_model'], 'automobile.insurance.policy')
        self.assertEqual(act_one['res_id'], pol_1.id)

        # Used plan line & parent insurance are both blocked from deletion
        with self.assertRaises(UserError):
            used_line.unlink()
        with self.assertRaises(UserError):
            used_ins.unlink()
        # Unused sibling plan line can still be deleted
        unused_line.unlink()

        # With 2 policies, smart button opens list view filtered to both policies
        pol_2 = self.env['automobile.insurance.policy'].sudo().create({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': veh.id,
            'vehicle_product_id': self.model_city.product_id.id,
            'insurance_line_id': used_line.id,
            'duration_years': '2',
        })
        used_ins.invalidate_recordset(['policy_count'])
        self.assertEqual(used_ins.policy_count, 2)
        act_many = used_ins.action_view_insurance_policies()
        self.assertEqual(act_many['view_mode'], 'list,form')
        found = self.env['automobile.insurance.policy'].sudo().search(act_many['domain'])
        self.assertEqual(found, pol_1 | pol_2)

    def test_03_trade_in_job_card_locks_and_workflow_gates(self):
        """Won Lead becomes read-only & auto-creates Job Card; Job Card handles Trade-In, Customisation & Discount -> Quotation -> MO & PDI/RTO."""
        zx_spec = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'showroom_stock',
            'fuel_type': 'gasoline',
            'transmission': 'automatic',
            'color': 'Pearl',
            'car_value': 1500000.0,
        })
        lead = self.env['crm.lead'].with_user(self.user_sales).create({
            'name': 'Inquiry City ZX',
            'type': 'opportunity',
            'partner_id': self.customer.id,
            'user_id': self.user_sales.id,
            'email_from': 'buyer@customer.example.com',
            'phone': '+91-9999900000',
            'expected_revenue': 1550000.0,
            'description': '<p>Customer prefers Pearl White delivery next month.</p>',
            'fleet_model_id': self.model_city.id,
            'vehicle_product_id': zx_spec.product_id.id,
            'customer_budget': 1600000.0,
        })
        # Book a test drive on the lead so we verify it appears on Job Card
        td = self.env['automobile.test.drive'].with_user(self.user_sales).create({
            'lead_id': lead.id,
            'partner_id': self.customer.id,
            'fleet_vehicle_id': self.demo_car.id,
            'employee_id': self.employee_driver.id,
            'km_limit': 15.0,
        })
        self.assertEqual(td.action_view_lead()['res_id'], lead.id)

        # Direct Quotation creation from Lead is blocked
        with self.assertRaises(UserError):
            lead.with_user(self.user_sales).action_sale_quotations_new()

        # Marking Lead as Won locks fields AND stage transitions (cannot move back to any other stage)
        initial_stage = lead.stage_id
        won_stage = self.env['crm.stage'].search([('is_won', '=', True)], limit=1)
        lead.with_user(self.user_sales).action_set_won()
        self.assertEqual(lead.won_status, 'won')
        self.assertTrue(lead.is_won_locked)
        self.assertFalse(lead.job_card_id)

        # Won Lead fields are read-only, while test drives remain allowed
        with self.assertRaises(UserError):
            lead.with_user(self.user_sales).write({'customer_budget': 1700000.0})
        with self.assertRaises(UserError):
            lead.with_user(self.user_sales_mgr).write({'name': 'Tampered Won Inquiry'})
        td_action = lead.with_user(self.user_sales).action_schedule_test_drive()
        self.assertEqual(td_action['res_model'], 'automobile.test.drive')
        self.assertEqual(td_action['context']['default_lead_id'], lead.id)

        # Won Lead cannot be moved back to any earlier/other stage or marked Lost
        with self.assertRaises(UserError):
            lead.with_user(self.user_sales).write({'stage_id': initial_stage.id})
        with self.assertRaises(UserError):
            lead.with_user(self.user_sales_mgr).write({'stage_id': initial_stage.id})
        with self.assertRaises(UserError):
            lead.with_user(self.user_sales).action_set_lost()
        self.assertEqual(lead.stage_id, won_stage)
        self.assertEqual(lead.won_status, 'won')
        self.assertTrue(lead.is_won_locked)
        self.assertFalse(lead.job_card_id)

        # Form view locks stage_id statusbar once Won, and Kanban views disable record drag-and-drop
        crm_form_arch = self.env['crm.lead'].get_view(view_type='form')['arch']
        self.assertIn("won_status in ('won', 'lost')", crm_form_arch)
        for model_name in (
            'crm.lead',
            'automobile.job.card',
            'automobile.test.drive',
            'automobile.trade.in',
            'automobile.pdi',
            'automobile.rto.registration',
            'automobile.insurance.policy',
            'automobile.fancy.number',
            'automobile.license.plate',
            'automobile.vehicle.allotment',
            'fleet.vehicle',
            'sale.order',
            'stock.picking',
            'repair.order',
        ):
            kanban_arch = self.env[model_name].get_view(view_type='kanban')['arch']
            self.assertIn('records_draggable="0"', kanban_arch, f'{model_name} kanban should disable drag-and-drop')

        # Job Card is created explicitly via the Create Job Card button
        jc_action = lead.with_user(self.user_sales).action_create_job_card()
        job_card = lead.job_card_id
        self.assertTrue(job_card)
        self.assertEqual(jc_action['res_id'], job_card.id)
        self.assertEqual(job_card.lead_id, lead)
        self.assertEqual(job_card.partner_id, self.customer)
        self.assertEqual(job_card.fleet_model_id, self.model_city)
        self.assertEqual(job_card.vehicle_product_id, zx_spec.product_id)
        self.assertEqual(job_card.customer_budget, 1600000.0)
        self.assertIn(td, job_card.test_drive_ids)

        # Discount can only be added in the Negotiation & Customisation stage
        with self.assertRaises(UserError):
            job_card.with_user(self.user_sales).write({'discount_requested_pct': 5.0})

        # Enter Trade-In details on Job Card, validate 4-digit Trade-In Year constraint
        job_card.with_user(self.user_sales).action_start_negotiation()
        with self.assertRaises(ValidationError):
            job_card.with_user(self.user_sales).write({'trade_in_year': '201'})

        job_card.with_user(self.user_sales).write({
            'has_trade_in': True,
            'trade_in_brand': 'Maruti Suzuki',
            'trade_in_model': 'Swift VXi',
            'trade_in_year': '2019',
            'trade_in_expected_value': 300000.0,
            'trade_in_inspection_location': 'Showroom Bay 2',
            'trade_in_inspection_datetime': fields.Datetime.now(),
        })

        # Trade Employee cannot create inspection from Job Card directly (only Salesperson/Manager)
        with self.assertRaises(AccessError):
            job_card.with_user(self.user_trade_emp).action_create_trade_in_record()

        # Salesperson creates inspection from Job Card; Job Card Trade-In fields lock afterwards
        job_card.with_user(self.user_sales).action_create_trade_in_record()
        trade_in = job_card.trade_in_id
        self.assertEqual(trade_in.job_card_id, job_card)
        self.assertEqual(trade_in.trade_in_brand, 'Maruti Suzuki')
        self.assertEqual(trade_in.trade_in_model, 'Swift VXi')
        self.assertEqual(trade_in.vehicle_year, '2019')
        self.assertEqual(trade_in.expected_value, 300000.0)
        self.assertEqual(trade_in.inspection_location, 'Showroom Bay 2')
        with self.assertRaises(UserError):
            job_card.with_user(self.user_sales).write({'trade_in_brand': 'Tamper'})
        with self.assertRaises(UserError):
            job_card.with_user(self.user_sales).write({'trade_in_expected_value': 500000.0})

        # Salesperson only has read access: cannot create, write, or delete Trade-In records directly
        with self.assertRaises(AccessError):
            self.env['automobile.trade.in'].with_user(self.user_sales).create({
                'partner_id': self.customer.id,
                'trade_in_brand': 'Blocked',
                'trade_in_model': 'Create',
            })
        with self.assertRaises(AccessError):
            trade_in.with_user(self.user_sales).write({'expected_value': 150000.0})
        with self.assertRaises(AccessError):
            trade_in.with_user(self.user_sales).unlink()

        trade_in.with_user(self.user_trade_insp).write({
            'trade_employee_id': self.user_trade_emp.id,
            'inspection_location': 'Showroom Bay 2',
            'registration_number': 'KL-07-AB-1234',
        })
        trade_in.with_user(self.user_trade_insp).action_send_for_inspection()
        with self.assertRaises(UserError):
            trade_in.unlink()

        att = self.env['ir.attachment'].with_user(self.user_trade_emp).create({
            'name': 'car_front.txt',
            'raw': b'front-photo',
        })
        trade_in.with_user(self.user_trade_emp).write({
            'odometer_km': 42000.0,
            'vin_number': 'OLD-VIN-123',
            'assessed_value': 270000.0,
            'attachment_ids': [Command.set([att.id])],
        })
        trade_in.with_user(self.user_trade_emp).action_submit_inspection()
        self.assertEqual(trade_in.state, 'submitted')

        # Locked for Trade Employee once submitted
        with self.assertRaises(AccessError):
            trade_in.with_user(self.user_trade_emp).write({'odometer_km': 100.0})

        # Inspector edits (tracked) and Passes
        trade_in.with_user(self.user_trade_insp).write({'assessed_value': 280000.0})
        trade_in.with_user(self.user_trade_insp).action_pass_trade_in()
        self.assertEqual(trade_in.state, 'passed')
        offer_mail = self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.trade.in'),
            ('res_id', '=', trade_in.id),
        ], order='id desc', limit=1)
        self.assertTrue(offer_mail)
        self.assertTrue(
            any(a.name.endswith('.pdf') for a in offer_mail.attachment_ids),
            'Customer Trade-In offer email should include the PDF evaluation report.',
        )

        # Add Customisation / Accessory & Discount on Job Card
        job_card.with_user(self.user_sales).write({
            'discount_requested_pct': 8.0,
            'customisation_line_ids': [Command.create({
                'product_id': self.accessory_mat.id,
                'name': '3D Floor Mats',
                'quantity': 1.0,
                'price_unit': 6500.0,
                'notes': 'Front & Rear',
            })],
        })
        self.assertEqual(job_card.customisation_total, 6500.0)

        # Before customer acceptance, quotation vals exclude the Trade-In
        pre_accept_vals = job_card._prepare_quotation_vals()
        self.assertFalse(pre_accept_vals.get('has_trade_in'))
        self.assertFalse(pre_accept_vals.get('trade_in_id'))

        # Once Trade-In is customer_accepted, it is included on the Quotation
        trade_in.action_customer_accept()
        self.assertEqual(trade_in.state, 'customer_accepted')

        # Select an applicable Insurance Policy before creating Quotation
        ins_co = self.env['res.partner'].create({'name': 'Default Test Insurer'})
        ins_partner = self.env['automobile.vehicle.insurance'].with_user(self.user_sales_mgr).create({
            'insurance_company_id': ins_co.id,
            'line_ids': [Command.create({
                'vehicle_type_id': self.env.ref('automobile_sales.vehicle_type_car').id,
                'insurance_type': 'bumper_to_bumper',
                'min_years': '1',
                'rate_pct': 3.0,
            })],
        })
        job_card.with_user(self.user_sales).write({'insurance_line_id': ins_partner.line_ids[:1].id})

        # Create Quotation cleanly from Job Card with discount applied directly
        action = job_card.with_user(self.user_sales).action_create_quotation()
        order = self.env['sale.order'].browse(action['res_id'])
        self.assertEqual(job_card.state, 'quoted')
        self.assertEqual(order.job_card_id, job_card)
        self.assertEqual(order.opportunity_id, lead)
        self.assertEqual(order.crm_approved_discount_pct, 8.0)
        self.assertEqual(order.trade_in_id.state, 'applied')
        veh_line = order.order_line.filtered(lambda l: l.automobile_line_type == 'vehicle')[:1]
        self.assertEqual(veh_line.discount, 0.0)
        discount_lines = order.order_line.filtered(lambda l: l.automobile_line_type == 'discount')
        self.assertTrue(discount_lines)
        self.assertLess(sum(discount_lines.mapped('price_subtotal')), 0.0)
        accessory_lines = order.order_line.filtered(lambda l: l.automobile_line_type == 'accessory')
        self.assertEqual(len(accessory_lines), 1)
        self.assertEqual(accessory_lines.product_id, self.accessory_mat)
        self.assertEqual(accessory_lines.price_unit, 6500.0)

        # Job Card is read-only for all users once Quoted
        self.assertFalse(job_card.with_user(self.user_sales).is_editable)
        self.assertFalse(job_card.with_user(self.user_sales_mgr).is_editable)
        with self.assertRaises(AccessError):
            job_card.with_user(self.user_sales).write({'customisation_notes': 'Tamper'})
        with self.assertRaises(AccessError):
            job_card.with_user(self.user_sales_mgr).write({'customisation_notes': 'Manager Tamper'})

        # Reopen Negotiation: updates sync into the existing quotation
        job_card.with_user(self.user_sales_mgr).action_reopen_negotiation()
        self.assertEqual(job_card.state, 'negotiation')
        self.assertEqual(job_card.active_sale_order_id, order)
        job_card.with_user(self.user_sales).write({
            'discount_requested_pct': 10.0,
        })
        self.assertEqual(order.crm_approved_discount_pct, 10.0)
        veh_line = order.order_line.filtered(lambda l: l.automobile_line_type == 'vehicle')[:1]
        self.assertEqual(veh_line.discount, 0.0)
        updated_discount_lines = order.order_line.filtered(lambda l: l.automobile_line_type == 'discount')
        self.assertTrue(updated_discount_lines)
        self.assertIn('10', updated_discount_lines[:1].name)
        update_action = job_card.with_user(self.user_sales).action_update_quotation()
        self.assertEqual(update_action['res_id'], order.id)
        self.assertEqual(job_card.state, 'quoted')
        self.assertEqual(job_card.sale_order_count, 1)
        # Restore original discount before continuing if needed
        self.assertEqual(order.crm_approved_discount_pct, 10.0)

        # Quotation cannot be sent or confirmed before Sales Manager approval
        self.assertEqual(order.automobile_stage, 'draft')
        with self.assertRaises(UserError):
            order.with_user(self.user_sales).action_quotation_send()
        with self.assertRaises(UserError):
            order.with_user(self.user_sales).action_confirm()

        # Salesperson requests manager approval; non-manager cannot approve/reject
        order.with_user(self.user_sales).action_request_manager_approval()
        self.assertEqual(order.manager_approval_state, 'pending')
        self.assertEqual(order.automobile_stage, 'pending_approval')
        with self.assertRaises(AccessError):
            order.with_user(self.user_sales).action_manager_approve()

        # Sales Manager rejects with reason -> salesperson sees warning, reworks, and re-requests approval
        reject_act = order.with_user(self.user_sales_mgr).action_manager_reject()
        self.assertEqual(reject_act.get('res_model'), 'automobile.quotation.reject.wizard')
        reject_wiz = self.env['automobile.quotation.reject.wizard'].with_user(self.user_sales_mgr).create({
            'sale_order_id': order.id,
            'rejection_reason': 'Please revise accessories pricing before sending to customer.',
        })
        reject_wiz.action_confirm_reject()
        self.assertEqual(order.manager_approval_state, 'rejected')
        self.assertEqual(order.automobile_stage, 'manager_rejected')
        self.assertIn('revise accessories', order.manager_rejection_reason)
        with self.assertRaises(UserError):
            order.with_user(self.user_sales).action_quotation_send()

        # Rework and re-request approval -> Manager approves -> can send to customer, still cannot confirm
        order.with_user(self.user_sales).action_request_manager_approval()
        order.with_user(self.user_sales_mgr).action_manager_approve()
        self.assertEqual(order.manager_approval_state, 'approved')
        self.assertEqual(order.automobile_stage, 'manager_approved')
        send_action = order.with_user(self.user_sales).action_quotation_send()
        self.assertEqual(
            send_action['context'].get('default_template_id'),
            self.env.ref('automobile_sales.mail_template_automobile_quotation_customer').id,
        )
        with self.assertRaises(UserError):
            order.with_user(self.user_sales).action_confirm()

        # Customer rejects with reason -> manager approval resets -> rework, re-approve, then customer accepts
        order.action_customer_reject_quotation(reason='Please confirm floor mats inclusion.')
        self.assertEqual(order.customer_approval_state, 'rejected')
        self.assertEqual(order.manager_approval_state, 'draft')
        self.assertEqual(order.automobile_stage, 'customer_rejected')
        order.with_user(self.user_sales).action_request_manager_approval()
        self.assertEqual(order.automobile_stage, 'pending_approval')
        order.with_user(self.user_sales_mgr).action_manager_approve()
        order.action_customer_accept_quotation()
        self.assertEqual(order.customer_approval_state, 'accepted')
        self.assertEqual(order.automobile_stage, 'customer_accepted')


        # Confirm SO -> deferred delivery until RTO Completed; 0 stock means PDI created & vehicle not yet in stock
        order.write({'rto_user_id': self.user_rto.id})
        order.action_confirm()
        self.assertEqual(order.automobile_stage, 'sale')
        self.assertFalse(order.picking_ids)
        self.assertFalse(order.is_delivery_vehicle_in_stock)
        self.assertTrue(order.pdi_id)
        self.assertFalse(order.insurance_policy_id)
        self.assertFalse(order.rto_id)

        # Vehicle becomes available in WH/Stock; Invoice remains gated until PDI Passed
        self.env['stock.quant'].sudo().with_context(inventory_mode=True).create({
            'product_id': zx_spec.product_id.id,
            'location_id': order.warehouse_id.lot_stock_id.id,
            'inventory_quantity': 1.0,
        }).action_apply_inventory()

        self.assertTrue(order.is_delivery_vehicle_in_stock)
        with self.assertRaises(UserError):
            order._create_invoices()

        # Quality Team completes every line (status + mandatory photo), submits -> Quality Inspector passes
        pdi = order.pdi_id
        pdi.with_user(self.user_quality).action_start_inspection()
        sample_photo = base64.b64encode(b'valid-pdi-photo')
        for line in pdi.line_ids:
            line.with_user(self.user_quality).write({
                'status': 'passed',
                'photo': sample_photo,
                'photo_filename': f'{line.id}.jpg',
            })
        pdi.with_user(self.user_quality).action_submit_pdi()
        with self.assertRaises(AccessError):
            pdi.with_user(self.user_quality).write({'notes': 'Post submit fail'})
        pdi.with_user(self.user_quality_insp).write({'notes': 'Inspector checked & verified'})
        pdi.with_user(self.user_quality_insp).action_pass_pdi()
        self.assertEqual(pdi.state, 'passed')
        self.assertNotIn('repair', dict(pdi._fields['failure_disposition'].selection))
        self.assertNotIn('repair', dict(self.env['automobile.pdi.fail.wizard']._fields['disposition'].selection))
        self.assertFalse(order.rto_id)

        # Customer Invoice creation + Payment -> creates Insurance Policy; Policy Issue -> creates RTO & notifies assigned RTO
        policy = self._issue_order_insurance_policy(order, policy_number='POL-ZZ-001')
        self.assertEqual(policy.state, 'issued')
        self.assertTrue(order.rto_id)

        # Registration Group registers RTO -> assigned RTO member notified -> App No & PDF submit -> RC & HSRP Plate -> Road Tax -> Completed
        rto = order.rto_id
        self.assertEqual(rto.rto_user_id, self.user_rto)
        self.assertTrue(rto.rto_assigned_notified)
        self.assertEqual(rto.insurance_policy_number, 'POL-ZZ-001')
        self.assertTrue(rto.insurance_policy_pdf)
        rto_mail = self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.rto.registration'),
            ('res_id', '=', rto.id),
        ], order='id desc', limit=1)
        self.assertTrue(rto_mail)
        self.assertIn(rto.name, rto_mail.subject or '')
        id_proof_zz = self._create_rto_id_proof(rto, 'id_proof_zz.pdf')
        rto.with_user(self.user_rto).write({
            'rto_office': 'Ernakulam RTO',
            'application_no': 'APP-ZZ-9999',
            'rto_application_pdf': base64.b64encode(b'%PDF-1.4\n% RTO Application').decode(),
            'rto_application_filename': 'rto_app_zz.pdf',
            'attachment_ids': [Command.link(id_proof_zz.id)],
        })
        rto.with_user(self.user_rto).action_submit_rto()
        self.assertEqual(rto.state, 'submitted')
        self.assertFalse(rto.rc_number)
        self._advance_rto_payment_to_registration(rto, amount=45000.0)
        self.assertEqual(rto.state, 'registration')
        self.assertTrue(rto.road_tax_payment_id)
        self.assertEqual(rto.road_tax_payment_id.state, 'paid')
        self.assertEqual(rto.road_tax_payment_id.amount, 45000.0)
        self.assertEqual(rto.road_tax_payment_id.partner_id, self.user_rto.partner_id)
        rto.with_user(self.user_rto).write({'perm_reg_no': 'KL-07-ZZ-9999'})
        rto.with_user(self.user_rto).action_mark_registered()
        self.assertEqual(rto.state, 'registered')
        self.assertTrue(rto.license_plate_id)
        self.assertEqual(rto.rc_state, 'pending')
        self.assertEqual(rto.rc_number, 'KL-07-ZZ-9999')
        self.assertTrue(rto.plate_allotted_email_sent)
        self.assertFalse(order.delivery_ready_email_sent)
        self.assertEqual(order.fleet_vehicle_id.license_plate, 'KL-07-ZZ-9999')
        rto.with_user(self.user_rto).write({
            'rc_number': 'RC-KL07-9999',
            'rc_digital_copy': base64.b64encode(b'%PDF-1.4 rc-zz-9999').decode(),
            'rc_digital_filename': 'rc_zz_9999.pdf',
        })
        rto.with_user(self.user_rto).action_rc_digital_issued()

        # Complete HSRP License Plate fitment via separate License Plate record & PO
        hsrp_vendor = self.env['res.partner'].create({'name': 'Rosmerta HSRP Vendor'})
        plate_rec = rto.license_plate_id
        with self.assertRaises(ValidationError):
            self.env['automobile.license.plate'].sudo().create({'rto_id': rto.id})
        with self.assertRaises(UserError):
            plate_rec.sudo().copy()
        plate_rec.with_user(self.user_rto).write({'hsrp_vendor_id': hsrp_vendor.id, 'hsrp_unit_cost': 1200.0})
        plate_rec.with_user(self.user_rto).action_order_plate()
        self.assertTrue(plate_rec.hsrp_po_id)
        plate_rec.with_user(self.user_rto).action_receive_plate()
        plate_rec.with_user(self.user_rto).write({
            'hsrp_front_laser_code': 'IN-F-999901',
            'hsrp_rear_laser_code': 'IN-R-999902',
            'plate_fitment_photo': 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
        })
        plate_rec.with_user(self.user_rto).action_affix_plate()
        self.assertEqual(rto.plate_state, 'affixed')
        rto.with_user(self.user_rto).action_complete_rto()
        self.assertEqual(rto.state, 'completed')
        self.assertTrue(order.picking_ids)
        self.assertTrue(order.delivery_ready_email_sent)

        with self.assertRaises(AccessError):
            rto.with_user(self.user_rto).write({'rto_office': 'Tamper'})
        rto.with_user(self.user_sales_mgr).write({'notes': 'Sales manager verified RTO plate'})
        with self.assertRaises(UserError):
            pdi.unlink()
        with self.assertRaises(UserError):
            rto.unlink()

    def test_05_pdi_line_audit_override_wizard_and_delivery_ownership(self):
        """PDI records checked_by & checked_date, requires override reason popup on failed checks, emails customer, and gates delivery to Admin/Sales Manager/SO Owner."""
        zx_spec = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'showroom_stock',
            'fuel_type': 'gasoline',
            'transmission': 'automatic',
            'color': 'Blue',
            'car_value': 1500000.0,
        })
        vin_unit = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'showroom_stock',
            'product_id': zx_spec.product_id.id,
            'vin_sn': 'VIN-DEL-001',
        })
        vin_unit._receive_into_showroom_stock(self.company)

        order = self.env['sale.order'].with_user(self.user_sales).create({
            'partner_id': self.customer.id,
            'user_id': self.user_sales.id,
            'rto_user_id': self.user_rto.id,
            'fleet_model_id': self.model_city.id,
            'vehicle_product_id': zx_spec.product_id.id,
        })
        order.with_user(self.user_sales).action_request_manager_approval()
        order.with_user(self.user_sales_mgr).action_manager_approve()
        order.action_customer_accept_quotation()
        order.action_confirm()
        self.assertTrue(order.picking_ids)
        self.assertTrue(order.is_delivery_vehicle_in_stock)
        self.assertTrue(order.pdi_id)
        self.assertTrue(order.rto_id)

        pdi = order.pdi_id
        pdi.with_user(self.user_quality_insp).write({
            'quality_user_id': self.user_quality.id,
            'inspection_deadline': fields.Datetime.now(),
        })
        pdi.with_user(self.user_quality_insp).action_assign_quality_employee()
        pdi.with_user(self.user_quality).action_start_inspection()
        sample_photo = base64.b64encode(b'pdi-evidence').decode()
        first_line = pdi.line_ids[:1]
        first_line.with_user(self.user_quality).write({
            'status': 'failed',
            'remarks': 'Minor paint scuff',
            'photo': sample_photo,
            'photo_filename': 'line_1.jpg',
        })
        for line in pdi.line_ids[1:]:
            line.with_user(self.user_quality).write({
                'status': 'passed',
                'photo': sample_photo,
                'photo_filename': f'{line.id}.jpg',
            })
        self.assertEqual(first_line.verified_by_id, self.user_quality)
        self.assertTrue(first_line.checked_date)
        pdi.with_user(self.user_quality).action_submit_pdi()

        # Final invoice creation blocked before PDI, Insurance, and RTO complete
        with self.assertRaises(UserError):
            order._create_invoices()

        # Quality Inspector clicking Mark PDI Passed opens Override Wizard when failed lines exist
        action = pdi.with_user(self.user_quality_insp).action_pass_pdi()
        self.assertIsInstance(action, dict)
        self.assertEqual(action.get('res_model'), 'automobile.pdi.override.wizard')

        wiz = self.env['automobile.pdi.override.wizard'].with_user(self.user_quality_insp).create({
            'pdi_id': pdi.id,
            'override_reason': 'Polished and touched up after inspection; approved for delivery.',
        })
        wiz.action_confirm_override()
        self.assertEqual(pdi.state, 'passed')
        self.assertEqual(pdi.overridden_by_id, self.user_quality_insp)
        self.assertTrue(pdi.override_date)
        self.assertEqual(first_line.status, 'failed')
        self.assertTrue(pdi.pdi_result_email_sent)
        self.assertTrue(order.rto_id)

        # Issue Insurance Policy -> RTO can proceed before full payment
        self._issue_order_insurance_policy(order, policy_number='POL-AA-1234')
        self.assertTrue(order.rto_id)

        # Complete RTO registration
        id_proof_aa = self._create_rto_id_proof(order.rto_id, 'id_proof_aa.pdf')
        order.rto_id.with_user(self.user_rto).write({
            'rto_office': 'Ernakulam RTO',
            'application_no': 'APP-AA-1234',
            'rto_application_pdf': base64.b64encode(b'%PDF-1.4 rto-aa-app').decode(),
            'rto_application_filename': 'rto_aa_app.pdf',
            'attachment_ids': [Command.link(id_proof_aa.id)],
        })
        order.rto_id.with_user(self.user_rto).action_submit_rto()
        self._advance_rto_payment_to_registration(order.rto_id, amount=12000.0)
        order.rto_id.with_user(self.user_rto).write({'perm_reg_no': 'KL-07-AA-1234'})
        order.rto_id.with_user(self.user_rto).action_mark_registered()
        self.assertEqual(order.rto_id.state, 'registered')
        self.assertEqual(order.rto_id.rc_state, 'pending')
        order.rto_id.with_user(self.user_rto).write({
            'rc_number': 'RC-KL07-1234',
            'rc_digital_copy': base64.b64encode(b'%PDF-1.4 rc-aa-1234').decode(),
            'rc_digital_filename': 'rc_aa_1234.pdf',
        })
        order.rto_id.with_user(self.user_rto).action_rc_digital_issued()
        self.assertEqual(order.rto_id.rc_state, 'digital_issued')

        # Affix HSRP plate via linked License Plate record & PO -> Completed
        hsrp_vendor = self.env['res.partner'].create({'name': 'Rosmerta HSRP AA'})
        plate_rec = order.rto_id.license_plate_id
        plate_rec.with_user(self.user_rto).write({'hsrp_vendor_id': hsrp_vendor.id})
        plate_rec.with_user(self.user_rto).action_order_plate()
        plate_rec.with_user(self.user_rto).write({
            'hsrp_front_laser_code': 'IN-F-123401',
            'hsrp_rear_laser_code': 'IN-R-123402',
            'plate_fitment_photo': 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
        })
        plate_rec.with_user(self.user_rto).action_affix_plate()
        order.rto_id.with_user(self.user_rto).action_complete_rto()
        self.assertEqual(order.rto_id.state, 'completed')

        picking = order.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing')[:1]
        self.assertTrue(picking)
        self.assertEqual(picking.automobile_pdi_id, order.pdi_id)
        self.assertEqual(picking.automobile_rto_id, order.rto_id)
        picking.move_ids.write({'quantity': 1.0})

        # Delivery blocked before full customer payment
        with self.assertRaises(UserError):
            picking.with_user(self.user_sales).button_validate()

        # Complete full payment -> unlocks delivery
        self._create_and_pay_customer_invoice(order)

        # Non-authorized users cannot validate delivery
        with self.assertRaises(AccessError):
            picking.with_user(self.user_sales_2).button_validate()
        with self.assertRaises(AccessError):
            picking.with_user(self.user_fleet).button_validate()
        with self.assertRaises(AccessError):
            picking.with_user(self.user_rto).button_validate()

        picking.with_user(self.user_sales).button_validate()
        self.assertEqual(picking.state, 'done')

    def test_06_pdi_photo_gate_repair_loop_and_vendor_return_replacement(self):
        """Enforce mandatory per-line photo, Re-PDI loop (no Repair option), Vendor Return without/with replacement PO & fresh PDI."""
        zx_spec = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'showroom_stock',
            'variant_trim': 'ZX',
            'fuel_type': 'gasoline',
            'transmission': 'automatic',
            'color': 'White',
            'car_value': 1500000.0,
        })
        vendor = self.env['res.partner'].create({'name': 'Honda Plant Vendor'})
        po_orig = self.env['purchase.order'].sudo().create({
            'partner_id': vendor.id,
            'order_line': [Command.create({
                'product_id': zx_spec.product_id.id,
                'product_qty': 1.0,
                'price_unit': 1200000.0,
            })],
        })
        po_orig.button_confirm()
        orig_receipt = po_orig.picking_ids[:1]
        orig_receipt.move_ids.write({'quantity': 1.0})
        orig_receipt.button_validate()

        order = self.env['sale.order'].with_user(self.user_sales).create({
            'partner_id': self.customer.id,
            'user_id': self.user_sales.id,
            'fleet_model_id': self.model_city.id,
            'vehicle_product_id': zx_spec.product_id.id,
        })
        order.with_user(self.user_sales).action_request_manager_approval()
        order.with_user(self.user_sales_mgr).action_manager_approve()
        order.action_customer_accept_quotation()
        order.action_confirm()
        self.assertFalse(order.picking_ids)
        self.assertTrue(order.pdi_id)
        pdi1 = order.pdi_id

        # 4.2: Cannot submit with pending items or missing line photos
        pdi1.with_user(self.user_quality).action_start_inspection()
        with self.assertRaises(UserError):
            pdi1.with_user(self.user_quality).action_submit_pdi()
        pdi1.line_ids.with_user(self.user_quality).write({'status': 'passed'})
        with self.assertRaises(UserError):
            pdi1.with_user(self.user_quality).action_submit_pdi()

        sample_photo = base64.b64encode(b'check-photo')
        for line in pdi1.line_ids:
            line.with_user(self.user_quality).write({'photo': sample_photo, 'photo_filename': f'{line.id}.jpg'})
        pdi1.with_user(self.user_quality).action_submit_pdi()

        # 4.4: Fail with Re-PDI (no Repair option) -> creates Attempt #2 PDI
        fail_act = pdi1.with_user(self.user_quality_insp).action_fail_pdi()
        self.assertEqual(fail_act.get('res_model'), 'automobile.pdi.fail.wizard')
        FailWiz = self.env['automobile.pdi.fail.wizard']
        self.assertNotIn('repair', dict(FailWiz._fields['disposition'].selection))
        fail_wiz1 = FailWiz.with_user(self.user_quality_insp).create({
            'pdi_id': pdi1.id,
            'disposition': 're_pdi',
            'failure_reason': 'Scratch on front bumper',
            're_pdi_employee_mode': 'same',
            're_pdi_user_id': self.user_quality.id,
        })
        fail_wiz1.action_confirm_fail()
        self.assertEqual(pdi1.state, 'failed')
        self.assertEqual(pdi1.failure_disposition, 're_pdi')
        pdi2 = order.pdi_id
        self.assertNotEqual(pdi2, pdi1)
        self.assertEqual(pdi2.previous_pdi_id, pdi1)
        self.assertEqual(pdi2.attempt_number, 2)
        self.assertEqual(pdi1.state, 'failed')

        # 4.6: Fail Attempt #2 with Vendor Return (0 other stock -> creates Replacement PO, not treated as available)
        pdi2.with_user(self.user_quality).action_start_inspection()
        for line in pdi2.line_ids:
            line.with_user(self.user_quality).write({
                'status': 'failed' if line == pdi2.line_ids[:1] else 'passed',
                'photo': sample_photo,
                'photo_filename': f'{line.id}.jpg',
            })
        pdi2.with_user(self.user_quality).action_submit_pdi()

        fail_wiz2 = self.env['automobile.pdi.fail.wizard'].with_user(self.user_quality_insp).with_context(
            default_pdi_id=pdi2.id
        ).create({
            'pdi_id': pdi2.id,
            'disposition': 'vendor_return',
            'failure_reason': 'Engine defect — return to plant vendor',
        })
        self.assertFalse(fail_wiz2.replacement_in_stock)
        fail_wiz2.action_confirm_fail()
        self.assertEqual(pdi2.state, 'failed')
        self.assertTrue(pdi2.return_picking_id)
        self.assertTrue(pdi2.replacement_po_id)
        self.assertFalse(order.is_delivery_vehicle_in_stock)

        # Validate Vendor Return of bad unit, then receive Replacement PO -> triggers Attempt #3 PDI
        pdi2.return_picking_id.move_ids.write({'quantity': 1.0})
        pdi2.return_picking_id.sudo().button_validate()

        repl_po = pdi2.replacement_po_id
        repl_po.sudo().button_confirm()
        repl_receipt = repl_po.picking_ids[:1]
        repl_receipt.move_ids.write({'quantity': 1.0})
        repl_receipt.sudo().button_validate()

        pdi3 = order.pdi_id
        self.assertEqual(pdi3.attempt_number, 3)
        self.assertEqual(pdi3.previous_pdi_id, pdi2)
        self.assertTrue(order.is_delivery_vehicle_in_stock)

        # If Vendor Return runs when ANOTHER good unit IS already in stock -> NO Replacement PO, immediate fresh PDI
        current_qty = self.env['stock.quant'].sudo()._get_available_quantity(zx_spec.product_id, order.warehouse_id.lot_stock_id)
        self.env['stock.quant'].sudo().with_context(inventory_mode=True).create({
            'product_id': zx_spec.product_id.id,
            'location_id': order.warehouse_id.lot_stock_id.id,
            'inventory_quantity': current_qty + 2.0,
        }).action_apply_inventory()

        pdi3.with_user(self.user_quality).action_start_inspection()
        for line in pdi3.line_ids:
            line.with_user(self.user_quality).write({
                'status': 'failed' if line == pdi3.line_ids[:1] else 'passed',
                'photo': sample_photo,
                'photo_filename': f'{line.id}.jpg',
            })
        pdi3.with_user(self.user_quality).action_submit_pdi()
        fail_wiz3 = self.env['automobile.pdi.fail.wizard'].with_user(self.user_quality_insp).create({
            'pdi_id': pdi3.id,
            'disposition': 'vendor_return',
            'failure_reason': 'Minor electrical issue; swap with good showroom unit',
            'vendor_id': vendor.id,
        })
        self.assertTrue(fail_wiz3.replacement_in_stock)
        fail_wiz3.action_confirm_fail()
        self.assertFalse(pdi3.replacement_po_id)
        pdi4 = order.pdi_id
        self.assertEqual(pdi4.attempt_number, 4)

    def test_06_trade_in_email_fallback_reexamination_and_extra_call(self):
        # Simulate blank company & active user email addresses -> email_from fallback must prevent NO_FOUND_FROM
        self.company.sudo().write({'email': False, 'alias_domain_id': False})
        self.env['res.users'].sudo().browse(self.env.uid).write({'email': False})

        lead = self.env['crm.lead'].with_user(self.user_sales).create({
            'name': 'Trade-In Re-Exam Inquiry',
            'partner_id': self.customer.id,
            'email_from': self.customer.email,
        })
        job_card = lead.job_card_id
        job_card.with_user(self.user_sales).write({
            'has_trade_in': True,
            'trade_in_brand': 'Hyundai',
            'trade_in_model': 'i20 Sportz',
            'trade_in_year': '2020',
            'trade_in_expected_value': 450000.0,
            'trade_in_inspection_location': 'Bay 1',
            'trade_in_inspection_datetime': fields.Datetime.now(),
        })
        job_card.with_user(self.user_sales).action_create_trade_in_record()
        ti1 = job_card.trade_in_id
        ti1.with_user(self.user_trade_insp).write({
            'trade_employee_id': self.user_trade_emp.id,
            'registration_number': 'KL-07-CD-5678',
        })
        ti1.with_user(self.user_trade_insp).action_send_for_inspection()

        emp_mail = self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.trade.in'),
            ('res_id', '=', ti1.id),
        ], order='id desc', limit=1)
        self.assertTrue(emp_mail)
        self.assertTrue(emp_mail.email_from)
        self.assertIn(self.user_trade_emp.partner_id, emp_mail.recipient_ids)
        self.assertNotIn(self.customer, emp_mail.recipient_ids)

        ti1.with_user(self.user_trade_emp).write({
            'odometer_km': 32000.0,
            'vin_number': 'HYUNDAI-VIN-001',
            'assessed_value': 400000.0,
            'attachment_ids': [Command.create({
                'name': 'inspection.png',
                'raw': b'fake-png',
                'res_model': 'automobile.trade.in',
                'res_id': ti1.id,
            })],
        })
        ti1.with_user(self.user_trade_emp).action_submit_inspection()
        ti1.with_user(self.user_trade_insp).write({'assessed_value': 410000.0})
        ti1.with_user(self.user_trade_insp).action_pass_trade_in()

        offer_mail = self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.trade.in'),
            ('res_id', '=', ti1.id),
        ], order='id desc', limit=1)
        self.assertTrue(offer_mail.email_from)
        self.assertIn(self.customer, offer_mail.recipient_ids)

        # Rejection requires a non-empty reason
        with self.assertRaises(UserError):
            ti1.action_customer_reject(reason='   ', followup_action='none')

        # Option 2: Re-Examine Same Vehicle -> keeps ti1 rejected, creates Attempt #2, re-links Job Card & emails employee
        ti1.action_customer_reject(reason='Expected at least 4.4L after servicing', followup_action='re_examine')
        self.assertEqual(ti1.state, 'customer_rejected')
        self.assertEqual(ti1.customer_followup_action, 're_examine')
        self.assertEqual(ti1.customer_rejection_reason, 'Expected at least 4.4L after servicing')
        self.assertEqual(ti1.reexamination_count, 1)

        ti2 = ti1.reexamination_ids[:1]
        self.assertEqual(ti2.attempt_number, 2)
        self.assertEqual(ti2.previous_trade_in_id, ti1)
        self.assertEqual(ti2.state, 'pending_inspection')
        self.assertEqual(ti2.trade_in_brand, 'Hyundai')
        self.assertEqual(ti2.trade_in_model, 'i20 Sportz')
        self.assertEqual(job_card.trade_in_id, ti2)

        ti2_mail = self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.trade.in'),
            ('res_id', '=', ti2.id),
        ], order='id desc', limit=1)
        self.assertTrue(ti2_mail)
        self.assertIn(self.user_trade_emp.partner_id, ti2_mail.recipient_ids)

        # Complete Attempt #2 and choose Option 3: Request Extra Trade-In -> Call Activity + Calendar Event
        ti2.with_user(self.user_trade_emp).write({
            'assessed_value': 415000.0,
            'attachment_ids': [Command.create({
                'name': 'reexam.png',
                'raw': b'fake-reexam-png',
                'res_model': 'automobile.trade.in',
                'res_id': ti2.id,
            })],
        })
        ti2.with_user(self.user_trade_emp).action_submit_inspection()
        ti2.with_user(self.user_trade_insp).write({'assessed_value': 420000.0})
        ti2.with_user(self.user_trade_insp).action_pass_trade_in()

        ti2.action_customer_reject(
            reason='Want to bundle a second scooter as an extra trade-in',
            followup_action='extra_trade_in',
            preferred_call_datetime='2026-12-15T11:30',
        )
        self.assertEqual(ti2.state, 'customer_rejected')
        self.assertEqual(ti2.customer_followup_action, 'extra_trade_in')
        self.assertTrue(ti2.extra_trade_in_call_event_id)
        event = ti2.extra_trade_in_call_event_id
        self.assertIn(self.customer, event.partner_ids)
        self.assertIn(self.user_trade_insp.partner_id, event.partner_ids)

        call_type = self.env.ref('mail.mail_activity_data_call')
        activity = self.env['mail.activity'].sudo().search([
            ('res_model', '=', 'automobile.trade.in'),
            ('res_id', '=', ti2.id),
            ('activity_type_id', '=', call_type.id),
        ], limit=1)
        self.assertTrue(activity)
        self.assertEqual(activity.user_id, self.user_trade_insp)
        self.assertEqual(activity.calendar_event_id, event)

    def test_07_job_card_vehicle_product_and_multi_trade_in_quotation_lines(self):
        """Quotation created from Job Card always adds the vehicle product line (even when only fleet_model_id is set) and adds all customer_accepted trade-ins from trade_in_ids."""
        parent_model = self.env['fleet.vehicle.model'].create({
            'name': 'Civic',
            'brand_id': self.brand.id,
            'vehicle_type': 'car',
        })
        child_model = self.env['fleet.vehicle.model'].create({
            'name': 'ZX Turbo',
            'parent_model': parent_model.id,
            'brand_id': self.brand.id,
            'vehicle_type': 'car',
            'default_fuel_type': 'gasoline',
            'base_list_price': 1800000.0,
        })
        self.assertFalse(parent_model.product_id)
        self.assertTrue(child_model.product_id)
        self.assertEqual(child_model.product_id.name, 'Honda / Civic ZX Turbo (Gasoline)')

        # Create trade-in records in different states: only customer_accepted should go to quotation lines
        ti_draft = self.env['automobile.trade.in'].sudo().create({
            'partner_id': self.customer.id,
            'trade_in_brand': 'Suzuki',
            'trade_in_model': 'Alto',
            'assessed_value': 150000.0,
            'state': 'draft',
        })
        ti_rejected = self.env['automobile.trade.in'].sudo().create({
            'partner_id': self.customer.id,
            'trade_in_brand': 'Ford',
            'trade_in_model': 'Figo',
            'assessed_value': 200000.0,
            'state': 'customer_rejected',
        })
        ti_acc_1 = self.env['automobile.trade.in'].sudo().create({
            'partner_id': self.customer.id,
            'trade_in_brand': 'Honda',
            'trade_in_model': 'Jazz',
            'assessed_value': 300000.0,
            'state': 'customer_accepted',
        })
        ti_acc_2 = self.env['automobile.trade.in'].sudo().create({
            'partner_id': self.customer.id,
            'trade_in_brand': 'Toyota',
            'trade_in_model': 'Glanza',
            'assessed_value': 220000.0,
            'state': 'customer_accepted',
        })

        # Create Job Card without passing vehicle_product_id (simulating hidden UI field)
        ins_co = self.env['res.partner'].create({'name': 'Test07 Insurer'})
        ins_partner = self.env['automobile.vehicle.insurance'].with_user(self.user_sales_mgr).create({
            'insurance_company_id': ins_co.id,
            'line_ids': [Command.create({
                'vehicle_type_id': self.env.ref('automobile_sales.vehicle_type_car').id,
                'insurance_type': 'comprehensive',
                'min_years': '1',
                'rate_pct': 2.5,
            })],
        })
        job_card = self.env['automobile.job.card'].with_user(self.user_sales).create({
            'partner_id': self.customer.id,
            'parent_fleet_model_id': parent_model.id,
            'fleet_model_id': child_model.id,
            'trade_in_ids': [Command.set([ti_draft.id, ti_rejected.id, ti_acc_1.id, ti_acc_2.id])],
            'insurance_line_id': ins_partner.line_ids[:1].id,
        })
        self.assertEqual(job_card.vehicle_product_id, child_model.product_id)
        self.assertEqual(job_card.trade_in_count, 4)
        self.assertEqual(job_card.trade_in_assessed_value, 520000.0)

        # Even if an existing Job Card had vehicle_product_id cleared in DB, quotation still resolves & adds vehicle line
        job_card.sudo().with_context(skip_state_lock=True, skip_so_sync=True).write({'vehicle_product_id': False})
        action = job_card.with_user(self.user_sales).action_create_quotation()
        order = self.env['sale.order'].browse(action['res_id'])

        self.assertEqual(order.vehicle_product_id, child_model.product_id)
        veh_lines = order.order_line.filtered(lambda l: l.automobile_line_type == 'vehicle')
        self.assertEqual(len(veh_lines), 1)
        self.assertEqual(veh_lines.product_id, child_model.product_id)
        self.assertEqual(veh_lines.price_unit, 1800000.0)

        ti_lines = order.order_line.filtered(lambda l: l.automobile_line_type == 'trade_in')
        self.assertEqual(len(ti_lines), 2)
        self.assertEqual(set(ti_lines.mapped('trade_in_id').ids), {ti_acc_1.id, ti_acc_2.id})
        self.assertEqual(sum(ti_lines.mapped('price_unit')), -520000.0)
        self.assertEqual(ti_acc_1.state, 'applied')
        self.assertEqual(ti_acc_2.state, 'applied')
        self.assertEqual(ti_draft.state, 'draft')
        self.assertEqual(ti_rejected.state, 'customer_rejected')
        self.assertEqual(set(order.trade_in_ids.ids), {ti_acc_1.id, ti_acc_2.id})

        # Verify Job Card Report SQL query aggregates accepted/applied trade-ins cleanly
        jc_wiz = self.env['automobile.job.card.report.wizard'].create({'partner_id': self.customer.id})
        report_data = jc_wiz._prepare_report_data()
        self.assertGreaterEqual(report_data['record_count'], 1)

        # Reopen negotiation: change child model (without vehicle_product_id) & swap trade-ins -> Update Quotation
        child_model_2 = self.env['fleet.vehicle.model'].create({
            'name': 'VX CVT',
            'parent_model': parent_model.id,
            'brand_id': self.brand.id,
            'vehicle_type': 'car',
            'default_fuel_type': 'gasoline',
            'base_list_price': 1600000.0,
        })
        ti_acc_3 = self.env['automobile.trade.in'].sudo().create({
            'partner_id': self.customer.id,
            'trade_in_brand': 'Hyundai',
            'trade_in_model': 'i20',
            'assessed_value': 250000.0,
            'state': 'customer_accepted',
        })
        job_card.with_user(self.user_sales_mgr).action_reopen_negotiation()
        job_card.with_user(self.user_sales).write({
            'fleet_model_id': child_model_2.id,
            'trade_in_ids': [Command.set([ti_draft.id, ti_acc_1.id, ti_acc_3.id])],
        })
        job_card.with_user(self.user_sales).action_update_quotation()
        self.assertEqual(job_card.vehicle_product_id, child_model_2.product_id)
        self.assertEqual(order.vehicle_product_id, child_model_2.product_id)
        veh_lines = order.order_line.filtered(lambda l: l.automobile_line_type == 'vehicle')
        self.assertEqual(len(veh_lines), 1)
        self.assertEqual(veh_lines.product_id, child_model_2.product_id)
        self.assertEqual(veh_lines.price_unit, 1600000.0)
        ti_lines = order.order_line.filtered(lambda l: l.automobile_line_type == 'trade_in')
        self.assertEqual(set(ti_lines.mapped('trade_in_id').ids), {ti_acc_1.id, ti_acc_3.id})
        self.assertEqual(ti_acc_2.state, 'customer_accepted')
        self.assertFalse(ti_acc_2.sale_order_id)
        self.assertEqual(ti_acc_3.state, 'applied')

        # Cancelling quotation releases all applied trade-ins back to customer_accepted
        order._action_cancel()
        self.assertEqual(ti_acc_1.state, 'customer_accepted')
        self.assertEqual(ti_acc_3.state, 'customer_accepted')

        # CRM Lead created with only parent/child model (no vehicle_product_id) -> Job Card -> Quotation adds vehicle line
        lead_no_prod = self.env['crm.lead'].with_user(self.user_sales).create({
            'name': 'Civic Inquiry (UI style)',
            'type': 'opportunity',
            'partner_id': self.customer.id,
            'parent_fleet_model_id': parent_model.id,
            'fleet_model_id': child_model.id,
        })
        self.assertEqual(lead_no_prod.vehicle_product_id, child_model.product_id)
        lead_no_prod.with_user(self.user_sales).action_set_won()
        lead_no_prod.with_user(self.user_sales).action_create_job_card()
        jc2 = lead_no_prod.job_card_id
        self.assertEqual(jc2.vehicle_product_id, child_model.product_id)
        jc2.with_user(self.user_sales).write({'insurance_line_id': ins_partner.line_ids[:1].id})
        so2_action = jc2.with_user(self.user_sales).action_create_quotation()
        so2 = self.env['sale.order'].browse(so2_action['res_id'])
        self.assertEqual(so2.order_line.filtered(lambda l: l.automobile_line_type == 'vehicle').product_id, child_model.product_id)

    def test_08_trade_in_rejection_email_and_fleet_enhancements(self):
        """Verify rejection email buttons, Vehicle Types on fleet.vehicle.model, Features filtering, Airbags, naming, and Kanban smart button."""
        # 1. Trade-In rejection email includes both Accept and Reject buttons
        ti = self.env['automobile.trade.in'].with_user(self.user_trade_insp).create({
            'partner_id': self.customer.id,
            'trade_in_brand': 'BMW',
            'trade_in_model': 'M4',
            'vehicle_year': '2022',
            'registration_number': 'KL-01-BM-0004',
            'trade_employee_id': self.user_trade_emp.id,
            'inspector_id': self.user_trade_insp.id,
            'expected_value': 4500000.0,
        })
        ti.with_user(self.user_trade_insp).action_send_for_inspection()
        ti.with_user(self.user_trade_emp).write({
            'vin_number': 'BMW-M4-VIN-0004',
            'odometer_km': 15000.0,
            'assessed_value': 4000000.0,
            'attachment_ids': [Command.create({
                'name': 'm4_check.png',
                'raw': b'fake-png',
                'res_model': 'automobile.trade.in',
                'res_id': ti.id,
            })],
        })
        ti.with_user(self.user_trade_emp).action_submit_inspection()
        ti.with_user(self.user_trade_insp).write({'inspector_remarks': 'Chassis damage observed'})
        ti.with_user(self.user_trade_insp).action_reject_trade_in()

        rej_mail = self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.trade.in'),
            ('res_id', '=', ti.id),
        ], order='id desc', limit=1)
        self.assertTrue(rej_mail)
        self.assertIn(f'/automobile/trade_in/{ti.id}/accept/{ti.access_token}', rej_mail.body_html)
        self.assertIn(f'/automobile/trade_in/{ti.id}/reject/{ti.access_token}', rej_mail.body_html)
        self.assertIn('Accept Rejection Result', rej_mail.body_html)
        self.assertIn('Reject & Request Follow-Up', rej_mail.body_html)

        # 2. Vehicle Types on fleet.vehicle.type & Features filtering + Airbags
        vtype_car = self.env.ref('automobile_sales.vehicle_type_car')
        vtype_bike = self.env.ref('automobile_sales.vehicle_type_bike')
        self.assertEqual(vtype_car._name, 'fleet.vehicle.type')
        self.assertEqual(vtype_bike._name, 'fleet.vehicle.type')
        self.assertTrue(vtype_car.has_airbags)
        self.assertFalse(vtype_bike.has_airbags)

        feat_car_only = self.env['automobile.safety.feature'].with_user(self.user_fleet).create({
            'name': 'Panoramic Sunroof',
            'vehicle_type_ids': [Command.set([vtype_car.id])],
        })
        feat_bike_only = self.env['automobile.safety.feature'].with_user(self.user_fleet).create({
            'name': 'Dual-Channel Bike ABS',
            'vehicle_type_ids': [Command.set([vtype_bike.id])],
        })

        airbag_front = self.env.ref('automobile_sales.demo_airbag_type_front_driver')
        airbag_curtain = self.env.ref('automobile_sales.demo_airbag_type_curtain')

        parent_car = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'Creta',
            'brand_id': self.brand.id,
            'vehicle_type_model_id': vtype_car.id,
        })
        year_str = str(fields.Date.today().year)
        child_car = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'SX Option',
            'parent_model': parent_car.id,
            'model_year': year_str,
            'default_fuel_type': 'gasoline',
            'color': 'Pearl White',
            'base_list_price': 1850000.0,
            'safety_feature_ids': [Command.set([feat_car_only.id])],
        })
        # Parent model does not create a product; child CRM & product name follow Brand / Parent + Variant + Year + (Fuel Type, Color)
        expected_car_name = f'Honda / Creta SX Option {year_str} (Gasoline, Pearl White)'
        self.assertFalse(parent_car.product_id)
        self.assertEqual(child_car.display_name, expected_car_name)
        self.assertEqual(child_car.product_id.name, expected_car_name)

        lead = self.env['crm.lead'].with_user(self.user_sales).create({
            'name': 'Creta Interest',
            'partner_id': self.customer.id,
            'parent_fleet_model_id': parent_car.id,
            'fleet_model_id': child_car.id,
        })
        self.assertEqual(lead.fleet_model_id.display_name, expected_car_name)
        self.assertEqual(lead.vehicle_product_id.name, expected_car_name)

        # Feature incompatible with vehicle type raises ValidationError
        with self.assertRaises(ValidationError):
            child_car.write({'safety_feature_ids': [Command.link(feat_bike_only.id)]})

        # Bike model hides/clears airbags
        parent_bike = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'CB350',
            'brand_id': self.brand.id,
            'vehicle_type_model_id': vtype_bike.id,
        })
        child_bike = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'DLX Pro',
            'parent_model': parent_bike.id,
            'default_fuel_type': 'gasoline',
            'color': 'Matte Black',
            'base_list_price': 220000.0,
        })
        veh_bike = self.env['fleet.vehicle'].with_user(self.user_fleet).create({
            'model_id': child_bike.id,
            'vehicle_role': 'showroom_stock',
            'has_airbags': True,
            'airbag_type_ids': [Command.set([airbag_front.id])],
        })
        self.assertFalse(veh_bike.supports_airbags)
        self.assertFalse(veh_bike.has_airbags)
        self.assertFalse(veh_bike.airbag_type_ids)

        veh_car = self.env['fleet.vehicle'].with_user(self.user_fleet).create({
            'model_id': child_car.id,
            'vehicle_role': 'showroom_stock',
            'has_airbags': True,
            'airbag_type_ids': [Command.set([airbag_front.id, airbag_curtain.id])],
        })
        self.assertTrue(veh_car.supports_airbags)
        self.assertTrue(veh_car.has_airbags)
        self.assertEqual(set(veh_car.airbag_type_ids.ids), {airbag_front.id, airbag_curtain.id})
        self.assertIn(feat_car_only, veh_car.safety_feature_ids)

        # 3. fleet.vehicle.model smart button opens Kanban filtered to Showroom Stock, Registered, Reserved, Demo
        state_reg = self.env.ref('fleet.fleet_vehicle_state_registered')
        state_res = self.env.ref('automobile_sales.fleet_vehicle_state_reserved')
        state_demo = self.env.ref('automobile_sales.fleet_vehicle_state_demo')
        state_sold = self.env.ref('automobile_sales.fleet_vehicle_state_delivered')

        child_car_2 = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'EX Base',
            'parent_model': parent_car.id,
            'default_fuel_type': 'diesel',
            'color': 'Silver',
            'base_list_price': 1400000.0,
        })
        v_reg = self.env['fleet.vehicle'].create({'model_id': child_car.id, 'state_id': state_reg.id, 'vehicle_role': 'customer_sold'})
        v_res = self.env['fleet.vehicle'].create({'model_id': child_car_2.id, 'state_id': state_res.id, 'vehicle_role': 'showroom_stock'})
        v_demo = self.env['fleet.vehicle'].create({'model_id': child_car.id, 'state_id': state_demo.id, 'vehicle_role': 'demo_test_drive'})
        v_sold = self.env['fleet.vehicle'].create({'model_id': child_car.id, 'state_id': state_sold.id, 'vehicle_role': 'customer_sold'})

        self.assertEqual(parent_car.vehicle_count, 4)
        self.assertEqual(child_car.vehicle_count, 3)
        self.assertEqual(child_car_2.vehicle_count, 1)

        parent_act = parent_car.action_model_vehicle()
        self.assertEqual(parent_act['view_mode'], 'kanban,list,form')
        parent_vehicles = self.env['fleet.vehicle'].search(parent_act['domain'])
        self.assertEqual(set(parent_vehicles.ids), {veh_car.id, v_reg.id, v_res.id, v_demo.id})
        self.assertNotIn(v_sold, parent_vehicles)

        child_act = child_car.action_model_vehicle()
        self.assertEqual(child_act['view_mode'], 'kanban,list,form')
        child_vehicles = self.env['fleet.vehicle'].search(child_act['domain'])
        self.assertEqual(set(child_vehicles.ids), {veh_car.id, v_reg.id, v_demo.id})
        self.assertNotIn(v_res, child_vehicles)

        # Even with 0 matching vehicles, smart button opens Kanban rather than a blank form
        empty_model = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'EmptyModel',
            'brand_id': self.brand.id,
            'vehicle_type_model_id': vtype_car.id,
        })
        self.assertEqual(empty_model.vehicle_count, 0)
        self.assertEqual(empty_model.action_model_vehicle()['view_mode'], 'kanban,list,form')

    def test_09_insurance_road_tax_category_and_airbag_count(self):
        """Verify Vehicle Insurance config, 1-5 yr filtering, Job Card gate & calculation, Quotation lines, Road Tax rate, Category filter, and Airbag Count."""
        vtype_car = self.env.ref('automobile_sales.vehicle_type_car')
        vtype_bike = self.env.ref('automobile_sales.vehicle_type_bike')
        vtype_car.with_user(self.user_admin).write({'road_tax_rate': 10.0})

        # 1. Vehicle Category filtering by vehicle_type_ids
        cat_sedan = self.env['fleet.vehicle.model.category'].with_user(self.user_fleet).create({
            'name': 'Executive Sedan',
            'vehicle_type_ids': [Command.set([vtype_car.id])],
        })
        cat_cruiser = self.env['fleet.vehicle.model.category'].with_user(self.user_fleet).create({
            'name': 'Cruiser Bike',
            'vehicle_type_ids': [Command.set([vtype_bike.id])],
        })
        parent_car = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'Accord',
            'brand_id': self.brand.id,
            'vehicle_type_model_id': vtype_car.id,
            'category_id': cat_sedan.id,
        })
        with self.assertRaises(ValidationError):
            parent_car.with_user(self.user_fleet).write({'category_id': cat_cruiser.id})

        child_car = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'Hybrid Tech',
            'parent_model': parent_car.id,
            'default_fuel_type': 'full_hybrid',
            'color': 'Blue',
            'base_list_price': 2000000.0,
        })
        self.assertEqual(child_car.category_id, cat_sedan)

        # Child model Ex-Showroom Price must be strictly greater than 0
        with self.assertRaises(ValidationError):
            self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
                'name': 'Zero Price Trim',
                'parent_model': parent_car.id,
                'default_fuel_type': 'gasoline',
                'base_list_price': 0.0,
            })
        with self.assertRaises(ValidationError):
            child_car.with_user(self.user_fleet).write({'base_list_price': -100.0})

        # Updating category on Parent Model propagates to Child Models
        cat_suv_car = self.env['fleet.vehicle.model.category'].with_user(self.user_fleet).create({
            'name': 'Luxury Sedan',
            'vehicle_type_ids': [Command.set([vtype_car.id])],
        })
        parent_car.with_user(self.user_fleet).write({'category_id': cat_suv_car.id})
        self.assertEqual(child_car.category_id, cat_suv_car)
        parent_car.with_user(self.user_fleet).write({'category_id': cat_sedan.id})
        self.assertEqual(child_car.category_id, cat_sedan)

        # 2. Vehicle Insurance Partner & Plans (1-yr vs 2-yr min + bike plan)
        partner_icici = self.env['res.partner'].create({'name': 'ICICI Lombard'})
        partner_hdfc = self.env['res.partner'].create({'name': 'HDFC Ergo'})
        agent = self.env['res.partner'].create({'name': 'Policy Agent'})

        ins_icici = self.env['automobile.vehicle.insurance'].with_user(self.user_sales_mgr).create({
            'insurance_company_id': partner_icici.id,
            'agent_id': agent.id,
            'branch_location': 'Kochi MG Road',
            'line_ids': [
                Command.create({
                    'vehicle_type_id': vtype_car.id,
                    'insurance_type': 'bumper_to_bumper',
                    'min_years': '1',
                    'rate_pct': 3.5,
                }),
                Command.create({
                    'vehicle_type_id': vtype_car.id,
                    'insurance_type': 'zero_dep',
                    'min_years': '2',
                    'rate_pct': 4.0,
                }),
                Command.create({
                    'vehicle_type_id': vtype_bike.id,
                    'insurance_type': 'third_party',
                    'min_years': '1',
                    'rate_pct': 2.0,
                }),
            ],
        })
        ins_hdfc = self.env['automobile.vehicle.insurance'].with_user(self.user_sales_mgr).create({
            'insurance_company_id': partner_hdfc.id,
            'branch_location': 'Ernakulam',
            'line_ids': [
                Command.create({
                    'vehicle_type_id': vtype_car.id,
                    'insurance_type': 'comprehensive',
                    'min_years': '1',
                    'rate_pct': 3.0,
                }),
            ],
        })

        line_1yr = ins_icici.line_ids.filtered(lambda l: l.vehicle_type_id == vtype_car and l.min_years == '1')
        line_2yr = ins_icici.line_ids.filtered(lambda l: l.vehicle_type_id == vtype_car and l.min_years == '2')
        line_bike = ins_icici.line_ids.filtered(lambda l: l.vehicle_type_id == vtype_bike)
        line_hdfc = ins_hdfc.line_ids[:1]

        # 3. Job Card Insurance Tab: year filtering, gate, breakdown & quotation creation
        jc = self.env['automobile.job.card'].with_user(self.user_sales).create({
            'partner_id': self.customer.id,
            'parent_fleet_model_id': parent_car.id,
            'fleet_model_id': child_car.id,
            'customer_insurance_years': '1',
        })
        self.assertIn(line_1yr, jc.applicable_insurance_line_ids)
        self.assertIn(line_hdfc, jc.applicable_insurance_line_ids)
        self.assertNotIn(line_2yr, jc.applicable_insurance_line_ids)
        self.assertNotIn(line_bike, jc.applicable_insurance_line_ids)

        # Required before creating Quotation
        with self.assertRaises(UserError):
            jc.with_user(self.user_sales).action_create_quotation()

        # Select 2 years -> 2-yr min plan becomes applicable
        jc.with_user(self.user_sales).write({'customer_insurance_years': '2'})
        self.assertIn(line_2yr, jc.applicable_insurance_line_ids)
        line_2yr.with_user(self.user_sales).with_context(job_card_id=jc.id).action_select_for_job_card()
        self.assertEqual(jc.insurance_line_id, line_2yr)
        # 2,000,000 * 4% = 80,000/yr * 2 yrs = 160,000
        self.assertEqual(jc.insurance_base_amount, 2000000.0)
        self.assertEqual(jc.insurance_annual_amount, 80000.0)
        self.assertEqual(jc.insurance_calculated_amount, 160000.0)
        self.assertTrue(jc.insurance_calculation_note)

        # Shared insurance service product list_price must NOT be mutated
        ins_product = self.company._get_automobile_service_product('insurance')
        orig_ins_list_price = ins_product.list_price

        action = jc.with_user(self.user_sales).action_create_quotation()
        order = self.env['sale.order'].browse(action['res_id'])
        self.assertEqual(ins_product.list_price, orig_ins_list_price)

        ins_so_line = order.order_line.filtered(lambda l: l.automobile_line_type == 'insurance')[:1]
        self.assertIn(line_2yr.name, ins_so_line.name)
        self.assertEqual(ins_so_line.price_unit, 160000.0)

        # Road tax = 10% of 2,000,000 = 200,000
        rt_so_line = order.order_line.filtered(lambda l: l.automobile_line_type == 'road_tax')[:1]
        self.assertEqual(rt_so_line.price_unit, 200000.0)

        # Job card is locked once quoted (including insurance fields)
        with self.assertRaises(AccessError):
            jc.with_user(self.user_sales).write({'customer_insurance_years': '3'})

        # 4. fleet.vehicle.model & fleet.vehicle computed airbag_count from len(airbag_type_ids)
        ab_1 = self.env.ref('automobile_sales.demo_airbag_type_front_driver')
        ab_2 = self.env.ref('automobile_sales.demo_airbag_type_front_passenger')
        ab_3 = self.env.ref('automobile_sales.demo_airbag_type_curtain')

        child_car.with_user(self.user_fleet).write({
            'has_airbags': True,
            'airbag_type_ids': [Command.set([ab_1.id, ab_2.id])],
        })
        self.assertTrue(child_car.supports_airbags)
        self.assertEqual(child_car.airbag_count, 2)

        veh_from_model = self.env['fleet.vehicle'].with_user(self.user_fleet).create({
            'model_id': child_car.id,
            'vehicle_role': 'showroom_stock',
        })
        self.assertTrue(veh_from_model.has_airbags)
        self.assertEqual(veh_from_model.airbag_count, 2)
        self.assertEqual(set(veh_from_model.airbag_type_ids.ids), {ab_1.id, ab_2.id})

        child_car.with_user(self.user_fleet).write({'has_airbags': False})
        self.assertEqual(child_car.airbag_count, 0)
        self.assertFalse(child_car.airbag_type_ids)
        self.assertEqual(veh_from_model.airbag_count, 0)

        veh = self.env['fleet.vehicle'].with_user(self.user_fleet).create({
            'model_id': child_car.id,
            'vehicle_role': 'showroom_stock',
            'has_airbags': True,
            'airbag_type_ids': [Command.set([ab_1.id, ab_2.id, ab_3.id])],
        })
        self.assertEqual(veh.airbag_count, 3)
        veh.with_user(self.user_fleet).write({'airbag_type_ids': [Command.set([ab_1.id])]})
        self.assertEqual(veh.airbag_count, 1)
        veh.with_user(self.user_fleet).write({'has_airbags': False})
        self.assertEqual(veh.airbag_count, 0)

    def test_10_insurance_policy_agent_email_reject_call_and_reapply(self):
        """SO confirmation emails insurance agent; rejection creates Call activity; wizard re-requests same or new insurer; Vendor Bill & issue."""
        vtype_car = self.env.ref('automobile_sales.vehicle_type_car')
        parent_car = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'i20',
            'brand_id': self.brand.id,
            'vehicle_type_model_id': vtype_car.id,
        })
        child_car = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'Asta',
            'parent_model': parent_car.id,
            'model_year': str(fields.Date.today().year),
            'default_fuel_type': 'gasoline',
            'color': 'Red',
            'base_list_price': 1000000.0,
        })
        self.env['fleet.vehicle'].with_user(self.user_fleet).create({
            'model_id': child_car.id,
            'vehicle_role': 'showroom_stock',
            'vin_sn': 'VIN-INS-1010',
        })
        # Ensure stock on hand for SO confirmation
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.company.id)], limit=1)
        self.env['stock.quant'].sudo().with_context(inventory_mode=True).create({
            'product_id': child_car.product_id.id,
            'location_id': warehouse.lot_stock_id.id,
            'inventory_quantity': 2.0,
        }).action_apply_inventory()

        ins_co_a = self.env['res.partner'].create({'name': 'Apex Insurer', 'email': 'claims@apex.example.com'})
        agent_a = self.env['res.partner'].create({'name': 'Agent Alpha', 'email': 'alpha@apex.example.com', 'parent_id': ins_co_a.id})
        ins_co_b = self.env['res.partner'].create({'name': 'Zenith Insurer', 'email': 'hello@zenith.example.com'})
        agent_b = self.env['res.partner'].create({'name': 'Agent Beta', 'email': 'beta@zenith.example.com', 'parent_id': ins_co_b.id})

        ins_a = self.env['automobile.vehicle.insurance'].with_user(self.user_sales_mgr).create({
            'insurance_company_id': ins_co_a.id,
            'agent_id': agent_a.id,
            'line_ids': [
                Command.create({
                    'vehicle_type_id': vtype_car.id,
                    'insurance_type': 'comprehensive',
                    'min_years': '1',
                    'rate_pct': 2.0,
                }),
                Command.create({
                    'vehicle_type_id': vtype_car.id,
                    'insurance_type': 'bumper_to_bumper',
                    'min_years': '1',
                    'rate_pct': 3.0,
                }),
            ],
        })
        plan_a1 = ins_a.line_ids.filtered(lambda l: l.insurance_type == 'comprehensive')[:1]
        plan_a2 = ins_a.line_ids.filtered(lambda l: l.insurance_type == 'bumper_to_bumper')[:1]

        ins_b = self.env['automobile.vehicle.insurance'].with_user(self.user_sales_mgr).create({
            'insurance_company_id': ins_co_b.id,
            'agent_id': agent_b.id,
            'line_ids': [
                Command.create({
                    'vehicle_type_id': vtype_car.id,
                    'insurance_type': 'zero_dep',
                    'min_years': '1',
                    'rate_pct': 4.0,
                }),
            ],
        })
        plan_b1 = ins_b.line_ids[:1]

        jc = self.env['automobile.job.card'].with_user(self.user_sales).create({
            'partner_id': self.customer.id,
            'user_id': self.user_sales.id,
            'parent_fleet_model_id': parent_car.id,
            'fleet_model_id': child_car.id,
            'customer_insurance_years': '1',
            'insurance_line_id': plan_a1.id,
        })
        jc.with_user(self.user_sales).action_start_negotiation()
        action = jc.with_user(self.user_sales).action_create_quotation()
        order = self.env['sale.order'].browse(action['res_id'])
        order.with_user(self.user_sales).action_request_manager_approval()
        order.with_user(self.user_sales_mgr).action_manager_approve()
        order.sudo().write({'customer_approval_state': 'accepted'})
        order.with_user(self.user_sales).action_confirm()
        self.assertTrue(order.insurance_policy_id)
        self.assertTrue(order.pdi_id)
        self.assertTrue(order.rto_id)
        self.assertTrue(order.picking_ids)
        with self.assertRaises(UserError):
            order._create_invoices()

        pdi = order.pdi_id
        pdi.sudo().write({'inspector_id': self.user_quality_insp.id})
        pdi.with_user(self.user_quality_insp).write({
            'quality_user_id': self.user_quality.id,
            'inspection_deadline': fields.Datetime.now(),
        })
        pdi.with_user(self.user_quality_insp).action_assign_quality_employee()
        pdi.with_user(self.user_quality).action_start_inspection()
        sample_photo = base64.b64encode(b'ins10-pdi-photo').decode()
        for line in pdi.line_ids:
            line.with_user(self.user_quality).write({
                'status': 'passed',
                'photo': sample_photo,
                'photo_filename': f'ins10_{line.id}.jpg',
            })
        pdi.with_user(self.user_quality).action_submit_pdi()
        pdi.with_user(self.user_quality_insp).action_pass_pdi()

        # Passing PDI auto-creates Insurance Policy #1; invoicing stays blocked until Insurance is Issued
        policy_1 = order.insurance_policy_id
        self.assertTrue(policy_1)
        self.assertEqual(policy_1.state, 'requested')
        with self.assertRaises(UserError):
            order._create_invoices()
        self.assertEqual(policy_1.attempt_number, 1)
        self.assertEqual(policy_1.customer_amount, 20000.0)
        self.assertEqual(policy_1.commission_amount, 0.0)
        self.assertEqual(policy_1.payable_amount, 20000.0)
        mail_1 = self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.insurance.policy'),
            ('res_id', '=', policy_1.id),
        ], order='id desc', limit=1)
        self.assertTrue(mail_1)
        self.assertIn('A new car insurance policy for', mail_1.body_html)
        self.assertIn('comprehensive plan.', mail_1.body_html)
        self.assertIn('buyer@customer.example.com, +91-9999900000', mail_1.body_html)
        self.assertIn(f'/automobile/insurance/{policy_1.id}/accept/{policy_1.access_token}', mail_1.body_html)
        self.assertIn(f'/automobile/insurance/{policy_1.id}/reject/{policy_1.access_token}', mail_1.body_html)

        # Agent rejects -> state=rejected + immediate Call activity scheduled with customer
        policy_1.sudo().action_agent_reject('Customer address mismatch on ID proof')
        self.assertEqual(policy_1.state, 'rejected')
        self.assertEqual(policy_1.rejection_reason, 'Customer address mismatch on ID proof')
        call_type = self.env.ref('mail.mail_activity_data_call')
        call_act = policy_1.activity_ids.filtered(lambda a: a.activity_type_id == call_type)
        self.assertTrue(call_act)
        self.assertEqual(call_act.user_id, self.user_sales)
        self.assertEqual(call_act.date_deadline, fields.Date.context_today(policy_1))

        # Re-request SAME company with updated plan & duration after calling customer
        wiz_same = self.env['automobile.insurance.reapply.wizard'].with_user(self.user_sales).create({
            'policy_id': policy_1.id,
            'reapply_mode': 'same_company',
            'customer_insurance_years': '2',
            'insurance_line_id': plan_a2.id,
            'changes_taken': 'Called customer; address corrected and customer opted for 2-Year Bumper to Bumper.',
        })
        self.assertIn(plan_a2, wiz_same.available_insurance_line_ids)
        self.assertNotIn(plan_b1, wiz_same.available_insurance_line_ids)
        wiz_same.action_confirm_reapply()

        policy_2 = order.insurance_policy_id
        self.assertNotEqual(policy_2, policy_1)
        self.assertEqual(policy_1.state, 'rejected')
        self.assertFalse(policy_1.activity_ids)
        self.assertEqual(policy_2.state, 'requested')
        self.assertEqual(policy_2.attempt_number, 2)
        self.assertEqual(policy_2.previous_policy_id, policy_1)
        self.assertEqual(policy_2.customer_amount, 60000.0)
        # SO insurance line is NOT prematurely overwritten while replacement policy is still Requested
        self.assertEqual(order.insurance_amount, 20000.0)
        ins_so_line = order.order_line.filtered(lambda l: l.automobile_line_type == 'insurance')[:1]
        self.assertEqual(ins_so_line.price_unit, 20000.0)
        with self.assertRaises(UserError):
            order._create_invoices()

        # Agent rejects Attempt #2 -> Salesperson switches to NEW insurance company
        policy_2.sudo().action_agent_reject('Underwriting limit exceeded for 2yr B2B')
        self.assertEqual(policy_2.state, 'rejected')
        wiz_new = self.env['automobile.insurance.reapply.wizard'].with_user(self.user_sales).create({
            'policy_id': policy_2.id,
            'reapply_mode': 'new_company',
            'customer_insurance_years': '2',
            'insurance_line_id': plan_b1.id,
            'changes_taken': 'Customer agreed to switch to Zenith Zero Depreciation 2-Year plan.',
        })
        self.assertIn(plan_b1, wiz_new.available_insurance_line_ids)
        self.assertNotIn(plan_a1, wiz_new.available_insurance_line_ids)
        wiz_new.action_confirm_reapply()

        policy_3 = order.insurance_policy_id
        self.assertEqual(policy_3.attempt_number, 3)
        self.assertEqual(policy_3.insurance_company_id, ins_co_b)
        self.assertEqual(policy_3.state, 'requested')
        self.assertEqual(policy_3.customer_amount, 80000.0)
        self.assertEqual(policy_3.commission_amount, 0.0)
        self.assertEqual(policy_3.payable_amount, 80000.0)

        # New insurer's agent accepts -> Vendor Bill created -> Issued with document
        policy_3.sudo().action_agent_accept()
        self.assertEqual(policy_3.state, 'accepted')

        purchase_journal = self.env['account.journal'].sudo().search([
            ('company_id', '=', self.company.id),
            ('type', '=', 'purchase'),
        ], limit=1)
        if purchase_journal:
            policy_3.with_user(self.user_sales_mgr).action_create_vendor_bill()
            self.assertTrue(policy_3.vendor_bill_id)
            self.assertEqual(policy_3.vendor_bill_id.partner_id, ins_co_b)
            self.assertEqual(policy_3.vendor_bill_id.amount_untaxed, 80000.0)

        policy_doc = self.env['ir.attachment'].with_user(self.user_sales).create({
            'name': 'zenith_policy.txt',
            'raw': b'Zenith Policy Certificate POL-2026-999',
        })
        policy_3.with_user(self.user_sales).write({
            'policy_number': 'POL-2026-999',
            'start_date': fields.Date.context_today(policy_3),
            'expiry_date': fields.Date.add(fields.Date.context_today(policy_3), years=2),
            'policy_attachment_ids': [Command.set([policy_doc.id])],
        })
        policy_3.with_user(self.user_sales).action_mark_issued()
        self.assertEqual(policy_3.state, 'issued')
        self.assertEqual(order.fleet_vehicle_id.insurance_policy_id, policy_3)
        self.assertEqual(order.fleet_vehicle_id.insurance_policy_number, 'POL-2026-999')

        # Issuing replacement policy #3 automatically updates the SO insurance fields & SO insurance line
        self.assertEqual(order.insurance_line_id, plan_b1)
        self.assertEqual(order.customer_insurance_years, '2')
        self.assertEqual(order.insurance_amount, 80000.0)
        ins_so_line = order.order_line.filtered(lambda l: l.automobile_line_type == 'insurance')[:1]
        self.assertTrue(ins_so_line)
        self.assertEqual(ins_so_line.price_unit, 80000.0)
        self.assertIn(plan_b1.name, ins_so_line.name)

        # Because the issued insurance changed the SO line, Manager + Customer approval are required before invoicing
        self.assertTrue(order.needs_order_change_approval)
        self.assertEqual(order.manager_approval_state, 'draft')
        self.assertEqual(order.customer_approval_state, 'pending')
        self.assertTrue(order.order_change_summary)
        self.assertTrue(policy_3.so_needs_revision_approval)
        with self.assertRaises(UserError):
            order._create_invoices()
        with self.assertRaises(UserError):
            order.with_user(self.user_sales).action_quotation_send()

        # Salesperson requests manager approval -> Manager rejects -> Re-requests -> Manager approves
        order.with_user(self.user_sales).action_request_manager_approval()
        self.assertEqual(order.manager_approval_state, 'pending')
        with self.assertRaises(UserError):
            order._create_invoices()
        order.with_user(self.user_sales_mgr)._finalize_manager_reject('Verify updated premium with customer first.')
        self.assertEqual(order.state, 'sale')
        self.assertEqual(order.manager_approval_state, 'rejected')
        order.with_user(self.user_sales).action_request_manager_approval()
        order.with_user(self.user_sales_mgr).action_manager_approve()
        self.assertEqual(order.manager_approval_state, 'approved')
        self.assertEqual(order.customer_approval_state, 'pending')
        # Still blocked until Customer accepts
        with self.assertRaises(UserError):
            order._create_invoices()
        send_rev = order.with_user(self.user_sales).action_quotation_send()
        self.assertEqual(
            send_rev['context'].get('default_template_id'),
            self.env.ref('automobile_sales.mail_template_automobile_quotation_customer').id,
        )

        # Customer rejects revised order -> state stays sale, manager approval resets -> re-approve -> customer accepts
        order.action_customer_reject_quotation(reason='Please double check the zero-dep coverage tenure.')
        self.assertEqual(order.state, 'sale')
        self.assertEqual(order.customer_approval_state, 'rejected')
        self.assertEqual(order.manager_approval_state, 'draft')
        with self.assertRaises(UserError):
            order._create_invoices()
        order.with_user(self.user_sales).action_request_manager_approval()
        order.with_user(self.user_sales_mgr).action_manager_approve()
        order.action_customer_accept_quotation()
        self.assertEqual(order.customer_approval_state, 'accepted')
        self.assertFalse(order.needs_order_change_approval)
        self.assertFalse(policy_3.so_needs_revision_approval)

        # RTO is already created in draft; complete RTO before final invoice & full payment
        self.assertTrue(order.rto_id)
        rto = order.rto_id
        id_proof_10 = self._create_rto_id_proof(rto, 'id_proof_10.pdf')
        rto.sudo().write({
            'rto_user_id': self.user_rto.id,
            'rto_office': 'Ernakulam',
            'application_no': 'APP-INS-10',
            'rto_application_pdf': base64.b64encode(b'%PDF-1.4\n% RTO App 10').decode(),
            'rto_application_filename': 'app_10.pdf',
            'attachment_ids': [Command.link(id_proof_10.id)],
            'perm_reg_no': 'KL-07-IN-1010',
        })
        rto.with_user(self.user_rto).action_submit_rto()
        self._advance_rto_payment_to_registration(rto, amount=50000.0)
        rto.with_user(self.user_rto).action_mark_registered()
        rto.with_user(self.user_rto).write({
            'rc_digital_copy': base64.b64encode(b'%PDF-1.4\n% RC 10').decode(),
            'rc_digital_filename': 'rc_10.pdf',
        })
        rto.with_user(self.user_rto).action_rc_digital_issued()
        hsrp_v = self.env['res.partner'].create({'name': 'HSRP Vendor 10'})
        rto.license_plate_id.with_user(self.user_rto).write({'hsrp_vendor_id': hsrp_v.id})
        rto.license_plate_id.with_user(self.user_rto).action_order_plate()
        rto.license_plate_id.with_user(self.user_rto).action_receive_plate()
        rto.license_plate_id.with_user(self.user_rto).action_affix_plate()
        rto.with_user(self.user_rto).action_complete_rto()

        # Now final invoice creation succeeds with the updated insurance line & full payment succeeds
        invoices = self._create_and_pay_customer_invoice(order)
        self.assertIn(invoices.payment_state, ('in_payment', 'paid'))
        self.assertTrue(order.is_customer_invoice_paid)
        self.assertTrue(order.rto_id)

    def test_11_test_drive_followup_email_and_lead_conversion(self):
        """Completing a test drive emails customer without application no.; interested creates CRM lead, not interested marks failed."""
        # 1. Interested path on standalone Test Drive (no pre-existing lead)
        td_1 = self.env['automobile.test.drive'].with_user(self.user_sales).create({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': self.demo_car.id,
            'employee_id': self.employee_driver.id,
            'km_limit': 15.0,
        })
        self.assertFalse(td_1.lead_id)
        td_1.with_user(self.user_sales).action_schedule()
        td_1.with_user(self.user_sales).write({'end_odometer': td_1.start_odometer + 8.0})
        td_1.with_user(self.user_sales).action_complete_test_drive()

        self.assertEqual(td_1.state, 'done')
        self.assertTrue(td_1.followup_email_sent)
        self.assertEqual(td_1.conversion_status, 'pending')

        followup_mail = self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.test.drive'),
            ('res_id', '=', td_1.id),
            ('subject', 'ilike', 'Thank You for Your Test Drive'),
        ], order='id desc', limit=1)
        self.assertTrue(followup_mail)
        self.assertNotIn(td_1.name, followup_mail.subject or '')
        self.assertNotIn(td_1.name, followup_mail.body_html or '')
        self.assertIn(f'/automobile/test_drive/{td_1.id}/interested/{td_1.followup_access_token}', followup_mail.body_html)
        self.assertIn(f'/automobile/test_drive/{td_1.id}/not_interested/{td_1.followup_access_token}', followup_mail.body_html)

        td_1.with_user(self.user_sales).write({
            'customer_experience_rating': 'excellent',
            'customer_feedback': 'Smooth ride and great acceleration',
        })
        td_1.with_user(self.user_sales).action_mark_interested_create_lead()
        self.assertEqual(td_1.conversion_status, 'converted')
        self.assertTrue(td_1.lead_id)
        self.assertFalse(td_1.job_card_id)
        self.assertEqual(td_1.lead_id.partner_id, self.customer)
        self.assertEqual(td_1.lead_id.fleet_model_id, self.model_city)
        self.assertIn('Smooth ride and great acceleration', td_1.lead_id.description or '')

        # Completed + converted test drive remains locked against subsequent edits
        with self.assertRaises(UserError):
            td_1.with_user(self.user_sales).write({'customer_feedback': 'Tampered'})

        # 2. Walk-in Not interested path -> marks Not Interested, no lead created
        td_2 = self.env['automobile.test.drive'].with_user(self.user_sales).create({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': self.demo_car.id,
            'employee_id': self.employee_driver.id,
            'km_limit': 15.0,
        })
        td_2.with_user(self.user_sales).action_schedule()
        td_2.with_user(self.user_sales).write({'end_odometer': td_2.start_odometer + 5.0})
        td_2.with_user(self.user_sales).action_complete_test_drive()
        td_2.with_user(self.user_sales).action_customer_not_interested(
            rating='average',
            feedback='Prefer a larger SUV cabin',
        )
        self.assertEqual(td_2.state, 'not_interested')
        self.assertEqual(td_2.conversion_status, 'not_interested')
        self.assertFalse(td_2.lead_id)
        self.assertEqual(td_2.customer_experience_rating, 'average')
        self.assertEqual(td_2.customer_feedback, 'Prefer a larger SUV cabin')

        # 3. Lead-linked Interested path -> converts Lead to Won and auto-creates Job Card
        lead_int = self.env['crm.lead'].with_user(self.user_sales).create({
            'name': 'City Inquiry - Interested',
            'type': 'opportunity',
            'partner_id': self.customer.id,
            'parent_fleet_model_id': self.model_city_parent.id,
            'fleet_model_id': self.model_city.id,
        })
        td_3 = self.env['automobile.test.drive'].with_user(self.user_sales).create({
            'lead_id': lead_int.id,
            'partner_id': self.customer.id,
            'fleet_vehicle_id': self.demo_car.id,
            'employee_id': self.employee_driver.id,
            'km_limit': 15.0,
        })
        td_3.with_user(self.user_sales).action_schedule()
        td_3.with_user(self.user_sales).write({'end_odometer': td_3.start_odometer + 6.0})
        td_3.with_user(self.user_sales).action_complete_test_drive()
        td_3.with_user(self.user_sales).action_customer_interested(
            rating='excellent',
            feedback='Ready to book today',
        )
        self.assertEqual(td_3.conversion_status, 'converted')
        self.assertEqual(lead_int.won_status, 'won')
        self.assertTrue(lead_int.job_card_id)
        self.assertEqual(td_3.job_card_id, lead_int.job_card_id)

        # 4. Lead-linked Not Interested path -> marks both Test Drive & Lead Not Interested
        lead_ni = self.env['crm.lead'].with_user(self.user_sales).create({
            'name': 'City Inquiry - Not Interested',
            'type': 'opportunity',
            'partner_id': self.customer.id,
            'parent_fleet_model_id': self.model_city_parent.id,
            'fleet_model_id': self.model_city.id,
        })
        td_4 = self.env['automobile.test.drive'].with_user(self.user_sales).create({
            'lead_id': lead_ni.id,
            'partner_id': self.customer.id,
            'fleet_vehicle_id': self.demo_car.id,
            'employee_id': self.employee_driver.id,
            'km_limit': 15.0,
        })
        td_4.with_user(self.user_sales).action_schedule()
        td_4.with_user(self.user_sales).write({'end_odometer': td_4.start_odometer + 4.0})
        td_4.with_user(self.user_sales).action_complete_test_drive()
        td_4.with_user(self.user_sales).action_customer_not_interested(
            rating='poor',
            feedback='Budget mismatch',
        )
        self.assertEqual(td_4.state, 'not_interested')
        self.assertEqual(td_4.conversion_status, 'not_interested')
        self.assertFalse(lead_ni.active)
        self.assertEqual(lead_ni.lost_reason_id.name, 'Not Interested')

    def test_12_license_plate_receive_repair_auto_affix(self):
        """Receiving HSRP plates and clicking Affixed on Vehicle updates plate state directly without repair module, and removed settings are gone."""
        # 1. Verify Fleet & Variant Synchronization fields removed from Configuration Settings
        SettingsModel = self.env['res.config.settings']
        for removed_field in (
            'automobile_trim_attribute_id',
            'automobile_fuel_attribute_id',
            'automobile_transmission_attribute_id',
            'automobile_color_attribute_id',
            'automobile_auto_create_fleet_stock',
        ):
            self.assertNotIn(removed_field, SettingsModel._fields)
            self.assertNotIn(removed_field, self.env['res.company']._fields)
        view_arch = self.env['res.config.settings'].get_view(
            view_id=self.env.ref('automobile_sales.res_config_settings_view_form_automobile').id,
            view_type='form',
        )['arch']
        self.assertNotIn('automobile_fleet_variant', view_arch)

        # 2. Setup vehicle, confirmed SO, passed PDI, and Registered RTO
        vtype_car = self.env.ref('automobile_sales.vehicle_type_car')
        parent_car = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'Polo',
            'brand_id': self.brand.id,
            'vehicle_type_model_id': vtype_car.id,
        })
        child_car = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'GT TSI',
            'parent_model': parent_car.id,
            'model_year': str(fields.Date.today().year),
            'default_fuel_type': 'gasoline',
            'color': 'Red',
            'base_list_price': 1100000.0,
        })
        stock_unit_12 = self.env['fleet.vehicle'].with_user(self.user_fleet).create({
            'model_id': child_car.id,
            'vehicle_role': 'showroom_stock',
            'vin_sn': 'VIN-LP-1212',
        })
        stock_unit_12._receive_into_showroom_stock(self.company)

        hsrp_vendor = self.env['res.partner'].create({'name': 'Plate Vendor Test12'})
        ins_co = self.env['res.partner'].create({'name': 'Test12 Insurer'})
        ins_partner = self.env['automobile.vehicle.insurance'].sudo().create({
            'insurance_company_id': ins_co.id,
            'line_ids': [Command.create({
                'vehicle_type_id': vtype_car.id,
                'insurance_type': 'comprehensive',
                'min_years': '1',
                'rate_pct': 2.0,
            })],
        })
        jc = self.env['automobile.job.card'].with_user(self.user_sales).create({
            'partner_id': self.customer.id,
            'parent_fleet_model_id': parent_car.id,
            'fleet_model_id': child_car.id,
            'customer_insurance_years': '1',
            'insurance_line_id': ins_partner.line_ids[:1].id,
        })
        jc.with_user(self.user_sales).action_start_negotiation()
        action = jc.with_user(self.user_sales).action_create_quotation()
        order = self.env['sale.order'].browse(action['res_id'])
        order.with_user(self.user_sales).action_request_manager_approval()
        order.with_user(self.user_sales_mgr).action_manager_approve()
        order.sudo().write({'customer_approval_state': 'accepted', 'rto_user_id': self.user_rto.id})
        order.with_user(self.user_sales).action_confirm()
        self.assertTrue(order.picking_ids)
        self.assertTrue(order.insurance_policy_id)
        self.assertTrue(order.rto_id)

        # Pass PDI & Issue Insurance -> complete RTO before full payment
        pdi = order.pdi_id
        pdi.sudo().write({'inspector_id': self.user_quality_insp.id})
        pdi.with_user(self.user_quality_insp).write({
            'quality_user_id': self.user_quality.id,
            'inspection_deadline': fields.Datetime.now(),
        })
        pdi.with_user(self.user_quality_insp).action_assign_quality_employee()
        pdi.with_user(self.user_quality).action_start_inspection()
        sample_photo = base64.b64encode(b'lp-pdi-photo').decode()
        for line in pdi.line_ids:
            line.with_user(self.user_quality).write({
                'status': 'passed',
                'photo': sample_photo,
                'photo_filename': f'lp_{line.id}.jpg',
            })
        pdi.with_user(self.user_quality).action_submit_pdi()
        pdi.with_user(self.user_quality_insp).action_pass_pdi()
        self._issue_order_insurance_policy(order, policy_number='POL-LP-1212')

        # Complete RTO & RC so License Plate record is created
        rto = order.rto_id
        id_proof_12 = self._create_rto_id_proof(rto, 'id_proof_12.pdf')
        rto.with_user(self.user_rto).write({
            'rto_office': 'Ernakulam',
            'application_no': 'APP-LP-12',
            'rto_application_pdf': base64.b64encode(b'%PDF-1.4 rto-app-12').decode(),
            'rto_application_filename': 'app_lp_12.pdf',
            'attachment_ids': [Command.link(id_proof_12.id)],
            'perm_reg_no': 'KL-07-LP-1212',
        })
        rto.with_user(self.user_rto).action_submit_rto()
        self._advance_rto_payment_to_registration(rto, amount=25000.0)
        rto.with_user(self.user_rto).action_mark_registered()
        rto.with_user(self.user_rto).write({
            'rc_digital_copy': base64.b64encode(b'%PDF-1.4\n%RC Book').decode(),
            'rc_digital_filename': 'RC-1212.pdf',
        })
        rto.with_user(self.user_rto).action_rc_digital_issued()

        plate = rto.license_plate_id
        self.assertTrue(plate)
        plate.with_user(self.user_rto).write({'hsrp_vendor_id': hsrp_vendor.id, 'hsrp_unit_cost': 1100.0})
        plate.with_user(self.user_rto).action_order_plate()
        self.assertEqual(plate.state, 'ordered')

        # 3. Receive plate -> ready for direct Affixed on Vehicle action
        plate.with_user(self.user_rto).action_receive_plate()
        self.assertEqual(plate.state, 'received')

        # 4. Clicking Affixed on Vehicle directly transitions plate state to affixed
        plate.with_user(self.user_rto).action_affix_plate()
        self.assertEqual(plate.state, 'affixed')
        self.assertEqual(rto.plate_state, 'affixed')
        self.assertTrue(plate.plate_affixed_date)

        # 5. Complete RTO -> Complete Full Payment -> Delivery validates cleanly
        rto.with_user(self.user_rto).action_complete_rto()
        self.assertEqual(rto.state, 'completed')
        self._create_and_pay_customer_invoice(order)
        picking = order.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing')[:1]
        self.assertTrue(picking)
        picking.with_user(self.user_sales).button_validate()
        self.assertEqual(picking.state, 'done')

    def test_09_fancy_number_hsrp_plate_emails_and_rc_workflow(self):
        """End-to-end Fancy Number (Job Card -> SO -> RTO), HSRP Plate emails & gate, and post-delivery RC tracking."""
        self.company.automobile_hsrp_vendor_id = False
        child_city = self.env['fleet.vehicle.model'].create({
            'name': 'City VX Fancy',
            'brand_id': self.brand.id,
            'parent_model': self.model_city_parent.id,
            'vehicle_type': 'car',
            'default_fuel_type': 'gasoline',
            'transmission': 'automatic',
            'base_list_price': 1450000.0,
        })
        spec = self.env['fleet.vehicle'].create({
            'model_id': child_city.id,
            'vehicle_role': 'showroom_stock',
            'fuel_type': 'gasoline',
            'transmission': 'automatic',
            'color': 'Pearl White',
            'car_value': 1450000.0,
        })
        stock_unit = self.env['fleet.vehicle'].create({
            'model_id': child_city.id,
            'vehicle_role': 'showroom_stock',
            'product_id': spec.product_id.id,
            'vin_sn': 'VIN-FANCY-0007',
        })
        stock_unit._receive_into_showroom_stock(self.company)

        # 1. Capture fancy number request on Job Card -> flows to Quotation & SO
        vtype_car = self.env.ref('automobile_sales.vehicle_type_car')
        ins_fancy = self.env['automobile.vehicle.insurance'].sudo().create({
            'insurance_company_id': self.env['res.partner'].create({'name': 'Fancy Insurer'}).id,
            'line_ids': [Command.create({
                'vehicle_type_id': vtype_car.id,
                'insurance_type': 'comprehensive',
                'min_years': '1',
                'rate_pct': 2.0,
            })],
        })
        jc = self.env['automobile.job.card'].with_user(self.user_sales).create({
            'partner_id': self.customer.id,
            'parent_fleet_model_id': self.model_city_parent.id,
            'fleet_model_id': child_city.id,
            'vehicle_product_id': spec.product_id.id,
            'customer_insurance_years': '1',
            'insurance_line_id': ins_fancy.line_ids[:1].id,
            'is_fancy_number': True,
            'fancy_requested_no': 'KL-07-CD-0007',
            'fancy_number_fee': 25000.0,
        })
        jc.action_start_negotiation()
        jc.action_create_quotation()
        order = jc.sale_order_ids[:1]
        self.assertTrue(order.is_fancy_number)
        self.assertEqual(order.fancy_requested_no, 'KL-07-CD-0007')
        self.assertEqual(order.fancy_number_fee, 25000.0)

        order.with_user(self.user_sales).action_request_manager_approval()
        order.with_user(self.user_sales_mgr).action_manager_approve()
        order.action_customer_accept_quotation()
        order.with_user(self.user_sales).write({'rto_user_id': self.user_rto.id})
        order.with_user(self.user_sales).action_confirm()

        # All 4 records (PDI, Insurance, RTO, Delivery) are created immediately upon SO confirmation
        self.assertTrue(order.pdi_id)
        self.assertTrue(order.insurance_policy_id)
        self.assertTrue(order.rto_id)
        self.assertTrue(order.picking_ids)
        # RTO submission is still blocked until Insurance Policy is Issued
        with self.assertRaises(UserError):
            order.rto_id.with_user(self.user_rto).action_submit_rto()

        # Pass PDI & Issue Insurance -> RTO can be submitted before full payment
        pdi = order.pdi_id
        self.assertTrue(pdi)
        pdi.sudo().write({'inspector_id': self.user_quality_insp.id})
        pdi.with_user(self.user_quality_insp).write({
            'quality_user_id': self.user_quality.id,
            'inspection_deadline': fields.Datetime.now(),
        })
        pdi.with_user(self.user_quality_insp).action_assign_quality_employee()
        pdi.with_user(self.user_quality).action_start_inspection()
        sample_photo = base64.b64encode(b'fancy-pdi-photo').decode()
        for line in pdi.line_ids:
            line.with_user(self.user_quality).write({
                'status': 'passed',
                'photo': sample_photo,
                'photo_filename': f'fancy_{line.id}.jpg',
            })
        pdi.with_user(self.user_quality).action_submit_pdi()
        pdi.with_user(self.user_quality_insp).action_pass_pdi()
        self._issue_order_insurance_policy(order, policy_number='POL-FANCY-0007')

        rto = order.rto_id
        self.assertTrue(rto)
        self.assertTrue(rto.is_fancy_number)
        self.assertTrue(rto.fancy_number_id)
        self.assertEqual(rto.fancy_status, 'requested')
        self.assertEqual(rto.fancy_requested_no, 'KL-07-CD-0007')
        self.assertEqual(rto.fancy_number_fee, 25000.0)

        # Single active record per Sales Order & no duplication allowed
        with self.assertRaises(ValidationError):
            self.env['automobile.rto.registration'].sudo().create({'sale_order_id': order.id})
        with self.assertRaises(UserError):
            rto.sudo().copy()
        with self.assertRaises(ValidationError):
            self.env['automobile.fancy.number'].sudo().create({'rto_id': rto.id})
        with self.assertRaises(UserError):
            rto.fancy_number_id.sudo().copy()

        # Cancel RTO -> Create New RTO Registration button creates replacement and links SO
        old_rto = rto
        old_rto.with_user(self.user_sales_mgr).action_cancel()
        self.assertEqual(old_rto.state, 'cancelled')
        self.assertFalse(old_rto.has_active_rto)
        recreate_act = old_rto.with_user(self.user_rto).action_create_new_rto()
        self.assertEqual(recreate_act['res_model'], 'automobile.rto.registration')
        rto = self.env['automobile.rto.registration'].browse(recreate_act['res_id'])
        self.assertNotEqual(rto.id, old_rto.id)
        self.assertEqual(rto.state, 'draft')
        self.assertEqual(order.rto_id, rto)
        self.assertTrue(old_rto.has_active_rto)
        self.assertTrue(rto.fancy_number_id)
        with self.assertRaises(UserError):
            old_rto.with_user(self.user_rto).action_create_new_rto()

        fancy_act = rto.with_user(self.user_rto).action_open_fancy_number()
        self.assertEqual(fancy_act['res_model'], 'automobile.fancy.number')
        self.assertEqual(fancy_act['res_id'], rto.fancy_number_id.id)
        fancy_rec = rto.fancy_number_id

        # Non-RTO group users cannot handle Fancy Number Request
        with self.assertRaises(AccessError):
            fancy_rec.with_user(self.user_sales).write({'fancy_booking_ref': 'UNAUTH'})
        with self.assertRaises(AccessError):
            fancy_rec.with_user(self.user_sales).action_start_auction()

        # 2. RTO validations: invalid reg no, negative fee, blocked smart buttons in draft
        with self.assertRaises(ValidationError):
            rto.with_user(self.user_rto).write({'rto_fee_paid': -100.0})
        with self.assertRaises(ValidationError):
            rto.with_user(self.user_rto).write({'perm_reg_no': 'INVALID@@'})
        with self.assertRaises(UserError):
            rto.with_user(self.user_rto).action_open_license_plate()
        with self.assertRaises(UserError):
            rto.with_user(self.user_rto).action_rc_digital_issued()

        id_proof_0007 = self._create_rto_id_proof(rto, 'id_proof_0007.pdf')
        rto.with_user(self.user_rto).write({
            'rto_office': 'Ernakulam RTO',
            'application_no': 'APP-FANCY-0007',
            'rto_application_pdf': base64.b64encode(b'%PDF-1.4 rto-application-0007').decode(),
            'rto_application_filename': 'rto_app_0007.pdf',
            'attachment_ids': [Command.link(id_proof_0007.id)],
            'rto_fee_paid': 15500.0,
        })
        with self.assertRaises(UserError):
            fancy_rec.with_user(self.user_rto).action_start_auction()
        fancy_rec.with_user(self.user_rto).write({
            'fancy_booking_ref': 'PARI-FANCY-0007',
            'fancy_fee_paid_by': 'dealership',
        })

        # Submit RTO & complete Road Tax Payment -> Registration stage; Fancy auction still gates Mark Registered
        rto.with_user(self.user_rto).action_submit_rto()
        self.assertEqual(rto.state, 'submitted')
        self.assertFalse(rto.rc_number)
        self._advance_rto_payment_to_registration(rto, amount=45000.0)
        self.assertEqual(rto.state, 'registration')

        fancy_rec.with_user(self.user_rto).action_start_auction()
        self.assertEqual(fancy_rec.state, 'auction_pending')
        self.assertEqual(rto.fancy_status, 'auction_pending')
        with self.assertRaises(UserError):
            rto.with_user(self.user_rto).action_mark_registered()

        # 3. Confirming Fancy Allotted requires Allotment Letter (PDF) proof
        with self.assertRaises(UserError):
            fancy_rec.with_user(self.user_rto).action_mark_allotted()
        with self.assertRaises(ValidationError):
            fancy_rec.with_user(self.user_rto).write({
                'fancy_allotment_doc': base64.b64encode(b'not-a-pdf').decode(),
                'fancy_allotment_filename': 'allotment.txt',
            })
        fancy_rec.with_user(self.user_rto).write({
            'fancy_allotment_doc': base64.b64encode(b'%PDF-1.4 fancy-allotment-proof').decode(),
            'fancy_allotment_filename': 'fancy_allotment_0007.pdf',
        })
        fancy_rec.with_user(self.user_rto).action_mark_allotted()
        self.assertEqual(fancy_rec.state, 'allotted')
        self.assertEqual(rto.fancy_status, 'allotted')
        self.assertEqual(rto.perm_reg_no, 'KL-07-CD-0007')

        # Once allotted, Fancy Number form is locked (only notes editable)
        with self.assertRaises(AccessError):
            fancy_rec.with_user(self.user_rto).write({'fancy_booking_ref': 'CHANGED'})

        # In Registration stage, attachment_ids and rto_fee_paid remain locked
        with self.assertRaises(AccessError):
            rto.with_user(self.user_rto).write({'attachment_ids': [Command.clear()]})
        with self.assertRaises(AccessError):
            rto.with_user(self.user_rto).write({'rto_fee_paid': 9999.0})
        rto.with_user(self.user_rto).write({'perm_reg_no': 'KL-07-CD-0007', 'notes': 'Registration with fancy plate'})
        self.assertEqual(rto.notes, 'Registration with fancy plate')

        # RTO & Fancy Number fees sync onto uninvoiced SO lines automatically
        rto_so_line = order.order_line.filtered(lambda l: l.automobile_line_type == 'rto_charge')[:1]
        fancy_so_line = order.order_line.filtered(lambda l: l.automobile_line_type == 'fancy_number')[:1]
        self.assertTrue(rto_so_line)
        self.assertEqual(rto_so_line.price_unit, 15500.0)
        self.assertTrue(fancy_so_line)
        self.assertEqual(fancy_so_line.price_unit, 25000.0)

        # 4. Mark Registered proceeds before full payment -> locks perm_reg_no, creates License Plate + unlocks RC Book tab + sends email
        rto.with_user(self.user_rto).action_mark_registered()
        self.assertEqual(rto.state, 'registered')
        self.assertTrue(rto.license_plate_id)
        self.assertEqual(rto.rc_state, 'pending')
        self.assertEqual(rto.rc_number, 'KL-07-CD-0007')
        self.assertTrue(rto.with_user(self.user_rto).is_rc_editable)
        self.assertTrue(rto.plate_allotted_email_sent)
        with self.assertRaises(AccessError):
            rto.with_user(self.user_rto).write({'perm_reg_no': 'KL-07-XX-1111'})

        # 5. Inline RC Book PDF validations & Digital RC Issued by RTO group
        with self.assertRaises(AccessError):
            rto.with_user(self.user_sales).action_rc_digital_issued()
        with self.assertRaises(ValidationError):
            rto.with_user(self.user_rto).write({'rc_number': '12'})
        with self.assertRaises(UserError):
            rto.with_user(self.user_rto).action_rc_digital_issued()
        with self.assertRaises(ValidationError):
            rto.with_user(self.user_rto).write({
                'rc_digital_copy': base64.b64encode(b'not-a-pdf-image').decode(),
                'rc_digital_filename': 'rc_photo.jpg',
            })

        valid_pdf = base64.b64encode(b'%PDF-1.4\n% Government RC Book PDF').decode()
        rto.with_user(self.user_rto).write({
            'rc_digital_copy': valid_pdf,
            'rc_digital_filename': 'RC-KL07-0007.pdf',
        })
        rto.with_user(self.user_rto).action_rc_digital_issued()
        self.assertEqual(rto.rc_state, 'digital_issued')
        self.assertEqual(rto.rc_number, 'KL-07-CD-0007')
        self.assertTrue(rto.rc_valid_upto and rto.rc_valid_upto > rto.rc_issue_date)
        self.assertFalse(rto.with_user(self.user_rto).is_rc_editable)
        with self.assertRaises(AccessError):
            rto.with_user(self.user_rto).write({'rc_notes': 'TAMPER'})
        self.assertTrue(rto.rc_digital_copy)
        self.assertEqual(rto.rc_digital_filename, 'RC-KL07-0007.pdf')
        self.assertEqual(rto.rc_number, 'KL-07-CD-0007')

        plate_act = rto.with_user(self.user_rto).action_open_license_plate()
        self.assertEqual(plate_act['res_model'], 'automobile.license.plate')
        self.assertEqual(plate_act['res_id'], rto.license_plate_id.id)
        plate_rec = rto.license_plate_id
        with self.assertRaises(ValidationError):
            self.env['automobile.license.plate'].sudo().create({'rto_id': rto.id})
        with self.assertRaises(UserError):
            plate_rec.sudo().copy()

        allotted_mail = self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.license.plate'),
            ('res_id', '=', plate_rec.id),
            ('subject', 'ilike', 'KL-07-CD-0007'),
        ], order='id desc', limit=1)
        self.assertTrue(allotted_mail)

        # 6. Delivery exists already (created on SO confirm) but validation stays blocked until HSRP affixed, RTO Completed, and Full Payment
        self.assertTrue(order.picking_ids)

        with self.assertRaises(UserError):
            plate_rec.with_user(self.user_rto).action_order_plate()

        hsrp_vendor = self.env['res.partner'].create({'name': 'Rosmerta HSRP Pvt Ltd'})
        with self.assertRaises(ValidationError):
            plate_rec.with_user(self.user_rto).write({'hsrp_unit_cost': -50.0})
        plate_rec.with_user(self.user_rto).write({
            'hsrp_vendor_id': hsrp_vendor.id,
            'hsrp_unit_cost': 1150.0,
        })
        plate_rec.with_user(self.user_rto).action_order_plate()
        self.assertEqual(plate_rec.state, 'ordered')
        self.assertTrue(plate_rec.hsrp_po_id)
        self.assertEqual(plate_rec.hsrp_po_id.state, 'purchase')
        self.assertEqual(plate_rec.hsrp_po_id.partner_id, hsrp_vendor)
        self.assertEqual(plate_rec.hsrp_po_id.automobile_license_plate_id, plate_rec)
        self.assertEqual(plate_rec.hsrp_order_no, plate_rec.hsrp_po_id.name)
        po_act = plate_rec.with_user(self.user_rto).action_view_purchase_order()
        self.assertEqual(po_act['res_model'], 'purchase.order')
        self.assertEqual(po_act['res_id'], plate_rec.hsrp_po_id.id)

        # HSRP purchase cost is already included in the RTO registration fee and must not be added to the Sales Order
        self.assertFalse(order.order_line.filtered(lambda l: l.automobile_line_type == 'hsrp_plate'))
        plate_rec.hsrp_po_id.sudo().order_line[:1].write({'price_unit': 1350.0})
        self.assertEqual(plate_rec.hsrp_unit_cost, 1350.0)
        self.assertFalse(order.order_line.filtered(lambda l: l.automobile_line_type == 'hsrp_plate'))

        po_receipt = plate_rec.hsrp_po_id.picking_ids.filtered(lambda p: p.picking_type_code == 'incoming')[:1]
        self.assertTrue(po_receipt)
        self.assertNotEqual(po_receipt.state, 'done')
        plate_rec.with_user(self.user_rto).action_receive_plate()
        self.assertEqual(plate_rec.state, 'received')
        self.assertEqual(po_receipt.state, 'done')
        po_line = plate_rec.hsrp_po_id.sudo().order_line.filtered(lambda l: not l.display_type)[:1]
        self.assertEqual(po_line.qty_received, 1.0)
        self.assertEqual(plate_rec.hsrp_po_id.sudo().receipt_status, 'full')

        with self.assertRaises(ValidationError):
            plate_rec.with_user(self.user_rto).write({
                'hsrp_front_laser_code': 'IN-0007AA',
                'hsrp_rear_laser_code': 'IN-0007AA',
            })

        plate_rec.with_user(self.user_rto).write({
            'hsrp_front_laser_code': 'IN-F-0007A',
            'hsrp_rear_laser_code': 'IN-R-0007B',
            'plate_fitment_photo': 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
        })
        # Direct Affixed on Vehicle action runs action_affix_plate()
        plate_rec.with_user(self.user_rto).action_affix_plate()
        self.assertEqual(plate_rec.state, 'affixed')
        self.assertEqual(rto.plate_state, 'affixed')

        with self.assertRaises(AccessError):
            plate_rec.with_user(self.user_rto).write({'notes': 'Tamper'})

        # HSRP Affixed + Digital RC -> RTO Completed -> Full Payment -> Delivery Ready Email & Delivery validates cleanly
        rto.with_user(self.user_rto).action_complete_rto()
        self.assertEqual(rto.state, 'completed')
        self.assertFalse(order.delivery_ready_email_sent)

        self._create_and_pay_customer_invoice(order)
        order.invalidate_recordset(['is_customer_invoice_paid'])
        self.assertTrue(order.is_customer_invoice_paid)
        self.assertTrue(order.delivery_ready_email_sent)

        picking = order.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing')[:1]
        self.assertTrue(picking)
        picking.move_ids.write({'quantity': 1.0})
        # Delivery Order validates cleanly (PDI Passed + Insurance Issued + RC Issued + RTO Completed + HSRP Affixed + Full Payment)
        picking.with_user(self.user_sales).button_validate()
        self.assertEqual(picking.state, 'done')

    def test_13_gated_pdi_invoice_insurance_rto_road_tax_and_delivery(self):
        """Full end-to-end gated workflow: SO Confirm -> PDI -> Invoice Gate -> Payment -> Insurance -> Assigned RTO -> Plate -> Road Tax Approval -> Completed -> Delivery + Call."""
        vtype_car = self.env.ref('automobile_sales.vehicle_type_car')
        user_rto_other = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Other RTO Officer',
            'login': 'td_rto_other',
            'email': 'other_rto@example.com',
            'group_ids': [Command.set([self.env.ref('automobile_sales.group_rto_registration').id])],
        })
        parent_car = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'Verna',
            'brand_id': self.brand.id,
            'vehicle_type_model_id': vtype_car.id,
        })
        child_car = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'SX',
            'parent_model': parent_car.id,
            'model_year': str(fields.Date.today().year),
            'default_fuel_type': 'gasoline',
            'color': 'Black',
            'base_list_price': 1500000.0,
        })
        stock_unit_13 = self.env['fleet.vehicle'].with_user(self.user_fleet).create({
            'model_id': child_car.id,
            'vehicle_role': 'showroom_stock',
            'vin_sn': 'VIN-GATE-1313',
        })
        stock_unit_13._receive_into_showroom_stock(self.company)

        ins_co = self.env['res.partner'].create({'name': 'Shield General Insurance', 'email': 'claims@shield.example.com'})
        agent = self.env['res.partner'].create({'name': 'Agent Priya', 'email': 'priya@shield.example.com', 'parent_id': ins_co.id})
        ins_partner = self.env['automobile.vehicle.insurance'].sudo().create({
            'insurance_company_id': ins_co.id,
            'agent_id': agent.id,
            'line_ids': [Command.create({
                'vehicle_type_id': vtype_car.id,
                'insurance_type': 'comprehensive',
                'min_years': '1',
                'rate_pct': 3.0,
            })],
        })
        jc = self.env['automobile.job.card'].with_user(self.user_sales).create({
            'partner_id': self.customer.id,
            'user_id': self.user_sales.id,
            'parent_fleet_model_id': parent_car.id,
            'fleet_model_id': child_car.id,
            'customer_insurance_years': '1',
            'insurance_line_id': ins_partner.line_ids[:1].id,
        })
        jc.with_user(self.user_sales).action_start_negotiation()
        action = jc.with_user(self.user_sales).action_create_quotation()
        order = self.env['sale.order'].browse(action['res_id'])
        order.with_user(self.user_sales).write({'rto_user_id': self.user_rto.id})
        order.with_user(self.user_sales).action_request_manager_approval()
        order.with_user(self.user_sales_mgr).action_manager_approve()
        order.action_customer_accept_quotation()
        order.with_user(self.user_sales).action_confirm()

        # 1. On confirm: ALL 4 records (PDI, Insurance, RTO, Delivery) are created immediately
        self.assertTrue(order.pdi_id)
        self.assertTrue(order.picking_ids)
        self.assertTrue(order.insurance_policy_id)
        self.assertTrue(order.rto_id)

        # 2. Final/Regular invoice creation is blocked before PDI/Insurance/RTO complete, while partial Down Payment succeeds
        with self.assertRaises(UserError):
            order.sudo()._create_invoices()
        adv_wiz = self.env['sale.advance.payment.inv'].with_context(
            active_model='sale.order',
            active_ids=[order.id],
        ).sudo().create({'advance_payment_method': 'delivered'})
        with self.assertRaises(UserError):
            adv_wiz.create_invoices()
        dp_wiz = self.env['sale.advance.payment.inv'].with_context(
            active_model='sale.order',
            active_ids=[order.id],
        ).sudo().create({'advance_payment_method': 'percentage', 'amount': 20.0})
        dp_wiz.create_invoices()
        dp_inv = order.invoice_ids.filtered(lambda m: m.move_type == 'out_invoice')[:1]
        self.assertTrue(dp_inv)
        dp_inv.sudo().action_post()
        self.env['account.payment.register'].with_context(
            active_model='account.move',
            active_ids=dp_inv.ids,
        ).sudo().create({}).action_create_payments()
        order.invalidate_recordset(['is_customer_invoice_paid'])
        self.assertFalse(order.is_customer_invoice_paid)

        # Pass PDI
        pdi = order.pdi_id
        pdi.sudo().write({'inspector_id': self.user_quality_insp.id})
        pdi.with_user(self.user_quality_insp).write({
            'quality_user_id': self.user_quality.id,
            'inspection_deadline': fields.Datetime.now(),
        })
        pdi.with_user(self.user_quality_insp).action_assign_quality_employee()
        pdi.with_user(self.user_quality).action_start_inspection()
        sample_photo = base64.b64encode(b'gate13-photo').decode()
        for line in pdi.line_ids:
            line.with_user(self.user_quality).write({
                'status': 'passed',
                'photo': sample_photo,
                'photo_filename': f'g13_{line.id}.jpg',
            })
        pdi.with_user(self.user_quality).action_submit_pdi()
        pdi.with_user(self.user_quality_insp).action_pass_pdi()
        self.assertEqual(pdi.state, 'passed')
        self.assertNotIn('repair', dict(pdi._fields['failure_disposition'].selection))
        self.assertNotIn('repair', dict(self.env['automobile.pdi.fail.wizard']._fields['disposition'].selection))
        policy = order.insurance_policy_id
        self.assertTrue(policy)
        self.assertEqual(policy.state, 'requested')

        # 3. Final invoice remains blocked while Insurance and RTO are incomplete
        with self.assertRaises(UserError):
            order.sudo()._create_invoices()

        # 4. Issuing Insurance Policy enables RTO submission (no full payment needed for RTO)
        policy_doc = self.env['ir.attachment'].sudo().create({
            'name': 'shield_policy_1313.pdf',
            'raw': b'%PDF-1.4\n% Shield Policy Certificate',
            'mimetype': 'application/pdf',
            'res_model': 'automobile.insurance.policy',
            'res_id': policy.id,
        })
        policy.sudo().action_agent_accept_and_issue(
            policy_number='SHIELD-2026-1313',
            attachment_ids=[policy_doc.id],
        )
        self.assertEqual(policy.state, 'issued')

        rto = order.rto_id
        self.assertTrue(rto)
        self.assertEqual(rto.rto_user_id, self.user_rto)
        self.assertTrue(rto.rto_assigned_notified)
        self.assertEqual(rto.insurance_company_id, ins_co)
        self.assertEqual(rto.insurance_policy_number, 'SHIELD-2026-1313')
        self.assertTrue(rto.insurance_policy_pdf)
        self.assertEqual(rto.insurance_policy_filename, 'shield_policy_1313.pdf')
        assigned_mail = self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.rto.registration'),
            ('res_id', '=', rto.id),
            ('subject', 'ilike', rto.name),
        ], order='id desc', limit=1)
        self.assertTrue(assigned_mail)
        self.assertTrue(rto.activity_ids.filtered(lambda a: a.user_id == self.user_rto))

        # 5. Non-assigned RTO member cannot edit/submit; RTO Office & Application No. required to submit
        with self.assertRaises(AccessError):
            rto.with_user(user_rto_other).write({'application_no': 'UNAUTH'})
        with self.assertRaises(AccessError):
            rto.with_user(user_rto_other).action_submit_rto()

        # Submitting without RTO Office / Application Number / Application PDF / ID Proof raises UserError
        with self.assertRaises(UserError):
            rto.with_user(self.user_rto).action_submit_rto()
        rto.with_user(self.user_rto).write({'rto_office': 'Ernakulam'})
        with self.assertRaises(UserError):
            rto.with_user(self.user_rto).action_submit_rto()
        rto.with_user(self.user_rto).write({'application_no': 'APP-1313'})
        with self.assertRaises(UserError):
            rto.with_user(self.user_rto).action_submit_rto()
        with self.assertRaises(ValidationError):
            rto.with_user(self.user_rto).write({
                'rto_application_pdf': base64.b64encode(b'not-a-pdf').decode(),
                'rto_application_filename': 'bad.txt',
            })
        rto.with_user(self.user_rto).write({
            'rto_application_pdf': base64.b64encode(b'%PDF-1.4\n% RTO Application 1313').decode(),
            'rto_application_filename': 'rto_app_1313.pdf',
        })
        with self.assertRaises(UserError):
            rto.with_user(self.user_rto).action_submit_rto()
        id_proof_1313 = self._create_rto_id_proof(rto, 'id_proof_1313.pdf')
        rto.with_user(self.user_rto).write({'attachment_ids': [Command.link(id_proof_1313.id)]})

        rto.with_user(self.user_rto).action_submit_rto()
        self.assertEqual(rto.state, 'submitted')
        self.assertFalse(rto.rc_number)

        rto.with_user(self.user_rto).write({'road_tax_amount': 120000.0})
        rto.with_user(self.user_rto).action_request_road_tax_payment()
        self.assertEqual(rto.state, 'payment_requested')
        self.assertEqual(rto.road_tax_payment_state, 'requested')

        with self.assertRaises(AccessError):
            rto.with_user(self.user_rto).action_approve_and_initiate_road_tax_payment()
        rto.with_user(self.user_sales_mgr).write({'road_tax_payment_ref': 'NEFT-2026-1313'})
        rto.with_user(self.user_sales_mgr).action_approve_and_initiate_road_tax_payment()
        self.assertEqual(rto.state, 'payment_initiated')
        self.assertEqual(rto.road_tax_payment_state, 'payment_initiated')
        self.assertEqual(rto.road_tax_approved_by_id, self.user_sales_mgr)
        self.assertTrue(rto.road_tax_payment_id)
        self.assertEqual(rto.road_tax_payment_id.state, 'paid')
        self.assertEqual(rto.road_tax_payment_id.amount, 120000.0)
        self.assertEqual(rto.road_tax_payment_id.partner_id, self.user_rto.partner_id)
        self.assertIn(rto.name, rto.road_tax_payment_id.memo or '')
        pay_act = rto.with_user(self.user_rto).action_view_road_tax_payment()
        self.assertEqual(pay_act['res_model'], 'account.payment')
        self.assertEqual(pay_act['res_id'], rto.road_tax_payment_id.id)

        with self.assertRaises(UserError):
            rto.with_user(self.user_rto).action_move_to_registration()
        rto.with_user(self.user_rto).write({
            'road_tax_paid_receipt_pdf': base64.b64encode(b'%PDF-1.4\n% Paid Tax Receipt').decode(),
            'road_tax_paid_receipt_filename': 'paid_tax_1313.pdf',
        })
        rto.with_user(self.user_rto).action_move_to_registration()
        self.assertEqual(rto.state, 'registration')
        self.assertEqual(rto.road_tax_payment_state, 'completed')

        # 6. Mark Registered -> creates HSRP Plate & unlocks RC Book tab -> Affix Plate + Issue Digital RC -> Submit RTO Details & Complete
        rto.with_user(self.user_rto).write({'perm_reg_no': 'KL-07-GT-1313'})
        rto.with_user(self.user_rto).action_mark_registered()
        self.assertEqual(rto.state, 'registered')
        self.assertTrue(rto.license_plate_id)
        self.assertEqual(rto.rc_state, 'pending')

        plate = rto.license_plate_id
        hsrp_vendor = self.env['res.partner'].create({'name': 'HSRP Vendor 13'})
        plate.with_user(self.user_rto).write({'hsrp_vendor_id': hsrp_vendor.id, 'hsrp_unit_cost': 1000.0})
        plate.with_user(self.user_rto).action_order_plate()
        plate.with_user(self.user_rto).action_receive_plate()
        plate.with_user(self.user_rto).action_affix_plate()
        self.assertEqual(plate.state, 'affixed')

        rto.with_user(self.user_rto).write({
            'rc_digital_copy': base64.b64encode(b'%PDF-1.4\n% Digital RC 1313').decode(),
            'rc_digital_filename': 'rc_1313.pdf',
        })
        rto.with_user(self.user_rto).action_rc_digital_issued()

        # 7. Completing RTO still validates RTO Application PDF
        rto.with_user(self.user_rto).write({'rto_application_pdf': False, 'rto_application_filename': False})
        with self.assertRaises(UserError):
            rto.with_user(self.user_rto).action_complete_rto()
        with self.assertRaises(ValidationError):
            rto.with_user(self.user_rto).write({
                'rto_application_pdf': base64.b64encode(b'not-a-pdf').decode(),
                'rto_application_filename': 'bad.txt',
            })
        rto.with_user(self.user_rto).write({
            'rto_application_pdf': base64.b64encode(b'%PDF-1.4\n% RTO Application 1313').decode(),
            'rto_application_filename': 'rto_app_1313.pdf',
        })
        rto.with_user(self.user_rto).action_complete_rto()
        self.assertEqual(rto.state, 'completed')
        self.assertEqual(rto.road_tax_payment_state, 'completed')

        # 8. Delivery still blocked until full customer payment is completed
        picking = order.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing')[:1]
        self.assertTrue(picking)
        self.assertEqual(picking.automobile_pdi_id, pdi)
        self.assertEqual(picking.automobile_rto_id, rto)
        self.assertEqual(picking.automobile_insurance_policy_id, policy)
        picking.move_ids.write({'quantity': 1.0})
        with self.assertRaises(UserError):
            picking.with_user(self.user_sales).button_validate()

        # 9. Create Final Regular Invoice (deducting 20% down payment) & Complete Full Payment -> Delivery Ready email + Call Activity
        final_wiz = self.env['sale.advance.payment.inv'].with_context(
            active_model='sale.order',
            active_ids=[order.id],
        ).sudo().create({'advance_payment_method': 'delivered', 'deduct_down_payments': True})
        final_wiz.create_invoices()
        final_inv = order.invoice_ids.filtered(lambda m: m.move_type == 'out_invoice' and m.state == 'draft')[:1]
        self.assertTrue(final_inv)
        final_inv.sudo().action_post()
        self.env['account.payment.register'].with_context(
            active_model='account.move',
            active_ids=final_inv.ids,
        ).sudo().create({}).action_create_payments()
        order.invalidate_recordset(['is_customer_invoice_paid'])
        self.assertTrue(order.is_customer_invoice_paid)
        self.assertTrue(order.delivery_ready_email_sent)
        ready_mail = self.env['mail.mail'].sudo().search([
            ('model', '=', 'sale.order'),
            ('res_id', '=', order.id),
            ('subject', 'ilike', 'Ready for Delivery'),
        ], order='id desc', limit=1)
        self.assertTrue(ready_mail)
        self.assertIn('sales agent will contact you', ready_mail.body_html)
        self.assertTrue(ready_mail.attachment_ids)

        call_type = self.env.ref('mail.mail_activity_data_call')
        del_call = picking.activity_ids.filtered(lambda a: a.activity_type_id == call_type)
        self.assertTrue(del_call)
        self.assertEqual(del_call.user_id, self.user_sales)

        picking.with_user(self.user_sales).button_validate()
        self.assertEqual(picking.state, 'done')

    def test_12_vehicle_product_serial_uniqueness_and_child_qty_available(self):
        """Vehicle products always store_by serial, child models allow only one product, and child model exposes qty_available."""
        brand = self.env['fleet.vehicle.model.brand'].create({'name': 'Toyota'})
        parent_model = self.env['fleet.vehicle.model'].create({
            'name': 'Fortuner',
            'brand_id': brand.id,
            'vehicle_type': 'car',
        })
        child_model = self.env['fleet.vehicle.model'].create({
            'name': 'Legender',
            'parent_model': parent_model.id,
            'default_fuel_type': 'diesel',
            'color': 'Pearl White',
            'base_list_price': 4500000.0,
        })

        # 1. Auto-created product for child model is always stored by unique serial & engine number
        prod = child_model.product_id
        self.assertTrue(prod)
        self.assertTrue(prod.is_vehicle)
        self.assertTrue(prod.is_storable)
        self.assertEqual(prod.tracking, 'serial')
        self.assertEqual(prod.store_by, 'serial_engine')

        # Attempting to change store_by / tracking / is_storable on product or template always keeps serial_engine
        prod.write({'store_by': 'quantity'})
        self.assertEqual(prod.store_by, 'serial_engine')
        self.assertEqual(prod.tracking, 'serial')
        self.assertTrue(prod.is_storable)

        prod.write({'tracking': 'lot'})
        self.assertEqual(prod.store_by, 'serial_engine')
        self.assertEqual(prod.tracking, 'serial')

        prod.product_tmpl_id.write({'store_by': 'untracked'})
        self.assertEqual(prod.store_by, 'serial_engine')
        self.assertEqual(prod.tracking, 'serial')
        self.assertTrue(prod.is_storable)

        # 2. Direct creation, conversion, re-linking, or duplication of vehicle products is blocked
        child_model_unlinked = self.env['fleet.vehicle.model'].with_context(skip_model_variant_sync=True).create({
            'name': 'GR Sport',
            'parent_model': parent_model.id,
            'default_fuel_type': 'diesel',
            'color': 'Black',
            'base_list_price': 4800000.0,
        })
        self.assertFalse(child_model_unlinked.product_id)

        with self.assertRaises(UserError):
            self.env['product.product'].create({
                'name': 'Direct Vehicle Product',
                'type': 'consu',
                'is_vehicle': True,
                'parent_fleet_model_id': parent_model.id,
                'fleet_model_id': child_model_unlinked.id,
            })

        with self.assertRaises(UserError):
            self.env['product.product'].create({
                'name': 'Missing Models Vehicle Test',
                'type': 'consu',
                'is_vehicle': True,
            })

        regular_prod = self.env['product.product'].create({
            'name': 'Regular Non-Vehicle Product',
            'type': 'consu',
            'store_by': 'quantity',
        })
        self.assertEqual(regular_prod.store_by, 'quantity')
        with self.assertRaises(UserError):
            regular_prod.write({'is_vehicle': True})
        with self.assertRaises(UserError):
            regular_prod.write({'fleet_model_id': child_model_unlinked.id})

        with self.assertRaises(UserError):
            prod.copy()
        with self.assertRaises(UserError):
            prod.product_tmpl_id.copy()

        # Normal fields on an existing vehicle product can still be updated
        prod.write({'default_code': 'FORT-LEG-01'})
        self.assertEqual(prod.default_code, 'FORT-LEG-01')

        # Even via internal context, creating a duplicate product for a child model that already has one is blocked
        with self.assertRaises(ValidationError):
            self.env['product.product'].with_context(allow_vehicle_product_create=True).create({
                'name': 'Duplicate Child Vehicle Product',
                'type': 'consu',
                'is_vehicle': True,
                'parent_fleet_model_id': parent_model.id,
                'fleet_model_id': child_model.id,
            })

        # Creating multiple fleet vehicles on the child model reuses its single product
        veh_1 = self.env['fleet.vehicle'].create({
            'model_id': child_model.id,
            'vehicle_role': 'showroom_stock',
            'vin_sn': 'VIN-FORT-001',
        })
        veh_2 = self.env['fleet.vehicle'].create({
            'model_id': child_model.id,
            'vehicle_role': 'showroom_stock',
            'vin_sn': 'VIN-FORT-002',
        })
        self.assertEqual(veh_1.product_id, prod)
        self.assertEqual(veh_2.product_id, prod)
        self.assertEqual(len(child_model.product_variant_ids), 1)

        # 3. qty_available shown on the child model matches on-hand serial stock (and 0 on parent model)
        self.assertEqual(parent_model.qty_available, 0.0)
        self.assertEqual(child_model.qty_available, 0.0)

        veh_1._receive_into_showroom_stock(self.company)
        veh_2._receive_into_showroom_stock(self.company)
        child_model.invalidate_recordset(['qty_available'])
        prod.invalidate_recordset(['qty_available'])
        self.assertEqual(prod.qty_available, 2.0)
        self.assertEqual(child_model.qty_available, 2.0)
        self.assertEqual(parent_model.qty_available, 0.0)

    def test_21_same_insurance_no_reapproval_and_so_line_edit_reapproval(self):
        """Same insurance issued needs no re-approval; any SO line edit (pre- or post-confirm) requires Manager + Customer approval."""
        vtype_car = self.env.ref('automobile_sales.vehicle_type_car')
        parent_car = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'Verna',
            'brand_id': self.brand.id,
            'vehicle_type_model_id': vtype_car.id,
        })
        child_car = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'SX',
            'parent_model': parent_car.id,
            'model_year': str(fields.Date.today().year),
            'default_fuel_type': 'gasoline',
            'color': 'Silver',
            'base_list_price': 1000000.0,
        })
        self.env['fleet.vehicle'].with_user(self.user_fleet).create({
            'model_id': child_car.id,
            'vehicle_role': 'showroom_stock',
            'vin_sn': 'VIN-REV-2101',
        })
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.company.id)], limit=1)
        self.env['stock.quant'].sudo().with_context(inventory_mode=True).create({
            'product_id': child_car.product_id.id,
            'location_id': warehouse.lot_stock_id.id,
            'inventory_quantity': 2.0,
        }).action_apply_inventory()

        ins_co = self.env['res.partner'].create({'name': 'Steady Insurer', 'email': 'steady@insurer.example.com'})
        ins_rec = self.env['automobile.vehicle.insurance'].with_user(self.user_sales_mgr).create({
            'insurance_company_id': ins_co.id,
            'line_ids': [
                Command.create({
                    'vehicle_type_id': vtype_car.id,
                    'insurance_type': 'comprehensive',
                    'min_years': '1',
                    'rate_pct': 2.0,
                }),
            ],
        })
        plan_same = ins_rec.line_ids[:1]

        jc = self.env['automobile.job.card'].with_user(self.user_sales).create({
            'partner_id': self.customer.id,
            'user_id': self.user_sales.id,
            'parent_fleet_model_id': parent_car.id,
            'fleet_model_id': child_car.id,
            'customer_insurance_years': '1',
            'insurance_line_id': plan_same.id,
        })
        jc.with_user(self.user_sales).action_start_negotiation()
        order = self.env['sale.order'].browse(jc.with_user(self.user_sales).action_create_quotation()['res_id'])

        # 1. Pre-confirmation: editing an order line after approval resets Manager & Customer approval
        order.with_user(self.user_sales).action_request_manager_approval()
        order.with_user(self.user_sales_mgr).action_manager_approve()
        order.action_customer_accept_quotation()
        self.assertEqual(order.manager_approval_state, 'approved')
        self.assertEqual(order.customer_approval_state, 'accepted')

        rto_line = order.order_line.filtered(lambda l: l.automobile_line_type == 'rto_charge')[:1]
        rto_line.with_user(self.user_sales).write({'price_unit': rto_line.price_unit + 1500.0})
        self.assertEqual(order.manager_approval_state, 'draft')
        self.assertEqual(order.customer_approval_state, 'pending')
        with self.assertRaises(UserError):
            order.with_user(self.user_sales).action_confirm()

        # Re-approve & confirm SO
        order.with_user(self.user_sales).action_request_manager_approval()
        order.with_user(self.user_sales_mgr).action_manager_approve()
        order.action_customer_accept_quotation()
        order.with_user(self.user_sales).action_confirm()

        # Pass PDI -> Policy #1 requested
        pdi = order.pdi_id
        pdi.sudo().write({'inspector_id': self.user_quality_insp.id})
        pdi.with_user(self.user_quality_insp).write({
            'quality_user_id': self.user_quality.id,
            'inspection_deadline': fields.Datetime.now(),
        })
        pdi.with_user(self.user_quality_insp).action_assign_quality_employee()
        pdi.with_user(self.user_quality).action_start_inspection()
        sample_photo = base64.b64encode(b'rev21-pdi-photo').decode()
        for line in pdi.line_ids:
            line.with_user(self.user_quality).write({
                'status': 'passed',
                'photo': sample_photo,
                'photo_filename': f'rev21_{line.id}.jpg',
            })
        pdi.with_user(self.user_quality).action_submit_pdi()
        pdi.with_user(self.user_quality_insp).action_pass_pdi()

        # 2. Reject Policy #1 and re-issue with the EXACT SAME plan, duration, and premium -> NO re-approval needed
        policy_1 = order.insurance_policy_id
        policy_1.sudo().action_agent_reject('KYC address typo, please resend')
        wiz_same = self.env['automobile.insurance.reapply.wizard'].with_user(self.user_sales).create({
            'policy_id': policy_1.id,
            'reapply_mode': 'same_company',
            'customer_insurance_years': '1',
            'insurance_line_id': plan_same.id,
            'changes_taken': 'Corrected KYC address; kept exact same plan and 1-year tenure.',
        })
        wiz_same.action_confirm_reapply()
        policy_2 = order.insurance_policy_id
        policy_2.sudo().action_agent_accept()
        doc = self.env['ir.attachment'].with_user(self.user_sales).create({
            'name': 'steady_policy.pdf',
            'raw': b'%PDF-1.4 same-policy',
        })
        policy_2.with_user(self.user_sales).write({
            'policy_number': 'POL-SAME-001',
            'start_date': fields.Date.context_today(policy_2),
            'expiry_date': fields.Date.add(fields.Date.context_today(policy_2), years=1),
            'policy_attachment_ids': [Command.set([doc.id])],
        })
        policy_2.with_user(self.user_sales).action_mark_issued()

        # Same insurance issued -> approvals remain intact, no revision approval needed
        self.assertFalse(order.needs_order_change_approval)
        self.assertEqual(order.manager_approval_state, 'approved')
        self.assertEqual(order.customer_approval_state, 'accepted')

        # 3. Manual SO line update on confirmed order -> resets approval & blocks invoice until Manager + Customer approve
        rto_line.with_user(self.user_sales).write({'price_unit': rto_line.price_unit + 2500.0})
        self.assertTrue(order.needs_order_change_approval)
        self.assertEqual(order.manager_approval_state, 'draft')
        self.assertEqual(order.customer_approval_state, 'pending')
        with self.assertRaises(UserError):
            order._create_invoices()

        # Manager approves + Customer accepts -> complete RTO -> final invoice succeeds
        order.with_user(self.user_sales).action_request_manager_approval()
        order.with_user(self.user_sales_mgr).action_manager_approve()
        order.with_user(self.user_sales).action_customer_accept_quotation()
        self.assertFalse(order.needs_order_change_approval)

        rto = order.rto_id
        self.assertTrue(rto)
        id_proof_21 = self._create_rto_id_proof(rto, 'id_proof_21.pdf')
        rto.sudo().write({
            'rto_user_id': self.user_rto.id,
            'rto_office': 'Ernakulam',
            'application_no': 'APP-REV-21',
            'rto_application_pdf': base64.b64encode(b'%PDF-1.4\n% RTO 21').decode(),
            'rto_application_filename': 'app_21.pdf',
            'attachment_ids': [Command.link(id_proof_21.id)],
            'perm_reg_no': 'KL-07-RV-2121',
        })
        rto.with_user(self.user_rto).action_submit_rto()
        self._advance_rto_payment_to_registration(rto, amount=40000.0)
        rto.with_user(self.user_rto).action_mark_registered()
        rto.with_user(self.user_rto).write({
            'rc_digital_copy': base64.b64encode(b'%PDF-1.4\n% RC 21').decode(),
            'rc_digital_filename': 'rc_21.pdf',
        })
        rto.with_user(self.user_rto).action_rc_digital_issued()
        hsrp_v21 = self.env['res.partner'].create({'name': 'HSRP Vendor 21'})
        rto.license_plate_id.with_user(self.user_rto).write({'hsrp_vendor_id': hsrp_v21.id})
        rto.license_plate_id.with_user(self.user_rto).action_order_plate()
        rto.license_plate_id.with_user(self.user_rto).action_receive_plate()
        rto.license_plate_id.with_user(self.user_rto).action_affix_plate()
        rto.with_user(self.user_rto).action_complete_rto()

        invoices = self._create_and_pay_customer_invoice(order)
        self.assertIn(invoices.payment_state, ('in_payment', 'paid'))
        self.assertTrue(order.is_customer_invoice_paid)
        self.assertTrue(order.rto_id)

    def test_22_customer_buttons_eager_records_down_payment_insurance_change_and_delivery_gate(self):
        """Salesperson/Manager Customer Accept & Reject buttons -> Eager PDI/Insurance/RTO/Delivery -> Down Payment -> Insurance Change -> Revision Approval -> RTO -> Final Invoice -> Full Payment -> Delivery."""
        vtype_car = self.env.ref('automobile_sales.vehicle_type_car')
        parent_car = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'Creta',
            'brand_id': self.brand.id,
            'vehicle_type_model_id': vtype_car.id,
        })
        child_car = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'SX(O)',
            'parent_model': parent_car.id,
            'model_year': str(fields.Date.today().year),
            'default_fuel_type': 'gasoline',
            'color': 'White',
            'base_list_price': 1000000.0,
        })
        stock_unit = self.env['fleet.vehicle'].with_user(self.user_fleet).create({
            'model_id': child_car.id,
            'vehicle_role': 'showroom_stock',
            'vin_sn': 'VIN-DP-2222',
        })
        stock_unit._receive_into_showroom_stock(self.company)

        ins_co_a = self.env['res.partner'].create({'name': 'Insurer Alpha 22', 'email': 'alpha22@example.com'})
        ins_co_b = self.env['res.partner'].create({'name': 'Insurer Beta 22', 'email': 'beta22@example.com'})
        ins_a = self.env['automobile.vehicle.insurance'].sudo().create({
            'insurance_company_id': ins_co_a.id,
            'line_ids': [Command.create({
                'vehicle_type_id': vtype_car.id,
                'insurance_type': 'comprehensive',
                'min_years': '1',
                'rate_pct': 2.0,
            })],
        })
        ins_b = self.env['automobile.vehicle.insurance'].sudo().create({
            'insurance_company_id': ins_co_b.id,
            'line_ids': [Command.create({
                'vehicle_type_id': vtype_car.id,
                'insurance_type': 'zero_dep',
                'min_years': '1',
                'rate_pct': 3.5,
            })],
        })
        plan_a = ins_a.line_ids[:1]
        plan_b = ins_b.line_ids[:1]

        jc = self.env['automobile.job.card'].with_user(self.user_sales).create({
            'partner_id': self.customer.id,
            'user_id': self.user_sales.id,
            'parent_fleet_model_id': parent_car.id,
            'fleet_model_id': child_car.id,
            'customer_insurance_years': '1',
            'insurance_line_id': plan_a.id,
        })
        jc.with_user(self.user_sales).action_start_negotiation()
        order = self.env['sale.order'].browse(jc.with_user(self.user_sales).action_create_quotation()['res_id'])
        order.with_user(self.user_sales).write({'rto_user_id': self.user_rto.id})

        # 1. Manager approves -> Non-sales user cannot record customer decision
        order.with_user(self.user_sales).action_request_manager_approval()
        order.with_user(self.user_sales_mgr).action_manager_approve()
        with self.assertRaises(AccessError):
            order.with_user(self.user_quality).action_customer_accept_quotation()
        with self.assertRaises(AccessError):
            order.with_user(self.user_rto).action_record_customer_reject()

        # 2. Salesperson clicks Customer Reject button -> opens wizard -> records rejection + schedules follow-up call
        rej_act = order.with_user(self.user_sales).action_record_customer_reject()
        self.assertEqual(rej_act['res_model'], 'automobile.quotation.reject.wizard')
        self.assertEqual(rej_act['context'].get('default_rejection_type'), 'customer')
        rej_wiz = self.env['automobile.quotation.reject.wizard'].with_user(self.user_sales).create({
            'sale_order_id': order.id,
            'rejection_type': 'customer',
            'rejection_reason': 'Customer wants to review color and payment schedule.',
        })
        rej_wiz.action_confirm_reject()
        self.assertEqual(order.customer_approval_state, 'rejected')
        self.assertEqual(order.manager_approval_state, 'draft')

        # 3. Re-approve -> Sales Manager records Customer Accept -> Confirm SO -> ALL 4 records created immediately
        order.with_user(self.user_sales).action_request_manager_approval()
        order.with_user(self.user_sales_mgr).action_manager_approve()
        order.with_user(self.user_sales_mgr).action_customer_accept_quotation()
        self.assertEqual(order.customer_approval_state, 'accepted')

        order.with_user(self.user_sales).action_confirm()
        self.assertTrue(order.pdi_id)
        self.assertTrue(order.insurance_policy_id)
        self.assertTrue(order.rto_id)
        picking = order.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing')[:1]
        self.assertTrue(picking)
        self.assertEqual(picking.automobile_pdi_id, order.pdi_id)
        self.assertEqual(picking.automobile_rto_id, order.rto_id)
        self.assertEqual(picking.automobile_insurance_policy_id, order.insurance_policy_id)

        # 4. Down payment (20%) allowed BEFORE PDI/Insurance/RTO pass; Regular invoice and 100% down payment BLOCKED
        with self.assertRaises(UserError):
            self.env['sale.advance.payment.inv'].with_context(
                active_model='sale.order',
                active_ids=[order.id],
            ).sudo().create({'advance_payment_method': 'delivered'}).create_invoices()

        with self.assertRaises(UserError):
            self.env['sale.advance.payment.inv'].with_context(
                active_model='sale.order',
                active_ids=[order.id],
            ).sudo().create({'advance_payment_method': 'percentage', 'amount': 100.0}).create_invoices()

        dp_wiz = self.env['sale.advance.payment.inv'].with_context(
            active_model='sale.order',
            active_ids=[order.id],
        ).sudo().create({'advance_payment_method': 'percentage', 'amount': 20.0})
        self.assertTrue(dp_wiz.automobile_clearance_pending)
        dp_wiz.create_invoices()
        dp_inv = order.invoice_ids.filtered(lambda m: m.move_type == 'out_invoice')[:1]
        dp_inv.sudo().action_post()
        self.env['account.payment.register'].with_context(
            active_model='account.move',
            active_ids=dp_inv.ids,
        ).sudo().create({}).action_create_payments()
        order.invalidate_recordset(['is_customer_invoice_paid'])
        self.assertIn(dp_inv.payment_state, ('in_payment', 'paid'))
        self.assertFalse(order.is_customer_invoice_paid)
        dp_paid_amount = dp_inv.amount_total

        # Second down payment trying to reach >= 100% before clearance is also blocked
        with self.assertRaises(UserError):
            self.env['sale.advance.payment.inv'].with_context(
                active_model='sale.order',
                active_ids=[order.id],
            ).sudo().create({'advance_payment_method': 'percentage', 'amount': 80.0}).create_invoices()

        # 5. Customer changes Insurance Plan AFTER Down Payment paid (Plan A 20k -> Plan B 35k)
        policy_1 = order.insurance_policy_id
        self.assertEqual(policy_1.customer_amount, 20000.0)
        change_wiz = self.env['automobile.insurance.reapply.wizard'].with_user(self.user_sales).create({
            'policy_id': policy_1.id,
            'reapply_mode': 'new_company',
            'customer_insurance_years': '1',
            'insurance_line_id': plan_b.id,
            'changes_taken': 'Customer upgraded to Zero Dep after down payment.',
        })
        self.assertTrue(change_wiz.can_update_so_line)
        change_wiz.action_confirm_reapply()
        self.assertEqual(policy_1.state, 'cancelled')
        policy_2 = order.insurance_policy_id
        self.assertEqual(policy_2.customer_amount, 35000.0)

        policy_doc = self.env['ir.attachment'].sudo().create({
            'name': 'beta22_policy.pdf',
            'raw': b'%PDF-1.4\n% Beta Policy 22',
            'mimetype': 'application/pdf',
            'res_model': 'automobile.insurance.policy',
            'res_id': policy_2.id,
        })
        policy_2.sudo().action_agent_accept_and_issue(
            policy_number='BETA-22-999',
            attachment_ids=[policy_doc.id],
        )
        # SO insurance line updated automatically (was uninvoiced) & revision approval triggered
        ins_line = order.order_line.filtered(lambda l: l.automobile_line_type == 'insurance')[:1]
        self.assertEqual(ins_line.price_unit, 35000.0)
        self.assertTrue(order.needs_order_change_approval)

        # RTO submission is blocked while revised SO awaits Manager + Customer approval
        with self.assertRaises(UserError):
            order.rto_id.with_user(self.user_rto).action_submit_rto()

        # Approve revised SO via Salesperson Customer Accept button
        order.with_user(self.user_sales).action_request_manager_approval()
        order.with_user(self.user_sales_mgr).action_manager_approve()
        order.with_user(self.user_sales).action_customer_accept_quotation()
        self.assertFalse(order.needs_order_change_approval)

        # 6. Complete PDI and RTO BEFORE full customer payment
        pdi = order.pdi_id
        pdi.sudo().write({'inspector_id': self.user_quality_insp.id})
        pdi.with_user(self.user_quality_insp).write({
            'quality_user_id': self.user_quality.id,
            'inspection_deadline': fields.Datetime.now(),
        })
        pdi.with_user(self.user_quality_insp).action_assign_quality_employee()
        pdi.with_user(self.user_quality).action_start_inspection()
        photo = base64.b64encode(b'pdi22-photo').decode()
        for line in pdi.line_ids:
            line.with_user(self.user_quality).write({
                'status': 'passed',
                'photo': photo,
                'photo_filename': f'pdi22_{line.id}.jpg',
            })
        pdi.with_user(self.user_quality).action_submit_pdi()
        pdi.with_user(self.user_quality_insp).action_pass_pdi()
        self.assertEqual(pdi.state, 'passed')

        rto = order.rto_id
        self.assertEqual(rto.insurance_policy_id, policy_2)
        self.assertEqual(rto.insurance_policy_number, 'BETA-22-999')
        id_proof_22 = self._create_rto_id_proof(rto, 'id_proof_22.pdf')
        rto.with_user(self.user_rto).write({
            'rto_office': 'Ernakulam',
            'application_no': 'APP-DP-22',
            'rto_application_pdf': base64.b64encode(b'%PDF-1.4\n% RTO App 22').decode(),
            'rto_application_filename': 'app_22.pdf',
            'attachment_ids': [Command.link(id_proof_22.id)],
            'perm_reg_no': 'KL-07-DP-2222',
        })
        rto.with_user(self.user_rto).action_submit_rto()
        self._advance_rto_payment_to_registration(rto, amount=80000.0)
        rto.with_user(self.user_rto).action_mark_registered()
        rto.with_user(self.user_rto).write({
            'rc_digital_copy': base64.b64encode(b'%PDF-1.4\n% RC 22').decode(),
            'rc_digital_filename': 'rc_22.pdf',
        })
        rto.with_user(self.user_rto).action_rc_digital_issued()
        hsrp_v = self.env['res.partner'].create({'name': 'HSRP Vendor 22'})
        rto.license_plate_id.with_user(self.user_rto).write({'hsrp_vendor_id': hsrp_v.id})
        rto.license_plate_id.with_user(self.user_rto).action_order_plate()
        rto.license_plate_id.with_user(self.user_rto).action_receive_plate()
        rto.license_plate_id.with_user(self.user_rto).action_affix_plate()
        rto.with_user(self.user_rto).action_complete_rto()
        self.assertEqual(rto.state, 'completed')
        self.assertTrue(order.is_operational_clearance_done)

        # 7. Delivery STILL blocked before full customer payment!
        picking.move_ids.write({'quantity': 1.0})
        with self.assertRaises(UserError):
            picking.with_user(self.user_sales).button_validate()

        # 8. Create Regular Final Invoice (deducting down payment) -> pay remaining balance -> Delivery succeeds!
        final_wiz = self.env['sale.advance.payment.inv'].with_context(
            active_model='sale.order',
            active_ids=[order.id],
        ).sudo().create({'advance_payment_method': 'delivered', 'deduct_down_payments': True})
        self.assertFalse(final_wiz.automobile_clearance_pending)
        final_wiz.create_invoices()
        final_inv = order.invoice_ids.filtered(lambda m: m.move_type == 'out_invoice' and m.state == 'draft')[:1]
        self.assertTrue(final_inv)
        self.assertAlmostEqual(dp_paid_amount + final_inv.amount_total, order.amount_total, places=2)
        final_inv.sudo().action_post()
        self.env['account.payment.register'].with_context(
            active_model='account.move',
            active_ids=final_inv.ids,
        ).sudo().create({}).action_create_payments()

        order.invalidate_recordset(['is_customer_invoice_paid'])
        self.assertTrue(order.is_customer_invoice_paid)
        self.assertTrue(order.delivery_ready_email_sent)

        picking.with_user(self.user_sales).button_validate()
        self.assertEqual(picking.state, 'done')
        self.assertEqual(order.fleet_vehicle_id.vehicle_role, 'customer_sold')
        self.assertEqual(order.fleet_vehicle_id.license_plate, 'KL-07-DP-2222')

    def test_23_rto_customer_fleet_models_insurance_history_and_draft_requirements(self):
        """RTO filters Fleet Vehicles by Customer, shows Parent Model, Variant & Insurance History, and requires Draft fields & ID Proof."""
        Rto = self.env['automobile.rto.registration']
        self.assertEqual(Rto._fields['attachment_ids'].string, 'ID Proof')
        self.assertFalse(Rto._fields['insurance_policy_number'].readonly)

        customer_a = self.env['res.partner'].create({'name': 'RTO Customer Alpha', 'email': 'alpha@rto.example.com'})
        customer_b = self.env['res.partner'].create({'name': 'RTO Customer Beta', 'email': 'beta@rto.example.com'})

        brand_23 = self.env['fleet.vehicle.model.brand'].sudo().create({'name': 'RtoBrand23'})
        vtype_car = self.env.ref('automobile_sales.vehicle_type_car')
        parent_m1 = self.env['fleet.vehicle.model'].sudo().create({
            'name': 'RtoParentOne',
            'brand_id': brand_23.id,
            'vehicle_type_model_id': vtype_car.id,
        })
        variant_m1 = self.env['fleet.vehicle.model'].sudo().create({
            'name': 'RtoVariantOne',
            'parent_model': parent_m1.id,
            'model_year': str(fields.Date.today().year),
            'default_fuel_type': 'gasoline',
            'color': 'Silver',
            'base_list_price': 900000.0,
        })
        parent_m2 = self.env['fleet.vehicle.model'].sudo().create({
            'name': 'RtoParentTwo',
            'brand_id': brand_23.id,
            'vehicle_type_model_id': vtype_car.id,
        })
        variant_m2 = self.env['fleet.vehicle.model'].sudo().create({
            'name': 'RtoVariantTwo',
            'parent_model': parent_m2.id,
            'model_year': str(fields.Date.today().year),
            'default_fuel_type': 'diesel',
            'color': 'Black',
            'base_list_price': 1100000.0,
        })

        veh_a1 = self.env['fleet.vehicle'].sudo().create({
            'parent_model_id': parent_m1.id,
            'model_id': variant_m1.id,
            'customer_id': customer_a.id,
            'vehicle_role': 'customer_sold',
            'vin_sn': 'VIN-RTO-23-A1',
        })
        veh_a2 = self.env['fleet.vehicle'].sudo().create({
            'parent_model_id': parent_m2.id,
            'model_id': variant_m2.id,
            'customer_id': customer_a.id,
            'vehicle_role': 'customer_sold',
            'vin_sn': 'VIN-RTO-23-A2',
        })
        so_a_no_rto = self.env['sale.order'].sudo().create({
            'partner_id': customer_a.id,
        })
        veh_a_so_no_rto = self.env['fleet.vehicle'].sudo().create({
            'parent_model_id': parent_m1.id,
            'model_id': variant_m1.id,
            'customer_id': customer_a.id,
            'sale_order_id': so_a_no_rto.id,
            'vehicle_role': 'customer_sold',
            'vin_sn': 'VIN-RTO-23-A-SONORTO',
        })
        so_a_with_rto = self.env['sale.order'].sudo().create({
            'partner_id': customer_a.id,
        })
        existing_so_rto = Rto.sudo().create({
            'partner_id': customer_a.id,
            'sale_order_id': so_a_with_rto.id,
        })
        so_a_with_rto.sudo().write({'rto_id': existing_so_rto.id})
        veh_a_so_with_rto = self.env['fleet.vehicle'].sudo().create({
            'parent_model_id': parent_m1.id,
            'model_id': variant_m1.id,
            'customer_id': customer_a.id,
            'sale_order_id': so_a_with_rto.id,
            'vehicle_role': 'customer_sold',
            'vin_sn': 'VIN-RTO-23-A-SORTO',
        })
        so_a_cancelled_rto = self.env['sale.order'].sudo().create({
            'partner_id': customer_a.id,
        })
        cancelled_so_rto = Rto.sudo().create({
            'partner_id': customer_a.id,
            'sale_order_id': so_a_cancelled_rto.id,
            'state': 'cancelled',
        })
        so_a_cancelled_rto.sudo().write({'rto_id': cancelled_so_rto.id})
        veh_a_so_cancelled_rto = self.env['fleet.vehicle'].sudo().create({
            'parent_model_id': parent_m1.id,
            'model_id': variant_m1.id,
            'customer_id': customer_a.id,
            'sale_order_id': so_a_cancelled_rto.id,
            'vehicle_role': 'customer_sold',
            'vin_sn': 'VIN-RTO-23-A-SOCANCEL',
        })
        trade_in_a = self.env['automobile.trade.in'].sudo().create({
            'partner_id': customer_a.id,
            'trade_in_brand': 'Honda',
            'trade_in_model': 'Old City',
        })
        veh_a_trade_in = self.env['fleet.vehicle'].sudo().create({
            'parent_model_id': parent_m1.id,
            'model_id': variant_m1.id,
            'customer_id': customer_a.id,
            'trade_in_id': trade_in_a.id,
            'vehicle_role': 'trade_in',
            'vin_sn': 'VIN-RTO-23-A-TI',
        })
        veh_b1 = self.env['fleet.vehicle'].sudo().create({
            'parent_model_id': parent_m1.id,
            'model_id': variant_m1.id,
            'customer_id': customer_b.id,
            'vehicle_role': 'customer_sold',
            'vin_sn': 'VIN-RTO-23-B1',
        })

        ins_co = self.env['res.partner'].sudo().create({
            'name': 'RTO Test Insurer 23',
            'email': 'ins23@example.com',
            'is_insurance_company': True,
        })
        ins_cfg = self.env['automobile.vehicle.insurance'].sudo().create({
            'insurance_company_id': ins_co.id,
            'line_ids': [Command.create({
                'name': 'Comprehensive 23',
                'vehicle_type_id': vtype_car.id,
                'insurance_type': 'comprehensive',
                'rate_pct': 3.5,
            })],
        })
        ins_line = ins_cfg.line_ids[:1]

        pol_old = self.env['automobile.insurance.policy'].sudo().create({
            'partner_id': customer_a.id,
            'fleet_vehicle_id': veh_a1.id,
            'insurance_line_id': ins_line.id,
            'customer_amount': 31500.0,
            'state': 'rejected',
        })
        pol_issued = self.env['automobile.insurance.policy'].sudo().create({
            'partner_id': customer_a.id,
            'fleet_vehicle_id': veh_a1.id,
            'insurance_line_id': ins_line.id,
            'customer_amount': 31500.0,
            'policy_number': 'POL-RTO-23-A1',
            'state': 'issued',
        })
        veh_a1.sudo().write({'insurance_policy_id': pol_issued.id})
        pol_b = self.env['automobile.insurance.policy'].sudo().create({
            'partner_id': customer_b.id,
            'fleet_vehicle_id': veh_b1.id,
            'insurance_line_id': ins_line.id,
            'customer_amount': 31500.0,
            'policy_number': 'POL-RTO-23-B1',
            'state': 'issued',
        })
        veh_b1.sudo().write({'insurance_policy_id': pol_b.id})

        # 1. Saving Draft with only Customer does NOT auto-send email; Fleet Vehicles require trade_in_id=False and sale_order_id.rto_id=False
        rto = Rto.with_user(self.user_rto).create({
            'partner_id': customer_a.id,
        })
        self.assertFalse(rto.rto_ready_email_sent)
        self.assertFalse(self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.rto.registration'),
            ('res_id', '=', rto.id),
        ]))
        self.assertEqual(rto.available_fleet_vehicle_ids, veh_a1 | veh_a2 | veh_a_so_no_rto | veh_a_so_cancelled_rto)
        self.assertNotIn(veh_a_so_with_rto, rto.available_fleet_vehicle_ids)
        self.assertNotIn(veh_a_trade_in, rto.available_fleet_vehicle_ids)
        self.assertNotIn(veh_b1, rto.available_fleet_vehicle_ids)
        self.assertNotIn(self.demo_car, rto.available_fleet_vehicle_ids)
        self.assertEqual(rto.insurance_history_ids, pol_issued | pol_old)

        # Manual Send RTO Ready Email button works in Draft stage
        rto.with_user(self.user_rto).action_send_rto_ready_email()
        self.assertTrue(rto.rto_ready_email_sent)
        self.assertTrue(self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.rto.registration'),
            ('res_id', '=', rto.id),
        ]))

        # Submitting with only Customer raises ValidationError listing missing Draft fields
        with self.assertRaises(ValidationError) as cm:
            rto.with_user(self.user_rto).action_submit_rto()
        err_msg = str(cm.exception)
        for expected_label in (
            'Fleet Vehicle (VIN)',
            'Parent Model',
            'Vehicle Variant',
            'RTO Office',
            'RTO Application Number',
            'RTO Application (PDF)',
            'ID Proof',
        ):
            self.assertIn(expected_label, err_msg)

        # 2. Selecting Fleet Vehicle computes Parent Model, Variant, Product, Insurance Policy & Vehicle History
        #    and updates fleet_vehicle.rto_id so it is no longer selectable on other RTOs
        rto.with_user(self.user_rto).write({'fleet_vehicle_id': veh_a1.id})
        self.assertEqual(veh_a1.rto_id, rto)
        self.assertEqual(veh_a1.rto_state, 'draft')
        other_rto_draft = Rto.with_user(self.user_rto).new({'partner_id': customer_a.id})
        self.assertNotIn(veh_a1, other_rto_draft.available_fleet_vehicle_ids._origin)
        self.assertEqual(rto.parent_fleet_model_id, parent_m1)
        self.assertEqual(rto.fleet_model_id, variant_m1)
        self.assertEqual(rto.vehicle_product_id, variant_m1.product_id)
        self.assertEqual(rto.vin_sn, 'VIN-RTO-23-A1')
        self.assertEqual(rto.insurance_policy_id, pol_issued)
        self.assertEqual(rto.insurance_policy_number, 'POL-RTO-23-A1')
        self.assertEqual(rto.insurance_history_ids, pol_issued | pol_old)

        # Switching to veh_a2 updates Parent Model & Variant, frees veh_a1.rto_id, links veh_a2.rto_id, and clears veh_a1's insurance history
        rto.with_user(self.user_rto).write({'fleet_vehicle_id': veh_a2.id})
        self.assertFalse(veh_a1.rto_id)
        self.assertEqual(veh_a2.rto_id, rto)
        self.assertEqual(rto.parent_fleet_model_id, parent_m2)
        self.assertEqual(rto.fleet_model_id, variant_m2)
        self.assertFalse(rto.insurance_history_ids)

        # Switch back to veh_a1 and verify ValidationError until PDF & ID Proof are provided
        rto.with_user(self.user_rto).write({
            'fleet_vehicle_id': veh_a1.id,
            'insurance_policy_id': pol_issued.id,
            'rto_office': 'Ernakulam RTO',
            'application_no': 'APP-RTO-23',
        })
        with self.assertRaises(ValidationError):
            rto.with_user(self.user_rto).action_submit_rto()
        rto.with_user(self.user_rto).write({
            'rto_application_pdf': base64.b64encode(b'%PDF-1.4\n% RTO App 23').decode(),
            'rto_application_filename': 'rto_app_23.pdf',
        })
        # Still missing ID Proof
        with self.assertRaises(ValidationError):
            rto.with_user(self.user_rto).action_submit_rto()
        id_proof_23 = self._create_rto_id_proof(rto, 'aadhaar_23.pdf')
        rto.with_user(self.user_rto).write({'attachment_ids': [Command.link(id_proof_23.id)]})
        rto.with_user(self.user_rto).action_submit_rto()
        self.assertEqual(rto.state, 'submitted')

        # Send RTO Ready Email button cannot be triggered outside Draft stage
        with self.assertRaises(UserError):
            rto.with_user(self.user_rto).action_send_rto_ready_email()

        # 3. Single-vehicle Customer onchange auto-selects Fleet Vehicle, Parent Model, Variant & Insurance
        draft_b = Rto.with_user(self.user_rto).new({'partner_id': customer_b.id})
        draft_b._onchange_partner_id()
        self.assertEqual(draft_b.fleet_vehicle_id._origin, veh_b1)
        self.assertEqual(draft_b.parent_fleet_model_id._origin, parent_m1)
        self.assertEqual(draft_b.fleet_model_id._origin, variant_m1)
        self.assertEqual(draft_b.insurance_policy_id._origin, pol_b)
        self.assertEqual(draft_b.insurance_history_ids._origin, pol_b)

        # 3b. Only Issued policies are selectable; selecting Insurance Policy without Fleet Vehicle auto-fills Fleet & details
        draft_from_ins = Rto.with_user(self.user_rto).new({'partner_id': customer_a.id})
        self.assertEqual(draft_from_ins.available_insurance_policy_ids._origin, pol_issued)
        self.assertNotIn(pol_old, draft_from_ins.available_insurance_policy_ids._origin)
        draft_from_ins.insurance_policy_id = pol_issued
        draft_from_ins._onchange_insurance_policy_id()
        self.assertEqual(draft_from_ins.fleet_vehicle_id._origin, veh_a1)
        self.assertEqual(draft_from_ins.parent_fleet_model_id._origin, parent_m1)
        self.assertEqual(draft_from_ins.fleet_model_id._origin, variant_m1)
        self.assertEqual(draft_from_ins.vehicle_product_id._origin, variant_m1.product_id)
        self.assertEqual(draft_from_ins.insurance_company_id._origin, ins_co)
        self.assertEqual(draft_from_ins.insurance_policy_number, 'POL-RTO-23-A1')

        # 4. Form view renders cleanly with Draft email button, Parent Model, Variant, ID Proof & Road Tax Payment smart button
        form_view = Rto.with_user(self.user_rto).get_view(view_type='form')
        arch = form_view['arch']
        self.assertIn('name="action_send_rto_ready_email"', arch)
        self.assertIn('invisible="state != \'draft\'"', arch)
        self.assertIn('name="parent_fleet_model_id"', arch)
        self.assertIn('name="fleet_model_id"', arch)
        self.assertIn('string="ID Proof"', arch)
        self.assertIn('icon="credit_card"', arch)
        self.assertNotIn('icon="fa-credit-card"', arch)
        self.assertIn('name="road_tax_payment_state" readonly="1"', arch)

        # 5. Road Tax Request & Approval activities render HTML cleanly without (-) or escaped tags
        rto.sudo().write({'rto_user_id': self.user_rto.id})
        rto.with_user(self.user_rto).write({
            'road_tax_amount': 12500.0,
            'road_tax_request_receipt_pdf': base64.b64encode(b'%PDF-1.4\n% Tax Req 23').decode(),
            'road_tax_request_receipt_filename': 'tax_req_23.pdf',
        })
        rto.with_user(self.user_rto).action_request_road_tax_payment()
        req_act = rto.activity_ids.filtered(lambda a: 'Approve & Pay Road Tax' in (a.summary or ''))[:1]
        self.assertTrue(req_act)
        self.assertNotIn('(-)', req_act.summary or '')
        self.assertIn(customer_a.name, req_act.summary or '')
        self.assertIn('<strong>', req_act.note or '')
        self.assertNotIn('&lt;p&gt;', req_act.note or '')
        self.assertNotIn('&lt;strong&gt;', req_act.note or '')

        rto.with_user(self.user_sales_mgr).action_approve_and_initiate_road_tax_payment()
        app_act = rto.activity_ids.filtered(lambda a: 'Upload Road Tax Receipt & Start Registration' in (a.summary or ''))[:1]
        self.assertTrue(app_act)
        self.assertIn('<strong>', app_act.note or '')
        self.assertNotIn('&lt;p&gt;', app_act.note or '')
        self.assertNotIn('&lt;strong&gt;', app_act.note or '')

        # 6. Fleet Vehicle shows linked RTO data, and cancelling + creating a new RTO updates fleet_vehicle.rto_id
        veh_a1.invalidate_recordset()
        self.assertEqual(veh_a1.rto_id, rto)
        self.assertEqual(veh_a1.rto_office, 'Ernakulam RTO')
        self.assertEqual(veh_a1.rto_application_no, 'APP-RTO-23')
        self.assertEqual(veh_a1.rto_state, 'payment_initiated')
        veh_rto_act = veh_a1.with_user(self.user_fleet).action_view_rto()
        self.assertEqual(veh_rto_act['res_model'], 'automobile.rto.registration')
        self.assertEqual(veh_rto_act['res_id'], rto.id)
        fleet_rto_arch = self.env['fleet.vehicle'].with_user(self.user_fleet).get_view(view_type='form')['arch']
        self.assertIn('name="page_rto"', fleet_rto_arch)
        self.assertIn('name="action_view_rto"', fleet_rto_arch)
        self.assertIn('name="rto_id"', fleet_rto_arch)

        # Cancel RTO -> veh_a1 becomes selectable again; creating a new RTO updates veh_a1.rto_id
        rto.with_user(self.user_sales_mgr).action_cancel()
        self.assertEqual(veh_a1.rto_state, 'cancelled')
        avail_after_cancel = Rto.with_user(self.user_rto).new({'partner_id': customer_a.id})
        self.assertIn(veh_a1, avail_after_cancel.available_fleet_vehicle_ids._origin)
        new_rto_act = rto.with_user(self.user_rto).action_create_new_rto()
        new_rto = Rto.browse(new_rto_act['res_id'])
        self.assertEqual(veh_a1.rto_id, new_rto)
        self.assertEqual(veh_a1.rto_state, 'draft')
        self.assertTrue(rto.has_active_rto)
        avail_after_new = Rto.with_user(self.user_rto).new({'partner_id': customer_a.id})
        self.assertNotIn(veh_a1, avail_after_new.available_fleet_vehicle_ids._origin)

        # 7. Inline RC Book inside RTO Registration: no standalone model, RC Book page present in RTO form, validates required RC fields before Digital RC Issued
        self.assertNotIn('automobile.rc.book', self.env)
        rto_arch = Rto.with_user(self.user_rto).get_view(view_type='form')['arch']
        self.assertIn('name="rc_book_page"', rto_arch)
        self.assertIn('name="action_rc_digital_issued"', rto_arch)
        self.assertNotIn('action_open_rc_book', rto_arch)
        self.assertNotIn('rc_book_id', rto_arch)

        id_proof_23 = self._create_rto_id_proof(new_rto, 'id_proof_23.pdf')
        new_rto.with_user(self.user_rto).write({
            'rto_office': 'Ernakulam RTO',
            'application_no': 'APP-RC-2300',
            'rto_application_pdf': base64.b64encode(b'%PDF-1.4\n% RTO App 23').decode(),
            'rto_application_filename': 'rto_app_23.pdf',
            'attachment_ids': [Command.link(id_proof_23.id)],
            'perm_reg_no': 'KL-07-RC-2300',
        })
        new_rto.with_user(self.user_rto).action_submit_rto()
        self._advance_rto_payment_to_registration(new_rto, amount=30000.0)
        new_rto.with_user(self.user_rto).action_mark_registered()
        self.assertEqual(new_rto.rc_state, 'pending')
        self.assertTrue(new_rto.with_user(self.user_rto).is_rc_editable)

        # Clearing RC fields triggers ValidationError listing every missing RC field
        new_rto.with_user(self.user_rto).write({
            'rc_number': False,
            'rc_issue_date': False,
            'rc_valid_upto': False,
            'rc_digital_copy': False,
        })
        with self.assertRaises(ValidationError) as rc_cm:
            new_rto.with_user(self.user_rto).action_rc_digital_issued()
        rc_err = str(rc_cm.exception)
        for expected_field in (
            'RC Number',
            'RC Issue Date',
            'RC Valid Upto',
            'RC Document (PDF)',
        ):
            self.assertIn(expected_field, rc_err)

        today_rc = fields.Date.context_today(new_rto)
        new_rto.with_user(self.user_rto).write({
            'rc_number': 'RC-KL07-2300',
            'rc_issue_date': today_rc,
            'rc_valid_upto': fields.Date.add(today_rc, years=15),
            'rc_digital_copy': base64.b64encode(b'%PDF-1.4\n% Direct RC 23').decode(),
            'rc_digital_filename': 'direct_rc_23.pdf',
        })
        # rc_notes is intentionally empty; issuing should succeed
        self.assertFalse(new_rto.rc_notes)
        new_rto.with_user(self.user_rto).action_rc_digital_issued()
        self.assertEqual(new_rto.rc_state, 'digital_issued')
        self.assertFalse(new_rto.with_user(self.user_rto).is_rc_editable)

        # 8. Standalone License Plate (HSRP) omits sale_order_id and allows editing all fields & full workflow directly
        LicensePlate = self.env['automobile.license.plate'].with_user(self.user_rto)
        lp_arch = LicensePlate.get_view(view_type='form')['arch']
        self.assertNotIn('name="sale_order_id"', lp_arch)
        self.assertNotIn('name="is_fancy_number"', lp_arch)
        self.assertIn('Allotted Plate Number Missing:', lp_arch)
        self.assertIn("invisible=\"state != 'not_ordered' or not plate_number or (rto_id and rto_state not in ('registered', 'completed'))\"", lp_arch)
        self.assertIn('readonly="not is_editable or state != \'not_ordered\'"', lp_arch)
        lp_list_arch = LicensePlate.get_view(view_type='list')['arch']
        self.assertNotIn('name="sale_order_id"', lp_list_arch)

        hsrp_vendor_23 = self.env['res.partner'].sudo().create({'name': 'Direct HSRP Vendor 23'})
        lp_direct = LicensePlate.create({})
        self.assertTrue(lp_direct.is_editable)
        self.assertEqual(lp_direct.state, 'not_ordered')
        lp_direct.write({
            'partner_id': customer_a.id,
            'fleet_vehicle_id': veh_a2.id,
            'vehicle_product_id': variant_m2.product_id.id,
            'plate_number': 'KL-07-LP-2300',
            'is_fancy_number': True,
            'hsrp_vendor_id': hsrp_vendor_23.id,
            'hsrp_unit_cost': 950.0,
        })
        lp_direct.action_order_plate()
        self.assertEqual(lp_direct.state, 'ordered')
        self.assertTrue(lp_direct.hsrp_po_id)
        lp_direct.action_receive_plate()
        self.assertEqual(lp_direct.state, 'received')
        lp_direct.action_affix_plate()
        self.assertEqual(lp_direct.state, 'affixed')
        self.assertEqual(veh_a2.license_plate, 'KL-07-LP-2300')
        self.assertFalse(lp_direct.is_editable)

    def test_24_insurance_policy_customer_sale_orders_and_non_trade_in_fleet(self):
        """Insurance Policy filters Sales Orders (policy false/cancelled) and Fleet Vehicles (trade_in_id=False) from Customer."""
        Policy = self.env['automobile.insurance.policy']
        customer_a = self.env['res.partner'].create({'name': 'Ins Customer A', 'email': 'insa@example.com'})
        customer_b = self.env['res.partner'].create({'name': 'Ins Customer B', 'email': 'insb@example.com'})

        vtype_car = self.env.ref('automobile_sales.vehicle_type_car')
        brand_24 = self.env['fleet.vehicle.model.brand'].sudo().create({'name': 'InsBrand24'})
        parent_m = self.env['fleet.vehicle.model'].sudo().create({
            'name': 'InsParent24',
            'brand_id': brand_24.id,
            'vehicle_type_model_id': vtype_car.id,
        })
        variant_m = self.env['fleet.vehicle.model'].sudo().create({
            'name': 'InsVariant24',
            'parent_model': parent_m.id,
            'model_year': str(fields.Date.today().year),
            'default_fuel_type': 'gasoline',
            'color': 'White',
            'base_list_price': 850000.0,
        })

        ins_co = self.env['res.partner'].sudo().create({
            'name': 'Insurer 24',
            'email': 'ins24@example.com',
            'is_insurance_company': True,
        })
        ins_cfg = self.env['automobile.vehicle.insurance'].sudo().create({
            'insurance_company_id': ins_co.id,
            'line_ids': [Command.create({
                'name': 'Plan 24',
                'vehicle_type_id': vtype_car.id,
                'insurance_type': 'comprehensive',
                'rate_pct': 3.0,
            })],
        })
        ins_line = ins_cfg.line_ids[:1]

        veh_a = self.env['fleet.vehicle'].sudo().create({
            'parent_model_id': parent_m.id,
            'model_id': variant_m.id,
            'customer_id': customer_a.id,
            'vehicle_role': 'customer_sold',
            'vin_sn': 'VIN-INS-24-A',
        })
        veh_a_rejected_pol = self.env['fleet.vehicle'].sudo().create({
            'parent_model_id': parent_m.id,
            'model_id': variant_m.id,
            'customer_id': customer_a.id,
            'vehicle_role': 'customer_sold',
            'vin_sn': 'VIN-INS-24-A-REJ',
        })
        pol_veh_rejected = Policy.sudo().create({
            'partner_id': customer_a.id,
            'fleet_vehicle_id': veh_a_rejected_pol.id,
            'insurance_line_id': ins_line.id,
            'state': 'rejected',
        })
        veh_a_rejected_pol.sudo().write({'insurance_policy_id': pol_veh_rejected.id})
        veh_a_issued_pol = self.env['fleet.vehicle'].sudo().create({
            'parent_model_id': parent_m.id,
            'model_id': variant_m.id,
            'customer_id': customer_a.id,
            'vehicle_role': 'customer_sold',
            'vin_sn': 'VIN-INS-24-A-ISS',
        })
        pol_veh_issued = Policy.sudo().create({
            'partner_id': customer_a.id,
            'fleet_vehicle_id': veh_a_issued_pol.id,
            'insurance_line_id': ins_line.id,
            'state': 'issued',
        })
        veh_a_issued_pol.sudo().write({'insurance_policy_id': pol_veh_issued.id})
        trade_in_a = self.env['automobile.trade.in'].sudo().create({
            'partner_id': customer_a.id,
            'trade_in_brand': 'Honda',
            'trade_in_model': 'TradeIn24',
        })
        veh_a_trade_in = self.env['fleet.vehicle'].sudo().create({
            'parent_model_id': parent_m.id,
            'model_id': variant_m.id,
            'customer_id': customer_a.id,
            'trade_in_id': trade_in_a.id,
            'vehicle_role': 'trade_in',
            'vin_sn': 'VIN-INS-24-TI',
        })
        veh_b = self.env['fleet.vehicle'].sudo().create({
            'parent_model_id': parent_m.id,
            'model_id': variant_m.id,
            'customer_id': customer_b.id,
            'vehicle_role': 'customer_sold',
            'vin_sn': 'VIN-INS-24-B',
        })

        so_no_pol = self.env['sale.order'].sudo().create({
            'partner_id': customer_a.id,
            'user_id': self.user_sales.id,
            'parent_fleet_model_id': parent_m.id,
            'fleet_model_id': variant_m.id,
        })
        so_no_pol.sudo().write({'state': 'sale'})
        so_cancelled_pol = self.env['sale.order'].sudo().create({
            'partner_id': customer_a.id,
            'user_id': self.user_sales.id,
            'parent_fleet_model_id': parent_m.id,
            'fleet_model_id': variant_m.id,
        })
        so_cancelled_pol.sudo().write({'state': 'sale'})
        pol_cancelled = Policy.sudo().create({
            'partner_id': customer_a.id,
            'sale_order_id': so_cancelled_pol.id,
            'fleet_vehicle_id': veh_a.id,
            'insurance_line_id': ins_line.id,
            'state': 'cancelled',
        })
        so_cancelled_pol.sudo().write({'insurance_policy_id': pol_cancelled.id})

        so_active_pol = self.env['sale.order'].sudo().create({
            'partner_id': customer_a.id,
            'user_id': self.user_sales.id,
            'parent_fleet_model_id': parent_m.id,
            'fleet_model_id': variant_m.id,
        })
        so_active_pol.sudo().write({'state': 'sale'})
        pol_active = Policy.sudo().create({
            'partner_id': customer_a.id,
            'sale_order_id': so_active_pol.id,
            'fleet_vehicle_id': veh_a_issued_pol.id,
            'insurance_line_id': ins_line.id,
            'state': 'issued',
        })
        so_active_pol.sudo().write({'insurance_policy_id': pol_active.id})

        so_other_cust = self.env['sale.order'].sudo().create({
            'partner_id': customer_b.id,
            'user_id': self.user_sales.id,
            'parent_fleet_model_id': parent_m.id,
            'fleet_model_id': variant_m.id,
        })
        so_other_cust.sudo().write({'state': 'sale'})

        # Unsaved onchange policy for customer_a filters Sales Orders & non-trade-in Fleet Vehicles
        draft_pol = Policy.with_user(self.user_sales).new({'partner_id': customer_a.id})
        draft_pol._onchange_partner_id()
        self.assertEqual(draft_pol.available_sale_order_ids._origin, so_no_pol | so_cancelled_pol)
        self.assertNotIn(so_active_pol, draft_pol.available_sale_order_ids._origin)
        self.assertNotIn(so_other_cust, draft_pol.available_sale_order_ids._origin)
        self.assertEqual(draft_pol.available_fleet_vehicle_ids._origin, veh_a | veh_a_rejected_pol)
        self.assertNotIn(veh_a_issued_pol, draft_pol.available_fleet_vehicle_ids._origin)
        self.assertNotIn(veh_a_trade_in, draft_pol.available_fleet_vehicle_ids._origin)
        self.assertNotIn(veh_b, draft_pol.available_fleet_vehicle_ids._origin)
        self.assertNotIn(self.demo_car, draft_pol.available_fleet_vehicle_ids._origin)

        # Form view renders cleanly with Customer before Sales Order in main group and available_sale_order_ids domain
        form_view = Policy.with_user(self.user_sales).get_view(view_type='form')
        arch = form_view['arch']
        self.assertIn('name="available_sale_order_ids"', arch)
        for related_field in (
            'name="customer_phone"',
            'name="customer_email"',
            'name="vehicle_type_model_id"',
            'name="vin_sn"',
            'name="license_plate"',
        ):
            self.assertIn(related_field, arch)
        main_section = arch[arch.index('name="available_sale_order_ids"'):]
        self.assertLess(main_section.index('name="partner_id"'), main_section.index('name="sale_order_id"'))

        # Draft policy can be saved with only Customer, and requesting requires all 7 fields with ValidationError
        incomplete_pol = Policy.with_user(self.user_sales).create({
            'partner_id': customer_a.id,
            'duration_years': False,
        })
        with self.assertRaises(ValidationError) as cm:
            incomplete_pol.with_user(self.user_sales).action_send_to_agent()
        err_msg = str(cm.exception)
        for expected_label in (
            'Vehicle Model',
            'Vehicle Variant',
            'Fleet Vehicle (VIN)',
            'Insurance Company',
            'Insurance Agent',
            'Selected Insurance Plan',
            'Insurance Duration (Years)',
        ):
            self.assertIn(expected_label, err_msg)

        ins_agent = self.env['res.partner'].sudo().create({
            'name': 'Agent 24',
            'parent_id': ins_co.id,
            'email': 'agent24@example.com',
        })
        incomplete_pol.with_user(self.user_sales).write({
            'parent_fleet_model_id': parent_m.id,
            'fleet_model_id': variant_m.id,
            'fleet_vehicle_id': veh_a.id,
            'insurance_company_id': ins_co.id,
            'agent_id': ins_agent.id,
            'insurance_line_id': ins_line.id,
            'duration_years': '1',
        })
        incomplete_pol.with_user(self.user_sales).action_send_to_agent()
        self.assertEqual(incomplete_pol.state, 'requested')
        # Creating/linking insurance updates fleet_vehicle.insurance_policy_id and removes it from other policies' available list
        self.assertEqual(veh_a.insurance_policy_id, incomplete_pol)
        check_avail = Policy.with_user(self.user_sales).new({'partner_id': customer_a.id})
        self.assertNotIn(veh_a, check_avail.available_fleet_vehicle_ids._origin)
        self.assertIn(veh_a_rejected_pol, check_avail.available_fleet_vehicle_ids._origin)

        # Selecting Fleet Vehicle auto-computes Vehicle Model & Vehicle Variant; selecting Sales Order auto-fills & locks SO fields
        ins_cfg.sudo().write({'agent_id': ins_agent.id})
        so_no_pol.sudo().write({
            'fleet_vehicle_id': veh_a_rejected_pol.id,
            'insurance_line_id': ins_line.id,
            'customer_insurance_years': '3',
            'insurance_amount': 76500.0,
        })
        so_pol = Policy.with_user(self.user_sales).new({'partner_id': customer_a.id, 'sale_order_id': so_no_pol.id})
        so_pol._onchange_sale_order_id()
        self.assertEqual(so_pol.fleet_vehicle_id._origin, veh_a_rejected_pol)
        self.assertEqual(so_pol.parent_fleet_model_id._origin, parent_m)
        self.assertEqual(so_pol.fleet_model_id._origin, variant_m)
        self.assertEqual(so_pol.insurance_line_id._origin, ins_line)
        self.assertEqual(so_pol.insurance_company_id._origin, ins_co)
        self.assertEqual(so_pol.agent_id._origin, ins_agent)
        self.assertEqual(so_pol.duration_years, '3')
        self.assertEqual(so_pol.customer_amount, 76500.0)
        self.assertTrue(so_pol.so_has_fleet_vehicle)
        self.assertTrue(so_pol.so_has_insurance_line)
        self.assertTrue(so_pol.so_has_insurance_company)
        self.assertTrue(so_pol.so_has_agent)
        self.assertTrue(so_pol.so_has_duration_years)
        self.assertTrue(so_pol.so_has_customer_amount)

        # Switching Fleet Vehicle directly on a manual policy auto-updates Vehicle Model & Variant and replaces rejected policy on fleet
        manual_pol = Policy.with_user(self.user_sales).create({
            'partner_id': customer_a.id,
            'fleet_vehicle_id': veh_a_rejected_pol.id,
        })
        self.assertEqual(manual_pol.parent_fleet_model_id, parent_m)
        self.assertEqual(manual_pol.fleet_model_id, variant_m)
        self.assertEqual(veh_a_rejected_pol.insurance_policy_id, manual_pol)
        check_avail_after_manual = Policy.with_user(self.user_sales).new({'partner_id': customer_a.id})
        self.assertNotIn(veh_a_rejected_pol, check_avail_after_manual.available_fleet_vehicle_ids._origin)

        # Agent Accept / Reject buttons in Requested state are restricted to Admin & RTO group
        with self.assertRaises(AccessError):
            incomplete_pol.with_user(self.user_sales).action_agent_accept()
        with self.assertRaises(AccessError):
            incomplete_pol.with_user(self.user_sales).action_open_reject_wizard()
        with self.assertRaises(AccessError):
            incomplete_pol.with_user(self.user_sales).action_agent_reject('Unauthorized')

        sales_arch = Policy.with_user(self.user_sales).get_view(view_type='form')['arch']
        self.assertNotIn('name="action_agent_accept"', sales_arch)
        self.assertNotIn('name="action_open_reject_wizard"', sales_arch)

        rto_arch = Policy.with_user(self.user_rto).get_view(view_type='form')['arch']
        self.assertIn('name="action_agent_accept"', rto_arch)
        self.assertIn('name="action_open_reject_wizard"', rto_arch)

        # RTO user can reject via wizard and accept requested policies
        rej_act = incomplete_pol.with_user(self.user_rto).action_open_reject_wizard()
        self.assertEqual(rej_act['res_model'], 'automobile.insurance.reject.wizard')
        rej_wiz = self.env['automobile.insurance.reject.wizard'].with_user(self.user_rto).create({
            'policy_id': incomplete_pol.id,
            'rejection_reason': 'High risk zone - rejected by agent',
        })
        rej_wiz.action_confirm_reject()
        self.assertEqual(incomplete_pol.state, 'rejected')
        self.assertEqual(incomplete_pol.rejection_reason, 'High risk zone - rejected by agent')
        rej_act_rec = incomplete_pol.activity_ids[:1]
        self.assertTrue(rej_act_rec)
        self.assertIn('<strong>Insurance Inquiry Rejected', rej_act_rec.note or '')
        self.assertNotIn('&lt;p&gt;', rej_act_rec.note or '')
        self.assertNotIn('&lt;strong&gt;', rej_act_rec.note or '')

        # Reapply wizard defaults to same_company, shows insurance_company_id & agent_id, hides sale_order/vehicle_type/previous_company
        ReapplyWiz = self.env['automobile.insurance.reapply.wizard'].with_user(self.user_sales)
        reapply_defaults = ReapplyWiz.with_context(default_policy_id=incomplete_pol.id).default_get([
            'policy_id', 'reapply_mode', 'insurance_company_id', 'agent_id', 'customer_insurance_years',
        ])
        self.assertEqual(reapply_defaults.get('reapply_mode'), 'same_company')
        self.assertEqual(reapply_defaults.get('insurance_company_id'), ins_co.id)
        self.assertEqual(reapply_defaults.get('agent_id'), ins_agent.id)
        reapply_arch = ReapplyWiz.get_view(view_type='form')['arch']
        self.assertIn('name="insurance_company_id"', reapply_arch)
        self.assertIn('name="agent_id"', reapply_arch)
        self.assertNotIn('name="sale_order_id"', reapply_arch)
        self.assertNotIn('name="vehicle_type_model_id"', reapply_arch)
        self.assertIn('name="previous_insurance_company_id" invisible="1"', reapply_arch)

        # Before choosing a new plan, Choose Another Plan button is eligible; afterwards it hides on the rejected policy
        self.assertFalse(incomplete_pol.has_reapplied_policy)
        reapply_wiz = ReapplyWiz.create({
            'policy_id': incomplete_pol.id,
            'insurance_company_id': ins_co.id,
            'agent_id': ins_agent.id,
            'insurance_line_id': ins_line.id,
            'customer_insurance_years': '1',
            'changes_taken': 'Updated documents and re-requested with same insurer.',
        })
        reapply_act_2 = reapply_wiz.action_confirm_reapply()
        attempt_2 = Policy.browse(reapply_act_2['res_id'])
        self.assertTrue(incomplete_pol.has_reapplied_policy)
        # Re-requesting after rejection updates fleet_vehicle.insurance_policy_id to the new policy
        self.assertEqual(veh_a.insurance_policy_id, attempt_2)
        with self.assertRaises(UserError):
            incomplete_pol.with_user(self.user_sales).action_open_reapply_wizard()
        self.assertIn('invisible="state != \'rejected\' or has_reapplied_policy"', sales_arch)

        # Reject attempt 2 and create attempt 3 -> Previous Attempts smart button opens all related attempts as a list
        attempt_2.with_user(self.user_rto).action_agent_reject('Need revised plan on attempt 2')
        reapply_wiz_3 = ReapplyWiz.create({
            'policy_id': attempt_2.id,
            'insurance_company_id': ins_co.id,
            'agent_id': ins_agent.id,
            'insurance_line_id': ins_line.id,
            'customer_insurance_years': '1',
            'changes_taken': 'Third attempt with updated details.',
        })
        reapply_act_3 = reapply_wiz_3.action_confirm_reapply()
        attempt_3 = Policy.browse(reapply_act_3['res_id'])
        self.assertEqual(veh_a.insurance_policy_id, attempt_3)
        self.assertEqual(attempt_3.previous_attempt_count, 2)
        prev_act_3 = attempt_3.with_user(self.user_sales).action_view_previous_policy()
        self.assertEqual(prev_act_3['view_mode'], 'list,form')
        self.assertEqual(
            set(self.env['automobile.insurance.policy'].search(prev_act_3['domain']).ids),
            {incomplete_pol.id, attempt_2.id},
        )
        self.assertEqual(incomplete_pol.previous_attempt_count, 2)
        prev_act_1 = incomplete_pol.with_user(self.user_sales).action_view_previous_policy()
        self.assertEqual(prev_act_1['view_mode'], 'list,form')
        self.assertEqual(
            set(self.env['automobile.insurance.policy'].search(prev_act_1['domain']).ids),
            {attempt_2.id, attempt_3.id},
        )

        # RTO user can also mark a requested policy accepted directly
        manual_pol.with_user(self.user_sales).write({
            'insurance_company_id': ins_co.id,
            'agent_id': ins_agent.id,
            'insurance_line_id': ins_line.id,
            'duration_years': '1',
        })
        manual_pol.with_user(self.user_sales).action_send_to_agent()
        self.assertEqual(manual_pol.state, 'requested')
        manual_pol.with_user(self.user_rto).action_agent_accept()
        self.assertEqual(manual_pol.state, 'accepted')

        # Standalone policy (without sale_order_id) can be marked Issued cleanly without singleton errors
        standalone_doc = self.env['ir.attachment'].sudo().create({
            'name': 'standalone_policy_24.pdf',
            'raw': b'%PDF-1.4\n% Standalone Policy 24',
            'mimetype': 'application/pdf',
            'res_model': 'automobile.insurance.policy',
            'res_id': manual_pol.id,
        })
        today = fields.Date.context_today(manual_pol)
        manual_pol.with_user(self.user_sales).write({
            'policy_number': 'POL-STANDALONE-24',
            'start_date': today,
            'expiry_date': fields.Date.add(today, years=1),
            'policy_attachment_ids': [Command.link(standalone_doc.id)],
        })
        manual_pol.with_user(self.user_sales).action_mark_issued()
        self.assertEqual(manual_pol.state, 'issued')
        self.assertEqual(manual_pol.fleet_vehicle_id.insurance_policy_id, manual_pol)
        issued_mail = self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.insurance.policy'),
            ('res_id', '=', manual_pol.id),
            ('email_to', 'ilike', customer_a.email),
        ], order='id desc', limit=1)
        self.assertTrue(issued_mail)
        self.assertIn('POL-STANDALONE-24', issued_mail.subject or '')
        self.assertIn(standalone_doc, issued_mail.attachment_ids)

        # Duplicating an insurance policy copies ONLY customer, salesperson, insurance company, agent, plan, and duration
        alt_agent = self.env['res.partner'].sudo().create({
            'name': 'Alt Agent 24',
            'parent_id': ins_co.id,
            'email': 'alt_agent24@example.com',
        })
        manual_pol.sudo().write({
            'sale_order_id': so_no_pol.id,
            'agent_id': alt_agent.id,
            'duration_years': '3',
            'ex_showroom_price': 850000.0,
            'customer_amount': 76500.0,
            'attempt_number': 2,
            'previous_policy_id': incomplete_pol.id,
            'rejection_reason': 'Old rejection reason',
            'changes_taken': 'Old call notes',
            'notes': 'Old internal notes',
        })
        dup_pol = manual_pol.with_user(self.user_sales).copy()
        self.assertNotEqual(dup_pol.name, manual_pol.name)
        self.assertNotEqual(dup_pol.access_token, manual_pol.access_token)
        # Copied fields
        self.assertEqual(dup_pol.partner_id, manual_pol.partner_id)
        self.assertEqual(dup_pol.user_id, manual_pol.user_id)
        self.assertEqual(dup_pol.insurance_company_id, ins_co)
        self.assertEqual(dup_pol.agent_id, alt_agent)
        self.assertEqual(dup_pol.insurance_line_id, ins_line)
        self.assertEqual(dup_pol.duration_years, '3')
        # Non-copied fields reset/empty
        self.assertEqual(dup_pol.state, 'draft')
        self.assertEqual(dup_pol.attempt_number, 1)
        self.assertFalse(dup_pol.sale_order_id)
        self.assertFalse(dup_pol.fleet_vehicle_id)
        self.assertFalse(dup_pol.parent_fleet_model_id)
        self.assertFalse(dup_pol.fleet_model_id)
        self.assertEqual(dup_pol.ex_showroom_price, 0.0)
        self.assertEqual(dup_pol.customer_amount, 0.0)
        self.assertFalse(dup_pol.policy_number)
        self.assertFalse(dup_pol.start_date)
        self.assertFalse(dup_pol.expiry_date)
        self.assertFalse(dup_pol.policy_attachment_ids)
        self.assertFalse(dup_pol.previous_policy_id)
        self.assertFalse(dup_pol.request_sent_date)
        self.assertFalse(dup_pol.agent_response_date)
        self.assertFalse(dup_pol.rejection_reason)
        self.assertFalse(dup_pol.changes_taken)
        self.assertFalse(dup_pol.notes)
        self.assertFalse(dup_pol.vendor_bill_id)

        # Issued insurance data is updated on and shown on the Fleet Vehicle
        veh_a_rejected_pol.invalidate_recordset()
        self.assertEqual(veh_a_rejected_pol.insurance_policy_id, manual_pol)
        self.assertEqual(veh_a_rejected_pol.insurance_policy_state, 'issued')
        self.assertEqual(veh_a_rejected_pol.insurance_company_id, ins_co)
        self.assertEqual(veh_a_rejected_pol.insurance_agent_id, alt_agent)
        self.assertEqual(veh_a_rejected_pol.insurance_line_id, ins_line)
        self.assertEqual(veh_a_rejected_pol.insurance_type, ins_line.insurance_type)
        self.assertEqual(veh_a_rejected_pol.insurance_duration_years, '3')
        self.assertEqual(veh_a_rejected_pol.insurance_policy_number, 'POL-STANDALONE-24')
        self.assertEqual(veh_a_rejected_pol.insurance_start_date, today)
        self.assertEqual(veh_a_rejected_pol.insurance_expiry_date, fields.Date.add(today, years=1))
        self.assertEqual(veh_a_rejected_pol.insurance_customer_amount, 76500.0)
        self.assertIn(standalone_doc, veh_a_rejected_pol.insurance_attachment_ids)
        self.assertIn(manual_pol, veh_a_rejected_pol.issued_insurance_policy_ids)
        self.assertEqual(veh_a_rejected_pol.issued_insurance_count, 1)
        veh_ins_act = veh_a_rejected_pol.with_user(self.user_fleet).action_view_insurance_policy()
        self.assertEqual(veh_ins_act['res_model'], 'automobile.insurance.policy')
        self.assertEqual(veh_ins_act['res_id'], manual_pol.id)
        fleet_arch = self.env['fleet.vehicle'].with_user(self.user_fleet).get_view(view_type='form')['arch']
        self.assertIn('name="page_insurance"', fleet_arch)
        self.assertIn('name="action_view_insurance_policy"', fleet_arch)
        self.assertIn('name="insurance_company_id"', fleet_arch)
        self.assertIn('name="insurance_attachment_ids"', fleet_arch)

        # Insurance policy records can ONLY be deleted in Draft state
        for non_draft_pol in (manual_pol, incomplete_pol, pol_cancelled, attempt_3):
            self.assertNotEqual(non_draft_pol.state, 'draft')
            with self.assertRaises(UserError):
                non_draft_pol.sudo().unlink()
        dup_pol_id = dup_pol.id
        dup_pol.sudo().unlink()
        self.assertFalse(Policy.sudo().browse(dup_pol_id).exists())

    def test_25_vehicle_serial_engine_vendors_and_showroom_stock(self):
        """Test serial_engine tracking, model vendor pricing sync, PO receipt engine/chassis capture, and on-hand stock showroom vehicle creation."""
        brand = self.env['fleet.vehicle.model.brand'].create({'name': 'SkodaTest25'})
        parent_m = self.env['fleet.vehicle.model'].create({
            'name': 'KushaqT25',
            'brand_id': brand.id,
            'vehicle_type': 'car',
        })
        child_m = self.env['fleet.vehicle.model'].create({
            'name': 'Monte Carlo 1.5 TSI',
            'parent_model': parent_m.id,
            'default_fuel_type': 'gasoline',
            'color': 'Tornado Red',
            'base_list_price': 1850000.0,
        })
        prod = child_m.product_id
        self.assertTrue(prod)
        self.assertEqual(prod.tracking, 'serial')
        self.assertEqual(prod.store_by, 'serial_engine')
        self.assertIn(('serial_engine', 'By Unique Chassis & Engine No.'), prod.product_tmpl_id._fields['store_by'].selection)

        # Direct fleet.vehicle without pre-existing product also syncs to serial_engine
        child_m2 = self.env['fleet.vehicle.model'].with_context(skip_model_variant_sync=True).create({
            'name': 'Style 1.0 TSI',
            'parent_model': parent_m.id,
            'default_fuel_type': 'gasoline',
            'color': 'Silver',
            'base_list_price': 1450000.0,
        })
        veh_direct = self.env['fleet.vehicle'].create({
            'model_id': child_m2.id,
            'vin_sn': 'CHS-DIRECT-T25',
            'engine_number': 'ENG-DIRECT-T25',
            'vehicle_role': 'showroom_stock',
        })
        self.assertTrue(veh_direct.product_id)
        self.assertEqual(veh_direct.product_id.store_by, 'serial_engine')
        self.assertEqual(veh_direct.product_id.tracking, 'serial')

        # 1. Model Vendors page uses product.supplierinfo directly and syncs model.vendors
        vendor_1 = self.env['res.partner'].create({
            'name': 'Skoda Plant Distributors',
            'is_company': True,
        })
        vendor_2 = self.env['res.partner'].create({
            'name': 'Alternate Plant Supply',
            'is_company': True,
        })
        sinfo_1 = self.env['product.supplierinfo'].create({
            'product_tmpl_id': prod.product_tmpl_id.id,
            'product_id': prod.id,
            'partner_id': vendor_1.id,
            'price': 1520000.0,
            'delay': 5,
        })
        sinfo_2 = self.env['product.supplierinfo'].create({
            'product_tmpl_id': prod.product_tmpl_id.id,
            'product_id': prod.id,
            'partner_id': vendor_2.id,
            'price': 1560000.0,
            'delay': 7,
        })
        self.assertIn(sinfo_1, child_m.seller_ids)
        self.assertEqual(sinfo_1.product_tmpl_id, prod.product_tmpl_id)
        self.assertEqual(sinfo_1.price, 1520000.0)
        self.assertIn(vendor_1, child_m.vendors)
        self.assertIn(vendor_2, child_m.vendors)

        sinfo_1.write({'price': 1545000.0})
        self.assertEqual(child_m.seller_ids.filtered(lambda s: s == sinfo_1).price, 1545000.0)

        # Removing supplierinfo line removes vendor from model.vendors
        sup_2_id = sinfo_2.id
        sinfo_2.unlink()
        self.assertFalse(self.env['product.supplierinfo'].sudo().browse(sup_2_id).exists())
        self.assertNotIn(vendor_2, child_m.vendors)

        # 2. Purchase Order picks up vendor price; Receipt enforces unique Chassis & Engine No.
        po = self.env['purchase.order'].create({
            'partner_id': vendor_1.id,
            'order_line': [(0, 0, {
                'product_id': prod.id,
                'product_qty': 1.0,
            })],
        })
        self.assertEqual(po.order_line[0].price_unit, 1545000.0)
        po.button_confirm()
        receipt = po.picking_ids[:1]
        self.assertTrue(receipt)

        # Missing engine_number on receipt -> UserError
        receipt.move_ids.write({'quantity': 1.0})
        for ml in receipt.move_line_ids:
            ml.write({'chassis_number': 'CHS-T25-001', 'engine_number': False, 'quantity': 1.0})
        with self.assertRaises(UserError):
            receipt.button_validate()

        # Providing both unique Chassis No. & Engine No. -> previews combined Serial & creates unregistered showroom_stock vehicle
        receipt.move_line_ids.write({
            'chassis_number': 'CHS-T25-001',
            'engine_number': 'ENG-T25-001',
            'quantity': 1.0,
        })
        self.assertEqual(receipt.move_line_ids[:1].lot_name, 'CHS-T25-001 / ENG-T25-001')
        receipt.button_validate()
        self.assertEqual(receipt.state, 'done')

        lot_1 = self.env['stock.lot'].search([('chassis_number', '=', 'CHS-T25-001'), ('product_id', '=', prod.id)], limit=1)
        self.assertTrue(lot_1)
        self.assertEqual(lot_1.name, 'CHS-T25-001 / ENG-T25-001')
        self.assertEqual(lot_1.chassis_number, 'CHS-T25-001')
        self.assertEqual(lot_1.engine_number, 'ENG-T25-001')

        showroom_state = self.env.ref('automobile_sales.fleet_vehicle_state_showroom_stock')
        veh_1 = self.env['fleet.vehicle'].search([('lot_id', '=', lot_1.id)], limit=1)
        self.assertTrue(veh_1)
        self.assertEqual(veh_1.vin_sn, 'CHS-T25-001')
        self.assertEqual(veh_1.engine_number, 'ENG-T25-001')
        self.assertFalse(veh_1.license_plate)
        self.assertEqual(veh_1.vehicle_role, 'showroom_stock')
        self.assertEqual(veh_1.state_id, showroom_state)
        self.assertEqual(veh_1.model_id, child_m)

        # Duplicate Engine No. in another receipt is blocked
        po_dup = self.env['purchase.order'].create({
            'partner_id': vendor_1.id,
            'order_line': [(0, 0, {
                'product_id': prod.id,
                'product_qty': 1.0,
                'price_unit': 1545000.0,
            })],
        })
        po_dup.button_confirm()
        receipt_dup = po_dup.picking_ids[:1]
        receipt_dup.move_ids.write({'quantity': 1.0})
        receipt_dup.move_line_ids.write({
            'chassis_number': 'CHS-T25-002',
            'engine_number': 'ENG-T25-001',
            'quantity': 1.0,
        })
        with self.assertRaises(UserError):
            receipt_dup.button_validate()

        # 3. Child Model On-Hand Stock tab lists quants & creates/opens Showroom Stock vehicles
        child_m.invalidate_recordset(['stock_quant_ids', 'qty_available'])
        self.assertEqual(child_m.qty_available, 1.0)
        q1 = child_m.stock_quant_ids.filtered(lambda q: q.lot_id == lot_1)[:1]
        self.assertTrue(q1)
        self.assertEqual(q1.chassis_number, 'CHS-T25-001')
        self.assertEqual(q1.engine_number, 'ENG-T25-001')
        self.assertEqual(q1.fleet_vehicle_id, veh_1)

        # Calling action_create_showroom_vehicle on an existing lot opens veh_1 without duplicating
        open_act = q1.action_create_showroom_vehicle()
        self.assertEqual(open_act['res_model'], 'fleet.vehicle')
        self.assertEqual(open_act['res_id'], veh_1.id)

        # Seed a second unit directly via combined serial lot and create via On-Hand Stock row button
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.env.company.id)], limit=1)
        lot_2 = self.env['stock.lot'].create({
            'chassis_number': 'CHS-T25-002',
            'engine_number': 'ENG-T25-002',
            'product_id': prod.id,
            'company_id': self.env.company.id,
        })
        self.assertEqual(lot_2.name, 'CHS-T25-002 / ENG-T25-002')
        self.env['stock.quant'].with_context(inventory_mode=True).create({
            'product_id': prod.id,
            'location_id': warehouse.lot_stock_id.id,
            'lot_id': lot_2.id,
            'inventory_quantity': 1.0,
        }).action_apply_inventory()

        child_m.invalidate_recordset(['stock_quant_ids', 'qty_available'])
        q2 = child_m.stock_quant_ids.filtered(lambda q: q.lot_id == lot_2)[:1]
        self.assertTrue(q2)
        self.assertTrue(q2.fleet_vehicle_id)
        veh_2 = q2.fleet_vehicle_id
        create_act = q2.action_create_showroom_vehicle()
        self.assertEqual(create_act['res_model'], 'fleet.vehicle')
        self.assertEqual(create_act['res_id'], veh_2.id)
        self.assertTrue(veh_2.exists())
        self.assertEqual(veh_2.lot_id, lot_2)
        self.assertEqual(veh_2.vin_sn, 'CHS-T25-002')
        self.assertEqual(veh_2.engine_number, 'ENG-T25-002')
        self.assertFalse(veh_2.license_plate)
        self.assertEqual(veh_2.vehicle_role, 'showroom_stock')
        self.assertEqual(veh_2.state_id, showroom_state)

        # 4. Views contain expected Vendor, On-Hand Stock, and Engine No. elements
        model_arch = self.env['fleet.vehicle.model'].get_view(view_type='form')['arch']
        self.assertIn('name="seller_ids"', model_arch)
        self.assertIn('name="page_on_hand_stock"', model_arch)
        self.assertIn('name="stock_quant_ids"', model_arch)
        self.assertIn('name="action_create_showroom_vehicle"', model_arch)
        fleet_arch = self.env['fleet.vehicle'].get_view(view_type='form')['arch']
        self.assertIn('name="engine_number"', fleet_arch)
        self.assertIn('name="lot_id"', fleet_arch)
        self.assertIn('duplicate="0"', fleet_arch)

        # Duplicating a Fleet Vehicle opens a pre-filled form with blank Chassis/Engine No.,
        # and programmatic copy() succeeds when unique Chassis & Engine numbers are supplied
        dup_action = veh_2.action_duplicate_vehicle()
        self.assertEqual(dup_action['res_model'], 'fleet.vehicle')
        self.assertEqual(dup_action['context']['default_model_id'], veh_2.model_id.id)
        self.assertEqual(dup_action['context']['default_product_id'], veh_2.product_id.id)
        self.assertFalse(dup_action['context']['default_vin_sn'])
        self.assertFalse(dup_action['context']['default_engine_number'])
        veh_copy = veh_2.copy({'vin_sn': 'CHS-T25-COPY', 'engine_number': 'ENG-T25-COPY'})
        self.assertEqual(veh_copy.product_id, veh_2.product_id)
        self.assertEqual(veh_copy.vin_sn, 'CHS-T25-COPY')
        self.assertEqual(veh_copy.engine_number, 'ENG-T25-COPY')

    def test_26_serial_engine_quant_uniqueness_and_not_same(self):
        """Test By Unique Chassis & Engine No. tracking option, stock.quant storage with qty=1, uniqueness, and chassis != engine."""
        Product = self.env['product.product']
        Quant = self.env['stock.quant']
        Lot = self.env['stock.lot']
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.env.company.id)], limit=1)
        loc_stock = warehouse.lot_stock_id

        # 1. Standard non-vehicle product can select Tracking = By Unique Chassis & Engine No.
        custom_unit = Product.create({
            'name': 'Custom EV Scooter Batch',
            'type': 'consu',
            'store_by': 'serial_engine',
        })
        self.assertFalse(custom_unit.is_vehicle)
        self.assertTrue(custom_unit.is_storable)
        self.assertEqual(custom_unit.tracking, 'serial')
        self.assertEqual(custom_unit.store_by, 'serial_engine')
        self.assertTrue(custom_unit.is_serial_engine_tracked)
        self.assertIn(custom_unit.product_tmpl_id, self.env['product.template'].search([('store_by', '=', 'serial_engine')]))
        self.assertNotIn(custom_unit.product_tmpl_id, self.env['product.template'].search([('store_by', '=', 'serial')]))

        # Regular serial product remains 'serial', not 'serial_engine'
        plain_serial = Product.create({
            'name': 'Plain Serial Battery',
            'type': 'consu',
            'store_by': 'serial',
        })
        self.assertEqual(plain_serial.store_by, 'serial')
        self.assertFalse(plain_serial.is_serial_engine_tracked)

        # 2. Direct stock.quant creation stores product, chassis_number, engine_number, quantity=1
        Quant.with_context(inventory_mode=True).create({
            'product_id': custom_unit.id,
            'location_id': loc_stock.id,
            'chassis_number': 'CH-26-001',
            'engine_number': 'EN-26-001',
            'inventory_quantity': 1.0,
        }).action_apply_inventory()

        q1 = Quant.search([
            ('product_id', '=', custom_unit.id),
            ('location_id', '=', loc_stock.id),
            ('chassis_number', '=', 'CH-26-001'),
        ], limit=1)
        self.assertTrue(q1)
        self.assertEqual(q1.product_id, custom_unit)
        self.assertEqual(q1.chassis_number, 'CH-26-001')
        self.assertEqual(q1.engine_number, 'EN-26-001')
        self.assertEqual(q1.quantity, 1.0)
        self.assertEqual(q1.lot_id.name, 'CH-26-001 / EN-26-001')
        self.assertEqual(q1.lot_id.chassis_number, 'CH-26-001')
        self.assertEqual(q1.lot_id.engine_number, 'EN-26-001')

        # Once Serial (lot_id) exists on quant, chassis_number & engine_number cannot be altered
        with self.assertRaises(ValidationError):
            q1.write({'chassis_number': 'CH-26-MUTATED'})
        with self.assertRaises(ValidationError):
            q1.write({'engine_number': 'EN-26-MUTATED'})

        # 3. Quantity > 1 is rejected
        with self.assertRaises(ValidationError):
            Quant.with_context(inventory_mode=True).create({
                'product_id': custom_unit.id,
                'location_id': loc_stock.id,
                'chassis_number': 'CH-26-002',
                'engine_number': 'EN-26-002',
                'inventory_quantity': 2.0,
            })

        # 4. Chassis == Engine (exact or case-insensitive) is rejected on quant, lot, and fleet.vehicle
        with self.assertRaises(ValidationError):
            Quant.with_context(inventory_mode=True).create({
                'product_id': custom_unit.id,
                'location_id': loc_stock.id,
                'chassis_number': 'SAME-26-999',
                'engine_number': 'same-26-999',
                'inventory_quantity': 1.0,
            })

        with self.assertRaises(ValidationError):
            Lot.create({
                'chassis_number': 'SAME-LOT-26',
                'engine_number': 'SAME-LOT-26',
                'product_id': custom_unit.id,
                'company_id': self.env.company.id,
            })

        with self.assertRaises(ValidationError):
            self.env['fleet.vehicle'].create({
                'model_id': self.model_city.id,
                'vin_sn': 'SAME-VIN-26',
                'engine_number': 'SAME-VIN-26',
                'vehicle_role': 'showroom_stock',
            })

        # 5. Unique Chassis & Unique Engine (and no cross-collision) enforced across stock/products
        other_unit = Product.create({
            'name': 'Other EV Scooter',
            'type': 'consu',
            'store_by': 'serial_engine',
        })
        # Duplicate engine number
        with self.assertRaises(ValidationError):
            Quant.with_context(inventory_mode=True).create({
                'product_id': other_unit.id,
                'location_id': loc_stock.id,
                'chassis_number': 'CH-26-003',
                'engine_number': 'EN-26-001',
                'inventory_quantity': 1.0,
            })
        # Duplicate chassis number
        with self.assertRaises(ValidationError):
            Quant.with_context(inventory_mode=True).create({
                'product_id': other_unit.id,
                'location_id': loc_stock.id,
                'chassis_number': 'CH-26-001',
                'engine_number': 'EN-26-003',
                'inventory_quantity': 1.0,
            })
        # Cross-collision: engine_number matches existing chassis_number
        with self.assertRaises(ValidationError):
            Quant.with_context(inventory_mode=True).create({
                'product_id': other_unit.id,
                'location_id': loc_stock.id,
                'chassis_number': 'CH-26-004',
                'engine_number': 'CH-26-001',
                'inventory_quantity': 1.0,
            })
        # Cross-collision: chassis_number matches existing engine_number
        with self.assertRaises(ValidationError):
            Quant.with_context(inventory_mode=True).create({
                'product_id': other_unit.id,
                'location_id': loc_stock.id,
                'chassis_number': 'EN-26-001',
                'engine_number': 'EN-26-004',
                'inventory_quantity': 1.0,
            })

        # 6. Incoming PO Receipt auto-splits 2 ordered units into 2 blank qty=1 lines for vendor Chassis/Engine entry
        vendor = self.env['res.partner'].create({'name': 'EV Supplier 26', 'is_company': True})
        po = self.env['purchase.order'].create({
            'partner_id': vendor.id,
            'order_line': [(0, 0, {
                'product_id': custom_unit.id,
                'product_qty': 2.0,
                'price_unit': 100000.0,
            })],
        })
        po.button_confirm()
        receipt = po.picking_ids[:1]
        self.assertEqual(len(receipt.move_line_ids), 2)
        self.assertTrue(all(ml.quantity == 1.0 and not ml.lot_id for ml in receipt.move_line_ids))

        move = receipt.move_ids[:1]
        self.assertTrue(move.show_details_visible)
        action = move.action_show_details()
        self.assertEqual(action['res_model'], 'automobile.stock.move.serial.wizard')
        self.assertEqual(action['view_id'], self.env.ref('automobile_sales.view_automobile_stock_move_serial_wizard_form').id)

        Wizard = self.env['automobile.stock.move.serial.wizard']
        wiz = Wizard.with_context(action['context']).create({'move_id': move.id})
        self.assertEqual(len(wiz.line_ids), 2)

        # Require all lines in the popup to be filled before confirming
        wiz.line_ids[0].chassis_number = 'Chs!26a'
        wiz.line_ids[0].engine_number = 'Eng#26a'
        with self.assertRaises(ValidationError):
            wiz.action_confirm_serials()

        # Inline onchange checks: same chassis == engine, sibling duplicate, existing DB duplicate
        wiz.line_ids[1].chassis_number = 'Eng#26a'
        res_same = wiz.line_ids[1]._onchange_chassis_number_validate()
        self.assertIn('warning', res_same)
        self.assertFalse(wiz.line_ids[1].chassis_number)

        wiz.line_ids[1].chassis_number = 'Chs!26a'
        res_sib = wiz.line_ids[1]._onchange_chassis_number_validate()
        self.assertIn('warning', res_sib)
        self.assertFalse(wiz.line_ids[1].chassis_number)

        wiz.line_ids[1].chassis_number = 'CH-26-001'
        res_db = wiz.line_ids[1]._onchange_chassis_number_validate()
        self.assertIn('warning', res_db)
        self.assertFalse(wiz.line_ids[1].chassis_number)

        wiz.line_ids[1].engine_number = 'EN-26-001'
        res_db_eng = wiz.line_ids[1]._onchange_engine_number_validate()
        self.assertIn('warning', res_db_eng)
        self.assertFalse(wiz.line_ids[1].engine_number)

        # Preserve original characters / casing (no character normalization) and confirm
        wiz.line_ids[1].chassis_number = 'CH-REC-26B'
        wiz.line_ids[1].engine_number = 'EN-REC-26B'
        wiz.action_confirm_serials()

        ml_a, ml_b = receipt.move_line_ids[0], receipt.move_line_ids[1]
        self.assertEqual(ml_a.chassis_number, 'Chs!26a')
        self.assertEqual(ml_a.engine_number, 'Eng#26a')
        self.assertEqual(ml_a.lot_name, 'Chs!26a / Eng#26a')
        self.assertEqual(ml_b.lot_name, 'CH-REC-26B / EN-REC-26B')
        receipt.button_validate()
        self.assertEqual(receipt.state, 'done')

        q_rec_a = Quant.search([
            ('product_id', '=', custom_unit.id),
            ('location_id', '=', loc_stock.id),
            ('chassis_number', '=', 'Chs!26a'),
        ], limit=1)
        self.assertTrue(q_rec_a)
        self.assertEqual(q_rec_a.lot_id.name, 'Chs!26a / Eng#26a')
        self.assertEqual(q_rec_a.engine_number, 'Eng#26a')
        self.assertEqual(q_rec_a.quantity, 1.0)

        # 7. Views expose readonly Chassis/Engine summary tab on Receipt, popup wizard view, and readonly Serial
        picking_arch = self.env['stock.picking'].get_view(view_type='form')['arch']
        self.assertIn('name="page_serial_engine_details"', picking_arch)
        self.assertNotIn('name="action_prepare_serial_engine_lines"', picking_arch)
        self.assertIn('readonly="1"', picking_arch)
        wiz_arch = Wizard.get_view(view_type='form')['arch']
        self.assertIn('name="action_confirm_serials"', wiz_arch)
        self.assertIn('name="chassis_number"', wiz_arch)
        self.assertIn('name="engine_number"', wiz_arch)
        quant_list_arch = Quant.get_view(
            view_id=self.env.ref('stock.view_stock_quant_tree_inventory_editable').id,
            view_type='list',
        )['arch']
        self.assertIn('name="chassis_number"', quant_list_arch)
        self.assertIn('name="engine_number"', quant_list_arch)
        self.assertIn('bool(lot_id) or not is_serial_engine_tracked', quant_list_arch)
        lot_form_arch = Lot.get_view(
            view_id=self.env.ref('stock.view_production_lot_form').id,
            view_type='form',
        )['arch']
        self.assertIn('name="chassis_number"', lot_form_arch)
        self.assertIn('name="engine_number"', lot_form_arch)
        self.assertIn('is_serial_engine_tracked', lot_form_arch)


@tagged('post_install', '-at_install')
class TestAutomobileTradeInPortal(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.customer = cls.env['res.partner'].create({
            'name': 'Portal Trade-In Customer',
            'email': 'portal.buyer@example.com',
        })
        cls.trade_emp = cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Portal Trade Emp',
            'login': 'portal_trade_emp',
            'email': 'portal_trade_emp@example.com',
            'group_ids': [Command.set([cls.env.ref('automobile_sales.group_trade_employee').id])],
        })
        cls.inspector = cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Portal Trade Inspector',
            'login': 'portal_trade_insp',
            'email': 'portal_trade_insp@example.com',
            'group_ids': [Command.set([cls.env.ref('automobile_sales.group_trade_in_inspector').id])],
        })
        cls.quality_insp = cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Portal Quality Inspector',
            'login': 'portal_quality_insp',
            'email': 'portal_quality_insp@example.com',
            'group_ids': [Command.set([cls.env.ref('automobile_sales.group_quality_inspector').id])],
        })

    def _make_passed_trade_in(self, token):
        return self.env['automobile.trade.in'].sudo().create({
            'partner_id': self.customer.id,
            'trade_in_brand': 'Honda',
            'trade_in_model': 'City ZX',
            'vehicle_year': '2021',
            'expected_value': 850000.0,
            'assessed_value': 800000.0,
            'trade_employee_id': self.trade_emp.id,
            'inspector_id': self.inspector.id,
            'access_token': token,
            'state': 'passed',
        })

    def _extract_csrf_token(self, html_text):
        match = re.search(r'<input[^>]*name="csrf_token"[^>]*value="([^"]+)"', html_text)
        if not match:
            match = re.search(r'<input[^>]*value="([^"]+)"[^>]*name="csrf_token"', html_text)
        return match.group(1) if match else ''

    def test_01_portal_accept_and_reject_workflows(self):
        # 1. Accept via email path-token URL (previously returned 404)
        ti_accept = self._make_passed_trade_in('accept-token-123')
        res_accept = self.url_open(f'/automobile/trade_in/{ti_accept.id}/accept/{ti_accept.access_token}')
        self.assertEqual(res_accept.status_code, 200)
        ti_accept.invalidate_recordset()
        self.assertEqual(ti_accept.state, 'customer_accepted')

        # 2. GET /reject/<token> displays form with reason & follow-up options without rejecting yet
        ti_reexam = self._make_passed_trade_in('reject-reexam-456')
        res_form = self.url_open(f'/automobile/trade_in/{ti_reexam.id}/reject/{ti_reexam.access_token}')
        self.assertEqual(res_form.status_code, 200)
        self.assertIn('Re-Examine the Same Vehicle', res_form.text)
        self.assertIn('Request an Extra Trade-In', res_form.text)
        ti_reexam.invalidate_recordset()
        self.assertEqual(ti_reexam.state, 'passed')

        # 3. Blank reason on POST stays on form and keeps state=passed
        csrf = self._extract_csrf_token(res_form.text)
        res_blank = self.url_open(
            f'/automobile/trade_in/{ti_reexam.id}/reject/submit',
            data={
                'csrf_token': csrf,
                'token': ti_reexam.access_token,
                'rejection_reason': '   ',
                'followup_action': 're_examine',
            },
        )
        self.assertEqual(res_blank.status_code, 200)
        self.assertIn('Please provide a reason', res_blank.text)
        ti_reexam.invalidate_recordset()
        self.assertEqual(ti_reexam.state, 'passed')

        # 4. Valid POST with re_examine creates Attempt #2
        csrf = self._extract_csrf_token(res_blank.text)
        res_submit_reexam = self.url_open(
            f'/automobile/trade_in/{ti_reexam.id}/reject/submit',
            data={
                'csrf_token': csrf,
                'token': ti_reexam.access_token,
                'rejection_reason': 'Paint condition not rechecked properly',
                'followup_action': 're_examine',
            },
        )
        self.assertEqual(res_submit_reexam.status_code, 200)
        ti_reexam.invalidate_recordset()
        self.assertEqual(ti_reexam.state, 'customer_rejected')
        self.assertEqual(ti_reexam.reexamination_count, 1)

        # 5. Valid POST with extra_trade_in schedules Call Activity & Calendar Event
        ti_extra = self._make_passed_trade_in('reject-extra-789')
        res_extra_form = self.url_open(f'/automobile/trade_in/{ti_extra.id}/reject/{ti_extra.access_token}')
        self.assertEqual(res_extra_form.status_code, 200)
        csrf_extra = self._extract_csrf_token(res_extra_form.text)
        res_submit_extra = self.url_open(
            f'/automobile/trade_in/{ti_extra.id}/reject/submit',
            data={
                'csrf_token': csrf_extra,
                'token': ti_extra.access_token,
                'rejection_reason': 'Want to include an extra car too',
                'followup_action': 'extra_trade_in',
                'preferred_call_datetime': '2026-12-16T15:00',
            },
        )
        self.assertEqual(res_submit_extra.status_code, 200)
        ti_extra.invalidate_recordset()
        self.assertEqual(ti_extra.state, 'customer_rejected')
        self.assertEqual(ti_extra.customer_followup_action, 'extra_trade_in')
        self.assertTrue(ti_extra.extra_trade_in_call_event_id)
        self.assertIn(self.customer, ti_extra.extra_trade_in_call_event_id.partner_ids)
        self.assertIn(self.inspector.partner_id, ti_extra.extra_trade_in_call_event_id.partner_ids)

    def test_02_insurance_agent_portal_accept_and_reject(self):
        """Insurance agent accepts via single-step policy number + PDF upload (moving straight to issued) or rejects with reason."""
        vtype_car = self.env.ref('automobile_sales.vehicle_type_car')
        ins_co = self.env['res.partner'].create({'name': 'Portal Insurer', 'email': 'portal@ins.example.com'})
        agent = self.env['res.partner'].create({'name': 'Portal Agent', 'email': 'agent@ins.example.com', 'parent_id': ins_co.id})
        ins = self.env['automobile.vehicle.insurance'].sudo().create({
            'insurance_company_id': ins_co.id,
            'agent_id': agent.id,
            'line_ids': [Command.create({
                'vehicle_type_id': vtype_car.id,
                'insurance_type': 'comprehensive',
                'min_years': '1',
                'rate_pct': 2.0,
            })],
        })
        plan = ins.line_ids[:1]
        brand = self.env['fleet.vehicle.model.brand'].sudo().create({'name': 'PortalInsBrand'})
        parent_m = self.env['fleet.vehicle.model'].sudo().create({'name': 'PortalCar', 'brand_id': brand.id, 'vehicle_type': 'car'})
        child_m = self.env['fleet.vehicle.model'].sudo().create({'name': 'LX', 'brand_id': brand.id, 'parent_model': parent_m.id, 'vehicle_type': 'car', 'base_list_price': 1000000.0})
        fleet_v = self.env['fleet.vehicle'].sudo().create({'model_id': child_m.id, 'vehicle_role': 'showroom_stock'})
        so = self.env['sale.order'].sudo().create({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': fleet_v.id,
            'insurance_line_id': plan.id,
            'customer_insurance_years': '1',
            'insurance_amount': 20000.0,
        })
        p_accept = self.env['automobile.insurance.policy'].sudo().create({
            'sale_order_id': so.id,
            'fleet_vehicle_id': fleet_v.id,
            'insurance_line_id': plan.id,
            'duration_years': '1',
            'customer_amount': 20000.0,
            'state': 'requested',
            'access_token': 'ins-accept-token-1',
        })
        res_acc_form = self.url_open(f'/automobile/insurance/{p_accept.id}/accept/{p_accept.access_token}')
        self.assertEqual(res_acc_form.status_code, 200)
        self.assertIn('name="policy_number"', res_acc_form.text)
        self.assertIn('name="policy_file"', res_acc_form.text)
        p_accept.invalidate_recordset()
        self.assertEqual(p_accept.state, 'requested')

        # Invalid non-PDF file stays in requested and shows error
        csrf_bad = self._extract_csrf_token(res_acc_form.text)
        res_bad = self.url_open(
            f'/automobile/insurance/{p_accept.id}/accept/submit',
            data={
                'csrf_token': csrf_bad,
                'token': p_accept.access_token,
                'policy_number': 'POL-PORTAL-777',
                'start_date': '2026-12-17',
                'expiry_date': '2027-12-17',
            },
            files={'policy_file': ('not_a_pdf.txt', b'plain text', 'text/plain')},
        )
        self.assertEqual(res_bad.status_code, 200)
        self.assertIn('valid PDF policy document', res_bad.text)
        p_accept.invalidate_recordset()
        self.assertEqual(p_accept.state, 'requested')

        # Valid Policy No. + Dates + PDF transitions straight to issued & syncs fleet vehicle
        csrf_ok = self._extract_csrf_token(res_bad.text)
        res_ok = self.url_open(
            f'/automobile/insurance/{p_accept.id}/accept/submit',
            data={
                'csrf_token': csrf_ok,
                'token': p_accept.access_token,
                'policy_number': 'POL-PORTAL-777',
                'start_date': '2026-12-17',
                'expiry_date': '2027-12-17',
            },
            files={'policy_file': ('issued_policy.pdf', b'%PDF-1.4\n%Issued Policy\n%%EOF', 'application/pdf')},
        )
        self.assertEqual(res_ok.status_code, 200)
        p_accept.invalidate_recordset()
        fleet_v.invalidate_recordset()
        self.assertEqual(p_accept.state, 'issued')
        self.assertEqual(p_accept.policy_number, 'POL-PORTAL-777')
        self.assertTrue(p_accept.policy_attachment_ids)
        self.assertEqual(fleet_v.insurance_policy_id, p_accept)
        self.assertEqual(fleet_v.insurance_policy_number, 'POL-PORTAL-777')

        p_reject = self.env['automobile.insurance.policy'].sudo().create({
            'sale_order_id': so.id,
            'insurance_line_id': plan.id,
            'duration_years': '1',
            'customer_amount': 20000.0,
            'state': 'requested',
            'access_token': 'ins-reject-token-2',
        })
        res_form = self.url_open(f'/automobile/insurance/{p_reject.id}/reject/{p_reject.access_token}')
        self.assertEqual(res_form.status_code, 200)
        csrf = self._extract_csrf_token(res_form.text)
        res_sub = self.url_open(
            f'/automobile/insurance/{p_reject.id}/reject/submit',
            data={
                'csrf_token': csrf,
                'token': p_reject.access_token,
                'rejection_reason': 'Need updated customer RC copy',
            },
        )
        self.assertEqual(res_sub.status_code, 200)
        p_reject.invalidate_recordset()
        self.assertEqual(p_reject.state, 'rejected')
        self.assertEqual(p_reject.rejection_reason, 'Need updated customer RC copy')
        self.assertTrue(p_reject.activity_ids)

    def test_03_test_drive_followup_portal_feedback(self):
        """Customer portal test drive follow-up submits feedback, creates lead when interested, or marks failed."""
        brand = self.env['fleet.vehicle.model.brand'].sudo().create({'name': 'PortalBrandTD'})
        parent_m = self.env['fleet.vehicle.model'].sudo().create({
            'name': 'Vista',
            'brand_id': brand.id,
            'vehicle_type': 'car',
        })
        child_m = self.env['fleet.vehicle.model'].sudo().create({
            'name': 'Top',
            'parent_model': parent_m.id,
            'brand_id': brand.id,
            'vehicle_type': 'car',
            'default_fuel_type': 'electric',
            'color': 'Blue',
            'base_list_price': 1500000.0,
        })
        demo_v = self.env['fleet.vehicle'].sudo().create({
            'model_id': child_m.id,
            'vehicle_role': 'demo_test_drive',
            'license_plate': 'TD-PORTAL-01',
        })
        emp = self.env['res.users'].sudo().with_context(no_reset_password=True).create({
            'name': 'Portal TD Emp',
            'login': 'portal_td_emp',
            'email': 'portal_td_emp@example.com',
        })

        # Interested via portal POST
        td_int = self.env['automobile.test.drive'].sudo().create({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': demo_v.id,
            'employee_id': emp.id,
            'state': 'done',
            'followup_access_token': 'td-int-token-1',
        })
        res_int_form = self.url_open(f'/automobile/test_drive/{td_int.id}/interested/{td_int.followup_access_token}')
        self.assertEqual(res_int_form.status_code, 200)
        self.assertNotIn(td_int.name, res_int_form.text)
        csrf_int = self._extract_csrf_token(res_int_form.text)
        res_int_post = self.url_open(
            f'/automobile/test_drive/{td_int.id}/submit',
            data={
                'csrf_token': csrf_int,
                'token': td_int.followup_access_token,
                'rating': 'excellent',
                'interest_choice': 'interested',
                'feedback': 'Loved the quiet EV cabin!',
            },
        )
        self.assertEqual(res_int_post.status_code, 200)
        td_int.invalidate_recordset()
        self.assertEqual(td_int.conversion_status, 'converted')
        self.assertTrue(td_int.lead_id)
        self.assertEqual(td_int.lead_id.fleet_model_id, child_m)

        # Not interested via portal POST
        td_fail = self.env['automobile.test.drive'].sudo().create({
            'partner_id': self.customer.id,
            'fleet_vehicle_id': demo_v.id,
            'employee_id': emp.id,
            'state': 'done',
            'followup_access_token': 'td-fail-token-2',
        })
        res_fail_form = self.url_open(f'/automobile/test_drive/{td_fail.id}/not_interested/{td_fail.followup_access_token}')
        self.assertEqual(res_fail_form.status_code, 200)
        csrf_fail = self._extract_csrf_token(res_fail_form.text)
        res_fail_post = self.url_open(
            f'/automobile/test_drive/{td_fail.id}/submit',
            data={
                'csrf_token': csrf_fail,
                'token': td_fail.followup_access_token,
                'rating': 'poor',
                'interest_choice': 'not_interested',
                'feedback': 'Range was lower than expected',
            },
        )
        self.assertEqual(res_fail_post.status_code, 200)
        td_fail.invalidate_recordset()
        self.assertEqual(td_fail.state, 'not_interested')
        self.assertEqual(td_fail.conversion_status, 'not_interested')
        self.assertFalse(td_fail.lead_id)
        self.assertEqual(td_fail.customer_feedback, 'Range was lower than expected')

    def test_04_confirmed_order_revision_customer_portal_accept_and_reject(self):
        """Customer portal Accept/Reject endpoints work on confirmed Sales Orders awaiting revision approval."""
        company = self.env.company
        vtype_car = self.env.ref('automobile_sales.vehicle_type_car')
        brand = self.env['fleet.vehicle.model.brand'].sudo().create({'name': 'PortalRevBrand'})
        parent_m = self.env['fleet.vehicle.model'].sudo().create({
            'name': 'PortalRevParent',
            'brand_id': brand.id,
            'vehicle_type_model_id': vtype_car.id,
        })
        child_m = self.env['fleet.vehicle.model'].sudo().create({
            'name': 'PortalRevChild',
            'parent_model': parent_m.id,
            'model_year': str(fields.Date.today().year),
            'default_fuel_type': 'gasoline',
            'color': 'Blue',
            'base_list_price': 500000.0,
        })
        order = self.env['sale.order'].sudo().create({
            'partner_id': self.customer.id,
            'company_id': company.id,
            'parent_fleet_model_id': parent_m.id,
            'fleet_model_id': child_m.id,
            'vehicle_product_id': child_m.product_id.id,
            'manager_approval_state': 'approved',
            'customer_approval_state': 'accepted',
        })
        order.sudo().action_confirm()
        # Trigger revision approval (e.g., line price updated)
        veh_line = order.order_line.filtered(lambda l: not l.display_type)[:1]
        veh_line.sudo().write({'price_unit': 520000.0})
        self.assertTrue(order.needs_order_change_approval)
        self.assertEqual(order.manager_approval_state, 'draft')

        # Manager approves -> token generated -> Customer rejects via portal POST
        order.sudo().write({
            'manager_approval_state': 'pending',
        })
        order.sudo().action_manager_approve()
        token_1 = order.sudo().quotation_decision_token
        self.assertTrue(token_1)

        res_rej_get = self.url_open(f'/automobile/quotation/{order.id}/reject/{token_1}')
        self.assertEqual(res_rej_get.status_code, 200)
        self.assertIn('Reject Revised Sales Order', res_rej_get.text)
        csrf = self._extract_csrf_token(res_rej_get.text)
        res_rej_post = self.url_open(
            f'/automobile/quotation/{order.id}/reject/{token_1}',
            data={'csrf_token': csrf, 'reason': 'Please clarify price increase.'},
        )
        self.assertEqual(res_rej_post.status_code, 200)
        self.assertIn('Revised Sales Order Rejected', res_rej_post.text)
        order.invalidate_recordset()
        self.assertEqual(order.state, 'sale')
        self.assertEqual(order.customer_approval_state, 'rejected')
        self.assertEqual(order.manager_approval_state, 'draft')

        # Re-approve by manager -> Customer accepts via portal GET
        order.sudo().write({'manager_approval_state': 'pending'})
        order.sudo().action_manager_approve()
        token_2 = order.sudo().quotation_decision_token
        res_acc = self.url_open(f'/automobile/quotation/{order.id}/accept/{token_2}')
        self.assertEqual(res_acc.status_code, 200)
        self.assertIn('Revised Sales Order Accepted', res_acc.text)
        order.invalidate_recordset()
        self.assertEqual(order.customer_approval_state, 'accepted')
        self.assertFalse(order.needs_order_change_approval)

    def test_05_quotation_manager_lock_and_expiry_portal_workflow(self):
        """Test post-manager-approval header field locks, past expiration guard, 2-day reminder cron, auto-cancel, expired portal attempt, and job card linking."""
        today = fields.Date.context_today(self.env['sale.order'])
        vtype_car = self.env.ref('automobile_sales.vehicle_type_car')
        sales_user = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Portal Expiry Salesperson',
            'login': 'portal_expiry_sales',
            'email': 'portal_expiry_sales@example.com',
            'group_ids': [Command.set([
                self.env.ref('base.group_user').id,
                self.env.ref('automobile_sales.group_automobile_salesperson').id,
            ])],
        })
        other_partner = self.env['res.partner'].create({'name': 'Other Customer'})
        pay_term = self.env['account.payment.term'].create({'name': 'Test 30 Days'})
        brand = self.env['fleet.vehicle.model.brand'].sudo().create({'name': 'PortalExpBrand'})
        parent_m = self.env['fleet.vehicle.model'].sudo().create({
            'name': 'Portal Exp Parent',
            'brand_id': brand.id,
            'vehicle_type_model_id': vtype_car.id,
        })
        child_m = self.env['fleet.vehicle.model'].sudo().create({
            'name': 'Portal Exp Child',
            'parent_model': parent_m.id,
            'model_year': str(today.year),
            'default_fuel_type': 'gasoline',
            'color': 'Blue',
            'base_list_price': 650000.0,
        })

        # 1. Past Expiration Date is rejected
        with self.assertRaises(ValidationError):
            self.env['sale.order'].create({
                'partner_id': self.customer.id,
                'user_id': sales_user.id,
                'parent_fleet_model_id': parent_m.id,
                'fleet_model_id': child_m.id,
                'vehicle_product_id': child_m.product_id.id,
                'validity_date': today - timedelta(days=1),
            })

        # 2. Valid quotation -> Manager approves -> 5 header fields are locked
        order = self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'user_id': sales_user.id,
            'parent_fleet_model_id': parent_m.id,
            'fleet_model_id': child_m.id,
            'vehicle_product_id': child_m.product_id.id,
            'validity_date': today + timedelta(days=2),
            'manager_approval_state': 'pending',
        })
        order.sudo().action_manager_approve()
        for bad_vals in (
            {'partner_id': other_partner.id},
            {'validity_date': today + timedelta(days=10)},
            {'date_order': fields.Datetime.now() + timedelta(hours=2)},
            {'payment_term_id': pay_term.id},
            {'commitment_date': fields.Datetime.now() + timedelta(days=5)},
        ):
            with self.assertRaises(UserError):
                order.with_user(sales_user).write(bad_vals)

        so_arch = self.env['sale.order'].get_view(view_type='form')['arch']
        self.assertIn("is_automobile_order and manager_approval_state == 'approved'", so_arch)

        # 3. 2 days before expiration -> cron schedules Call activity once
        self.env['sale.order']._cron_check_automobile_quotation_expiry()
        order.invalidate_recordset()
        self.assertTrue(order.expiry_reminder_activity_scheduled)
        call_type = self.env.ref('mail.mail_activity_data_call')
        reminder_acts = order.activity_ids.filtered(lambda a: a.activity_type_id == call_type and a.user_id == sales_user)
        self.assertEqual(len(reminder_acts), 1)
        # Running cron again does not duplicate reminder
        self.env['sale.order']._cron_check_automobile_quotation_expiry()
        self.assertEqual(
            len(order.activity_ids.filtered(lambda a: a.activity_type_id == call_type and a.user_id == sales_user)),
            1,
        )

        # 4. Past expiration -> cron auto-cancels quotation
        token = order.sudo().quotation_decision_token
        order.sudo().with_context(skip_manager_approval_lock=True, skip_validity_date_check=True).write({
            'validity_date': today - timedelta(days=1),
        })
        self.env['sale.order']._cron_check_automobile_quotation_expiry()
        order.invalidate_recordset()
        self.assertEqual(order.state, 'cancel')
        self.assertTrue(order.is_expired_cancelled)
        self.assertTrue(order.cancel_reason)

        # 5. Customer tries to approve expired quotation via portal -> blocked + salesperson notified & Call scheduled
        before_calls = len(order.activity_ids.filtered(lambda a: a.activity_type_id == call_type and a.user_id == sales_user))
        res_exp = self.url_open(f'/automobile/quotation/{order.id}/accept/{token}')
        self.assertEqual(res_exp.status_code, 200)
        self.assertIn('Quotation Expired', res_exp.text)
        self.assertIn(sales_user.name, res_exp.text)
        order.invalidate_recordset()
        self.assertEqual(order.state, 'cancel')
        self.assertNotEqual(order.customer_approval_state, 'accepted')
        after_calls = len(order.activity_ids.filtered(lambda a: a.activity_type_id == call_type and a.user_id == sales_user))
        self.assertEqual(after_calls, before_calls + 1)
        self.assertTrue(
            any('tried to approve expired' in (m.body or '') for m in order.message_ids),
            'Salesperson chatter notification should be posted on expired approval attempt',
        )

        # 6. Duplicating a Sales Order clears job_card_id/opportunity_id and available_job_card_ids filters by same customer & no active quotation
        ins_company = self.env['res.partner'].create({'name': 'Portal Exp Insurer', 'is_company': True})
        ins_partner = self.env['automobile.vehicle.insurance'].create({
            'insurance_company_id': ins_company.id,
        })
        cov_type = self.env.ref('automobile_sales.insurance_coverage_comprehensive')
        ins_line = self.env['automobile.vehicle.insurance.line'].create({
            'insurance_id': ins_partner.id,
            'vehicle_type_id': vtype_car.id,
            'coverage_type_id': cov_type.id,
            'min_years': '1',
            'rate_pct': 3.5,
        })
        jc_free = self.env['automobile.job.card'].create({
            'partner_id': self.customer.id,
            'parent_fleet_model_id': parent_m.id,
            'fleet_model_id': child_m.id,
            'vehicle_product_id': child_m.product_id.id,
            'insurance_line_id': ins_line.id,
        })
        jc_busy = self.env['automobile.job.card'].create({
            'partner_id': self.customer.id,
            'parent_fleet_model_id': parent_m.id,
            'fleet_model_id': child_m.id,
            'vehicle_product_id': child_m.product_id.id,
            'insurance_line_id': ins_line.id,
        })
        jc_other_cust = self.env['automobile.job.card'].create({
            'partner_id': other_partner.id,
            'parent_fleet_model_id': parent_m.id,
            'fleet_model_id': child_m.id,
            'vehicle_product_id': child_m.product_id.id,
            'insurance_line_id': ins_line.id,
        })
        so_busy = self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'job_card_id': jc_busy.id,
            'validity_date': today + timedelta(days=5),
        })
        so_dup = so_busy.copy()
        self.assertFalse(so_dup.job_card_id)
        self.assertFalse(so_dup.opportunity_id)
        self.assertIn(jc_free, so_dup.available_job_card_ids)
        self.assertNotIn(jc_busy, so_dup.available_job_card_ids)
        self.assertNotIn(jc_other_cust, so_dup.available_job_card_ids)
        # Linking jc_busy or jc_other_cust is blocked; linking jc_free succeeds
        with self.assertRaises(ValidationError):
            so_dup.write({'job_card_id': jc_busy.id})
        with self.assertRaises(ValidationError):
            so_dup.write({'job_card_id': jc_other_cust.id})
        so_dup.write({'job_card_id': jc_free.id})
        self.assertEqual(so_dup.job_card_id, jc_free)
