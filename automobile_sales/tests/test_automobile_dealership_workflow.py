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
        if not cls.env['automobile.pdi.template'].sudo().search_count([]):
            cls.env['automobile.pdi.template'].sudo().create([
                {'sequence': 10, 'name': 'Exterior Body & Paintwork Check'},
                {'sequence': 20, 'name': 'Engine & Electrical Check'},
            ])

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
            'customisation_notes': 'Install 3D mats before delivery',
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
        order.action_confirm()
        self.assertEqual(order.automobile_stage, 'sale')
        picking = order.picking_ids[:1]
        self.assertTrue(picking)
        self.assertFalse(picking.is_vehicle_available)
        self.assertTrue(order.pdi_id)
        self.assertTrue(order.pdi_id.inspector_id.has_group('automobile_sales.group_quality_inspector'))
        self.assertTrue(order.rto_id)
        self.assertFalse(order.is_delivery_vehicle_in_stock)
        self.assertFalse(order.rto_id.rto_ready_email_sent)

        # Without on-hand delivery stock, PDI Start/Submit and RTO Submit/Mark Registered are blocked
        with self.assertRaises(UserError):
            order.pdi_id.with_user(self.user_quality).action_start_inspection()
        with self.assertRaises(UserError):
            order.pdi_id.with_user(self.user_quality).action_submit_pdi()
        with self.assertRaises(UserError):
            order.rto_id.with_user(self.user_rto).action_submit_rto()
        order.rto_id.with_user(self.user_rto).write({'perm_reg_no': 'KL-07-ZZ-0001'})
        with self.assertRaises(UserError):
            order.rto_id.with_user(self.user_rto).action_mark_registered()

        # Vehicle becomes available in WH/Stock + Check Availability -> unlocks PDI & RTO actions and sends RTO Ready email
        self.env['stock.quant'].sudo().with_context(inventory_mode=True).create({
            'product_id': zx_spec.product_id.id,
            'location_id': order.warehouse_id.lot_stock_id.id,
            'inventory_quantity': 1.0,
        }).action_apply_inventory()
        picking.action_assign()

        self.assertTrue(picking.is_vehicle_available)
        self.assertTrue(order.pdi_id)
        self.assertEqual(picking.automobile_pdi_id, order.pdi_id)
        self.assertTrue(order.rto_id)
        self.assertTrue(order.is_delivery_vehicle_in_stock)
        self.assertTrue(order.rto_id.rto_ready_email_sent)

        # Quality Inspector assigns employee + deadline & notifies, then Quality Team completes checks & passes
        pdi = order.pdi_id
        pdi.with_user(self.user_quality_insp).write({
            'quality_user_id': self.user_quality.id,
            'inspection_deadline': fields.Datetime.now() + timedelta(days=2),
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
        rto.with_user(self.user_rto).write({
            'rto_office': 'Ernakulam RTO',
            'perm_reg_no': 'KL-07-ZZ-9999',
        })
        rto.with_user(self.user_rto).action_mark_registered()
        self.assertEqual(rto.state, 'registered')
        self.assertTrue(order.delivery_ready_email_sent)
        self.assertEqual(order.fleet_vehicle_id.license_plate, 'KL-07-ZZ-9999')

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
        self.assertTrue(order.rto_id)

        pdi = order.pdi_id
        pdi.with_user(self.user_quality_insp).write({
            'quality_user_id': self.user_quality.id,
            'inspection_deadline': fields.Datetime.now() + timedelta(days=2),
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

        # Complete RTO so delivery gates pass
        order.rto_id.with_user(self.user_rto).write({'perm_reg_no': 'KL-07-AA-1234'})
        order.rto_id.with_user(self.user_rto).action_mark_registered()

        # Non-authorized users cannot validate delivery
        with self.assertRaises(AccessError):
            picking.with_user(self.user_sales_2).button_validate()
        with self.assertRaises(AccessError):
            picking.with_user(self.user_fleet).button_validate()
        with self.assertRaises(AccessError):
            picking.with_user(self.user_rto).button_validate()

        picking.move_ids.write({'quantity': 1.0})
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

        # 4.2: Quality Inspector assigns Quality Employee; cannot submit with pending items or missing line photos
        pdi1.with_user(self.user_quality_insp).write({
            'quality_user_id': self.user_quality.id,
            'inspection_deadline': fields.Datetime.now() + timedelta(days=2),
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
        self.assertEqual(pdi2.previous_pdi_ids, pdi1)
        self.assertEqual(pdi2.attempt_number, 2)
        self.assertEqual(pdi1.state, 'failed')
        self.assertFalse(pdi2.quality_user_id)
        pdi2_insp_mail = self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.pdi'),
            ('res_id', '=', pdi2.id),
        ], order='id desc', limit=1)
        self.assertTrue(pdi2_insp_mail)
        self.assertIn(pdi2.inspector_id.partner_id, pdi2_insp_mail.recipient_ids)
        self.assertIn('recreated', (pdi2_insp_mail.body_html or '').lower())

        # 4.6: Quality Inspector assigns employee for recreated PDI #2 -> Fail Attempt #2 with Vendor Return
        pdi2.with_user(self.user_quality_insp).write({
            'quality_user_id': self.user_quality.id,
            'inspection_deadline': fields.Datetime.now() + timedelta(days=2),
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
        self.assertEqual(pdi3.previous_pdi_ids, pdi1 | pdi2)
        self.assertEqual(so_picking.state, 'assigned')
        self.assertFalse(pdi3.quality_user_id)
        pdi3_insp_mail = self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.pdi'),
            ('res_id', '=', pdi3.id),
        ], order='id desc', limit=1)
        self.assertTrue(pdi3_insp_mail)
        self.assertIn(pdi3.inspector_id.partner_id, pdi3_insp_mail.recipient_ids)

        # If Vendor Return runs when ANOTHER good unit IS already in stock -> NO Replacement PO, immediate fresh PDI
        current_qty = self.env['stock.quant'].sudo()._get_available_quantity(zx_spec.product_id, order.warehouse_id.lot_stock_id)
        self.env['stock.quant'].sudo().with_context(inventory_mode=True).create({
            'product_id': zx_spec.product_id.id,
            'location_id': order.warehouse_id.lot_stock_id.id,
            'inventory_quantity': current_qty + 2.0,
        }).action_apply_inventory()

        pdi3.with_user(self.user_quality_insp).write({
            'quality_user_id': self.user_quality.id,
            'inspection_deadline': fields.Datetime.now() + timedelta(days=2),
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

    def test_07_inspector_notify_rejected_trade_in_chain_quote_call_and_cancel_reason(self):
        # 1. Direct UI creation notifies Trade-In Inspector (mail + To-Do activity)
        direct_ti = self.env['automobile.trade.in'].with_user(self.user_trade_insp).create({
            'partner_id': self.customer.id,
            'trade_in_brand': 'Toyota',
            'trade_in_model': 'Glanza',
            'vehicle_year': '2022',
            'expected_value': 550000.0,
        })
        todo_type = self.env.ref('mail.mail_activity_data_todo')
        insp_todo = self.env['mail.activity'].sudo().search([
            ('res_model', '=', 'automobile.trade.in'),
            ('res_id', '=', direct_ti.id),
            ('activity_type_id', '=', todo_type.id),
        ], limit=1)
        self.assertTrue(insp_todo)
        self.assertEqual(insp_todo.user_id, direct_ti.inspector_id)

        insp_mail = self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.trade.in'),
            ('res_id', '=', direct_ti.id),
        ], order='id desc', limit=1)
        self.assertTrue(insp_mail)
        self.assertIn(direct_ti.inspector_id.partner_id, insp_mail.recipient_ids)

        # Assigning Trade Employee clears the To-Do activity and moves to inspection
        direct_ti.with_user(self.user_trade_insp).write({'trade_employee_id': self.user_trade_emp.id})
        direct_ti.with_user(self.user_trade_insp).action_send_for_inspection()
        self.assertFalse(insp_todo.exists())

        # 2 & 3. Inspector rejects submitted trade-in -> customer rejection email has 2 buttons;
        # Re-examination populates readonly Many2many previous_trade_in_ids across multiple attempts.
        direct_ti.with_user(self.user_trade_emp).write({
            'attachment_ids': [Command.create({
                'name': 'doc1.png',
                'raw': b'img1',
                'res_model': 'automobile.trade.in',
                'res_id': direct_ti.id,
            })],
        })
        direct_ti.with_user(self.user_trade_emp).action_submit_inspection()
        direct_ti.with_user(self.user_trade_insp).write({'inspector_remarks': 'Engine noise observed'})
        direct_ti.with_user(self.user_trade_insp).action_reject_trade_in()
        self.assertEqual(direct_ti.state, 'rejected')
        self.assertTrue(direct_ti.access_token)

        rej_mail = self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.trade.in'),
            ('res_id', '=', direct_ti.id),
        ], order='id desc', limit=1)
        urls = direct_ti.get_customer_decision_urls()
        self.assertIn(urls['accept_url'], rej_mail.body_html)
        self.assertIn(urls['reject_url'], rej_mail.body_html)

        # Customer rejects inspector rejection & requests Re-Examine -> Attempt #2
        direct_ti.action_customer_reject(reason='Workshop fixed the belt noise', followup_action='re_examine')
        ti_attempt2 = direct_ti.reexamination_ids[:1]
        self.assertEqual(ti_attempt2.attempt_number, 2)
        self.assertEqual(ti_attempt2.previous_trade_in_ids, direct_ti)

        # Re-reject Attempt #2 -> Attempt #3 holds [Attempt #1, Attempt #2] in previous_trade_in_ids
        ti_attempt2.with_user(self.user_trade_emp).write({
            'attachment_ids': [Command.create({
                'name': 'doc2.png',
                'raw': b'img2',
                'res_model': 'automobile.trade.in',
                'res_id': ti_attempt2.id,
            })],
        })
        ti_attempt2.with_user(self.user_trade_emp).action_submit_inspection()
        ti_attempt2.with_user(self.user_trade_insp).write({'assessed_value': 500000.0})
        ti_attempt2.with_user(self.user_trade_insp).action_pass_trade_in()
        ti_attempt2.action_customer_reject(reason='Still lower than market rate', followup_action='re_examine')
        ti_attempt3 = ti_attempt2.reexamination_ids[:1]
        self.assertEqual(ti_attempt3.attempt_number, 3)
        self.assertEqual(ti_attempt3.previous_trade_in_ids, direct_ti | ti_attempt2)

        # If customer ACCEPTS an inspector rejection -> stays rejected (not customer_accepted)
        ti_attempt3.with_user(self.user_trade_emp).write({
            'attachment_ids': [Command.create({
                'name': 'doc3.png',
                'raw': b'img3',
                'res_model': 'automobile.trade.in',
                'res_id': ti_attempt3.id,
            })],
        })
        ti_attempt3.with_user(self.user_trade_emp).action_submit_inspection()
        ti_attempt3.with_user(self.user_trade_insp).write({'inspector_remarks': 'Chassis damage'})
        ti_attempt3.with_user(self.user_trade_insp).action_reject_trade_in()
        ti_attempt3.action_customer_accept()
        self.assertEqual(ti_attempt3.state, 'rejected')
        self.assertTrue(ti_attempt3.customer_response_date)

        # 4. Customer rejecting sent quotation schedules immediate Call Activity + Calendar Event
        quote = self.env['sale.order'].with_user(self.user_sales).create({
            'partner_id': self.customer.id,
            'user_id': self.user_sales.id,
            'manager_approval_state': 'approved',
            'quotation_decision_token': 'q-tok-1',
        })
        quote.action_customer_reject_quotation(reason='Accessory package cost too high')
        self.assertEqual(quote.customer_approval_state, 'rejected')
        self.assertEqual(quote.manager_approval_state, 'draft')

        call_type = self.env.ref('mail.mail_activity_data_call')
        quote_call = self.env['mail.activity'].sudo().search([
            ('res_model', '=', 'sale.order'),
            ('res_id', '=', quote.id),
            ('activity_type_id', '=', call_type.id),
        ], limit=1)
        self.assertTrue(quote_call)
        self.assertEqual(quote_call.user_id, self.user_sales)
        self.assertEqual(quote_call.date_deadline, fields.Date.context_today(quote))
        self.assertTrue(quote_call.calendar_event_id)
        self.assertIn(self.customer, quote_call.calendar_event_id.partner_ids)
        self.assertIn(self.user_sales.partner_id, quote_call.calendar_event_id.partner_ids)

        # 5. Cancelling a Sale Order requires a reason via automobile.sale.cancel.wizard
        res = quote.with_user(self.user_sales).action_cancel()
        self.assertEqual(res.get('res_model'), 'automobile.sale.cancel.wizard')
        self.assertNotEqual(quote.state, 'cancel')

        cancel_wiz_blank = self.env['automobile.sale.cancel.wizard'].with_user(self.user_sales).create({
            'sale_order_ids': [Command.set([quote.id])],
            'cancel_reason': '   ',
        })
        with self.assertRaises(UserError):
            cancel_wiz_blank.action_confirm_cancel()

        cancel_wiz = self.env['automobile.sale.cancel.wizard'].with_user(self.user_sales).create({
            'sale_order_ids': [Command.set([quote.id])],
            'cancel_reason': 'Customer postponed vehicle purchase until next quarter',
        })
        cancel_wiz.action_confirm_cancel()
        self.assertEqual(quote.state, 'cancel')
        self.assertEqual(quote.cancel_reason, 'Customer postponed vehicle purchase until next quarter')

    def test_08_pdi_inspector_assignment_and_notification(self):
        spec = self.env['fleet.vehicle'].create({
            'model_id': self.model_city.id,
            'vehicle_role': 'catalog_spec',
            'fuel_type': 'gasoline',
            'transmission': 'automatic',
            'color': 'Blue',
            'car_value': 1400000.0,
        })
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.company.id)], limit=1)
        self.env['stock.quant'].sudo().with_context(inventory_mode=True).create({
            'product_id': spec.product_id.id,
            'location_id': warehouse.lot_stock_id.id,
            'inventory_quantity': 2.0,
        }).action_apply_inventory()

        # 1. Automatic PDI creation on order confirmation / stock reservation
        order_auto = self.env['sale.order'].with_user(self.user_sales).create({
            'partner_id': self.customer.id,
            'user_id': self.user_sales.id,
            'fleet_model_id': self.model_city.id,
            'vehicle_product_id': spec.product_id.id,
            'manager_approval_state': 'approved',
            'customer_approval_state': 'accepted',
        })
        order_auto.with_user(self.user_sales).action_confirm()
        pdi_auto = order_auto.pdi_id
        self.assertTrue(pdi_auto)
        self.assertTrue(pdi_auto.inspector_id.has_group('automobile_sales.group_quality_inspector'))
        self.assertTrue(pdi_auto.inspector_role)
        self.assertFalse(pdi_auto.quality_user_id)

        todo_type = self.env.ref('mail.mail_activity_data_todo')
        pdi_todo = self.env['mail.activity'].sudo().search([
            ('res_model', '=', 'automobile.pdi'),
            ('res_id', '=', pdi_auto.id),
            ('activity_type_id', '=', todo_type.id),
        ], limit=1)
        self.assertTrue(pdi_todo)
        self.assertEqual(pdi_todo.user_id, pdi_auto.inspector_id)

        pdi_mail = self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.pdi'),
            ('res_id', '=', pdi_auto.id),
        ], order='id desc', limit=1)
        self.assertTrue(pdi_mail)
        self.assertIn(pdi_auto.inspector_id.partner_id, pdi_mail.recipient_ids)

        # Non-inspector cannot assign quality_user_id/deadline; cannot start before inspector assigns employee
        with self.assertRaises(AccessError):
            pdi_auto.with_user(self.user_quality).write({'quality_user_id': self.user_quality.id})
        with self.assertRaises(UserError):
            pdi_auto.with_user(self.user_quality).action_start_inspection()

        # Assigning non-inspector raises ValidationError
        with self.assertRaises(ValidationError):
            pdi_auto.sudo().write({'inspector_id': self.user_sales.id})

        # Clicking Assign & Notify without deadline raises UserError
        deadline_dt = fields.Datetime.now() + timedelta(days=2)
        pdi_auto.with_user(pdi_auto.inspector_id).write({'quality_user_id': self.user_quality.id})
        self.assertFalse(pdi_auto.employee_notified)
        with self.assertRaises(UserError):
            pdi_auto.with_user(pdi_auto.inspector_id).action_assign_quality_employee()

        # Setting deadline and clicking Assign & Notify completes inspector To-Do, notifies & creates To-Do for employee
        pdi_auto.with_user(pdi_auto.inspector_id).write({'inspection_deadline': deadline_dt})
        pdi_auto.with_user(pdi_auto.inspector_id).action_assign_quality_employee()
        self.assertTrue(pdi_auto.employee_notified)
        self.assertFalse(pdi_todo.exists())
        emp_mail = self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.pdi'),
            ('res_id', '=', pdi_auto.id),
        ], order='id desc', limit=1)
        self.assertTrue(emp_mail)
        self.assertIn(self.user_quality.partner_id, emp_mail.recipient_ids)
        self.assertIn(pdi_auto.inspector_id.name, emp_mail.body_html or '')
        self.assertIn('before', (emp_mail.body_html or '').lower())
        emp_todo = self.env['mail.activity'].sudo().search([
            ('res_model', '=', 'automobile.pdi'),
            ('res_id', '=', pdi_auto.id),
            ('activity_type_id', '=', todo_type.id),
            ('user_id', '=', self.user_quality.id),
        ], limit=1)
        self.assertTrue(emp_todo)
        self.assertEqual(emp_todo.date_deadline, deadline_dt.date())

        # Once notified (employee_notified=True), employee & deadline are locked against modification
        user_quality_2 = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Quality Emp 2',
            'login': 'td_quality_2',
            'email': 'td_quality_2@example.com',
            'group_ids': [Command.set([self.env.ref('automobile_sales.group_quality_team').id])],
        })
        with self.assertRaises(UserError):
            pdi_auto.with_user(pdi_auto.inspector_id).write({'quality_user_id': user_quality_2.id})
        with self.assertRaises(UserError):
            pdi_auto.with_user(pdi_auto.inspector_id).write({'inspection_deadline': deadline_dt + timedelta(days=1)})

        # Start & submit pdi_auto, then mark FAILED with Re-PDI (same employee) -> unlocked for new employee & deadline!
        pdi_auto.with_user(self.user_quality).action_start_inspection()
        sample_photo = base64.b64encode(b'repdi-photo')
        for line in pdi_auto.line_ids:
            line.with_user(self.user_quality).write({
                'status': 'failed' if line == pdi_auto.line_ids[:1] else 'passed',
                'photo': sample_photo,
                'photo_filename': f'{line.id}.jpg',
            })
        pdi_auto.with_user(self.user_quality).action_submit_pdi()

        re_wiz_blank = self.env['automobile.pdi.fail.wizard'].with_user(self.user_quality_insp).create({
            'pdi_id': pdi_auto.id,
            'disposition': 're_pdi',
            'failure_reason': '   ',
            're_pdi_employee_mode': 'same',
        })
        with self.assertRaises(UserError):
            re_wiz_blank.action_confirm_fail()

        re_wiz = self.env['automobile.pdi.fail.wizard'].with_user(self.user_quality_insp).create({
            'pdi_id': pdi_auto.id,
            'disposition': 're_pdi',
            'failure_reason': 'Re-verify lighting alignment after adjustment',
            're_pdi_employee_mode': 'same',
            're_pdi_deadline': deadline_dt + timedelta(days=1),
        })
        re_wiz.action_confirm_fail()
        self.assertEqual(pdi_auto.state, 'failed')
        self.assertEqual(pdi_auto.failure_disposition, 're_pdi')
        pdi_re1 = order_auto.pdi_id
        self.assertEqual(pdi_re1.with_user(self.user_quality_insp).previous_pdi_ids, pdi_auto)
        self.assertEqual(pdi_re1.attempt_number, 2)
        # Auto-assigned & emailed immediately on Confirm Fail & Execute; fields are locked
        self.assertTrue(pdi_re1.employee_notified)
        self.assertEqual(pdi_re1.quality_user_id, self.user_quality)
        re1_emp_mail = self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.pdi'),
            ('res_id', '=', pdi_re1.id),
        ], order='id desc', limit=1)
        self.assertTrue(re1_emp_mail)
        self.assertIn(self.user_quality.partner_id, re1_emp_mail.recipient_ids)
        with self.assertRaises(UserError):
            pdi_re1.with_user(self.user_quality_insp).write({'inspection_deadline': deadline_dt + timedelta(days=5)})

        # Complete pdi_re1 and test Re-PDI with 'new' employee option -> auto-assigns user_quality_2 & accumulates M2M chain
        new_deadline = fields.Datetime.now() + timedelta(days=3)
        pdi_re1.with_user(self.user_quality).action_start_inspection()
        for line in pdi_re1.line_ids:
            line.with_user(self.user_quality).write({
                'status': 'failed' if line == pdi_re1.line_ids[:1] else 'passed',
                'photo': sample_photo,
                'photo_filename': f'{line.id}.jpg',
            })
        pdi_re1.with_user(self.user_quality).action_submit_pdi()
        re_wiz_new = self.env['automobile.pdi.fail.wizard'].with_user(self.user_quality_insp).create({
            'pdi_id': pdi_re1.id,
            'disposition': 're_pdi',
            'failure_reason': 'Assign second quality employee for final re-PDI',
            're_pdi_employee_mode': 'new',
            're_pdi_user_id': user_quality_2.id,
            're_pdi_deadline': new_deadline,
        })
        re_wiz_new.action_confirm_fail()
        pdi_re2 = order_auto.pdi_id
        self.assertEqual(pdi_re2.attempt_number, 3)
        self.assertEqual(pdi_re2.quality_user_id, user_quality_2)
        self.assertTrue(pdi_re2.employee_notified)
        self.assertEqual(pdi_re2.with_user(self.user_quality_insp).previous_pdi_ids, pdi_auto | pdi_re1)
        self.assertEqual(pdi_re2.with_user(self.user_admin).previous_pdi_ids, pdi_auto | pdi_re1)
        with self.assertRaises(AccessError):
            pdi_re2.with_user(self.user_quality).read(['previous_pdi_ids'])
        with self.assertRaises(AccessError):
            pdi_re2.with_user(self.user_sales).read(['previous_pdi_ids'])
        re2_emp_mail = self.env['mail.mail'].sudo().search([
            ('model', '=', 'automobile.pdi'),
            ('res_id', '=', pdi_re2.id),
        ], order='id desc', limit=1)
        self.assertTrue(re2_emp_mail)
        self.assertIn(user_quality_2.partner_id, re2_emp_mail.recipient_ids)
        if pdi_re2.fleet_vehicle_id:
            self.assertTrue(pdi_re2.with_user(self.user_quality).fleet_vehicle_id.display_name)
            with self.assertRaises(AccessError):
                pdi_re2.fleet_vehicle_id.with_user(self.user_quality).write({'vin_sn': 'TAMPER-VIN'})

        # Verify automobile.pdi.template access restricted strictly to Quality Inspector & Administrator
        with self.assertRaises(AccessError):
            self.env['automobile.pdi.template'].with_user(self.user_quality).search([])
        with self.assertRaises(AccessError):
            self.env['automobile.pdi.template'].with_user(self.user_sales).search([])
        tmpl_rec = self.env['automobile.pdi.template'].with_user(self.user_quality_insp).create({
            'sequence': 90,
            'name': 'Inspector Checklist Custom Item',
        })
        self.assertTrue(tmpl_rec.exists())
        tmpl_rec.with_user(self.user_admin).write({'sequence': 95})

        # 2. Competing orders when 2 units exist: order_wait reserves the 2nd unit (stock gate True),
        # while order_btn has 0 remaining on-hand stock (stock gate False) yet PDI & RTO are created with Quality Inspector
        order_wait = self.env['sale.order'].with_user(self.user_sales).create({
            'partner_id': self.customer.id,
            'user_id': self.user_sales.id,
            'fleet_model_id': self.model_city.id,
            'vehicle_product_id': spec.product_id.id,
            'manager_approval_state': 'approved',
            'customer_approval_state': 'accepted',
        })
        order_wait.with_user(self.user_sales).action_confirm()
        self.assertTrue(order_wait.pdi_id)
        self.assertTrue(order_wait.rto_id)
        self.assertTrue(order_wait.pdi_id.inspector_id.has_group('automobile_sales.group_quality_inspector'))
        self.assertTrue(order_wait.is_delivery_vehicle_in_stock)

        order_btn = self.env['sale.order'].with_user(self.user_sales).create({
            'partner_id': self.customer.id,
            'user_id': self.user_sales.id,
            'fleet_model_id': self.model_city.id,
            'vehicle_product_id': spec.product_id.id,
            'manager_approval_state': 'approved',
            'customer_approval_state': 'accepted',
        })
        order_btn.with_user(self.user_sales).action_confirm()
        self.assertTrue(order_btn.pdi_id)
        self.assertTrue(order_btn.rto_id)
        self.assertFalse(order_btn.is_delivery_vehicle_in_stock)
        self.assertFalse(order_btn.pdi_id.is_delivery_vehicle_in_stock)
        self.assertFalse(order_btn.rto_id.is_delivery_vehicle_in_stock)

        # Clear pdi_id via sudo to verify picking button action_create_pdi() also sets Quality Inspector
        old_pdi = order_btn.pdi_id
        order_btn.sudo().write({'pdi_id': False})
        old_pdi.sudo().unlink()
        picking_btn = order_btn.picking_ids[:1]
        picking_btn.with_user(self.user_sales).action_create_pdi()
        pdi_btn = order_btn.pdi_id
        self.assertTrue(pdi_btn)
        self.assertTrue(pdi_btn.inspector_id.has_group('automobile_sales.group_quality_inspector'))
        self.assertFalse(pdi_btn.quality_user_id)
        self.assertEqual(picking_btn.pdi_inspector_id, pdi_btn.inspector_id)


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

    def test_02_portal_inspector_rejected_trade_in_accept_and_reexamine(self):
        ti_ack = self.env['automobile.trade.in'].sudo().create({
            'partner_id': self.customer.id,
            'trade_in_brand': 'Kia',
            'trade_in_model': 'Seltos',
            'vehicle_year': '2020',
            'trade_employee_id': self.trade_emp.id,
            'inspector_id': self.inspector.id,
            'inspector_remarks': 'Flood damage detected',
            'access_token': 'insp-rej-ack-1',
            'state': 'rejected',
        })
        res_ack = self.url_open(f'/automobile/trade_in/{ti_ack.id}/accept/{ti_ack.access_token}')
        self.assertEqual(res_ack.status_code, 200)
        ti_ack.invalidate_recordset()
        self.assertEqual(ti_ack.state, 'rejected')
        self.assertTrue(ti_ack.customer_response_date)

        ti_re = self.env['automobile.trade.in'].sudo().create({
            'partner_id': self.customer.id,
            'trade_in_brand': 'Kia',
            'trade_in_model': 'Sonet',
            'vehicle_year': '2022',
            'trade_employee_id': self.trade_emp.id,
            'inspector_id': self.inspector.id,
            'inspector_remarks': 'Unclear service log',
            'access_token': 'insp-rej-re-2',
            'state': 'rejected',
        })
        res_form = self.url_open(f'/automobile/trade_in/{ti_re.id}/reject/{ti_re.access_token}')
        self.assertEqual(res_form.status_code, 200)
        self.assertIn('Respond to Trade-In Rejection', res_form.text)
        csrf = self._extract_csrf_token(res_form.text)
        res_submit = self.url_open(
            f'/automobile/trade_in/{ti_re.id}/reject/submit',
            data={
                'csrf_token': csrf,
                'token': ti_re.access_token,
                'rejection_reason': 'Attaching full authorized service history now',
                'followup_action': 're_examine',
            },
        )
        self.assertEqual(res_submit.status_code, 200)
        ti_re.invalidate_recordset()
        self.assertEqual(ti_re.state, 'customer_rejected')
        self.assertEqual(ti_re.reexamination_count, 1)
        self.assertEqual(ti_re.reexamination_ids[:1].previous_trade_in_ids, ti_re)
