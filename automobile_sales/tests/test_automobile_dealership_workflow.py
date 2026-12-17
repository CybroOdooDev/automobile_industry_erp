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
        cls.model_city = cls.env['fleet.vehicle.model'].create({
            'name': 'City',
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


        # Confirm SO -> standard Odoo creates Delivery immediately; 0 stock means NO PDI/RTO yet
        # Confirm SO -> moves Job Card to Done and triggers MO because local stock is 0
        order.action_confirm()
        self.assertEqual(order.automobile_stage, 'sale')
        picking = order.picking_ids[:1]
        self.assertTrue(picking)
        self.assertFalse(picking.is_vehicle_available)
        self.assertFalse(order.pdi_id)


        # Vehicle becomes available in WH/Stock + Check Availability -> creates PDI ONLY (still no RTO)
        self.env['stock.quant'].sudo().with_context(inventory_mode=True).create({
            'product_id': zx_spec.product_id.id,
            'location_id': order.warehouse_id.lot_stock_id.id,
            'inventory_quantity': 1.0,
        }).action_apply_inventory()
        picking.action_assign()

        self.assertTrue(picking.is_vehicle_available)
        self.assertTrue(order.pdi_id)
        self.assertEqual(picking.automobile_pdi_id, order.pdi_id)
        self.assertFalse(order.rto_id)

        # Quality Team completes every line (status + mandatory photo), submits -> Quality Inspector passes -> creates RTO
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
        self.assertTrue(order.rto_id)
        self.assertEqual(picking.automobile_rto_id, order.rto_id)

        # Registration Group registers RTO -> RTO Ready Email sent on creation -> locked -> Delivery email triggered
        rto = order.rto_id
        self.assertTrue(rto.rto_ready_email_sent)
        rto_mail = self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.rto.registration'),
            ('res_id', '=', rto.id),
        ], order='id desc', limit=1)
        self.assertTrue(rto_mail)
        self.assertIn(rto.name, rto_mail.subject or '')
        rto_doc = self.env['ir.attachment'].sudo().create({
            'name': 'rto_kyc_form20.pdf',
            'raw': b'%PDF-1.4 rto-doc',
            'mimetype': 'application/pdf',
            'res_model': 'automobile.rto.registration',
            'res_id': rto.id,
        })
        rto.with_user(self.user_rto).write({
            'rto_office': 'Ernakulam RTO',
            'rto_fee_paid': 12000.0,
            'attachment_ids': [Command.set([rto_doc.id])],
        })
        rto.with_user(self.user_rto).action_submit_rto()
        self.assertEqual(rto.state, 'submitted')
        self.assertTrue(rto.rc_book_id)
        # Only perm_reg_no and notes can be edited in Submitted stage
        rto.with_user(self.user_rto).write({'perm_reg_no': 'KL-07-ZZ-9999'})
        rto.rc_book_id.with_user(self.user_rto).write({
            'rc_number': 'RC-KL07-9999',
            'rc_digital_copy': base64.b64encode(b'%PDF-1.4 rc-zz-9999').decode(),
            'rc_digital_filename': 'rc_zz_9999.pdf',
        })
        rto.rc_book_id.with_user(self.user_rto).action_rc_digital_issued()
        self.assertEqual(rto.state, 'submitted')
        rto.with_user(self.user_rto).action_mark_registered()
        self.assertEqual(rto.state, 'registered')
        self.assertTrue(rto.license_plate_id)
        self.assertTrue(rto.plate_allotted_email_sent)
        self.assertFalse(order.delivery_ready_email_sent)
        self.assertEqual(order.fleet_vehicle_id.license_plate, 'KL-07-ZZ-9999')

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
            'fleet_model_id': self.model_city.id,
            'vehicle_product_id': zx_spec.product_id.id,
        })
        order.with_user(self.user_sales).action_request_manager_approval()
        order.with_user(self.user_sales_mgr).action_manager_approve()
        order.action_customer_accept_quotation()
        order.action_confirm()
        picking = order.picking_ids[:1]
        self.assertTrue(picking)
        self.assertTrue(picking.is_vehicle_available)
        self.assertTrue(order.pdi_id)
        self.assertEqual(picking.automobile_pdi_id, order.pdi_id)
        self.assertFalse(order.rto_id)

        pdi = order.pdi_id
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
        # RTO created only after PDI Passed
        self.assertTrue(order.rto_id)
        self.assertEqual(picking.automobile_rto_id, order.rto_id)

        # Complete RTO registration; delivery stays blocked until HSRP plate is affixed
        rto_doc_aa = self.env['ir.attachment'].sudo().create({
            'name': 'rto_aa_doc.pdf',
            'raw': b'%PDF-1.4 rto-aa-doc',
            'mimetype': 'application/pdf',
            'res_model': 'automobile.rto.registration',
            'res_id': order.rto_id.id,
        })
        order.rto_id.with_user(self.user_rto).write({
            'rto_office': 'Ernakulam RTO',
            'rto_fee_paid': 12000.0,
            'attachment_ids': [Command.set([rto_doc_aa.id])],
        })
        order.rto_id.with_user(self.user_rto).action_submit_rto()
        order.rto_id.with_user(self.user_rto).write({'perm_reg_no': 'KL-07-AA-1234'})
        order.rto_id.rc_book_id.with_user(self.user_rto).write({
            'rc_number': 'RC-KL07-1234',
            'rc_digital_copy': base64.b64encode(b'%PDF-1.4 rc-aa-1234').decode(),
            'rc_digital_filename': 'rc_aa_1234.pdf',
        })
        order.rto_id.rc_book_id.with_user(self.user_rto).action_rc_digital_issued()
        order.rto_id.with_user(self.user_rto).action_mark_registered()
        self.assertEqual(order.rto_id.state, 'registered')
        self.assertEqual(order.rto_id.rc_state, 'digital_issued')
        picking.move_ids.write({'quantity': 1.0})
        with self.assertRaises(UserError):
            picking.with_user(self.user_sales).button_validate()

        # Affix HSRP plate via linked License Plate record & PO -> delivery gate passes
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
        so_picking = order.picking_ids[:1]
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

        # 4.4 + 4.5: Fail with Repair -> creates Repair Order -> completion creates Attempt #2 PDI
        fail_act = pdi1.with_user(self.user_quality_insp).action_fail_pdi()
        self.assertEqual(fail_act.get('res_model'), 'automobile.pdi.fail.wizard')
        fail_wiz1 = self.env['automobile.pdi.fail.wizard'].with_user(self.user_quality_insp).create({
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
        self.assertFalse(so_picking.is_vehicle_available)

        # Validate Vendor Return of bad unit, then receive Replacement PO -> reserves & triggers Attempt #3 PDI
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
        self.assertEqual(so_picking.state, 'assigned')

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
        self.assertTrue(child_model.product_id)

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
        job_card = self.env['automobile.job.card'].with_user(self.user_sales).create({
            'partner_id': self.customer.id,
            'parent_fleet_model_id': parent_model.id,
            'fleet_model_id': child_model.id,
            'trade_in_ids': [Command.set([ti_draft.id, ti_rejected.id, ti_acc_1.id, ti_acc_2.id])],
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

        # 2. Vehicle Types on fleet.vehicle.model & Features filtering + Airbags
        vtype_car = self.env.ref('automobile_sales.vehicle_type_car')
        vtype_bike = self.env.ref('automobile_sales.vehicle_type_bike')
        self.assertTrue(vtype_car.is_vehicle_type)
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
        child_car = self.env['fleet.vehicle.model'].with_user(self.user_fleet).create({
            'name': 'SX Option',
            'parent_model': parent_car.id,
            'default_fuel_type': 'gasoline',
            'color': 'Pearl White',
            'safety_feature_ids': [Command.set([feat_car_only.id])],
        })
        # Child display_name and product.product name follow Variant Name + Fuel Type + Color
        self.assertEqual(child_car.display_name, 'SX Option (Gasoline, Pearl White)')
        self.assertEqual(child_car.product_id.name, 'SX Option (Gasoline, Pearl White)')

        lead = self.env['crm.lead'].with_user(self.user_sales).create({
            'name': 'Creta Interest',
            'partner_id': self.customer.id,
            'parent_fleet_model_id': parent_car.id,
            'fleet_model_id': child_car.id,
        })
        self.assertEqual(lead.fleet_model_id.display_name, 'SX Option (Gasoline, Pearl White)')
        self.assertEqual(lead.vehicle_product_id.name, 'SX Option (Gasoline, Pearl White)')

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

    def test_09_fancy_number_hsrp_plate_emails_and_rc_workflow(self):
        """End-to-end Fancy Number (Job Card -> SO -> RTO), HSRP Plate emails & gate, and post-delivery RC tracking."""
        self.company.automobile_hsrp_vendor_id = False
        child_city = self.env['fleet.vehicle.model'].create({
            'name': 'City VX Fancy',
            'brand_id': self.brand.id,
            'parent_model': self.model_city.id,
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
        self.env['fleet.vehicle'].create({
            'model_id': child_city.id,
            'vehicle_role': 'showroom_stock',
            'product_id': spec.product_id.id,
            'vin_sn': 'VIN-FANCY-0007',
        })
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.company.id)], limit=1)
        self.env['stock.quant'].sudo().with_context(inventory_mode=True).create({
            'product_id': spec.product_id.id,
            'location_id': warehouse.lot_stock_id.id,
            'inventory_quantity': 1.0,
        }).action_apply_inventory()

        # 1. Capture fancy number request on Job Card -> flows to Quotation & SO
        jc = self.env['automobile.job.card'].with_user(self.user_sales).create({
            'partner_id': self.customer.id,
            'parent_fleet_model_id': self.model_city.id,
            'fleet_model_id': child_city.id,
            'vehicle_product_id': spec.product_id.id,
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
        order.with_user(self.user_sales).action_confirm()

        # RTO MUST NOT be created before PDI passes (neither automatically nor manually)
        self.assertFalse(order.rto_id)
        with self.assertRaises(UserError):
            self.env['automobile.rto.registration'].sudo().create({'sale_order_id': order.id})

        # Pass PDI -> RTO is now created automatically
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

        # 2. RTO validations before submit: missing RTO office, missing documents, invalid reg no, negative fee, fancy gate
        with self.assertRaises(UserError):
            rto.with_user(self.user_rto).action_submit_rto()
        with self.assertRaises(ValidationError):
            rto.with_user(self.user_rto).write({'rto_fee_paid': -100.0})
        with self.assertRaises(ValidationError):
            rto.with_user(self.user_rto).write({'perm_reg_no': 'INVALID@@'})
        with self.assertRaises(UserError):
            rto.with_user(self.user_rto).action_open_license_plate()
        with self.assertRaises(UserError):
            rto.with_user(self.user_rto).action_open_rc_book()

        # Submit RTO requires at least one RTO document
        rto.with_user(self.user_rto).write({'rto_office': 'Ernakulam RTO'})
        with self.assertRaises(UserError):
            rto.with_user(self.user_rto).action_submit_rto()

        rto_doc = self.env['ir.attachment'].sudo().create({
            'name': 'customer_rto_docs.pdf',
            'raw': b'%PDF-1.4 rto-documents-pdf',
            'mimetype': 'application/pdf',
            'res_model': 'automobile.rto.registration',
            'res_id': rto.id,
        })
        rto.with_user(self.user_rto).write({
            'attachment_ids': [Command.set([rto_doc.id])],
        })
        fancy_rec.with_user(self.user_rto).write({
            'fancy_booking_ref': 'PARI-FANCY-0007',
            'fancy_fee_paid_by': 'dealership',
        })
        # Submit must fail when RTO Fee Paid is missing / zero
        with self.assertRaises(UserError):
            rto.with_user(self.user_rto).action_submit_rto()

        rto.with_user(self.user_rto).write({'rto_fee_paid': 15500.0})

        # Submit must fail while fancy auction is still pending on standalone Fancy Number form
        fancy_rec.with_user(self.user_rto).action_start_auction()
        self.assertEqual(fancy_rec.state, 'auction_pending')
        self.assertEqual(rto.fancy_status, 'auction_pending')
        with self.assertRaises(UserError):
            rto.with_user(self.user_rto).action_submit_rto()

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

        rto.with_user(self.user_rto).action_submit_rto()
        self.assertEqual(rto.state, 'submitted')
        self.assertTrue(rto.rc_book_id)
        self.assertFalse(rto.license_plate_id)

        # In Submitted stage, only perm_reg_no and notes can be edited (all other fields locked)
        with self.assertRaises(AccessError):
            rto.with_user(self.user_rto).write({'attachment_ids': [Command.clear()]})
        with self.assertRaises(AccessError):
            rto.with_user(self.user_rto).write({'rto_fee_paid': 9999.0})
        rto.with_user(self.user_rto).write({'perm_reg_no': 'KL-07-CD-0007', 'notes': 'Submitted to RTO office'})
        self.assertEqual(rto.notes, 'Submitted to RTO office')

        # Cannot click Registration before RC PDF is issued
        with self.assertRaises(UserError):
            rto.with_user(self.user_rto).action_mark_registered()

        # Verify RTO Fee and Company-Paid Fancy Number Fee synced onto confirmed Sales Order lines
        rto_so_line = order.order_line.filtered(lambda l: l.automobile_line_type == 'rto_charge')[:1]
        fancy_so_line = order.order_line.filtered(lambda l: l.automobile_line_type == 'fancy_number')[:1]
        self.assertTrue(rto_so_line)
        self.assertEqual(rto_so_line.price_unit, 15500.0)
        self.assertTrue(fancy_so_line)
        self.assertEqual(fancy_so_line.price_unit, 25000.0)

        # 4. RC Book PDF validations & Digital RC Issued by RTO group (RTO stays in Submitted so Registration button shows)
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
        self.assertEqual(rto.state, 'submitted')
        self.assertEqual(rc_rec.rc_number, 'KL-07-CD-0007')
        self.assertTrue(rc_rec.rc_valid_upto and rc_rec.rc_valid_upto > rc_rec.rc_issue_date)
        with self.assertRaises(AccessError):
            rc_rec.with_user(self.user_rto).write({'notes': 'TAMPER'})

        # 5. Now click Registration on RTO -> moves to 'registered', locks perm_reg_no, creates License Plate + sends email
        rto.with_user(self.user_rto).action_mark_registered()
        self.assertEqual(rto.state, 'registered')
        self.assertTrue(rto.license_plate_id)
        self.assertTrue(rto.plate_allotted_email_sent)
        self.assertTrue(rto.rc_digital_copy)
        self.assertEqual(rto.rc_digital_filename, 'RC-KL07-0007.pdf')
        self.assertEqual(rto.rc_number, 'KL-07-CD-0007')
        with self.assertRaises(AccessError):
            rto.with_user(self.user_rto).write({'perm_reg_no': 'KL-07-XX-1111'})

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

        # 6. Delivery stays blocked until HSRP plate is affixed; PO creation, price sync & auto-receive work cleanly
        picking = order.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing')[:1]
        picking.move_ids.write({'quantity': 1.0})
        with self.assertRaises(UserError):
            picking.with_user(self.user_sales).button_validate()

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

        hsrp_so_line = order.order_line.filtered(lambda l: l.automobile_line_type == 'hsrp_plate')[:1]
        self.assertTrue(hsrp_so_line)
        self.assertEqual(hsrp_so_line.price_unit, 1150.0)
        plate_rec.hsrp_po_id.sudo().order_line[:1].write({'price_unit': 1350.0})
        self.assertEqual(plate_rec.hsrp_unit_cost, 1350.0)
        self.assertEqual(hsrp_so_line.price_unit, 1350.0)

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
        plate_rec.with_user(self.user_rto).action_affix_plate()
        self.assertEqual(plate_rec.state, 'affixed')
        self.assertEqual(rto.plate_state, 'affixed')
        self.assertTrue(order.delivery_ready_email_sent)

        with self.assertRaises(AccessError):
            plate_rec.with_user(self.user_rto).write({'notes': 'Tamper'})

        # Delivery Order validates cleanly (PDI Passed + RC Issued + RTO Registered + HSRP Affixed)
        picking.with_user(self.user_sales).button_validate()
        self.assertEqual(picking.state, 'done')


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
