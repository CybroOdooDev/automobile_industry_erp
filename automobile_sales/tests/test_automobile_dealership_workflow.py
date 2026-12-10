# -*- coding: utf-8 -*-

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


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
        self.assertEqual(zx_vin.lot_id.name, 'VIN-ZX-101')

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

        # Marking Lead as Won automatically creates Job Card with all Lead data and makes Lead read-only
        lead.with_user(self.user_sales).action_set_won()
        self.assertEqual(lead.won_status, 'won')
        job_card = lead.job_card_id
        self.assertTrue(job_card)
        self.assertEqual(job_card.lead_id, lead)
        self.assertEqual(job_card.partner_id, self.customer)
        self.assertEqual(job_card.fleet_model_id, self.model_city)
        self.assertEqual(job_card.vehicle_product_id, zx_spec.product_id)
        self.assertEqual(job_card.customer_budget, 1600000.0)
        self.assertEqual(job_card.expected_revenue, 1550000.0)
        self.assertIn(td, job_card.test_drive_ids)

        # Won Lead is read-only for users (cannot edit fields or schedule new test drives)
        with self.assertRaises(UserError):
            lead.with_user(self.user_sales).write({'customer_budget': 1700000.0})
        with self.assertRaises(UserError):
            lead.with_user(self.user_sales_mgr).write({'name': 'Tampered Won Inquiry'})
        with self.assertRaises(UserError):
            lead.with_user(self.user_sales).action_schedule_test_drive()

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

        # Gate blocks Quotation before Customer Acceptance of Trade-In
        with self.assertRaises(UserError):
            job_card.with_user(self.user_sales).action_create_quotation()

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

        # Confirm SO -> moves Job Card to Done and triggers MO because local stock is 0
        order.action_confirm()
        self.assertEqual(job_card.state, 'done')
        self.assertEqual(order.allocation_status, 'manufacturing')
        self.assertTrue(order.automobile_mo_ids)

        # Simulate MO done -> creates standalone PDI and RTO
        mo = order.automobile_mo_ids[:1]
        mo.sudo().write({'qty_producing': 1.0})
        lot = self.env['stock.lot'].sudo().create({
            'name': 'MFG-VIN-7777',
            'product_id': zx_spec.product_id.id,
            'company_id': self.company.id,
        })
        mo.sudo().lot_producing_id = lot.id
        mo.sudo()._notify_automobile_order_ready() if mo.state == 'done' else mo.sudo().write({'state': 'done'})

        self.assertEqual(order.allocation_status, 'ready')
        self.assertTrue(order.pdi_id)
        self.assertTrue(order.rto_id)

        # Quality Team submits PDI -> locked for Quality Team -> Quality Inspector passes
        pdi = order.pdi_id
        pdi.with_user(self.user_quality).action_start_inspection()
        pdi.with_user(self.user_quality).action_submit_pdi()
        with self.assertRaises(AccessError):
            pdi.with_user(self.user_quality).write({'notes': 'Post submit fail'})
        pdi.with_user(self.user_quality_insp).write({'notes': 'Inspector checked & verified'})
        pdi.with_user(self.user_quality_insp).action_pass_pdi()
        self.assertEqual(pdi.state, 'passed')

        # Registration Group registers RTO -> locked for RTO team -> Sales Manager can edit -> Delivery email triggered
        rto = order.rto_id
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
        self.assertEqual(unit.lot_id.name, 'VIN-SELTOS-001')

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
            'lot_id': vin_unit.lot_id.id,
            'inventory_quantity': 1.0,
        }).action_apply_inventory()

        order = self.env['sale.order'].with_user(self.user_sales).create({
            'partner_id': self.customer.id,
            'user_id': self.user_sales.id,
            'fleet_model_id': self.model_city.id,
            'vehicle_product_id': zx_spec.product_id.id,
        })
        order.action_confirm()
        self.assertTrue(order.pdi_id)
        self.assertTrue(order.rto_id)

        pdi = order.pdi_id
        pdi.with_user(self.user_quality).action_start_inspection()
        first_line = pdi.line_ids[:1]
        first_line.with_user(self.user_quality).write({'status': 'failed', 'remarks': 'Minor paint scuff'})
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

        # Complete RTO so delivery gates pass
        order.rto_id.with_user(self.user_rto).write({'perm_reg_no': 'KL-07-AA-1234'})
        order.rto_id.with_user(self.user_rto).action_mark_registered()

        # Non-authorized users cannot create or validate delivery
        with self.assertRaises(AccessError):
            order.with_user(self.user_fleet).action_create_customer_delivery()
        with self.assertRaises(AccessError):
            order.with_user(self.user_rto).action_create_customer_delivery()
        with self.assertRaises(AccessError):
            order.with_user(self.user_sales_2).action_create_customer_delivery()

        # Responsible Salesperson CAN create and validate delivery
        order.with_user(self.user_sales).action_create_customer_delivery()
        picking = order.picking_ids[:1]
        self.assertTrue(picking)
        with self.assertRaises(AccessError):
            picking.with_user(self.user_sales_2).button_validate()
        with self.assertRaises(AccessError):
            picking.with_user(self.user_fleet).button_validate()

        picking.move_ids.write({'quantity': 1.0})
        if picking.move_line_ids:
            picking.move_line_ids[:1].lot_id = vin_unit.lot_id.id
        picking.with_user(self.user_sales).button_validate()
        self.assertEqual(picking.state, 'done')
