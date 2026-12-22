# -*- coding: utf-8 -*-

import base64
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
        cls.user_fleet = _make_user('td_fleet', 'group_automobile_fleet_mrp')

        cls.employee_driver = cls.env['hr.employee'].create({
            'name': 'Test Drive Driver',
            'user_id': cls.user_sales.id,
        })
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

    def _issue_order_insurance_policy(self, order, policy_number='POL-AUTO-001'):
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
        if not order.is_customer_invoice_paid:
            self._create_and_pay_customer_invoice(order)
        return policy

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
        """Fleet Officer can create vehicle models/brands/categories & Fleet records with per-variant pricing."""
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
            'vehicle_role': 'catalog_spec',
            'fuel_type': 'gasoline',
            'transmission': 'manual',
            'color': 'White',
            'car_value': 1200000.0,
        })
        zx = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'catalog_spec',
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
        with self.assertRaises(UserError):
            td.write({'notes': 'Blocked while scheduled'})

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

        with self.assertRaises(UserError):
            td.with_user(self.user_sales).write({'notes': 'Tamper'})
        with self.assertRaises(UserError):
            td.with_user(self.user_sales_mgr).write({'end_odometer': 1050.0})
        with self.assertRaises(UserError):
            td.with_user(self.user_sales_mgr).write({'location': 'Tamper Location'})

    def test_03_trade_in_job_card_locks_and_workflow_gates(self):
        """Won Lead becomes read-only & auto-creates Job Card; Job Card handles Trade-In, Customisation & Discount -> Quotation -> MO & PDI/RTO."""
        zx_spec = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'catalog_spec',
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

        # Marking Lead as Won locks fields but does NOT auto-create Job Card; stage & test drives remain allowed
        initial_stage = lead.stage_id
        won_stage = self.env['crm.stage'].search([('is_won', '=', True)], limit=1)
        lead.with_user(self.user_sales).action_set_won()
        self.assertEqual(lead.won_status, 'won')
        self.assertTrue(lead.is_won_locked)
        self.assertFalse(lead.job_card_id)

        # Won Lead fields are read-only, while test drives and stage changes remain allowed
        with self.assertRaises(UserError):
            lead.with_user(self.user_sales).write({'customer_budget': 1700000.0})
        with self.assertRaises(UserError):
            lead.with_user(self.user_sales_mgr).write({'name': 'Tampered Won Inquiry'})
        td_action = lead.with_user(self.user_sales).action_schedule_test_drive()
        self.assertEqual(td_action['res_model'], 'automobile.test.drive')
        self.assertEqual(td_action['context']['default_lead_id'], lead.id)

        # Stage can be changed out of Won and back to Won via stage_id write (persists in Won stage)
        lead.with_user(self.user_sales).write({'stage_id': initial_stage.id})
        self.assertEqual(lead.stage_id, initial_stage)
        self.assertEqual(lead.won_status, 'pending')
        self.assertFalse(lead.is_won_locked)
        lead.with_user(self.user_sales).write({'stage_id': won_stage.id})
        self.assertEqual(lead.stage_id, won_stage)
        self.assertEqual(lead.won_status, 'won')
        self.assertTrue(lead.is_won_locked)
        self.assertFalse(lead.job_card_id)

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
            'partnership_rate': 10.0,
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

        # Reopen Negotiation: cannot create a new quotation; updates sync into the existing quotation
        job_card.with_user(self.user_sales_mgr).action_reopen_negotiation()
        self.assertEqual(job_card.state, 'negotiation')
        self.assertEqual(job_card.active_sale_order_id, order)
        with self.assertRaises(UserError):
            job_card.with_user(self.user_sales).action_create_quotation()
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
        pdi.sudo().write({'inspector_id': self.user_quality_insp.id})
        pdi.with_user(self.user_quality_insp).write({
            'quality_user_id': self.user_quality.id,
            'inspection_deadline': fields.Datetime.now(),
        })
        pdi.with_user(self.user_quality_insp).action_assign_quality_employee()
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
        self.assertIn('repair', dict(pdi._fields['failure_disposition'].selection))
        self.assertIn('repair', dict(self.env['automobile.pdi.fail.wizard']._fields['disposition'].selection))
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
        rto.with_user(self.user_rto).write({
            'rto_office': 'Ernakulam RTO',
            'application_no': 'APP-ZZ-9999',
            'rto_application_pdf': base64.b64encode(b'%PDF-1.4\n% RTO Application').decode(),
            'rto_application_filename': 'rto_app_zz.pdf',
        })
        rto.with_user(self.user_rto).action_submit_rto()
        self.assertEqual(rto.state, 'submitted')
        self.assertFalse(rto.rc_book_id)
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
        self.assertTrue(rto.rc_book_id)
        self.assertTrue(rto.plate_allotted_email_sent)
        self.assertFalse(order.delivery_ready_email_sent)
        self.assertEqual(order.fleet_vehicle_id.license_plate, 'KL-07-ZZ-9999')
        rto.rc_book_id.with_user(self.user_rto).write({
            'rc_number': 'RC-KL07-9999',
            'rc_digital_copy': base64.b64encode(b'%PDF-1.4 rc-zz-9999').decode(),
            'rc_digital_filename': 'rc_zz_9999.pdf',
        })
        rto.rc_book_id.with_user(self.user_rto).action_rc_digital_issued()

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

    def test_04_model_attribute_variant_builder(self):
        """Fleet Officer configures attributes directly on fleet.vehicle.model and auto-generates product variants."""
        attr_trim = self.env.ref('automobile_sales.attr_vehicle_trim')
        attr_trans = self.env.ref('automobile_sales.attr_vehicle_transmission')
        val_ex = self.env['product.attribute.value'].with_user(self.user_fleet).create({
            'name': 'EX',
            'attribute_id': attr_trim.id,
        })
        val_sx = self.env['product.attribute.value'].with_user(self.user_fleet).create({
            'name': 'SX',
            'attribute_id': attr_trim.id,
        })
        val_man = self.env['product.attribute.value'].with_user(self.user_fleet).create({
            'name': 'Manual',
            'attribute_id': attr_trans.id,
        })
        val_aut = self.env['product.attribute.value'].with_user(self.user_fleet).create({
            'name': 'Automatic',
            'attribute_id': attr_trans.id,
        })
        brand_k = self.env['fleet.vehicle.model.brand'].with_user(self.user_fleet).create({'name': 'Kia'})
        seltos = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'Seltos',
            'brand_id': brand_k.id,
            'vehicle_type': 'car',
            'default_fuel_type': 'gasoline',
            'base_list_price': 1100000.0,
            'attribute_line_ids': [
                Command.create({'attribute_id': attr_trim.id, 'value_ids': [Command.set([val_ex.id, val_sx.id])]}),
                Command.create({'attribute_id': attr_trans.id, 'value_ids': [Command.set([val_man.id, val_aut.id])]}),
            ],
        })
        self.assertEqual(len(seltos.product_variant_ids), 4)
        self.assertEqual(seltos.product_tmpl_id.list_price, 1100000.0)

        first_variant = seltos.product_variant_ids[:1]
        first_variant.with_user(self.user_fleet).write({'fleet_catalog_price': 1350000.0})
        self.assertEqual(first_variant.lst_price, 1350000.0)

        unit = self.env['fleet.vehicle'].with_user(self.user_fleet).create({
            'model_id': seltos.id,
            'vehicle_role': 'showroom_stock',
            'product_id': first_variant.id,
            'vin_sn': 'VIN-SELTOS-001',
        })
        self.assertEqual(unit.product_id, first_variant)

    def test_05_pdi_line_audit_override_wizard_and_delivery_ownership(self):
        """PDI records checked_by & checked_date, requires override reason popup on failed checks, emails customer, and gates delivery to Admin/Sales Manager/SO Owner."""
        zx_spec = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'catalog_spec',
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
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.company.id)], limit=1)
        self.env['stock.quant'].sudo().with_context(inventory_mode=True).create({
            'product_id': zx_spec.product_id.id,
            'location_id': warehouse.lot_stock_id.id,
            'inventory_quantity': 1.0,
        }).action_apply_inventory()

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
        self.assertFalse(order.picking_ids)
        self.assertTrue(order.is_delivery_vehicle_in_stock)
        self.assertTrue(order.pdi_id)
        self.assertFalse(order.insurance_policy_id)
        self.assertFalse(order.rto_id)

        pdi = order.pdi_id
        pdi.sudo().write({'inspector_id': self.user_quality_insp.id})
        pdi.with_user(self.user_quality_insp).write({
            'quality_user_id': self.user_quality.id,
            'inspection_deadline': fields.Datetime.now(),
        })
        pdi.with_user(self.user_quality_insp).action_assign_quality_employee()
        pdi.with_user(self.user_quality).action_start_inspection()
        sample_photo = base64.b64encode(b'pdi-evidence')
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

        # Invoice creation blocked before PDI passes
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
        self.assertFalse(order.rto_id)

        # Create & Pay Invoice -> Insurance Policy -> Issue Policy -> creates RTO
        self._issue_order_insurance_policy(order, policy_number='POL-AA-1234')
        self.assertTrue(order.rto_id)

        # Complete RTO registration; delivery created only after Road Tax & Completed stage
        order.rto_id.with_user(self.user_rto).write({
            'rto_office': 'Ernakulam RTO',
            'application_no': 'APP-AA-1234',
            'rto_application_pdf': base64.b64encode(b'%PDF-1.4 rto-aa-app').decode(),
            'rto_application_filename': 'rto_aa_app.pdf',
        })
        order.rto_id.with_user(self.user_rto).action_submit_rto()
        self._advance_rto_payment_to_registration(order.rto_id, amount=12000.0)
        order.rto_id.with_user(self.user_rto).write({'perm_reg_no': 'KL-07-AA-1234'})
        order.rto_id.with_user(self.user_rto).action_mark_registered()
        self.assertEqual(order.rto_id.state, 'registered')
        self.assertTrue(order.rto_id.rc_book_id)
        order.rto_id.rc_book_id.with_user(self.user_rto).write({
            'rc_number': 'RC-KL07-1234',
            'rc_digital_copy': base64.b64encode(b'%PDF-1.4 rc-aa-1234').decode(),
            'rc_digital_filename': 'rc_aa_1234.pdf',
        })
        order.rto_id.rc_book_id.with_user(self.user_rto).action_rc_digital_issued()
        self.assertEqual(order.rto_id.rc_state, 'digital_issued')
        self.assertFalse(order.picking_ids)

        # Affix HSRP plate via linked License Plate record & PO -> Completed -> Delivery created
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
        """Enforce mandatory per-line photo, Repair repeat loop, Vendor Return without/with replacement PO & fresh PDI."""
        zx_spec = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'catalog_spec',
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
        pdi1.sudo().write({'inspector_id': self.user_quality_insp.id})
        pdi1.with_user(self.user_quality_insp).write({
            'quality_user_id': self.user_quality.id,
            'inspection_deadline': fields.Datetime.now(),
        })
        pdi1.with_user(self.user_quality_insp).action_assign_quality_employee()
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

        # 4.4 + 4.5: Fail with Repair -> creates Repair Order -> completion creates Attempt #2 PDI
        fail_act = pdi1.with_user(self.user_quality_insp).action_fail_pdi()
        self.assertEqual(fail_act.get('res_model'), 'automobile.pdi.fail.wizard')
        FailWiz = self.env['automobile.pdi.fail.wizard']
        self.assertIn('repair', dict(FailWiz._fields['disposition'].selection))
        fail_wiz1 = FailWiz.with_user(self.user_quality_insp).create({
            'pdi_id': pdi1.id,
            'disposition': 'repair',
            'failure_reason': 'Scratch on front bumper',
            'repair_user_id': self.user_quality.id,
        })
        fail_wiz1.action_confirm_fail()
        self.assertEqual(pdi1.state, 'failed')
        self.assertEqual(pdi1.failure_disposition, 'repair')
        self.assertTrue(pdi1.repair_order_id)

        pdi1.repair_order_id.sudo().action_repair_done()
        pdi2 = order.pdi_id
        self.assertNotEqual(pdi2, pdi1)
        self.assertEqual(pdi2.previous_pdi_id, pdi1)
        self.assertEqual(pdi2.attempt_number, 2)
        self.assertEqual(pdi1.state, 'failed')

        # 4.6: Fail Attempt #2 with Vendor Return (0 other stock -> creates Replacement PO, not treated as available)
        pdi2.sudo().write({'inspector_id': self.user_quality_insp.id})
        pdi2.with_user(self.user_quality_insp).write({
            'quality_user_id': self.user_quality.id,
            'inspection_deadline': fields.Datetime.now(),
        })
        pdi2.with_user(self.user_quality_insp).action_assign_quality_employee()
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

        pdi3.sudo().write({'inspector_id': self.user_quality_insp.id})
        pdi3.with_user(self.user_quality_insp).write({
            'quality_user_id': self.user_quality.id,
            'inspection_deadline': fields.Datetime.now(),
        })
        pdi3.with_user(self.user_quality_insp).action_assign_quality_employee()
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
            'trade_employee_id': self.user_trade_emp.id,
            'inspector_id': self.user_trade_insp.id,
            'expected_value': 4500000.0,
        })
        ti.with_user(self.user_trade_insp).action_send_for_inspection()
        ti.with_user(self.user_trade_emp).write({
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

        # 3. fleet.vehicle.model smart button opens Kanban filtered to Registered, Reserved, Demo
        state_reg = self.env.ref('fleet.fleet_vehicle_state_registered')
        state_res = self.env.ref('automobile_sales.fleet_vehicle_state_reserved')
        state_demo = self.env.ref('automobile_sales.fleet_vehicle_state_demo')
        state_sold = self.env.ref('automobile_sales.fleet_vehicle_state_delivered')

        child_car_2 = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'EX Base',
            'parent_model': parent_car.id,
            'default_fuel_type': 'diesel',
            'color': 'Silver',
        })
        v_reg = self.env['fleet.vehicle'].create({'model_id': child_car.id, 'state_id': state_reg.id, 'vehicle_role': 'customer_sold'})
        v_res = self.env['fleet.vehicle'].create({'model_id': child_car_2.id, 'state_id': state_res.id, 'vehicle_role': 'showroom_stock'})
        v_demo = self.env['fleet.vehicle'].create({'model_id': child_car.id, 'state_id': state_demo.id, 'vehicle_role': 'demo_test_drive'})
        v_sold = self.env['fleet.vehicle'].create({'model_id': child_car.id, 'state_id': state_sold.id, 'vehicle_role': 'customer_sold'})

        self.assertEqual(parent_car.vehicle_count, 3)
        self.assertEqual(child_car.vehicle_count, 2)
        self.assertEqual(child_car_2.vehicle_count, 1)

        parent_act = parent_car.action_model_vehicle()
        self.assertEqual(parent_act['view_mode'], 'kanban,list,form')
        parent_vehicles = self.env['fleet.vehicle'].search(parent_act['domain'])
        self.assertEqual(set(parent_vehicles.ids), {v_reg.id, v_res.id, v_demo.id})
        self.assertNotIn(v_sold, parent_vehicles)

        child_act = child_car.action_model_vehicle()
        self.assertEqual(child_act['view_mode'], 'kanban,list,form')
        child_vehicles = self.env['fleet.vehicle'].search(child_act['domain'])
        self.assertEqual(set(child_vehicles.ids), {v_reg.id, v_demo.id})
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

        # 2. Vehicle Insurance Partner & Plans (1-yr vs 2-yr min + bike plan)
        partner_icici = self.env['res.partner'].create({'name': 'ICICI Lombard'})
        partner_hdfc = self.env['res.partner'].create({'name': 'HDFC Ergo'})
        agent = self.env['res.partner'].create({'name': 'Policy Agent'})

        ins_icici = self.env['automobile.vehicle.insurance'].with_user(self.user_sales_mgr).create({
            'insurance_company_id': partner_icici.id,
            'agent_id': agent.id,
            'branch_location': 'Kochi MG Road',
            'partnership_rate': 12.0,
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
            'partnership_rate': 8.0,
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
            'partnership_rate': 10.0,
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
            'partnership_rate': 5.0,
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
        self.assertFalse(order.insurance_policy_id)
        self.assertTrue(order.pdi_id)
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
        self.assertEqual(policy_1.commission_amount, 2000.0)
        self.assertEqual(policy_1.payable_amount, 18000.0)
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
        self.assertEqual(policy_3.commission_amount, 4000.0)
        self.assertEqual(policy_3.payable_amount, 76000.0)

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
            self.assertEqual(policy_3.vendor_bill_id.amount_untaxed, 76000.0)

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

        # RTO is still NOT created and cannot be created before full customer payment
        self.assertFalse(order.rto_id)
        with self.assertRaises(UserError):
            self.env['automobile.rto.registration'].sudo().create({'sale_order_id': order.id})

        # Now invoice creation succeeds with the updated insurance line & full payment creates RTO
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
        """Receiving HSRP plates creates & confirms a Repair Order; completing the repair auto-runs action_affix_plate(), and removed settings are gone."""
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
        self.env['fleet.vehicle'].with_user(self.user_fleet).create({
            'model_id': child_car.id,
            'vehicle_role': 'showroom_stock',
            'vin_sn': 'VIN-LP-1212',
        })
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.company.id)], limit=1)
        self.env['stock.quant'].sudo().with_context(inventory_mode=True).create({
            'product_id': child_car.product_id.id,
            'location_id': warehouse.lot_stock_id.id,
            'inventory_quantity': 1.0,
        }).action_apply_inventory()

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
        self.assertFalse(order.picking_ids)
        self.assertFalse(order.insurance_policy_id)

        # Pass PDI -> Create & Pay Invoice -> Issue Insurance -> creates RTO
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
        rto.with_user(self.user_rto).write({
            'rto_office': 'Ernakulam',
            'application_no': 'APP-LP-12',
            'rto_application_pdf': base64.b64encode(b'%PDF-1.4 rto-app-12').decode(),
            'rto_application_filename': 'app_lp_12.pdf',
            'perm_reg_no': 'KL-07-LP-1212',
        })
        rto.with_user(self.user_rto).action_submit_rto()
        self._advance_rto_payment_to_registration(rto, amount=25000.0)
        rto.with_user(self.user_rto).action_mark_registered()
        rc = rto.rc_book_id
        rc.with_user(self.user_rto).write({
            'rc_digital_copy': base64.b64encode(b'%PDF-1.4\n%RC Book').decode(),
            'rc_digital_filename': 'RC-1212.pdf',
        })
        rc.with_user(self.user_rto).action_rc_digital_issued()

        plate = rto.license_plate_id
        self.assertTrue(plate)
        plate.with_user(self.user_rto).write({'hsrp_vendor_id': hsrp_vendor.id, 'hsrp_unit_cost': 1100.0})
        plate.with_user(self.user_rto).action_order_plate()
        self.assertEqual(plate.state, 'ordered')
        self.assertFalse(plate.repair_order_id)

        # 3. Receive plate -> auto-creates & confirms Repair Order
        plate.with_user(self.user_rto).action_receive_plate()
        self.assertEqual(plate.state, 'received')
        repair = plate.repair_order_id
        self.assertTrue(repair)
        self.assertEqual(repair.state, 'confirmed')
        self.assertEqual(repair.automobile_license_plate_id, plate)
        repair_act = plate.with_user(self.user_rto).action_view_repair_order()
        self.assertEqual(repair_act['res_model'], 'repair.order')
        self.assertEqual(repair_act['res_id'], repair.id)

        # 4. Completing Repair Order automatically triggers action_affix_plate()
        repair.sudo().action_repair_end()
        self.assertEqual(repair.state, 'done')
        self.assertEqual(plate.state, 'affixed')
        self.assertEqual(rto.plate_state, 'affixed')
        self.assertTrue(plate.plate_affixed_date)

        # 5. Complete RTO -> creates Delivery Order & validates cleanly
        rto.with_user(self.user_rto).action_complete_rto()
        self.assertEqual(rto.state, 'completed')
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
            'vehicle_role': 'catalog_spec',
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

        # RTO MUST NOT be created before PDI passes and Insurance is issued (neither automatically nor manually)
        self.assertFalse(order.rto_id)
        self.assertFalse(order.picking_ids)
        with self.assertRaises(UserError):
            self.env['automobile.rto.registration'].sudo().create({'sale_order_id': order.id})

        # Pass PDI -> still no RTO until Customer Invoice Paid + Insurance Policy Issued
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
        self.assertFalse(order.rto_id)
        with self.assertRaises(UserError):
            self.env['automobile.rto.registration'].sudo().create({'sale_order_id': order.id})

        # Create & Pay Invoice -> Issue Insurance -> RTO created automatically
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
            rto.with_user(self.user_rto).action_open_rc_book()

        rto.with_user(self.user_rto).write({
            'rto_office': 'Ernakulam RTO',
            'application_no': 'APP-FANCY-0007',
            'rto_application_pdf': base64.b64encode(b'%PDF-1.4 rto-application-0007').decode(),
            'rto_application_filename': 'rto_app_0007.pdf',
            'rto_fee_paid': 15500.0,
        })
        fancy_rec.with_user(self.user_rto).write({
            'fancy_booking_ref': 'PARI-FANCY-0007',
            'fancy_fee_paid_by': 'dealership',
        })

        # Submit RTO & complete Road Tax Payment -> Registration stage; Fancy auction still gates Mark Registered
        rto.with_user(self.user_rto).action_submit_rto()
        self.assertEqual(rto.state, 'submitted')
        self.assertFalse(rto.rc_book_id)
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

        # Already-invoiced RTO & Fancy Number SO lines keep their invoiced price_unit
        rto_so_line = order.order_line.filtered(lambda l: l.automobile_line_type == 'rto_charge')[:1]
        fancy_so_line = order.order_line.filtered(lambda l: l.automobile_line_type == 'fancy_number')[:1]
        self.assertTrue(rto_so_line)
        self.assertEqual(rto_so_line.price_unit, 12000.0)
        self.assertTrue(fancy_so_line)
        self.assertEqual(fancy_so_line.price_unit, 25000.0)

        # Dealership-paid fancy number fee adds a new SO line that must also be invoiced & paid before registering RTO
        with self.assertRaises(UserError):
            rto.with_user(self.user_rto).action_mark_registered()
        self._create_and_pay_customer_invoice(order)
        order.invalidate_recordset(['is_customer_invoice_paid'])
        self.assertTrue(order.is_customer_invoice_paid)

        # 4. Mark Registered -> locks perm_reg_no, creates License Plate + RC Book + sends email
        rto.with_user(self.user_rto).action_mark_registered()
        self.assertEqual(rto.state, 'registered')
        self.assertTrue(rto.license_plate_id)
        self.assertTrue(rto.rc_book_id)
        self.assertTrue(rto.plate_allotted_email_sent)
        with self.assertRaises(AccessError):
            rto.with_user(self.user_rto).write({'perm_reg_no': 'KL-07-XX-1111'})

        # 5. RC Book PDF validations & Digital RC Issued by RTO group
        rc_act = rto.with_user(self.user_rto).action_open_rc_book()
        self.assertEqual(rc_act['res_model'], 'automobile.rc.book')
        self.assertEqual(rc_act['res_id'], rto.rc_book_id.id)
        rc_rec = rto.rc_book_id
        with self.assertRaises(ValidationError):
            self.env['automobile.rc.book'].sudo().create({'rto_id': rto.id})
        with self.assertRaises(UserError):
            rc_rec.sudo().copy()
        with self.assertRaises(AccessError):
            rc_rec.with_user(self.user_sales).action_rc_digital_issued()
        with self.assertRaises(ValidationError):
            rc_rec.with_user(self.user_rto).write({'rc_number': '12'})
        with self.assertRaises(UserError):
            rc_rec.with_user(self.user_rto).action_rc_digital_issued()
        with self.assertRaises(ValidationError):
            rc_rec.with_user(self.user_rto).write({
                'rc_digital_copy': base64.b64encode(b'not-a-pdf-image').decode(),
                'rc_digital_filename': 'rc_photo.jpg',
            })

        valid_pdf = base64.b64encode(b'%PDF-1.4\n% Government RC Book PDF').decode()
        rc_rec.with_user(self.user_rto).write({
            'rc_digital_copy': valid_pdf,
            'rc_digital_filename': 'RC-KL07-0007.pdf',
        })
        rc_rec.with_user(self.user_rto).action_rc_digital_issued()
        self.assertEqual(rc_rec.state, 'digital_issued')
        self.assertEqual(rto.rc_state, 'digital_issued')
        self.assertEqual(rc_rec.rc_number, 'KL-07-CD-0007')
        self.assertTrue(rc_rec.rc_valid_upto and rc_rec.rc_valid_upto > rc_rec.rc_issue_date)
        with self.assertRaises(AccessError):
            rc_rec.with_user(self.user_rto).write({'notes': 'TAMPER'})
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

        # 6. Delivery stays deferred until HSRP plate is affixed & RTO Completed; PO creation, price sync & auto-receive work cleanly
        self.assertFalse(order.picking_ids)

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
        self.assertTrue(plate_rec.repair_order_id)
        self.assertEqual(plate_rec.repair_order_id.state, 'confirmed')
        self.assertEqual(plate_rec.repair_order_id.automobile_license_plate_id, plate_rec)
        repair_act = plate_rec.with_user(self.user_rto).action_view_repair_order()
        self.assertEqual(repair_act['res_model'], 'repair.order')
        self.assertEqual(repair_act['res_id'], plate_rec.repair_order_id.id)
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
        # Completing the Plate Fitment Repair Order automatically runs action_affix_plate()
        plate_rec.repair_order_id.sudo().action_repair_end()
        self.assertEqual(plate_rec.repair_order_id.state, 'done')
        self.assertEqual(plate_rec.state, 'affixed')
        self.assertEqual(rto.plate_state, 'affixed')
        self.assertFalse(order.picking_ids)

        with self.assertRaises(AccessError):
            plate_rec.with_user(self.user_rto).write({'notes': 'Tamper'})

        # HSRP Affixed + Digital RC -> RTO Completed -> creates Delivery Order & Delivery Ready Email
        rto.with_user(self.user_rto).action_complete_rto()
        self.assertEqual(rto.state, 'completed')
        self.assertTrue(order.delivery_ready_email_sent)

        picking = order.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing')[:1]
        self.assertTrue(picking)
        picking.move_ids.write({'quantity': 1.0})
        # Delivery Order validates cleanly (PDI Passed + RC Issued + RTO Completed + HSRP Affixed)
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

        # 1. On confirm: ONLY PDI checklist is created (no Delivery, no Insurance, no RTO)
        self.assertTrue(order.pdi_id)
        self.assertFalse(order.picking_ids)
        self.assertFalse(order.insurance_policy_id)
        self.assertFalse(order.rto_id)

        # 2. Invoice creation blocked before PDI passes (both direct and via Create Invoice wizard)
        with self.assertRaises(UserError):
            order.sudo()._create_invoices()
        adv_wiz = self.env['sale.advance.payment.inv'].with_context(
            active_model='sale.order',
            active_ids=[order.id],
        ).sudo().create({'advance_payment_method': 'delivered'})
        with self.assertRaises(UserError):
            adv_wiz.create_invoices()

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
        self.assertIn('repair', dict(pdi._fields['failure_disposition'].selection))
        self.assertIn('repair', dict(self.env['automobile.pdi.fail.wizard']._fields['disposition'].selection))
        policy = order.insurance_policy_id
        self.assertTrue(policy)
        self.assertEqual(policy.state, 'requested')
        self.assertFalse(order.rto_id)

        # 3. Invoice creation remains blocked while Insurance is not yet Issued
        with self.assertRaises(UserError):
            order.sudo()._create_invoices()

        # 4. Issuing Insurance Policy unlocks invoice creation (RTO still waits for full payment)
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
        self.assertFalse(order.rto_id)
        with self.assertRaises(UserError):
            self.env['automobile.rto.registration'].sudo().create({'sale_order_id': order.id})

        # 5. Partial payment does not create RTO; full customer payment creates RTO assigned to SO rto_user_id
        invoices = order.sudo()._create_invoices()
        invoices.sudo().action_post()
        partial_reg = self.env['account.payment.register'].with_context(
            active_model='account.move',
            active_ids=invoices.ids,
        ).sudo().create({'amount': 1000.0})
        partial_reg.action_create_payments()
        order.invalidate_recordset(['is_customer_invoice_paid'])
        self.assertFalse(order.is_customer_invoice_paid)
        self.assertFalse(order.rto_id)

        final_reg = self.env['account.payment.register'].with_context(
            active_model='account.move',
            active_ids=invoices.ids,
        ).sudo().create({})
        final_reg.action_create_payments()
        order.invalidate_recordset(['is_customer_invoice_paid'])
        self.assertIn(invoices.payment_state, ('in_payment', 'paid'))
        self.assertTrue(order.is_customer_invoice_paid)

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

        # 5. Non-assigned RTO member cannot edit/submit; assigned RTO submits -> Payment Request -> Sales Mgr Approves & Pays -> Receipt -> Registration
        with self.assertRaises(AccessError):
            rto.with_user(user_rto_other).write({'application_no': 'UNAUTH'})
        with self.assertRaises(AccessError):
            rto.with_user(user_rto_other).action_submit_rto()

        rto.with_user(self.user_rto).action_submit_rto()
        self.assertEqual(rto.state, 'submitted')
        self.assertFalse(rto.rc_book_id)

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

        # 6. Mark Registered -> creates HSRP Plate & RC Book -> Affix Plate + Issue Digital RC -> Submit RTO Details & Complete
        rto.with_user(self.user_rto).write({'perm_reg_no': 'KL-07-GT-1313'})
        rto.with_user(self.user_rto).action_mark_registered()
        self.assertEqual(rto.state, 'registered')
        self.assertTrue(rto.license_plate_id)
        self.assertTrue(rto.rc_book_id)

        plate = rto.license_plate_id
        hsrp_vendor = self.env['res.partner'].create({'name': 'HSRP Vendor 13'})
        plate.with_user(self.user_rto).write({'hsrp_vendor_id': hsrp_vendor.id, 'hsrp_unit_cost': 1000.0})
        plate.with_user(self.user_rto).action_order_plate()
        plate.with_user(self.user_rto).action_receive_plate()
        plate.with_user(self.user_rto).action_affix_plate()
        self.assertEqual(plate.state, 'affixed')

        rto.rc_book_id.with_user(self.user_rto).write({
            'rc_digital_copy': base64.b64encode(b'%PDF-1.4\n% Digital RC 1313').decode(),
            'rc_digital_filename': 'rc_1313.pdf',
        })
        rto.rc_book_id.with_user(self.user_rto).action_rc_digital_issued()
        self.assertFalse(order.picking_ids)

        # 7. Completing RTO requires RTO details (Office, Application No.) and valid RTO Application PDF
        with self.assertRaises(UserError):
            rto.with_user(self.user_rto).action_complete_rto()
        rto.with_user(self.user_rto).write({'rto_office': 'Ernakulam', 'application_no': 'APP-1313'})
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

        # 8. Delivery Order created + Delivery Ready email sent (with Insurance PDF) + Call Activity scheduled on Delivery
        picking = order.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing')[:1]
        self.assertTrue(picking)
        self.assertEqual(picking.automobile_pdi_id, pdi)
        self.assertEqual(picking.automobile_rto_id, rto)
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

        picking.move_ids.write({'quantity': 1.0})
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

        # 1. Auto-created product for child model is always stored by unique serial number
        prod = child_model.product_id
        self.assertTrue(prod)
        self.assertTrue(prod.is_vehicle)
        self.assertTrue(prod.is_storable)
        self.assertEqual(prod.tracking, 'serial')
        self.assertEqual(prod.store_by, 'serial')

        # Attempting to change store_by / tracking / is_storable on product or template always keeps serial
        prod.write({'store_by': 'quantity'})
        self.assertEqual(prod.store_by, 'serial')
        self.assertEqual(prod.tracking, 'serial')
        self.assertTrue(prod.is_storable)

        prod.write({'tracking': 'lot'})
        self.assertEqual(prod.store_by, 'serial')
        self.assertEqual(prod.tracking, 'serial')

        prod.product_tmpl_id.write({'store_by': 'untracked'})
        self.assertEqual(prod.store_by, 'serial')
        self.assertEqual(prod.tracking, 'serial')
        self.assertTrue(prod.is_storable)

        # 2. Direct creation, conversion, re-linking, or duplication of vehicle products is blocked
        child_model_unlinked = self.env['fleet.vehicle.model'].with_context(skip_model_variant_sync=True).create({
            'name': 'GR Sport',
            'parent_model': parent_model.id,
            'default_fuel_type': 'diesel',
            'color': 'Black',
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
            'partnership_rate': 5.0,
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

        # Manager approves + Customer accepts -> invoice succeeds
        order.with_user(self.user_sales).action_request_manager_approval()
        order.with_user(self.user_sales_mgr).action_manager_approve()
        order.action_customer_accept_quotation()
        self.assertFalse(order.needs_order_change_approval)

        invoices = self._create_and_pay_customer_invoice(order)
        self.assertIn(invoices.payment_state, ('in_payment', 'paid'))
        self.assertTrue(order.is_customer_invoice_paid)
        self.assertTrue(order.rto_id)

    def test_16_job_card_contact_compute_insurance_company_flag_and_manual_policy(self):
        """Verify Job Card email/phone compute overwrite, is_insurance_company/agent filtering, manual insurance policy vehicle filtering, and action help/views."""
        # 1. Job Card email & phone compute always overwrites when customer changes
        cust_a = self.env['res.partner'].create({
            'name': 'Cust Alpha',
            'email': 'alpha@example.com',
            'phone': '+91-9000011111',
        })
        cust_b = self.env['res.partner'].create({
            'name': 'Cust Beta',
            'email': 'beta@example.com',
            'phone': '+91-9000022222',
        })
        jc = self.env['automobile.job.card'].with_user(self.user_sales).create({
            'partner_id': cust_a.id,
        })
        self.assertEqual(jc.email_from, 'alpha@example.com')
        self.assertEqual(jc.phone, '+91-9000011111')
        jc.with_user(self.user_sales).write({'partner_id': cust_b.id})
        self.assertEqual(jc.email_from, 'beta@example.com')
        self.assertEqual(jc.phone, '+91-9000022222')

        # 2. Insurance Company boolean on res.partner + Agent filtering
        ins_co = self.env['res.partner'].create({
            'name': 'Star Motor Insurance',
            'is_company': True,
            'is_insurance_company': True,
            'email': 'star@ins.example.com',
        })
        agent_star = self.env['res.partner'].create({
            'name': 'Star Agent',
            'parent_id': ins_co.id,
            'email': 'agent@star.example.com',
        })
        other_co = self.env['res.partner'].create({
            'name': 'Other Non-Insurer Partner',
            'is_company': True,
            'is_insurance_company': False,
        })
        vtype_car = self.env.ref('automobile_sales.vehicle_type_car')
        ins_partner = self.env['automobile.vehicle.insurance'].sudo().create({
            'insurance_company_id': ins_co.id,
            'agent_id': agent_star.id,
            'line_ids': [Command.create({
                'vehicle_type_id': vtype_car.id,
                'insurance_type': 'comprehensive',
                'min_years': '1',
                'rate_pct': 3.0,
            })],
        })
        self.assertIn(ins_co, self.env['res.partner'].search([('is_insurance_company', '=', True)]))
        self.assertNotIn(other_co, self.env['res.partner'].search([('is_insurance_company', '=', True)]))

        # 3. Manual Insurance Policy: sale_order_id optional, partner_id & fleet_vehicle_id required, customer vehicle filter
        Policy = self.env['automobile.insurance.policy'].sudo()
        self.assertFalse(Policy._fields['sale_order_id'].required)
        self.assertTrue(Policy._fields['partner_id'].required)
        self.assertTrue(Policy._fields['fleet_vehicle_id'].required)

        sold_a = self.env['fleet.vehicle'].sudo().create({
            'model_id': self.model_city.id,
            'vehicle_role': 'customer_sold',
            'customer_id': cust_a.id,
            'vin_sn': 'VIN-SOLD-A-16',
        })
        sold_b = self.env['fleet.vehicle'].sudo().create({
            'model_id': self.model_city.id,
            'vehicle_role': 'customer_sold',
            'customer_id': cust_b.id,
            'vin_sn': 'VIN-SOLD-B-16',
        })
        manual_policy = Policy.create({
            'partner_id': cust_a.id,
            'fleet_vehicle_id': sold_a.id,
            'insurance_line_id': ins_partner.line_ids[:1].id,
            'duration_years': '1',
            'ex_showroom_price': 1000000.0,
            'customer_amount': 30000.0,
        })
        self.assertFalse(manual_policy.sale_order_id)
        self.assertEqual(manual_policy.insurance_company_id, ins_co)
        self.assertEqual(manual_policy.agent_id, agent_star)
        self.assertIn(sold_a, manual_policy.available_fleet_vehicle_ids)
        self.assertNotIn(sold_b, manual_policy.available_fleet_vehicle_ids)

        # 4. Actions have non-empty help messages and extra view modes
        for xmlid in (
            'automobile_sales.action_automobile_job_card',
            'automobile_sales.action_automobile_test_drives',
            'automobile_sales.action_automobile_trade_in',
            'automobile_sales.action_automobile_pdi',
            'automobile_sales.action_automobile_insurance_policies',
            'automobile_sales.action_automobile_rto',
            'automobile_sales.action_automobile_fancy_number',
            'automobile_sales.action_automobile_license_plate',
            'automobile_sales.action_automobile_rc_book',
            'automobile_sales.action_automobile_vehicle_insurance',
        ):
            act = self.env.ref(xmlid)
            self.assertTrue(act.help, f'Action {xmlid} should have an empty-state help message')
            self.assertIn('kanban', act.view_mode, f'Action {xmlid} should include kanban view')

    def test_17_kanban_stages_branch_address_insurance_card_and_policy_filters(self):
        """Verify expanded Kanban state stages with folded Cancelled, disabled drag-drop, Branch Address contact type, Insurance Kanban fields, and delivered VIN filtering."""
        # 1. Test Drive & Job Card Kanban stages expand all states and fold Cancelled
        td_groups = self.env['automobile.test.drive'].with_context(read_group_expand=True).formatted_read_group(
            [], ['state'], ['__count']
        )
        self.assertEqual(
            [g['state'] for g in td_groups],
            ['draft', 'scheduled', 'done', 'not_interested', 'cancelled'],
        )
        self.assertTrue(next(g for g in td_groups if g['state'] == 'cancelled').get('__fold'))
        self.assertFalse(next(g for g in td_groups if g['state'] == 'draft').get('__fold'))

        jc_groups = self.env['automobile.job.card'].with_context(read_group_expand=True).formatted_read_group(
            [], ['state'], ['__count']
        )
        self.assertEqual(
            [g['state'] for g in jc_groups],
            ['draft', 'negotiation', 'quoted', 'done', 'cancelled'],
        )
        self.assertTrue(next(g for g in jc_groups if g['state'] == 'cancelled').get('__fold'))
        self.assertFalse(next(g for g in jc_groups if g['state'] == 'draft').get('__fold'))

        td_kanban_arch = self.env['automobile.test.drive'].get_view(
            view_id=self.env.ref('automobile_sales.view_automobile_test_drive_kanban').id,
            view_type='kanban',
        )['arch']
        jc_kanban_arch = self.env['automobile.job.card'].get_view(
            view_id=self.env.ref('automobile_sales.view_automobile_job_card_kanban').id,
            view_type='kanban',
        )['arch']
        self.assertIn('records_draggable="0"', td_kanban_arch)
        self.assertIn('records_draggable="0"', jc_kanban_arch)

        # 2. res.partner Branch Address type & Insurance Kanban card fields
        ins_co = self.env['res.partner'].create({
            'name': 'Branch Insurer Ltd',
            'is_company': True,
            'is_insurance_company': True,
        })
        agent = self.env['res.partner'].create({
            'name': 'Kiran Agent',
            'parent_id': ins_co.id,
        })
        branch = self.env['res.partner'].create({
            'name': 'Calicut Branch',
            'parent_id': ins_co.id,
            'type': 'branch',
            'street': 'Mavoor Road',
            'city': 'Kozhikode',
        })
        self.assertEqual(branch.type_address_label, 'Branch Address')
        partner_arch = self.env['res.partner'].get_view(view_type='form')['arch']
        self.assertIn("'branch': 'store'", partner_arch)

        ins_partner = self.env['automobile.vehicle.insurance'].sudo().create({
            'insurance_company_id': ins_co.id,
            'agent_id': agent.id,
            'branch_id': branch.id,
            'partnership_rate': 14.5,
        })
        self.assertEqual(ins_partner.agent_name, 'Kiran Agent')
        self.assertIn('Kozhikode', ins_partner.branch_address or '')
        ins_kanban_arch = self.env['automobile.vehicle.insurance'].get_view(
            view_id=self.env.ref('automobile_sales.view_automobile_vehicle_insurance_kanban').id,
            view_type='kanban',
        )['arch']
        self.assertIn('agent_name', ins_kanban_arch)
        self.assertIn('branch_address', ins_kanban_arch)
        self.assertIn('partnership_rate', ins_kanban_arch)

        # 3. Insurance Policy delivered vehicle model/variant & VIN filtering
        cust = self.env['res.partner'].create({'name': 'Delivered Owner'})
        parent_2 = self.env['fleet.vehicle.model'].create({
            'name': 'Civic',
            'brand_id': self.brand.id,
            'vehicle_type': 'car',
        })
        variant_2 = self.env['fleet.vehicle.model'].create({
            'name': 'Civic ZX',
            'parent_model': parent_2.id,
            'brand_id': self.brand.id,
            'vehicle_type': 'car',
            'base_list_price': 2100000.0,
        })
        sold_city = self.env['fleet.vehicle'].sudo().create({
            'parent_model_id': self.model_city_parent.id,
            'model_id': self.model_city.id,
            'vehicle_role': 'customer_sold',
            'customer_id': cust.id,
            'vin_sn': 'VIN-DELIV-CITY-1',
        })
        sold_civic = self.env['fleet.vehicle'].sudo().create({
            'parent_model_id': parent_2.id,
            'model_id': variant_2.id,
            'vehicle_role': 'customer_sold',
            'customer_id': cust.id,
            'vin_sn': 'VIN-DELIV-CIVIC-1',
        })
        policy_draft = self.env['automobile.insurance.policy'].new({
            'partner_id': cust.id,
        })
        policy_draft._compute_available_customer_vehicles()
        self.assertEqual(
            policy_draft.available_parent_model_ids,
            self.model_city_parent | parent_2,
        )
        policy_draft.parent_fleet_model_id = parent_2
        policy_draft._onchange_parent_fleet_model_id()
        self.assertEqual(policy_draft.fleet_model_id, variant_2)
        self.assertEqual(policy_draft.fleet_vehicle_id, sold_civic)
        self.assertNotIn(sold_city, policy_draft.available_fleet_vehicle_ids)

    def test_18_pdi_new_banners_and_insurance_policy_blank_new(self):
        """Verify PDI creation hides stock/employee warnings until saved and Insurance Policy New opens blank."""
        pdi_arch = self.env['automobile.pdi'].with_user(self.user_quality_insp).get_view(
            view_id=self.env.ref('automobile_sales.view_automobile_pdi_form').id,
            view_type='form',
        )['arch']
        self.assertIn("not id or is_delivery_vehicle_in_stock or state in ('passed', 'failed')", pdi_arch)
        self.assertIn("not id or employee_notified or state in ('passed', 'failed')", pdi_arch)
        self.assertIn("not id or state != 'draft' or employee_notified", pdi_arch)

        policy_arch = self.env['automobile.insurance.policy'].get_view(
            view_id=self.env.ref('automobile_sales.automobile_insurance_policy_view_form').id,
            view_type='form',
        )['arch']
        self.assertIn('invisible="not partner_id"', policy_arch)
        self.assertNotIn('name="vehicle_product_id"', policy_arch)

        sole_owner = self.env['res.partner'].create({
            'name': 'Sole Demo Vehicle Owner',
            'phone': '+91-9000011111',
            'email': 'sole.owner@example.com',
        })
        veh_sold = self.env['fleet.vehicle'].sudo().create({
            'parent_model_id': self.model_city_parent.id,
            'model_id': self.model_city.id,
            'vehicle_role': 'customer_sold',
            'customer_id': sole_owner.id,
            'vin_sn': 'VIN-SOLE-OWNER-1',
        })
        veh_assigned = self.env['fleet.vehicle'].sudo().create({
            'parent_model_id': self.model_city_parent.id,
            'model_id': self.model_city.id,
            'vehicle_role': 'showroom_stock',
            'customer_id': sole_owner.id,
            'vin_sn': 'VIN-SOLE-OWNER-2',
        })
        spec = {
            'partner_id': {},
            'customer_phone': {},
            'customer_email': {},
            'sale_order_id': {},
            'parent_fleet_model_id': {},
            'fleet_model_id': {},
            'fleet_vehicle_id': {},
            'available_parent_model_ids': {},
            'available_fleet_model_ids': {},
            'available_fleet_vehicle_ids': {},
            'ex_showroom_price': {},
        }
        initial = self.env['automobile.insurance.policy'].onchange({}, [], spec)['value']
        self.assertFalse(initial.get('partner_id'))
        self.assertFalse(initial.get('parent_fleet_model_id'))
        self.assertFalse(initial.get('fleet_model_id'))
        self.assertFalse(initial.get('fleet_vehicle_id'))
        self.assertEqual(initial.get('ex_showroom_price', 0.0), 0.0)

        policy_cust = self.env['automobile.insurance.policy'].new({'partner_id': sole_owner.id})
        policy_cust._compute_available_customer_vehicles()
        policy_cust._onchange_partner_id()
        self.assertEqual(policy_cust.customer_phone, '+91-9000011111')
        self.assertEqual(policy_cust.customer_email, 'sole.owner@example.com')
        self.assertFalse(policy_cust.parent_fleet_model_id)
        self.assertFalse(policy_cust.fleet_model_id)
        self.assertFalse(policy_cust.fleet_vehicle_id)
        self.assertEqual(policy_cust.ex_showroom_price, 0.0)
        self.assertIn(veh_sold, policy_cust.available_fleet_vehicle_ids)
        self.assertIn(veh_assigned, policy_cust.available_fleet_vehicle_ids)

    def test_19_pdi_assigned_lock_manual_ui_duplicate_and_validation(self):
        """Verify PDI assigned lock, form arrangement/auto-fill, duplicate prevention, start-gate, photo error, and post-submit rules."""
        Pdi = self.env['automobile.pdi']
        # 1. Verify form view arrangement (company, partner, variant, VIN, sale_order) and button rules
        pdi_view = self.env.ref('automobile_sales.view_automobile_pdi_form')
        raw_arch = pdi_view.arch_db
        veh_group_arch = raw_arch[raw_arch.index('string="Vehicle &amp; Order"'):]
        idx_company = veh_group_arch.index('name="company_id"')
        idx_partner = veh_group_arch.index('name="partner_id"')
        idx_variant = veh_group_arch.index('name="fleet_vehicle_id"')
        idx_vin = veh_group_arch.index('name="vin_sn"')
        idx_so = veh_group_arch.index('name="sale_order_id"')
        self.assertTrue(idx_company < idx_partner < idx_variant < idx_vin < idx_so)
        pdi_arch = Pdi.with_user(self.user_quality_insp).get_view(
            view_id=pdi_view.id,
            view_type='form',
        )['arch']
        self.assertIn("state != 'in_progress' or not is_delivery_vehicle_in_stock or not all_lines_checked", pdi_arch)
        self.assertIn('invisible="state != \'submitted\'"', pdi_arch)
        self.assertNotIn('action_open_latest_followup_pdi', pdi_arch)
        self.assertNotIn('name="previous_pdi_ids"', pdi_arch)
        self.assertNotIn('name="vehicle_product_id"', pdi_arch)
        self.assertNotIn('name="fleet_model_id"', pdi_arch)
        self.assertIn('name="page_checklist"', pdi_arch)
        self.assertIn('name="page_related_pdis"', pdi_arch)
        self.assertIn('name="related_pdi_ids"', pdi_arch)
        # Non-inspector Quality Team user cannot access Related PDIs page
        team_arch = Pdi.with_user(self.user_quality).get_view(
            view_id=pdi_view.id,
            view_type='form',
        )['arch']
        self.assertNotIn('name="page_related_pdis"', team_arch)
        self.assertNotIn('name="related_pdi_ids"', team_arch)
        # Customer and Vehicle Variant (fleet.vehicle) are editable in draft without SO, readonly when SO is set; vin_sn is readonly
        for fname in ('partner_id', 'fleet_vehicle_id'):
            self.assertIn(f'name="{fname}"', pdi_arch)
            self.assertIn("readonly=\"state != 'draft' or bool(sale_order_id)\"", pdi_arch)
        self.assertIn('name="vin_sn"', pdi_arch)
        self.assertIn('name="sale_order_id" readonly="state != \'draft\'"', pdi_arch)

        # 2. Setup customer, vehicle variant, VIN, and Sales Order
        cust_pdi = self.env['res.partner'].create({'name': 'PDI Flow Customer', 'email': 'pdi.flow@example.com'})
        other_cust = self.env['res.partner'].create({'name': 'Other PDI Customer'})
        vin_1 = self.env['fleet.vehicle'].sudo().create({
            'parent_model_id': self.model_city_parent.id,
            'model_id': self.model_city.id,
            'product_id': self.model_city.product_id.id,
            'vehicle_role': 'customer_sold',
            'customer_id': cust_pdi.id,
            'company_id': self.company.id,
            'vin_sn': 'VIN-PDI-FLOW-001',
        })
        other_model = self.env['fleet.vehicle.model'].sudo().create({
            'name': 'City VX Manual',
            'parent_model': self.model_city_parent.id,
            'brand_id': self.brand.id,
            'vehicle_type': 'car',
            'base_list_price': 1400000.0,
        })
        other_vin = self.env['fleet.vehicle'].sudo().create({
            'parent_model_id': self.model_city_parent.id,
            'model_id': other_model.id,
            'product_id': other_model.product_id.id,
            'vehicle_role': 'customer_sold',
            'customer_id': other_cust.id,
            'company_id': self.company.id,
            'vin_sn': 'VIN-PDI-OTHER-002',
        })

        # 2a. Customer-first UI flow: filters Vehicle Variant (fleet.vehicle) by customer & fills VIN Number
        draft_cust = Pdi.with_user(self.user_quality_insp).new({'company_id': self.company.id})
        draft_cust.partner_id = cust_pdi
        draft_cust._compute_available_vehicle_options()
        draft_cust._onchange_partner_id()
        self.assertIn(vin_1.id, draft_cust.available_fleet_vehicle_ids._origin.ids)
        self.assertNotIn(other_vin.id, draft_cust.available_fleet_vehicle_ids._origin.ids)
        draft_cust.fleet_vehicle_id = vin_1
        draft_cust._compute_available_vehicle_options()
        draft_cust._onchange_fleet_vehicle_id()
        self.assertEqual(draft_cust.vin_sn, 'VIN-PDI-FLOW-001')
        self.assertEqual(draft_cust.fleet_model_id, self.model_city)

        # 2b. Sales-Order-first UI flow: auto-fills company, customer, Vehicle Variant (fleet.vehicle), VIN Number
        so = self.env['sale.order'].sudo().create({
            'partner_id': cust_pdi.id,
            'user_id': self.user_sales.id,
            'company_id': self.company.id,
            'parent_fleet_model_id': self.model_city_parent.id,
            'fleet_model_id': self.model_city.id,
            'vehicle_product_id': self.model_city.product_id.id,
            'fleet_vehicle_id': vin_1.id,
        })
        draft_so = Pdi.with_user(self.user_quality_insp).new({})
        draft_so.sale_order_id = so
        draft_so._compute_available_vehicle_options()
        draft_so._onchange_sale_order_id()
        self.assertEqual(draft_so.company_id, so.company_id)
        self.assertEqual(draft_so.partner_id, cust_pdi)
        self.assertEqual(draft_so.fleet_vehicle_id, vin_1)
        self.assertEqual(draft_so.vin_sn, 'VIN-PDI-FLOW-001')
        self.assertEqual(draft_so.fleet_model_id, self.model_city)

        # 3. Quality Inspector creates standalone PDI for vin_1 -> fleet_model_id & vehicle_product_id computed; NO inspector creation email sent; duplicate active PDI blocked
        self.user_quality_insp.sudo().write({'email': 'pdi.insp.notify@example.com'})
        pdi = Pdi.with_user(self.user_quality_insp).create({
            'company_id': self.company.id,
            'partner_id': cust_pdi.id,
            'fleet_vehicle_id': vin_1.id,
            'inspector_id': self.user_quality_insp.id,
        })
        self.assertEqual(pdi.vin_sn, 'VIN-PDI-FLOW-001')
        self.assertEqual(pdi.fleet_model_id, self.model_city)
        self.assertEqual(pdi.vehicle_product_id, self.model_city.product_id)
        insp_mails = self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.pdi'),
            ('res_id', '=', pdi.id),
        ])
        self.assertFalse(insp_mails, 'Inspector creating PDI directly should not send inspector creation email.')
        self.assertEqual(pdi.state, 'draft')
        with self.assertRaises(ValidationError) as ctx:
            Pdi.with_user(self.user_quality_insp).create({
                'company_id': self.company.id,
                'fleet_vehicle_id': vin_1.id,
                'inspector_id': self.user_quality_insp.id,
            })
        self.assertIn(pdi.name, str(ctx.exception))

        # 4a. Cannot mark checklist items passed/failed in draft before Start Inspection
        with self.assertRaises(UserError):
            pdi.line_ids[:1].with_user(self.user_quality_insp).write({'status': 'passed'})

        # 1. Assign & Notify changes state to 'assigned' and blocks updates even by Quality Inspector
        pdi.with_user(self.user_quality_insp).write({
            'quality_user_id': self.user_quality.id,
            'inspection_deadline': fields.Datetime.now(),
        })
        pdi.with_user(self.user_quality_insp).action_assign_quality_employee()
        self.assertEqual(pdi.state, 'assigned')
        self.assertTrue(pdi.employee_notified)
        self.assertFalse(pdi.is_editable)
        with self.assertRaises(AccessError):
            pdi.with_user(self.user_quality_insp).write({'notes': 'Should be blocked in assigned'})
        with self.assertRaises(AccessError):
            pdi.with_user(self.user_quality).write({'notes': 'Employee also blocked in assigned'})
        with self.assertRaises(AccessError):
            pdi.line_ids[:1].with_user(self.user_quality).write({'status': 'passed'})

        # 4b. Start Inspection -> in_progress; Submit hidden until all checked; Photo ValidationError
        pdi.with_user(self.user_quality).action_start_inspection()
        self.assertEqual(pdi.state, 'in_progress')
        self.assertFalse(pdi.all_lines_checked)

        # 5a. Inspector cannot Mark Passed / Failed before submission
        with self.assertRaises(UserError):
            pdi.with_user(self.user_quality_insp).action_pass_pdi()
        with self.assertRaises(UserError):
            pdi.with_user(self.user_quality_insp).action_fail_pdi()

        # Mark first line failed, rest passed, NO photo yet -> all_lines_checked=True, submit raises ValidationError
        first_line = pdi.line_ids[:1]
        first_line.with_user(self.user_quality).write({'status': 'failed', 'remarks': 'Scratch'})
        pdi.line_ids[1:].with_user(self.user_quality).write({'status': 'passed'})
        self.assertTrue(pdi.all_lines_checked)
        with self.assertRaises(ValidationError) as photo_err:
            pdi.with_user(self.user_quality).action_submit_pdi()
        self.assertIn('Please ensure all checklist item have attach inspection photo', str(photo_err.exception))

        # Attach photos and submit
        sample_photo = base64.b64encode(b'pdi19-photo').decode()
        for line in pdi.line_ids:
            line.with_user(self.user_quality).write({'photo': sample_photo, 'photo_filename': f'{line.id}.jpg'})
        pdi.with_user(self.user_quality).action_submit_pdi()
        self.assertEqual(pdi.state, 'submitted')

        # 5b. Failed checklist line status cannot be changed after submission or on Mark Passed override
        with self.assertRaises(AccessError):
            first_line.with_user(self.user_quality_insp).write({'status': 'passed'})
        override_act = pdi.with_user(self.user_quality_insp).action_pass_pdi()
        self.assertEqual(override_act.get('res_model'), 'automobile.pdi.override.wizard')
        self.env['automobile.pdi.override.wizard'].with_user(self.user_quality_insp).create({
            'pdi_id': pdi.id,
            'override_reason': 'Minor cosmetic item accepted.',
        }).action_confirm_override()
        self.assertEqual(pdi.state, 'passed')
        self.assertEqual(first_line.status, 'failed')

        # 3b. Now that PDI is passed, a new PDI for vin_1 is allowed, links parent, cannot unlink, and opens internally
        pdi_next = Pdi.with_user(self.user_quality_insp).create({
            'company_id': self.company.id,
            'fleet_vehicle_id': vin_1.id,
            'inspector_id': self.user_quality_insp.id,
        })
        self.assertEqual(pdi_next.state, 'draft')
        self.assertIn(pdi, pdi_next.previous_pdi_ids)
        self.assertIn(pdi, pdi_next.related_pdi_ids)
        self.assertIn(pdi_next, pdi.related_pdi_ids)
        with self.assertRaises(UserError):
            pdi_next.with_user(self.user_quality_insp).write({'previous_pdi_ids': [Command.unlink(pdi.id)]})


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
        child_m = self.env['fleet.vehicle.model'].sudo().create({'name': 'LX', 'brand_id': brand.id, 'parent_model': parent_m.id, 'vehicle_type': 'car'})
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
        })
        demo_v = self.env['fleet.vehicle'].sudo().create({
            'model_id': child_m.id,
            'vehicle_role': 'demo_test_drive',
            'license_plate': 'TD-PORTAL-01',
        })
        emp = self.env['hr.employee'].sudo().create({'name': 'Portal TD Emp'})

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
